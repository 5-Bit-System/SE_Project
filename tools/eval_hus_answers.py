"""Ask the v2 Lookup whole conversations with the real model and check the answers. Paid calls.

    python -m tools.eval_hus_answers [--only TEXT] [--show]

Cases: tests/hus/data/answer_cases.jsonl. Checks of a turn: `start` (first words), `has` / `not` (text in the reply),
`codes` (exactly these courses are listed), `codes_sub` (no other course is listed), `n` (number of courses listed).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from app.config import get_settings
from app.hus.graph.llm import build_chat_model
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

CASES = Path("tests/hus/data/answer_cases.jsonl")
_LISTED = re.compile(r"^\s*(?:- |\d+\. )?(?:#+ |\*\*)([A-Z]{3}\d{4}[A-Z]?)\b", re.MULTILINE)


def problems(turn: dict[str, Any], reply: str) -> list[str]:
    plain = reply.replace("**", "").lstrip("# \n")
    listed = set(_LISTED.findall(reply))
    found = []
    if (start := turn.get("start")) and not plain.startswith(start):
        found.append(f"does not start with {start!r}")
    found += [f"misses {t!r}" for t in turn.get("has", []) if t not in reply]
    found += [f"contains {t!r}" for t in turn.get("not", []) if t in reply]
    if "codes" in turn and listed != set(turn["codes"]):
        found.append(f"lists {sorted(listed)}, expected {sorted(turn['codes'])}")
    if "codes_sub" in turn and not (listed and listed <= set(turn["codes_sub"])):
        found.append(f"lists {sorted(listed)}, expected a part of {sorted(turn['codes_sub'])}")
    if "n" in turn and len(listed) != turn["n"]:
        found.append(f"lists {len(listed)} courses, expected {turn['n']}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="run the conversations that contain this text")
    parser.add_argument("--show", action="store_true", help="print the replies of failed turns")
    args = parser.parse_args()
    logging.getLogger("app.hus.v2").setLevel(logging.INFO)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(threadName)s %(message)s")
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [c for c in cases if not args.only or any(args.only in t["q"] for t in c["turns"])]
    model, data = build_chat_model(get_settings(), temperature=0.0), HUSRAGData.load_current()

    def run(case: dict[str, Any]) -> list[tuple[str, str, float, list[str], str, bool]]:
        runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
        rows = []
        for turn in case["turns"]:
            began = time.time()
            try:
                reply = runtime.chat(HUSQuestion(
                    question=turn["q"], major=case["major"], allow_generated_reference=True), account_id="eval").reply
                found = problems(turn, reply)
            except Exception as exc:
                reply, found = "", [f"crash {type(exc).__name__}: {exc}"[:200]]
            rows.append((case["major"], turn["q"], time.time() - began, found, reply, len(turn) > 1))
        return rows

    with ThreadPoolExecutor(3) as pool:
        rows = [row for found in pool.map(run, cases) for row in found]
    checked = [r for r in rows if r[5] or r[3]]
    for major, question, seconds, found, reply, _ in rows:
        if found:
            print(f"FAIL {major} | {question} | {seconds:.1f}s | {'; '.join(found)}")
            if args.show:
                print("     " + reply[:900].replace("\n", "\n     "))
    times = [r[2] for r in rows]
    print(f"{sum(not r[3] for r in checked)}/{len(checked)} checked turns right; "
          f"median {statistics.median(times):.1f}s, worst {max(times):.1f}s over {len(rows)} turns")


if __name__ == "__main__":
    main()
