"""Audit the current checkout's HUS demo API against catalog evidence."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from hus_llm_qa_cases import Case, build_cases
from hus_llm_qa_trace import AuditTrace

ROOT = Path(__file__).resolve().parents[1]
MODES = ("lexical", "vector", "hybrid")
CHAT = "/hus/chat"
TEST_KEY = "synthetic-offline-hus-qa-marker"


def read_json(path: Path):
    return json.loads(path.read_bytes())


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def fold(text: str) -> str:
    value = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in value if not unicodedata.combining(c))))


def subset(actual, expected) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and subset(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            subset(a, e) for a, e in zip(actual, expected, strict=True)
        )
    return type(actual) is type(expected) and actual == expected


def configure(source: Path, mode: str, index: Path, model: Path):
    from app.hus.retrieval_profile import configure_retrieval
    from app.services.hus_service import get_hus_answerer

    configure_retrieval("hybrid" if mode != "lexical" else mode, model_cache=model, root=source)
    os.environ.update(HUS_RETRIEVAL_MODE=mode, HUS_VECTOR_INDEX_PATH=str(index), HUS_ANSWER_POLICY="legacy")
    get_hus_answerer.cache_clear()
    return get_hus_answerer()


def check_assets(index: Path, model: Path) -> dict:
    packages = {}
    for pkg in ("chromadb", "torch", "transformers"):
        try:
            packages[pkg] = version(pkg)
        except PackageNotFoundError:
            packages[pkg] = None
    manifest_path = index / "manifest.json"
    manifest = read_json(manifest_path) if manifest_path.is_file() else {}
    return {
        "packages": packages,
        "index_path": str(index),
        "model_path": str(model),
        "model_exists": model.is_dir(),
        "index_manifest": manifest.get("index_id"),
        "collection": manifest.get("collection"),
        "sqlite_files": [str(p.relative_to(index)) for p in index.glob("*/chroma.sqlite3")],
        "live_key_in_process_at_start": bool(os.environ.get("HUS_LLM_API_KEY")),
    }


def search(answerer, mode, question, **scope) -> dict:
    from app.hus.retrieval import HUSRAGRetriever

    runner = answerer.retriever
    start = perf_counter()
    trace = None
    if isinstance(runner, HUSRAGRetriever):
        hits = runner.search(question, top_k=5, **scope)
        actual = "lexical"
    else:
        result = runner.search_with_trace(question, top_k=5, **scope)
        hits, trace = result.hits, asdict(result.trace)
        actual = trace.get("actual_mode", trace.get("mode_used"))
    return {
        "requested_mode": mode,
        "actual_mode": actual,
        "fallback_reason": (trace or {}).get("fallback_reason"),
        "ms": round((perf_counter() - start) * 1000, 3),
        "hits": [
            {"id": h.chunk.chunk_id, "dataset": h.chunk.dataset, "major": h.chunk.major,
             "version": h.chunk.version, "field": h.chunk.metadata.get("field"),
             "course_code": h.chunk.metadata.get("course_code"),
             "score": h.score, "terms": list(h.matched_terms)}
            for h in hits
        ],
        "trace": trace,
    }


def preflight(answerer, mode: str) -> dict:
    smoke = search(answerer, mode, "Giới thiệu ngành Khoa học máy tính và thông tin",
                   dataset="f1", major="computer_science", field="introduction", allow_generated=False)
    trace = smoke["trace"] or {}
    if mode == "hybrid" and not (trace.get("lexical") and trace.get("vector")):
        return {**smoke, "ready": False}
    return {**smoke, "ready": smoke["actual_mode"] == mode and bool(smoke["hits"])}


def request_for(case: Case, *, rewrite: bool = True) -> dict:
    return {
        "question": case.question,
        "major": case.major,
        "version": case.version,
        "dataset": getattr(case, "dataset", None) or "auto",
        "allow_generated_reference": case.allow_generated_reference,
        "allow_llm_rewrite": rewrite,
    }


def inspect_answer(case: Case, body: dict, http_status: int, *, profile: str) -> dict:
    answer = body.get("hus_answer") or {}
    status = answer.get("status", body.get("mode"))
    diag = (answer.get("diagnostic") or {}).get("code")
    expected_diagnostic = getattr(case, "expected_diagnostic", None)
    expected_citation = getattr(case, "expected_citation", None)
    expected_answer = "answered" in case.statuses
    reply = body.get("reply", "")
    citations = answer.get("citations", [])
    numbers = re.findall(r"\[(\d+)\]", reply)
    citation_ids = {c["citation_id"] for c in citations}
    generation = body.get("generation") or {}
    facts = answer.get("facts") or {}
    failures = []
    checks = {
        "http": http_status == 200,
        "status": status in case.statuses,
        "nonempty": bool(reply.strip()),
        "dataset": not case.expected_dataset or answer.get("dataset") == case.expected_dataset,
        "major": not expected_answer or answer.get("major") == case.major,
        "version": not case.expected_version or answer.get("version") == case.expected_version,
        "diagnostic": not expected_diagnostic or diag == expected_diagnostic,
        "facts": subset(facts, case.expected_facts),
        "terms": all(f" {fold(t)} " in f" {fold(reply)} " for t in case.expected_terms),
        "sources": (bool(citations) and all(c.get("quote") and c["dataset"] == answer.get("dataset")
                                           for c in citations)) if expected_answer else not citations,
        "source_metadata": not expected_citation or any(subset(c, expected_citation) for c in citations),
        "inline_citations": set(numbers) <= citation_ids,
        "generated_consent": case.allow_generated_reference or all(c["content_origin"] != "generated" for c in citations),
    }
    failures.extend(name for name, ok in checks.items() if not ok)
    return {
        "status": status,
        "diagnostic": diag,
        "passed": not failures,
        "failures": failures,
        "checks": checks,
        "false_refusal": expected_answer and http_status == 200 and status in {"no_information", "needs_clarification"},
        "render_path": "llm" if generation.get("used") else ("extractive" if status == "answered" else "refusal"),
        "llm_fallback": generation.get("fallback_reason") if generation and not generation.get("used") else None,
        "llm_disabled": profile == "disabled",
        "inline_citation_ids": numbers,
        "citation_ids": sorted(citation_ids),
    }


def qrels_for(case: Case, answerer) -> tuple[set, dict | None]:
    if case.expected_dataset not in {"f1", "f3"} or not (case.target_chunk_ids or case.target_codes or case.target_field):
        return set(), None
    version_scope = case.expected_version or (case.version if case.expected_dataset != "f1" else None)
    scope = {"dataset": case.expected_dataset, "major": case.major, "version": version_scope,
             "allow_generated": case.allow_generated_reference}
    chunks = answerer.data.chunks(**scope)
    gold = set(case.target_chunk_ids) or {
        c.chunk_id for c in chunks
        if (not case.target_codes or c.metadata.get("course_code") in case.target_codes)
        and (not case.target_field or c.metadata.get("field") == case.target_field)
    }
    available = {c.chunk_id for c in chunks}
    if gold - available:
        raise ValueError(f"{case.id}: qrels outside the selected corpus scope")
    return gold, scope


def replay_probe(case: Case, answerer, mode: str) -> dict:
    if case.expected_dataset == "f2":
        return {"eligible": False, "reason": "f2_structured_catalog_not_indexed"}
    gold, scope = qrels_for(case, answerer)
    if not gold or scope is None:
        return {"eligible": False, "reason": "no_annotated_chunk_in_scope"}
    result = search(answerer, mode, case.question, **scope)
    found = sorted(gold & {h["id"] for h in result["hits"]})
    return {
        **result, "scope": scope, "eligible": True, "gold_ids": sorted(gold), "found_ids": found,
        "recall_at_5": len(found) / len(gold), "hit_at_5": bool(found),
    }


def provider_mock(style: str, calls: list[dict]):
    """Use the production adapter and transport parsing with controlled completions."""
    import httpx

    from app.hus.llm.adapter import HUSGroundedAdapter
    from app.hus.llm.client import HUSLLMClient

    def respond(wire: httpx.Request) -> httpx.Response:
        messages = json.loads(wire.content)["messages"]
        data = json.loads(messages[1]["content"])
        dataset = data["scope"]["dataset"]
        calls.append({"dataset": dataset, "protocol": data["schema_version"], "fixture": style,
                      "sources": len(data["sources"]), "wire_sha256": sha256(wire.content).hexdigest()})
        if style == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=wire)
        if dataset == "f2":
            output = {"kind": "facts", "style": "direct", "fact_keys": sorted(data["facts"]),
                      "citation_ids": [s["citation_id"] for s in data["sources"]]}
            if style == "coverage":
                output["fact_keys"].pop()
        else:
            output = {"kind": "rewrite_v3", "items": [{"id": s["id"], "text": s["text"]}
                      for source in data["sources"] for s in source["segments"]]}
            if style == "coverage":
                output["items"][0]["text"] = "Nội dung khác."
        content = "{invalid JSON" if style == "json" else dump(output)
        return httpx.Response(200, json={"model": "hus-qa-test-model", "choices": [
            {"message": {"content": content}, "finish_reason": "stop"},
        ]})

    def make_adapter(settings):
        return HUSGroundedAdapter(HUSLLMClient(settings, transport=httpx.MockTransport(respond)))

    return patch("app.hus.llm.adapter.get_default_rewriter", side_effect=make_adapter)


class AuditClient:
    """Mount production routes and capture trace in the actual handler's thread."""

    def __init__(self):
        from starlette.testclient import TestClient

        self.demo = importlib.import_module("app.hus.demo")
        self.client = TestClient(self.demo.app, raise_server_exceptions=True)

    def chat(self, payload: dict, *, tracing: bool = True,
             fresh_client: bool = False) -> tuple[dict, int, float, AuditTrace | None]:
        from starlette.testclient import TestClient

        real_chat = self.demo.chat
        observed = None

        def traced_chat(*args, **kwargs):
            nonlocal observed
            with AuditTrace() as observed:
                return real_chat(*args, **kwargs)

        context = patch.object(self.demo, "chat", traced_chat) if tracing else nullcontext()
        with context:
            start = perf_counter()
            if fresh_client:
                with TestClient(self.demo.app) as client:
                    response = client.post(CHAT, json=payload)
            else:
                response = self.client.post(CHAT, json=payload)
            ms = round((perf_counter() - start) * 1000, 3)
        return response.json(), response.status_code, ms, observed


def row_for(api: AuditClient, case: Case, mode: str, *, profile: str, replay: bool = False) -> dict:
    payload = request_for(case)
    latency = None
    if replay:
        _, _, latency, _ = api.chat(payload, tracing=False)
    body, status, traced_ms, trace = api.chat(payload)
    return {
        "kind": "replay" if replay else "question", "profile": profile, "mode": mode,
        "case": asdict(case), "request": payload, "http_status": status,
        "traced_http_ms": traced_ms, "warm_http_ms": latency, "response": body,
        **inspect_answer(case, body, status, profile=profile),
        "block": trace.block if trace else None,
        "retrieval_calls": trace.retrieval_calls if trace else [],
        "trace": trace.events if trace else [],
    }


def history_audit(api: AuditClient, emit: Callable[[dict], None]) -> None:
    for path in ("/chat/history", "/hus/chat/history"):
        for method in ("GET", "POST", "DELETE"):
            response = api.client.request(method, path, params={"major": "mathematics"},
                                          json={"major": "mathematics", "role": "user", "reply": "QA"}
                                          if method == "POST" else None)
            emit({"kind": "history_unavailable", "path": path, "method": method,
                  "http_status": response.status_code, "response": response.json(),
                  "result": "not_supported" if response.status_code == 404 else "endpoint_responded"})


def run_questions(api: AuditClient, cases: list[Case], emit: Callable[[dict], None]):
    turns: Counter = Counter()
    for case in cases:
        row = row_for(api, case, "lexical", profile="disabled")
        if case.scenario:
            turns[case.scenario] += 1
            isolated, status, _, _ = api.chat(row["request"], tracing=False, fresh_client=True)
            row["conversation"] = {"scenario": case.scenario, "turn": turns[case.scenario],
                                   "fresh_client_same_response": status == row["http_status"]
                                   and isolated == row["response"]}
        emit(row)


def run_provider_checks(api: AuditClient, cases: list[Case], baselines: dict, emit: Callable[[dict], None]) -> None:
    os.environ.update(HUS_LLM_ENABLED="true", HUS_LLM_API_KEY=TEST_KEY, HUS_LLM_MODEL="hus-qa-test-model",
                      HUS_LLM_BASE_URL="https://synthetic-provider.invalid/v1")
    try:
        for style in ("copy", "json", "coverage", "timeout"):
            calls: list[dict] = []
            with provider_mock(style, calls):
                for case in cases:
                    before = len(calls)
                    row = row_for(api, case, "lexical", profile=style)
                    row["kind"] = "provider"
                    row["wire_calls"] = calls[before:]
                    canonical = baselines[case.id].get("hus_answer") or {}
                    actual = row["response"].get("hus_answer") or {}
                    row["canonical_facts_preserved"] = actual.get("facts") == canonical.get("facts")
                    row["canonical_sources_preserved"] = actual.get("citations") == canonical.get("citations")
                    row["canonical_reply_preserved_on_fallback"] = (
                        row["response"].get("reply") == baselines[case.id].get("reply")
                        if row["llm_fallback"] else None
                    )
                    emit(row)
    finally:
        os.environ["HUS_LLM_ENABLED"] = "false"
        os.environ.pop("HUS_LLM_API_KEY", None)


def guard_controls(answerer, emit: Callable[[dict], None]) -> None:
    from app.hus.answer_support import supported_hits

    hits = answerer.retriever.search("Mục tiêu đào tạo ngành Toán học", dataset="f1",
                                    major="mathematics", field="objectives", top_k=5)
    with AuditTrace() as trace:
        kept = supported_hits("Mục tiêu đào tạo phiên bản 2008 và phiên bản 2015?",
                                   hits, aliases={}, codes=set())
    emit({"kind": "white_box", "id": "W01", "input_hits": [h.chunk.chunk_id for h in hits],
          "passed": bool(hits) and not kept, "trace": trace.events})
    for consent in (False, True):
        with AuditTrace() as trace:
            hits = answerer.retriever.search("Nội dung học phần MAT3514", dataset="f3",
                                            major="mathematics_informatics", version="QD3567-2023",
                                            course_code="MAT3514", field="content", top_k=5,
                                            allow_generated=consent)
        emit({"kind": "white_box", "id": "W02", "allow_generated": consent, "passed": bool(hits) == consent,
              "trace": trace.events})


def run_live_checks(api: AuditClient, cases: list[Case], env_file: Path, limit: int,
                    emit: Callable[[dict], None]) -> None:
    from app.hus.llm.client import HUSLLMClient
    from tools.run_hus_llm import configure as configure_gemini

    # The established launcher reads only HUS variables and requires Google HTTPS.
    configure_gemini(env_file, root=ROOT)
    os.environ.update(HUS_LLM_AUTO="false", HUS_LLM_INTENT_ENABLED="false")
    selected = ("G4-01", "G1-03", "G1-06", "G1-13", "G4-02", "G4-07", "G4-17")
    cases_by_id = {c.id: c for c in cases}
    calls = 0
    complete_result = HUSLLMClient.complete_result

    def counted(client, messages, **options):
        nonlocal calls
        if calls >= limit:
            raise AssertionError("Live provider call cap exceeded")
        calls += 1
        return complete_result(client, messages, **options)

    with patch.object(HUSLLMClient, "complete_result", counted):
        for identifier in selected:
            if calls >= limit:
                break
            case = cases_by_id[identifier]
            canonical, _, _, _ = api.chat(request_for(case, rewrite=False), tracing=False)
            before = calls
            row = row_for(api, case, "lexical", profile="live")
            baseline = canonical.get("hus_answer") or {}
            actual = row["response"].get("hus_answer") or {}
            row.update(kind="live", wire_calls=calls - before,
                       canonical_facts_preserved=baseline.get("facts") == actual.get("facts"),
                       canonical_sources_preserved=baseline.get("citations") == actual.get("citations"))
            emit(row)
            generation = row["response"].get("generation") or {}
            if generation.get("http_status") in {401, 403, 429} or row["llm_fallback"] == "transport_error":
                break
    emit({"kind": "complete", "live_provider_calls": calls, "live_max_calls": limit})


def revision() -> str | None:
    result = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", "rev-parse", "HEAD"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New JSONL evidence file")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    parser.add_argument("--vector-index", type=Path, default=ROOT / "data/hus/vector_indexes/e5_small_v4_20261114")
    parser.add_argument("--model-cache", type=Path, default=ROOT / ".cache/hus/multilingual-e5-small")
    parser.add_argument("--skip-synthetic-provider", action="store_true")
    parser.add_argument("--live-max-calls", type=int, help="Run only the bounded live Gemini panel")
    parser.add_argument("--live-env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    if args.live_max_calls is not None and not 1 <= args.live_max_calls <= 6:
        parser.error("--live-max-calls must be between 1 and 6")
    return args


def main() -> int:
    args = options()
    source = ROOT
    sys.path.insert(0, str(source))
    initial = check_assets(args.vector_index.resolve(), args.model_cache.resolve())
    cases = build_cases(source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, HUS_LLM_ENABLED="false", HUS_LLM_AUTO="false",
                                      HUS_LLM_INTENT_ENABLED="false",
                                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"))
        output = stack.enter_context(args.output.open("x", encoding="utf-8", newline="\n"))
        if args.live_max_calls is not None:
            def emit_live(row):
                output.write(dump(row) + "\n")
                output.flush()

            emit_live({"kind": "environment", "source_root": str(source), "revision": revision()})
            run_live_checks(AuditClient(), cases, args.live_env_file, args.live_max_calls, emit_live)
            print(dump({"output": str(args.output)}))
            return 0
        metrics = Counter()
        clean_content_cases = []
        baselines = {}

        def emit(row):
            output.write(dump(row) + "\n")
            output.flush()
            metrics[row["kind"]] += 1
            if row["kind"] == "question":
                baselines[row["case"]["id"]] = row["response"]
                if row["passed"] and row["status"] == "answered":
                    clean_content_cases.append(row["case"]["id"])

        api = AuditClient()
        lexical = configure(source, "lexical", args.vector_index.resolve(), args.model_cache.resolve())
        emit({"kind": "environment", "source_root": str(source), "revision": revision(), "python": sys.version,
              "source_sha256": sha256((source / "database/data/hus_source.json").read_bytes()).hexdigest(),
              "case_counts": Counter(c.group for c in cases), "release": lexical.data.release_identity, **initial})
        history_audit(api, emit)
        run_questions(api, cases, emit)
        guard_controls(lexical, emit)
        for mode in dict.fromkeys(args.modes):
            try:
                answerer = configure(source, mode, args.vector_index.resolve(), args.model_cache.resolve())
                smoke = preflight(answerer, mode)
            except (ImportError, OSError, ValueError) as exc:
                smoke = {"ready": False, "error_type": type(exc).__name__, "error": str(exc)}
            emit({"kind": "preflight", "mode": mode, **smoke})
            if not smoke["ready"]:
                for case in cases:
                    if case.group in (2, 4):
                        emit({"kind": "replay_skipped", "mode": mode, "case": asdict(case),
                              "reason": smoke.get("fallback_reason") or smoke.get("error_type") or "native_unavailable"})
                continue
            for case in cases:
                if case.group in (2, 4):
                    row = row_for(api, case, mode, profile="disabled", replay=True)
                    row["probe"] = replay_probe(case, answerer, mode)
                    emit(row)
        configure(source, "lexical", args.vector_index.resolve(), args.model_cache.resolve())
        if not args.skip_synthetic_provider:
            qualifying = [c for c in cases if c.id in clean_content_cases or c.group == 4
                          or getattr(c, "expected_diagnostic", None) == "permission_required"]
            run_provider_checks(api, qualifying, baselines, emit)
        emit({"kind": "complete", "counts": dict(metrics), "live_provider_calls": 0})
    print(dump({"output": str(args.output), "counts": metrics}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
