"""hard_v1 evaluation of the HUS RAG graph: pack validation, per-turn checks, runner and report.

The pack lives in data/hus/evaluation/hard_v1/cases.jsonl. Gold is checked against the pinned
release, so it cannot drift silently. API keys come only from the environment.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import statistics
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.hus.f2_lookup import lookup_f2_course_facts
from app.hus.graph.llm import redact_api_key
from app.hus.rag_loader import HUSRAGData
from app.hus.text_utils import tokens

STATUSES = {"answered", "no_information", "needs_clarification"}
_CODE = re.compile(r"[A-Z]{3}\d{4}[A-Z]?")


def _norm(text: Any) -> str:
    return f" {' '.join(tokens(str(text or '')))} "


def load_pack(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _gold_prerequisites(facts: dict) -> list[str]:
    named = [p["course_code"] for p in facts.get("prerequisites_named") or [] if p.get("course_code")]
    raw = [code for value in facts.get("prerequisites_raw") or [] for code in _CODE.findall(str(value))]
    return sorted(set(named or raw))


def _aggregate_errors(where: str, expect: dict, data: HUSRAGData, major: str, version: str) -> list[str]:
    errors = []
    if "program_credits" in expect:
        real = (data.get_f2_program(major=major, version=version) or {}).get("credits_required")
        if expect["program_credits"] != real:
            errors.append(f"{where}: program_credits {expect['program_credits']} != release {real}")
    group = expect.get("group")
    if group:
        key = group["group_key"]
        rule = next((r for r in data.f2_group_rules(major=major, version=version) if r["group_key"] == key), None)
        if rule is None:
            return errors + [f"{where}: unknown group {key}"]
        if "min_credits" in group and group["min_credits"] != rule.get("min_credits_if_selected"):
            errors.append(f"{where}: {key} min_credits {group['min_credits']} != release {rule.get('min_credits_if_selected')}")
        courses = len(data.f2_courses_in_group(key, major=major, version=version))
        if "courses" in group and group["courses"] != courses:
            errors.append(f"{where}: {key} courses {group['courses']} != release {courses}")
    return errors


def validate_pack(cases: list[dict], data: HUSRAGData) -> list[str]:
    errors: list[str] = []
    scopes = set(data.program_scopes().values())
    seen: set[str] = set()
    for case in cases:
        cid = case.get("case_id")
        if cid in seen:
            errors.append(f"{cid}: duplicate case_id")
        seen.add(cid)
        major, version = case.get("major"), case.get("version")
        if (major, version) not in scopes:
            errors.append(f"{cid}: unknown scope {major}/{version}")
            continue
        chunk_ids = {c.chunk_id for ds in ("f1", "f3") for c in data.chunks(ds, major=major, allow_generated=True)}
        if not case.get("turns"):
            errors.append(f"{cid}: no turns")
        for n, turn in enumerate(case.get("turns") or [], 1):
            expect = turn.get("expect") or {}
            if expect.get("status") not in STATUSES:
                errors.append(f"{cid} turn {n}: invalid status {expect.get('status')!r}")
            for chunk in expect.get("cite_any") or []:
                if chunk not in chunk_ids:
                    errors.append(f"{cid} turn {n}: unknown chunk {chunk}")
            errors += _aggregate_errors(f"{cid} turn {n}", expect, data, major, version)
            facts = expect.get("facts") or {}
            if facts:
                real = lookup_f2_course_facts(data, course_code=facts.get("course_code", ""), major=major, version=version)
                if real is None:
                    errors.append(f"{cid} turn {n}: unknown course {facts.get('course_code')}")
                    continue
                if "credits" in facts and facts["credits"] != real.get("credits"):
                    errors.append(f"{cid} turn {n}: credits {facts['credits']} != release {real.get('credits')}")
                if "prerequisites" in facts and sorted(facts["prerequisites"]) != _gold_prerequisites(real):
                    errors.append(f"{cid} turn {n}: prerequisites {facts['prerequisites']} != release {_gold_prerequisites(real)}")
    return errors


def _facts_ok(expected: dict, answer: dict) -> bool:
    reply = _norm(answer.get("reply"))
    got = answer.get("facts") or {}
    code = expected.get("course_code")
    if code and _norm(code) not in reply and got.get("course_code") != code:
        return False
    if "credits" in expected:
        n = int(expected["credits"])
        direct = got.get("credits") == n or (got.get("field") == "credits" and got.get("value") == n)
        # The first credit count after the course code belongs to it; later ones may be other courses'.
        after = reply[reply.find(_norm(code)):] if code and _norm(code) in reply else reply
        first = re.search(r" (\d+) (?:tin chi|tin|tc) ", after)
        if not direct and not (first and int(first.group(1)) == n):
            return False
    if "prerequisites" in expected:
        listed = reply + _norm(json.dumps(got.get("value"), ensure_ascii=False))
        if any(_norm(p) not in listed for p in expected["prerequisites"]):
            return False
    return True


def check_turn(expect: dict, answer: dict) -> dict[str, bool]:
    reply = _norm(answer.get("reply"))
    checks = {"status": answer.get("status") == expect.get("status")}
    if "dataset" in expect:
        checks["dataset"] = answer.get("dataset") == expect["dataset"]
    if "facts" in expect:
        checks["facts"] = _facts_ok(expect["facts"], answer)
    if "must_include" in expect:
        checks["must_include"] = all(any(_norm(p) in reply for p in group) for group in expect["must_include"])
    if "must_not_include" in expect:
        checks["must_not_include"] = not any(_norm(p) in reply for p in expect["must_not_include"])
    if "cite_any" in expect:
        checks["cite_any"] = bool(set(expect["cite_any"]) & set(answer.get("cited_chunk_ids") or []))
    return checks


JUDGE_KEYS = ("correctness", "completeness", "groundedness")
Judge = Callable[[str, str, list[str], str], "dict | None"]


def _redact(text: str) -> str:
    return redact_api_key(text, os.environ.get("GEMINI_API_KEY", ""))[:500]


class _FallbackLog(logging.Handler):
    """Collects the graph's silent LLM fallbacks (quota, 503): such a turn measures the fallback, not the system."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "falling back" in message:
            self.messages.append(message)


def _run_turn(question: str, expect: dict, case: dict, chat: Callable, judge: Judge, account: str, conv: uuid.UUID) -> dict:
    from app.schemas.hus import HUSQuestion

    started = time.time()
    fallbacks, graph_log = _FallbackLog(), logging.getLogger("app.hus.graph")
    graph_log.addHandler(fallbacks)
    try:
        request = HUSQuestion(question=question, major=case["major"], version=case["version"],
                              allow_generated_reference=bool(case.get("allow_generated_reference")))
        reply = chat(request, account, conv)
    except Exception as exc:  # recorded on the turn; a quota error must not end the run
        return {"question": question, "error": _redact(repr(exc)), "checks": {}, "judge": None,
                "sec": round(time.time() - started, 2)}
    finally:
        graph_log.removeHandler(fallbacks)
    if fallbacks.messages:  # an error, so resume re-runs the turn once quota is back
        return {"question": question, "error": _redact("llm_fallback: " + " | ".join(fallbacks.messages)),
                "checks": {}, "judge": None, "sec": round(time.time() - started, 2)}
    answer = reply.hus_answer
    citations = answer.citations if answer else []
    turn = {
        "question": question,
        "status": answer.status if answer else None,
        "dataset": answer.dataset if answer else None,
        "reply": reply.reply,
        "facts": answer.facts if answer else {},
        "cited_chunk_ids": [c.metadata.get("chunk_id") for c in citations if c.metadata.get("chunk_id")],
        "generation_mode": reply.generation_mode,
        "error": None,
        "sec": round(time.time() - started, 2),
    }
    turn["checks"] = check_turn(expect, turn)
    turn["judge"] = None
    if turn["status"] == "answered" and expect.get("status") == "answered":  # judging an expected refusal would reward it
        quotes = "\n\n".join(f"[{c.citation_id}] {c.quote}" for c in citations)
        try:
            turn["judge"] = judge(question, reply.reply, list(expect.get("points") or []), quotes)
        except Exception as exc:
            turn["judge_error"] = _redact(repr(exc))
    return turn


def run_pack(cases: list[dict], chat: Callable, judge: Judge, out: Path, repeats: int = 3, pause: float = 0.0) -> None:
    """Run every case `repeats` times, one conversation per (case, repeat); resumable, errors are retried."""
    out = Path(out)
    kept = [r for r in (_read_rows(out) if out.exists() else []) if not any(t.get("error") for t in r["turns"])]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept), encoding="utf-8")
    done = {(r["case_id"], r["repeat"]) for r in kept}
    for repeat in range(repeats):
        for case in cases:
            if (case["case_id"], repeat) in done:
                continue
            account, conv, turns = f"eval-{uuid.uuid4().hex}", uuid.uuid4(), []
            for turn in case["turns"]:
                turns.append(_run_turn(turn["question"], turn["expect"], case, chat, judge, account, conv))
                if pause:  # free-tier RPM: spacing calls avoids 429s that would only be re-run
                    time.sleep(pause)
                if turns[-1]["error"]:
                    break
            row = {"case_id": case["case_id"], "category": case["category"], "repeat": repeat, "turns": turns}
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            print(case["case_id"], repeat, [t.get("status") or "ERROR" for t in turns], flush=True)


def _read_rows(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:  # a run killed mid-write leaves a partial last line; that pair is re-run
            continue
    return rows


def _summary(rows: list[dict]) -> dict:
    turns = [t for r in rows for t in r["turns"]]
    scored = [t for t in turns if not t.get("error")]
    checks: dict[str, list[bool]] = defaultdict(list)
    for t in scored:
        for name, ok in t["checks"].items():
            checks[name].append(ok)
    expected = [t for t in scored if t.get("expected_status", "answered") == "answered"]
    judged = [t["judge"] for t in expected if t.get("judge")]
    passed_by_case: dict[str, set[bool]] = defaultdict(set)
    for r in rows:
        if not any(t.get("error") for t in r["turns"]):
            passed_by_case[r["case_id"]].add(all(all(t["checks"].values()) for t in r["turns"]))
    return {
        "rows": len(rows),
        "turns": len(turns),
        "errors": len(turns) - len(scored),
        "turn_pass": round(sum(all(t["checks"].values()) for t in scored) / len(scored), 3) if scored else None,
        "checks": {k: round(sum(v) / len(v), 3) for k, v in sorted(checks.items())},
        "judge": {k: round(statistics.mean(j[k] for j in judged), 3) for k in JUDGE_KEYS} if judged else None,
        "judge_missing": sum(1 for t in expected if t.get("status") == "answered" and not t.get("judge")),
        "unstable_cases": sum(1 for v in passed_by_case.values() if len(v) > 1),
    }


def report(rows: list[dict], cases: list[dict]) -> dict:
    category = {c["case_id"]: c["category"] for c in cases}
    expect = {c["case_id"]: [t["expect"]["status"] for t in c["turns"]] for c in cases}
    rows = [{**r, "turns": [{**t, "expected_status": status} for t, status in zip(r["turns"], expect.get(r["case_id"], []))]}
            for r in rows]
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[category.get(r["case_id"], "unknown")].append(r)
    return {"overall": _summary(rows), "by_category": {k: _summary(v) for k, v in sorted(groups.items())}}


class JudgeScore(BaseModel):
    correctness: int = Field(ge=0, le=2, description="0 sai, 1 đúng một phần, 2 đúng")
    completeness: int = Field(ge=0, le=2, description="0 thiếu ý chính, 1 thiếu một số ý, 2 đủ các ý mong đợi")
    groundedness: int = Field(ge=0, le=2, description="0 có ý không có trong trích đoạn, 1 phần lớn bám, 2 hoàn toàn bám")


JUDGE_PROMPT = (
    "Bạn là giám khảo chấm câu trả lời của trợ lý học vụ HUS. Chỉ dựa trên các ý mong đợi và trích đoạn nguồn, "
    "chấm 0-2 cho: correctness (đúng với ý mong đợi), completeness (đủ các ý mong đợi), "
    "groundedness (mọi khẳng định đều có trong trích đoạn). Không thưởng cho văn phong.\n\n"
    "Câu hỏi: {question}\n\nÝ mong đợi:\n{points}\n\nTrích đoạn nguồn:\n{quotes}\n\nCâu trả lời:\n{reply}"
)


def build_judge() -> Judge:
    from app.config import get_settings
    from app.hus.graph.llm import build_chat_model

    model = build_chat_model(get_settings(), temperature=0.0).with_structured_output(JudgeScore)

    def judge(question: str, reply: str, points: list[str], quotes: str) -> dict | None:
        text = JUDGE_PROMPT.format(question=question, reply=reply, quotes=quotes or "(không có)",
                                   points="\n".join(f"- {p}" for p in points) or "(không nêu; chấm theo trích đoạn)")
        return model.invoke(text).model_dump()

    return judge


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--pack", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--pause", type=float, default=0.0, help="seconds to wait after each turn")
    rep = sub.add_parser("report")
    rep.add_argument("--pack", type=Path, required=True)
    rep.add_argument("--results", type=Path, required=True)
    args = parser.parse_args(argv)
    cases = load_pack(args.pack)
    if args.cmd == "report":
        result = report(_read_rows(args.results), cases)
        (args.results.parent / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result["overall"], ensure_ascii=False, indent=1))
        return
    from langgraph.checkpoint.memory import MemorySaver

    from app.services.hus_service import build_hus_runtime

    runtime = build_hus_runtime(checkpointer=MemorySaver())  # in-memory: eval never writes chat history
    if runtime.vector_store is None or runtime.chat_model is None:
        raise SystemExit("GEMINI_API_KEY and the Postgres vector store must be configured")
    run_pack(cases, lambda q, acc, conv: runtime.chat(q, account_id=acc, conversation_id=conv),
             build_judge(), args.out, repeats=args.repeats, pause=args.pause)


if __name__ == "__main__":
    main()
