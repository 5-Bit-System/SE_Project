"""Parallel offline pytest runner using greedy LPT file sharding."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MARKER = (
    "not postgres and not hus_postgres and not full_catalog_acceptance "
    "and not ui and not historical_eval"
)

# Seed weights for known heavy test files (larger than typical file byte sizes)
# so LPT places them into distinct shards first.
DEFAULT_HEAVY_FILE_WEIGHTS: dict[str, int] = {
    "test_f3_runtime_api.py": 120_000,
    "test_f3_runtime_release.py": 110_000,
    "test_program_questions.py": 100_000,
    "test_question_catalog.py": 90_000,
    "test_f3_detail.py": 70_000,
    "test_retrieval_configuration.py": 65_000,
    "test_hybrid_retrieval.py": 55_000,
    "test_vector_query.py": 50_000,
    "test_lookup_grounded_source_scope.py": 45_000,
}

_SUMMARY_SUBSTRINGS = (
    " tests collected",
    " test collected",
    "no tests ran",
    " deselected",
)


@dataclass(frozen=True)
class ShardResult:
    index: int
    files: list[str]
    returncode: int
    elapsed: float
    stdout: str
    stderr: str
    xml_path: Path


def extract_test_files(lines: Iterable[str]) -> list[str]:
    """Extract sorted unique test file paths from pytest --collect-only -q output."""
    files: set[str] = set()
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("=", "-")):
            continue
        lower = line.lower()
        if any(token in lower for token in _SUMMARY_SUBSTRINGS):
            continue
        candidate = line.split("::", 1)[0].strip()
        if not candidate:
            continue
        if candidate.endswith(".py") or Path(candidate).is_file():
            files.add(candidate)
    return sorted(files)


def _file_weight(file_path: str, weights: Mapping[str, int | float] | None) -> float:
    basename = Path(file_path).name
    if weights is not None:
        if file_path in weights:
            return float(weights[file_path])
        if basename in weights:
            return float(weights[basename])
    if basename in DEFAULT_HEAVY_FILE_WEIGHTS:
        return float(DEFAULT_HEAVY_FILE_WEIGHTS[basename])
    try:
        return float(os.path.getsize(file_path))
    except OSError:
        return 1.0


def partition_files(
    files: Sequence[str],
    workers: int,
    weights: Mapping[str, int | float] | None = None,
) -> list[list[str]]:
    """Partition test files into balanced shards using greedy LPT."""
    if not files:
        return []
    shard_count = min(max(1, workers), len(files))
    weighted = sorted(
        ((_file_weight(path, weights), path) for path in files),
        key=lambda item: (-item[0], item[1]),
    )
    shards: list[list[str]] = [[] for _ in range(shard_count)]
    loads: list[float] = [0.0] * shard_count
    for weight, path in weighted:
        target = min(range(shard_count), key=lambda idx: (loads[idx], idx))
        shards[target].append(path)
        loads[target] += weight
    return [sorted(shard) for shard in shards if shard]


def merge_junit_xml(shard_xml_paths: Sequence[Path | str], output_path: Path | str) -> Path:
    """Merge shard JUnit XML reports into a single <testsuites> XML file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    root = ET.Element("testsuites")
    totals = {"tests": 0, "errors": 0, "failures": 0, "skipped": 0}
    total_time = 0.0

    for raw_path in shard_xml_paths:
        path = Path(raw_path)
        if not path.is_file():
            continue
        tree = ET.parse(path)
        elem = tree.getroot()
        suites = [elem] if elem.tag == "testsuite" else list(elem.findall("testsuite"))
        for suite in suites:
            root.append(suite)
            for key in totals:
                try:
                    totals[key] += int(suite.attrib.get(key, "0"))
                except ValueError:
                    pass
            try:
                total_time += float(suite.attrib.get("time", "0"))
            except ValueError:
                pass

    for key, value in totals.items():
        root.set(key, str(value))
    root.set("time", f"{total_time:.3f}")

    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    return out


def _collect_test_files(marker: str, extra_args: Sequence[str]) -> tuple[int, list[str], str, str]:
    cmd = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", marker, *extra_args]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
    if proc.returncode not in (0, 5):
        return proc.returncode, [], proc.stdout, proc.stderr
    return proc.returncode, extract_test_files(proc.stdout.splitlines()), proc.stdout, proc.stderr


def _run_shard(
    index: int,
    shard_files: list[str],
    marker: str,
    extra_args: Sequence[str],
    root_tmp: Path,
) -> ShardResult:
    shard_tmp = root_tmp / f"shard_{index}_tmp"
    shard_tmp.mkdir(parents=True, exist_ok=True)
    shard_xml = root_tmp / f"shard_{index}.xml"

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    tmp_str = str(shard_tmp)
    env["TMPDIR"] = tmp_str
    env["TEMP"] = tmp_str
    env["TMP"] = tmp_str

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-m",
        marker,
        f"--junitxml={shard_xml}",
        *extra_args,
        *shard_files,
    ]
    start = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
    elapsed = time.monotonic() - start
    return ShardResult(
        index=index,
        files=shard_files,
        returncode=proc.returncode,
        elapsed=elapsed,
        stdout=proc.stdout,
        stderr=proc.stderr,
        xml_path=shard_xml,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run offline pytest suite across parallel shards.")
    parser.add_argument("-m", "--marker", default=DEFAULT_MARKER, help="Pytest -m expression.")
    parser.add_argument("--junitxml", default=None, help="Merged JUnit XML output path.")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(4, max(1, os.cpu_count() or 2)),
        help="Maximum number of parallel pytest shards.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args, extra_args = parser.parse_known_args(argv)
    if extra_args and extra_args[0] == "--":
        extra_args = extra_args[1:]

    collect_rc, files, collect_out, collect_err = _collect_test_files(args.marker, extra_args)
    if collect_rc not in (0, 5):
        if collect_out:
            sys.stdout.write(collect_out)
        if collect_err:
            sys.stderr.write(collect_err)
        return collect_rc

    if not files:
        print("No matching test files collected.")
        if args.junitxml:
            merge_junit_xml([], args.junitxml)
        return 0

    shards = partition_files(files, args.workers)
    root_tmp = Path(tempfile.mkdtemp(prefix="offline-pytest-shards-"))
    try:
        with ThreadPoolExecutor(max_workers=len(shards)) as executor:
            futures = [
                executor.submit(_run_shard, idx, shard, args.marker, extra_args, root_tmp)
                for idx, shard in enumerate(shards, start=1)
            ]
            results = [future.result() for future in futures]

        results.sort(key=lambda r: r.index)
        if args.junitxml:
            merge_junit_xml([r.xml_path for r in results], args.junitxml)

        for res in results:
            print(
                f"shard {res.index}: files={len(res.files)} "
                f"elapsed={res.elapsed:.2f}s returncode={res.returncode}"
            )

        failed = [res for res in results if res.returncode != 0]
        for res in failed:
            print(f"\n--- shard {res.index} FAILED (returncode={res.returncode}) ---")
            if res.stdout:
                sys.stdout.write(res.stdout)
                if not res.stdout.endswith("\n"):
                    sys.stdout.write("\n")
            if res.stderr:
                sys.stderr.write(res.stderr)
                if not res.stderr.endswith("\n"):
                    sys.stderr.write("\n")

        return 1 if failed else 0
    finally:
        shutil.rmtree(root_tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
