"""Offline CLI for the university course recommendation criteria."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from tools.rec_eval.contract import DATA_DIR, PROGRAMS, Curriculum, load_answer_key


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("phải là số nguyên dương")
    return number


def _provenance(keys: Mapping[str, Curriculum]) -> dict:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, check=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        commit = None
    digests = {}
    for short, program in PROGRAMS.items():
        filename = f"answer_key_{short}.json"
        digests[filename] = (
            hashlib.sha256((DATA_DIR / filename).read_bytes()).hexdigest()
            if program in keys else None
        )
    return {"git_commit": commit, "answer_key_sha256": digests}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Đánh giá ngoại tuyến luồng gợi ý môn học.")
    parser.add_argument("--per-stratum", type=_positive, default=4)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument("--workers", type=_positive, default=6)
    parser.add_argument("--tier", choices=("1", "2", "all"), default="all")
    parser.add_argument("--output", type=Path, default=Path("rec_eval_report"))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--review-pack", type=Path)
    args = parser.parse_args(argv)

    os.environ.update(
        PYTHON_DOTENV_DISABLED="1",
        STORAGE_BACKEND="json",
        DATABASE_MODEL="hus",
        DATABASE_URL="",
        RECOMMENDATION_LLM_ENABLED="false",
        HUS_RAG_LLM_ENABLED="false",
        GEMINI_API_KEY="",
        GEMINI_API_KEYS="",
        GEMINI_API_KEYS_FILE="",
    )
    from tools.rec_eval.adapter import curriculum_from_catalog, load_catalogs
    from tools.rec_eval.runner import build_report, to_markdown

    catalogs = load_catalogs()
    keys = {}
    for short, program in PROGRAMS.items():
        try:
            keys[program] = load_answer_key(short)
        except FileNotFoundError:
            continue
    if args.review_pack is not None:
        from tools.rec_eval.review_pack import create_pack

        curricula = {
            program: keys.get(program) or curriculum_from_catalog(catalog)
            for program, catalog in catalogs.items()
        }
        create_pack(curricula, args.review_pack, args.seed)
        print(f"Đã tạo phiếu duyệt cho 20 hồ sơ tại {args.review_pack}")
        return 0
    report = build_report(
        catalogs,
        keys,
        per_stratum=args.per_stratum,
        seed=args.seed,
        workers=args.workers,
        tier=args.tier,
    )
    report["settings"]["strict"] = args.strict
    report["provenance"] = _provenance(keys)
    markdown = to_markdown(report)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown.split("\n\n## Ca thử và ví dụ", 1)[0])
    print(f"\nBáo cáo tại {args.output}")
    return int(args.strict and any(row["status"] == "fail" for row in report["mandatory"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
