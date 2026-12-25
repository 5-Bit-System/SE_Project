"""Compare the old router (v1) with the v2 flag step on tests/hus/data/flag_cases.jsonl.

    python -m tools.eval_hus_flags --pipeline v1|v2 [--split dev|holdout|all] [--out FILE] [--limit N]

Both pipelines call the configured model (paid). A field is scored only when the case states it,
either as one value in `expected` or as a list in `expected.accept`. `requests` holds the intents of the
question in any order; a case that does not state it must stay one request. A failed model call is
reported as an error and left out of the accuracy figures.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from app.hus.text_utils import extract_course_codes
from app.hus.v2.contracts import INTENT_DATASET
from app.schemas.hus import HUSQuestion

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "tests" / "hus" / "data" / "flag_cases.jsonl"
FIELDS = ("dataset", "intent", "course_codes", "group_key", "course_type", "detail", "other_major",
          "requests", "overview")
DATASETS = ("f1", "f2", "f3", "clarify", "out_of_scope")
SPLITS = ("dev", "holdout")
MAX_PARALLEL_CALLS = 4

# Old (route, field) -> new intent. The old router has no how_to_study intent, so v1 can never
# answer those cases correctly. It also has no course_type or detail: v1 reports the defaults.
V1_INTENTS: dict[tuple[str, str | None], str] = {
    ("f1", "introduction"): "introduction",
    ("f1", "careers"): "careers",
    ("f1", "further_study"): "further_study",
    ("f1", "objectives"): "program_objectives",
    ("f1", None): "introduction",
    ("f2", "course_info"): "course_info",
    ("f2", "name"): "course_info",
    ("f2", "credits"): "credits",
    ("f2", "prerequisites"): "prerequisites",
    # One intent only in v2; the old combined answer is counted as the prerequisite question.
    ("f2", "credits_and_prerequisites"): "prerequisites",
    ("f2", "dependents"): "dependents",
    ("f2", "hours"): "hours",
    ("f2", "program_credits"): "program_credits",
    ("f2", "program_groups"): "program_structure",
    ("f2", "group_rules"): "program_structure",
    ("f2", "program_course_count"): "course_count",
    ("f2", "program_course_list"): "course_list",
    ("f2", None): "course_info",
    ("f3", "content"): "course_content",
    ("f3", "objectives"): "course_objectives",
    ("f3", "suggested_assessment"): "suggested_assessment",
    ("f3", "official_assessment"): "official_assessment",
    ("f3", None): "course_content",
}


# Any single intent; the `intent` field already says which one.
ONE_REQUEST = [[name] for name in (*INTENT_DATASET, "clarify", "out_of_scope")]


class ModelCallError(RuntimeError):
    """A model call failed. The message is the exception type only, never its text."""


# --- Pure scoring ----------------------------------------------------------------------------


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]
    for case in cases:
        expected = case["expected"]
        if "requests" not in expected and "requests" not in expected.get("accept", {}):
            expected.setdefault("accept", {})["requests"] = ONE_REQUEST
    return cases


def select_cases(cases: list[dict], split: str = "all", limit: int | None = None) -> list[dict]:
    chosen = [case for case in cases if split in ("all", case["split"])]
    return chosen if limit is None else chosen[:limit]


def allowed_values(expected: dict, field: str) -> list[Any] | None:
    """Values that count as right for a field, or None when the case does not score it."""
    if field in expected.get("accept", {}):
        return expected["accept"][field]
    return [expected[field]] if field in expected else None


def expected_dataset(expected: dict) -> str:
    """The dataset a case is counted under: the first accepted one."""
    return allowed_values(expected, "dataset")[0]


def _comparable(field: str, value: Any) -> Any:
    if field == "course_codes":
        return sorted({str(code).upper() for code in value or []})
    if field == "requests":
        return sorted(value or [])
    if field == "group_key":
        return str(value).upper() if value else None
    return value


def score_case(expected: dict, actual: dict) -> dict[str, bool]:
    """Right or wrong for every field the case scores."""
    scores = {}
    for field in FIELDS:
        values = allowed_values(expected, field)
        if values is not None:
            got = _comparable(field, actual.get(field))
            scores[field] = any(got == _comparable(field, value) for value in values)
    return scores


def evaluate_case(case: dict, actual: dict | None, error: str | None = None) -> dict:
    result = {
        "id": case["id"], "split": case["split"], "major": case["major"],
        "question": case["question"], "dataset": expected_dataset(case["expected"]),
        "expected": case["expected"], "actual": actual, "error": error, "scores": {},
        "all_correct": None,
    }
    if error is None:
        result["scores"] = score_case(case["expected"], actual or {})
        result["all_correct"] = all(result["scores"].values())
    return result


def _ratio(correct: int, total: int) -> dict:
    return {"correct": correct, "total": total,
            "accuracy": round(correct / total, 4) if total else None}


def summarize(results: list[dict]) -> dict[str, dict]:
    """Per expected dataset and overall. Errors are counted apart from the accuracy figures."""
    summary = {}
    for name in (*DATASETS, "overall"):
        rows = [r for r in results if name in ("overall", r["dataset"])]
        if not rows:
            continue
        answered = [r for r in rows if r["error"] is None]
        summary[name] = {
            "cases": len(rows),
            "errors": len(rows) - len(answered),
            "fields": {
                field: _ratio(sum(r["scores"][field] for r in answered if field in r["scores"]),
                              sum(field in r["scores"] for r in answered))
                for field in FIELDS
            },
            "all_correct": _ratio(sum(r["all_correct"] for r in answered), len(answered)),
        }
    return summary


def format_report(results: list[dict], summary: dict[str, dict]) -> str:
    def cell(ratio: dict) -> str:
        if not ratio["total"]:
            return "-"
        return f"{ratio['correct']}/{ratio['total']} ({ratio['accuracy']:.0%})"

    lines = []
    for name, part in summary.items():
        lines.append(f"[{name}] cases={part['cases']} errors={part['errors']} "
                     f"all fields correct={cell(part['all_correct'])}")
        lines.append("  " + "  ".join(f"{f}={cell(r)}" for f, r in part["fields"].items()))
    wrong = [r for r in results if r["all_correct"] is False]
    lines.append(f"\nWrong cases: {len(wrong)}")
    for r in wrong:
        lines.append(f"- {r['id']} [{r['major']}] {r['question']}")
        for field, right in r["scores"].items():
            if not right:
                values = allowed_values(r["expected"], field)
                shown = values[0] if len(values) == 1 else f"one of {values}"
                lines.append(f"    {field}: expected {shown}, actual {r['actual'].get(field)}")
    errors = [r for r in results if r["error"]]
    if errors:
        lines.append(f"\nErrors: {len(errors)}")
        lines += [f"- {r['id']}: {r['error']}" for r in errors]
    return "\n".join(lines)


def run_cases(cases: list[dict], predict: Callable[[dict], dict]) -> list[dict]:
    """Run at most MAX_PARALLEL_CALLS cases at once; results keep the case order."""
    def one(case: dict) -> dict:
        try:
            return evaluate_case(case, predict(case))
        except ModelCallError as exc:
            return evaluate_case(case, None, str(exc))
        except Exception as exc:
            return evaluate_case(case, None, type(exc).__name__)

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_CALLS) as pool:
        return list(pool.map(one, cases))


# --- Old router mapping ----------------------------------------------------------------------


def v1_intent(route: str, field: str | None) -> str:
    return V1_INTENTS.get((route, field), V1_INTENTS[(route, None)])


def v1_flag(state: dict, decision: Any = None) -> dict:
    """Map the old graph state after guard and router (and the router's raw decision) to v2 names."""
    route, field = state.get("route"), state.get("field")
    diagnostic = state.get("diagnostic") or {}
    blocked = route in ("basic", "clarify", "out_of_scope")
    code = state.get("course_code")
    if blocked and not code and decision is not None and decision.course_code:
        code = decision.course_code.strip().upper()
    # The graph refuses official assessment questions, but the router did recognize them.
    if (route == "out_of_scope" and diagnostic.get("code") == "evidence_unavailable"
            and getattr(decision, "field", None) == "official_assessment"):
        route, field, blocked = "f3", "official_assessment", False

    if blocked:
        dataset, intent = ("out_of_scope" if route == "basic" else route), "none"
    else:
        intent = v1_intent(route, field)
        dataset = INTENT_DATASET[intent]
    codes = [code] if code else []
    if not codes and state.get("fast_path"):  # two courses compared by credits
        codes = [c["course_code"] for c in state.get("detected_courses") or []]
    return {
        "dataset": dataset, "intent": intent, "course_codes": codes,
        "group_key": state.get("group_key"), "course_type": "all", "detail": "brief", "overview": False,
        "other_major": diagnostic.get("suggested_major"),
        "requests": [dataset if intent == "none" else intent],
    }


# --- Pipelines -------------------------------------------------------------------------------


class CallRecorder:
    """Model wrapper that remembers, per thread, the last structured result or failure.

    Both pipelines may swallow a failed call and fall back, which must not count as an answer.
    """

    def __init__(self, model: Any) -> None:
        self._model = model
        self._local = threading.local()

    def reset(self) -> None:
        self._local.result = self._local.error = None

    @property
    def result(self) -> Any:
        return getattr(self._local, "result", None)

    @property
    def error(self) -> str | None:
        return getattr(self._local, "error", None)

    def _call(self, call: Callable, *args: Any, **kwargs: Any) -> Any:
        try:
            value = call(*args, **kwargs)
        except Exception as exc:
            self._local.error = type(exc).__name__
            raise
        self._local.result, self._local.error = value, None
        return value

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda:
        runnable = self._model.with_structured_output(schema, **kwargs)
        return RunnableLambda(lambda value: self._call(runnable.invoke, value))

    def invoke(self, *args: Any, **kwargs: Any) -> Any:
        return self._call(self._model.invoke, *args, **kwargs)


def _version(data: Any, major: str) -> str:
    return next(v for m, v in data.program_scopes().values() if m == major)


def v1_history(nodes: Any, case: dict, version: str) -> list:
    """Rebuild checkpoint messages: the old graph keeps the answered course on each reply."""
    messages: list = []
    question = None
    for turn in case["history"]:
        if turn["role"] == "user":
            question = turn["text"]
            messages.append(HumanMessage(content=question))
            continue
        meta = {"major": case["major"], "curriculum_version": version}
        code = None
        if question:
            request = HUSQuestion(question=question, major=case["major"], version=version)
            code = nodes.input_guard(
                {"request": request.model_dump(), "messages": messages[:-1]}).get("course_code")
        if not code:
            named = extract_course_codes(turn["text"])
            code = next(iter(named)) if len(named) == 1 else None
        if code:
            meta["course_target"] = code
        messages.append(AIMessage(content=turn["text"], additional_kwargs=meta))
    return messages


def v1_predictor(data: Any, model: Any) -> Callable[[dict], dict]:
    from app.hus.citations import CitationResolver
    from app.hus.graph.nodes import HUSGraphNodes

    recorder = CallRecorder(model)
    nodes = HUSGraphNodes(data, CitationResolver(data), chat_model=recorder)

    def predict(case: dict) -> dict:
        version = _version(data, case["major"])
        request = HUSQuestion(question=case["question"], major=case["major"], version=version,
                              allow_generated_reference=True)
        state = {"request": request.model_dump(), "messages": v1_history(nodes, case, version)}
        recorder.reset()
        state.update({k: v for k, v in nodes.input_guard(state).items() if k != "messages"})
        # Same choice as _after_guard in app/hus/graph/workflow.py.
        route = state.get("route")
        done = route in ("basic", "out_of_scope", "clarify") or (
            state.get("fast_path") and route == "f2")
        if not done:
            state.update(nodes.llm_router(state))
        if recorder.error:
            raise ModelCallError(recorder.error)
        return v1_flag(state, recorder.result)

    return predict


def v2_predictor(data: Any, model: Any) -> Callable[[dict], dict]:
    from app.hus.v2.flagging import flag_question

    recorder = CallRecorder(model)

    def predict(case: dict) -> dict:
        major = case["major"]
        version = _version(data, major)
        recorder.reset()
        try:
            flag = flag_question(
                recorder, question=case["question"], major=major, version=version,
                history=[(turn["role"], turn["text"]) for turn in case["history"]],
                courses=data.f2_courses(major=major, version=version),
                groups=data.f2_group_rules(major=major, version=version),
            )
        except Exception as exc:
            raise ModelCallError(recorder.error or type(exc).__name__) from None
        if recorder.error:
            raise ModelCallError(recorder.error)
        found = {field: getattr(flag, field) for field in FIELDS if field != "requests"}
        return found | {"requests": [p.dataset if p.intent == "none" else p.intent for p in flag.parts()]}

    return predict


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pipeline", choices=("v1", "v2"), required=True)
    parser.add_argument("--split", choices=(*SPLITS, "all"), default="all")
    parser.add_argument("--out", type=Path,
                        help="JSON report (default backups/flag_eval_<pipeline>_<split>.json)")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")

    from app.config import get_settings
    from app.hus.graph.llm import build_chat_model
    from app.hus.rag_loader import HUSRAGData

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.disable(logging.CRITICAL)  # library and router warnings carry full exception text
    cases = select_cases(load_cases(), args.split, args.limit)
    try:
        model = build_chat_model(get_settings(), temperature=0.0)
        build = v1_predictor if args.pipeline == "v1" else v2_predictor
        predict = build(HUSRAGData.load_current(), model)
    except Exception as exc:
        print(f"Cannot start {args.pipeline}: {type(exc).__name__}", file=sys.stderr)
        return 2

    results = run_cases(cases, predict)
    summary = summarize(results)
    print(format_report(results, summary))
    out = args.out or ROOT / "backups" / f"flag_eval_{args.pipeline}_{args.split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(
        {"pipeline": args.pipeline, "split": args.split, "limit": args.limit,
         "summary": summary, "cases": results},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nReport: {out}")
    return 1 if results and all(r["error"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
