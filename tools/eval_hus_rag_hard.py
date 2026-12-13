"""hard_v1 evaluation of the HUS RAG graph: pack validation, per-turn checks, runner and report.

The pack lives in data/hus/evaluation/hard_v1/cases.jsonl. Gold is checked against the pinned
release, so it cannot drift silently. API keys come only from the environment.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.hus.f2_lookup import lookup_f2_course_facts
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
        if not direct and not re.search(rf" {n} (?:tin chi|tin|tc) ", reply):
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
