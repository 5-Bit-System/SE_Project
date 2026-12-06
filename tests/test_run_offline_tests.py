"""Unit tests for tools/run_offline_tests.py."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from tools.run_offline_tests import (
    DEFAULT_HEAVY_FILE_WEIGHTS,
    extract_test_files,
    merge_junit_xml,
    partition_files,
)


def test_extract_test_files_parses_deduplicates_and_filters(tmp_path: Path) -> None:
    existing_non_py = tmp_path / "custom_test_file"
    existing_non_py.write_text("placeholder", encoding="utf-8")

    lines = [
        "",
        "   ",
        "================ test session starts ================",
        "----------------",
        "tests/b/test_two.py::test_alpha",
        "tests/a/test_one.py::TestCls::test_beta",
        "tests/a/test_one.py::TestCls::test_gamma",
        f"{existing_non_py}::test_custom",
        "not_a_real_file_without_py_suffix",
        "3 tests collected, 1 deselected in 0.12s",
        "no tests ran in 0.01s",
    ]

    assert extract_test_files(lines) == sorted(
        [
            "tests/a/test_one.py",
            "tests/b/test_two.py",
            str(existing_non_py),
        ]
    )


def test_partition_files_disjoint_complete_and_spreads_heavy_files() -> None:
    heavy_files = [f"tests/hus/{name}" for name in list(DEFAULT_HEAVY_FILE_WEIGHTS)[:4]]
    light_files = [f"tests/unit/test_light_{idx}.py" for idx in range(8)]
    all_files = heavy_files + light_files

    shards = partition_files(all_files, workers=4)

    assert len(shards) == 4
    assert all(shard == sorted(shard) for shard in shards)
    flattened = [item for shard in shards for item in shard]
    assert len(flattened) == len(all_files)
    assert set(flattened) == set(all_files)

    # Every one of the top-4 heavy files must land in a distinct shard.
    heavy_shard_indices = {
        idx for idx, shard in enumerate(shards) for f in heavy_files if f in shard
    }
    assert len(heavy_shard_indices) == 4


def test_partition_files_handles_empty_and_caps_workers() -> None:
    assert partition_files([], workers=4) == []
    shards = partition_files(["tests/test_a.py", "tests/test_b.py"], workers=8)
    assert len(shards) == 2
    assert {f for shard in shards for f in shard} == {"tests/test_a.py", "tests/test_b.py"}


def test_partition_files_falls_back_to_file_byte_size(tmp_path: Path) -> None:
    big_a = tmp_path / "test_big_a.py"
    big_b = tmp_path / "test_big_b.py"
    small_a = tmp_path / "test_small_a.py"
    small_b = tmp_path / "test_small_b.py"

    big_a.write_text("x" * 5000, encoding="utf-8")
    big_b.write_text("y" * 4800, encoding="utf-8")
    small_a.write_text("a" * 50, encoding="utf-8")
    small_b.write_text("b" * 50, encoding="utf-8")

    shards = partition_files([str(big_a), str(big_b), str(small_a), str(small_b)], workers=2)

    assert len(shards) == 2
    assert (str(big_a) in shards[0]) != (str(big_b) in shards[0])


def test_merge_junit_xml_combines_suites_and_sums_attributes(tmp_path: Path) -> None:
    shard1 = tmp_path / "shard1.xml"
    shard2 = tmp_path / "shard2.xml"
    shard1.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuites>"
        '<testsuite name="shard1" tests="2" errors="0" failures="1" skipped="0" time="1.250">'
        '<testcase classname="a" name="test_ok" time="0.500" />'
        '<testcase classname="a" name="test_fail" time="0.750"><failure message="boom"/></testcase>'
        "</testsuite>"
        "</testsuites>",
        encoding="utf-8",
    )
    shard2.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite name="shard2" tests="3" errors="1" failures="0" skipped="1" time="2.500">'
        '<testcase classname="b" name="test_1" time="1.000" />'
        '<testcase classname="b" name="test_2" time="1.000" />'
        '<testcase classname="b" name="test_3" time="0.500"><skipped/></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )

    output = tmp_path / "nested" / "reports" / "pytest-offline.xml"
    merged_path = merge_junit_xml([shard1, shard2], output)

    assert merged_path == output
    assert output.is_file()

    root = ET.parse(output).getroot()
    assert root.tag == "testsuites"
    assert root.attrib["tests"] == "5"
    assert root.attrib["errors"] == "1"
    assert root.attrib["failures"] == "1"
    assert root.attrib["skipped"] == "1"
    assert root.attrib["time"] == "3.750"

    suites = root.findall("testsuite")
    assert len(suites) == 2
    testcases = root.findall(".//testcase")
    assert len(testcases) == 5
