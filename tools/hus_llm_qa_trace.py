"""Read-only line tracing for the HUS QA runner."""

from __future__ import annotations

import linecache
import re
import sys
from collections.abc import Callable
from dataclasses import asdict
from functools import lru_cache
from types import FrameType
from typing import Any

_SEARCH_SCOPE = (
    "dataset", "major", "version", "course_code", "field",
    "program_variant", "top_k", "allow_generated", "parent_ids",
)
_RETRIEVAL = {
    ("retrieval", "search"): "lexical",
    ("vector_query", "search_with_trace"): "vector",
    ("hybrid_retrieval", "search_with_trace"): "hybrid",
}
_GUARDS = {("answer_support", "supported_hits")}
_RULES = {
    ("question_routing", "question_intent"),
    ("question_routing", "career_exclusions"),
    ("question_routing", "out_of_scope"),
    ("question_routing", "unsupported_request"),
    ("question_routing", "requested_program_fields"),
    ("question_routing", "requested_program_variants"),
    ("question_routing", "requested_course_fields"),
}
_LINE_EVENTS = _GUARDS | {
    ("question_routing", "_requested_clauses"),
    ("answering", "_answer"),
}
_RETURNS = _RULES | _GUARDS | _RETRIEVAL.keys() | {
    ("answer_support", "_qualifier_supported"),
    ("answering", "_answer"),
    ("answering", "_f2"),
    ("answering", "_missing"),
    ("answering", "_program"),
    ("chat", "chat"),
    ("question_routing", "requested_text"),
    ("llm/generation", "generate_reply"),
    ("rag_loader", "chunks"),
    ("rag_loader", "get_f2_course"),
    ("rag_loader", "get_f2_program"),
    ("vector_runtime", "query"),
}


@lru_cache(maxsize=512)
def _module(filename: str) -> str:
    value = filename.replace("\\", "/")
    if "/app/hus/" in value and value.endswith(".py"):
        return value.rsplit("/app/hus/", 1)[1][:-3]
    return ""


def _key(frame: FrameType) -> tuple[str, str]:
    return _module(frame.f_code.co_filename), frame.f_code.co_name


def _location(frame: FrameType) -> dict[str, Any]:
    module, name = _key(frame)
    return {"file": f"app/hus/{module}.py", "function": name, "line": frame.f_lineno}


def _line(frame: FrameType, offset: int = 0) -> str:
    return linecache.getline(frame.f_code.co_filename, frame.f_lineno + offset).strip()


def _values(locals_: dict[str, Any], *names: str) -> dict[str, Any]:
    return {name: _simple(locals_[name]) for name in names if name in locals_}


def _simple(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (tuple, list, set, frozenset)):
        ordered = sorted(value, key=str) if isinstance(value, (set, frozenset)) else value
        return [_simple(item) for item in ordered]
    return None


def _chunk(chunk: Any) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "dataset": chunk.dataset,
        "major": chunk.major,
        "version": chunk.version,
        **_values(
            chunk.metadata, "field", "course_code", "program_variant", "content_origin",
            "review_status", "title", "unit_index",
        ),
    }


def _hits(hits: Any) -> list[dict[str, Any]]:
    return [
        {**_chunk(hit.chunk), "score": hit.score, "matched_terms": list(hit.matched_terms)}
        for hit in hits or ()
    ]


def _answer(value: Any) -> dict[str, Any]:
    answer = getattr(value, "evidence", value)
    if answer is None:
        return {}
    diagnostic = getattr(answer, "diagnostic", None)
    return {
        "status": answer.status,
        "dataset": answer.dataset,
        "major": answer.major,
        "version": answer.version,
        "diagnostic": getattr(diagnostic, "code", None),
        "suggested_major": getattr(diagnostic, "suggested_major", None),
        "citation_count": len(answer.citations),
        "citation_ids": [citation.citation_id for citation in answer.citations],
        "fact_keys": list(answer.facts or {}),
    }


class AuditTrace:
    """Observe calls in the current Python thread while retaining production behavior."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self._previous: Callable[..., Any] | None = None
        self._seen: set[str] = set()
        self._guard_inputs: dict[int, list[dict[str, Any]]] = {}
        self._scope_inputs: dict[int, str] = {}

    def __enter__(self) -> AuditTrace:
        self._previous = sys.gettrace()
        sys.settrace(self._global)
        return self

    def __exit__(self, *_: Any) -> None:
        sys.settrace(self._previous)

    @property
    def retrieval_calls(self) -> list[dict[str, Any]]:
        return [
            item for item in self.events
            if item["event"] == "retrieval_result" and item["top_level"]
        ]

    @property
    def retrieval_hits(self) -> list[dict[str, Any]]:
        calls = self.retrieval_calls
        return calls[-1]["hits"] if calls else []

    @property
    def block(self) -> dict[str, Any] | None:
        canonical_errors = [item for item in self.events if item["event"] == "canonical_error"]
        if canonical_errors:
            return next((item for item in canonical_errors if item["function"] == "_facts"), canonical_errors[0])
        gates = [item for item in self.events if item["event"] == "answer_gate"]
        if gates:
            terminal = gates[-1]
            if terminal["diagnostic"] == "evidence_rejected":
                guards = [item for item in self.events if item["event"] == "guard_rejected"]
                if guards:
                    return guards[-1]
                scope_filters = [
                    item for item in self.events
                    if item["event"] == "guard_scope_filter" and not item["kept_chunk_ids"]
                ]
                if scope_filters:
                    return scope_filters[-1]
                results = [item for item in self.events if item["event"] == "guard_result"]
                if results and not results[-1]["accepted"]:
                    return results[-1]
            if terminal["diagnostic"] == "retrieval_empty":
                calls = self.retrieval_calls
                if calls and not calls[-1]["hits"]:
                    return calls[-1]
            return terminal
        return None

    @property
    def generation(self) -> dict[str, Any] | None:
        return next(
            (item for item in reversed(self.events) if item["event"] == "generation_result"), None,
        )

    def _record(self, frame: FrameType, event: str, **data: Any) -> None:
        self._add(_location(frame), event, **data)

    def _add(self, location: dict[str, Any], event: str, **data: Any) -> None:
        row = {**location, "event": event, **data}
        marker = repr(row)
        if marker not in self._seen:
            self.events.append(row)
            self._seen.add(marker)

    def _global(self, frame: FrameType, event: str, _argument: Any) -> Callable | None:
        if event != "call":
            return None
        key = _key(frame)
        module, _ = key
        if key not in _RETURNS and key not in _LINE_EVENTS and not module.startswith("llm/"):
            return None
        frame.f_trace_lines = key in _LINE_EVENTS
        if key in _GUARDS:
            self._guard_inputs[id(frame)] = _hits(frame.f_locals["hits"])
        return self._local

    def _local(self, frame: FrameType, event: str, argument: Any) -> Callable:
        key = _key(frame)
        if event == "line":
            self._on_line(frame, key)
        elif event == "return":
            self._on_return(frame, key, argument)
        elif event == "exception" and key[0].startswith("llm"):
            self._llm_error(frame, argument[1])
            if type(argument[1]).__name__ == "RAGDataError":
                state = frame.f_locals
                fields = state.get("dict_keys", {}).get(state.get("field"))
                value = state.get("value")
                self._record(frame, "canonical_error", reason="invalid_canonical_llm_evidence",
                             unexpected_value_keys=sorted(set(value) - fields)
                             if fields is not None and isinstance(value, dict) else [])
        return self._local

    def _on_line(self, frame: FrameType, key: tuple[str, str]) -> None:
        code = _line(frame)
        state = frame.f_locals
        if key == ("question_routing", "_requested_clauses"):
            matcher = None
            rule = None
            if "CAREER_EXCLUSION.sub" in code:
                matcher, rule = frame.f_globals["CAREER_EXCLUSION"], "CAREER_EXCLUSION"
            elif "refused.sub" in code:
                matcher, rule = state["refused"], "refused"
            if matcher is not None and (match := matcher.match(state["text"])):
                self._record(
                    frame, "routing_exclusion", rule=rule, regexp=matcher.pattern,
                    matched_text=match[0], workplace=match.groupdict().get("workplace"),
                )
        elif key in _GUARDS and code == "continue" and "GREETING_CLAUSE" not in _line(frame, -1):
            self._guard_continue(frame, state, _line(frame, -1))
        elif key in _GUARDS and code == "neutral = set(REQUEST_WORDS)":
            original = self._guard_inputs[id(frame)]
            kept = {hit.chunk.chunk_id for hit in state["hits"]}
            removed = [hit["chunk_id"] for hit in original if hit["chunk_id"] not in kept]
            if removed:
                self._record(
                    frame, "guard_scope_filter", removed_chunk_ids=removed, kept_chunk_ids=sorted(kept),
                    reason="source_scope_prefilter",
                    **_values(state, "versions", "variants", "formats", "ai_profile_requested"),
                )
        elif key == ("answering", "_answer") and "self.retriever.search(" in code:
            self._record(
                frame, "answer_retrieval", **_values(
                    state, "query", "dataset", "field", "code", "search_version", "search_variant",
                ),
            )

    def _guard_continue(self, frame: FrameType, state: dict[str, Any], condition: str) -> None:
        data = _values(
            state, "specific", "versions", "workplaces", "qualifiers", "excluded",
            "variants", "domain_phrases", "conditional_objects", "whole_fields", "density",
        )
        if "specific <= " in condition and "words" in state:
            specific = state["specific"]
            words = state["words"]
            data["missing_specific"] = sorted(specific - set().union(*words.values()))
            data["missing_by_chunk"] = {
                chunk_id: sorted(specific - tokens) for chunk_id, tokens in words.items()
            }
            reason = "exact_token_coverage"
        elif "purpose_words" in condition:
            data["missing_specific"] = sorted(state["specific"] - state["purpose_words"])
            reason = "training_purpose_coverage"
        elif "place" in condition and "workplaces" in state and "bodies" in state:
            data["missing_workplaces"] = sorted(
                place for place in state["workplaces"]
                if not any(f" {place} " in body for body in state["bodies"].values())
            )
            reason = "workplace_coverage"
        elif "TEACHING_TERMS" in condition:
            data["rejected_chunk_id"] = state["hit"].chunk.chunk_id
            reason = "career_exclusion"
        elif "required !=" in condition:
            data["missing_chunk_ids"] = sorted(state["required"] - {hit.chunk.chunk_id for hit in state["group"]})
            reason = "whole_source_coverage"
        else:
            requirements = {
                "former_name_ids": "former_name_coverage",
                "basis_ids": "learning_basis_coverage",
                "condition_ids": "condition_coverage",
                "conditional_objects": "conditional_object_coverage",
                "domain_phrases": "domain_phrase_coverage",
                "VARIANT_BODY_PHRASES": "variant_coverage",
                "whole_fields": "whole_source_field",
            }
            reason = next((reason for marker, reason in requirements.items() if marker in condition), "source_qualification")
        if "group" in state:
            data["group_chunk_ids"] = [hit.chunk.chunk_id for hit in state["group"]]
        location = _location(frame)
        branch_line = location["line"]
        self._add(
            {**location, "line": branch_line - 1}, "guard_rejected", reason=reason,
            branch_line=branch_line, condition=condition, **data,
        )

    def _on_return(self, frame: FrameType, key: tuple[str, str], value: Any) -> None:
        state = frame.f_locals
        if key in _RULES:
            self._routing(frame, key, state, value)
        elif (key == ("question_routing", "requested_text") and isinstance(value, str)
              and frame.f_back and _key(frame.f_back) == ("question_routing", "out_of_scope")):
            self._scope_inputs[id(frame.f_back)] = value
        elif key in _GUARDS:
            self._guard_return(frame, state, value)
        elif key == ("answer_support", "_qualifier_supported") and value is False:
            caller = frame.f_back.f_back if frame.f_back else None
            if caller and _key(caller) in _GUARDS:
                self._add(
                    _location(caller), "guard_rejected", reason="source_qualification",
                    qualifier=state["phrase"], rejected_chunk_id=state["hit"].chunk.chunk_id,
                    qualifier_check=_location(frame),
                )
        elif key in _RETRIEVAL:
            self._retrieval(frame, key, state, value)
        elif key == ("answering", "_missing") and value is not None:
            caller = frame.f_back
            self._add(
                _location(caller or frame), "answer_gate", reason=state["reason"],
                **_answer(value), **_values(
                    caller.f_locals if caller else {}, "field", "codes", "code", "matches", "alias_matches",
                    "editions", "variants", "mentioned", "retrieved_any",
                ),
            )
        elif key in {("answering", "_answer"), ("answering", "_f2"), ("answering", "_program")}:
            self._record(frame, "answer_result", **_answer(value), **_values(state, "field", "code"))
        elif (key == ("rag_loader", "chunks") and value is not None
              and frame.f_back and _key(frame.f_back) in _RETRIEVAL):
            self._record(
                frame, "canonical_prefilter", **_values(state, *_SEARCH_SCOPE),
                stage_counts=_prefilter_counts(frame), chunks=[_chunk(chunk) for chunk in value or ()],
            )
        elif key in {("rag_loader", "get_f2_course"), ("rag_loader", "get_f2_program")}:
            self._record(frame, "exact_lookup", found=value is not None, **_values(state, *_SEARCH_SCOPE))
        elif key == ("llm/generation", "generate_reply"):
            self._generation(frame, state, value)
        elif key[0] == "chat":
            if value is not None:
                request = state["request"]
                self._record(
                    frame, "chat_result", mode=value.mode,
                    requested_major=request.major, requested_version=request.version,
                    requested_course=request.course_code, history_input="history" in type(request).model_fields,
                    **_answer(value.hus_answer),
                )
        elif key == ("vector_runtime", "query") and value is not None:
            self._record(frame, "native_chroma_query", passage_ids=value.get("ids", [[]])[0])

    def _routing(
        self, frame: FrameType, key: tuple[str, str], state: dict[str, Any], value: Any,
    ) -> None:
        _, function = key
        data = _values(state, "text", "clauses")
        if function == "out_of_scope":
            data["text"] = self._scope_inputs.pop(id(frame), "")
        if function in {"out_of_scope", "unsupported_request"} and value:
            groups = ("RECOMMENDATION", "EXTERNAL_ACTIONS") if function == "out_of_scope" else ("UNSUPPORTED",)
            data["matched_phrases"] = [
                phrase for group in groups for phrase in frame.f_globals[group]
                if f" {phrase} " in f" {data['text']} "
            ]
            if function == "unsupported_request":
                data["matched_years"] = re.findall(r"\b20(?:2[6-9]|[3-9]\d)\b", data["text"])
        if function in {"career_exclusions", "out_of_scope", "unsupported_request"} and not value:
            return
        self._record(frame, "routing_result", result=_simple(value), rule_line=_line(frame, -1), **data)

    def _guard_return(self, frame: FrameType, state: dict[str, Any], value: Any) -> None:
        original = self._guard_inputs.pop(id(frame), [])
        if value is None:
            return
        data = _values(state, "query", "specific", "versions", "workplaces", "qualifiers", "formats", "variants")
        filtered = {hit.chunk.chunk_id for hit in state["hits"]}
        if source_filtered := [hit["chunk_id"] for hit in original if hit["chunk_id"] not in filtered]:
            data["scope_filtered_out"] = source_filtered
        if _line(frame, -1).startswith("if len(versions) > 1"):
            self._record(frame, "guard_rejected", reason="conflicting_source_scope", **data)
        if state.get("source_denied") and "cannot become a request" in _line(frame, -1):
            self._record(frame, "guard_rejected", reason="negated_source_selector", **data)
        self._record(
            frame, "guard_result", guard_input=original, accepted=_hits(value),
            input_count=len(original), accepted_count=len(value),
            reason="accepted" if value else "no_source_group_satisfies_guard", **data,
        )

    def _retrieval(
        self, frame: FrameType, key: tuple[str, str], state: dict[str, Any], value: Any,
    ) -> None:
        if value is None:
            return
        mode = _RETRIEVAL[key]
        outer = frame.f_back
        while outer is not None and _key(outer) not in _RETRIEVAL:
            outer = outer.f_back
        details = _values(state, "query", "query_terms", "codes", *_SEARCH_SCOPE)
        candidates = state.get("candidates", ())
        details["candidate_count"] = len(candidates)
        details["candidate_ids"] = [chunk.chunk_id for chunk in candidates]
        if mode == "lexical":
            hits = value
            ranked = sorted(state.get("hits", ()), key=lambda hit: (-hit.score, hit.chunk.chunk_id))
            details["positive_match_count"] = len(ranked)
            details["outside_top_k"] = _hits(ranked[state["top_k"]:])
            details["mode_requested"] = details["mode_used"] = mode
            details["fallback_reason"] = None
            reason = (
                "retrieved" if value else "empty_prefilter" if not candidates else
                "empty_query_terms" if not state.get("query_terms") else "no_positive_bm25_match"
            )
        else:
            hits, trace = value.hits, value.trace
            allowed = state.get("allowed")
            eligible = list(allowed) if isinstance(allowed, dict) else details["candidate_ids"]
            details["eligible_parent_ids"] = eligible
            details["native_trace"] = asdict(trace)
            details["mode_requested"] = getattr(trace, "requested_mode", mode)
            details["mode_used"] = getattr(trace, "actual_mode", getattr(trace, "mode_used", mode))
            details["fallback_reason"] = trace.fallback_reason
            reason = "retrieved" if hits else "empty_prefilter" if not eligible else "empty_ranked_results"
        self._record(
            frame, "retrieval_result", reason=reason, top_level=outer is None,
            hits=_hits(hits), **details,
        )

    def _generation(self, frame: FrameType, state: dict[str, Any], value: Any) -> None:
        if value is None:
            return
        _, generation = value
        reason = getattr(generation, "fallback_reason", None)
        if generation is None:
            reason = "disabled" if state["request"].allow_llm_rewrite else "request_opt_out"
        errors = [item for item in self.events if item["event"] == "llm_error" and item["reason"] == reason]
        last_error = errors[-1] if errors else None
        first_with_diagnostic = next(
            (item for item in errors if item["diagnostic"] == last_error["diagnostic"]), None,
        )
        self._record(
            frame, "generation_result", path="rewrite", used=bool(generation and generation.used),
            reason=reason, http_status=getattr(generation, "http_status", None),
            output_check=first_with_diagnostic,
        )

    def _llm_error(self, frame: FrameType, error: BaseException) -> None:
        # Provider output, exception messages, settings and prompt are deliberately omitted.
        if type(error).__name__ != "HUSLLMError":
            return
        if frame.f_code.co_name == "generate_reply":
            return
        diagnostic = getattr(error, "diagnostic", None)
        caller = frame.f_back if frame.f_code.co_name in {"_bad", "_facts_bad", "_fail"} else None
        self._record(
            caller or frame, "llm_error", reason=error.code, http_status=error.status_code,
            diagnostic=diagnostic.model_dump(exclude_none=True) if diagnostic else None,
        )


def _prefilter_counts(frame: FrameType) -> dict[str, int]:
    """Explain the canonical predicate with cumulative counts from the same inventory."""
    state = frame.f_locals
    candidates = state["self"]._chunks[state["dataset"]]
    counts = {"dataset": len(candidates)}
    predicates = (
        ("major", lambda chunk: chunk.major == state["major"]),
        ("version", lambda chunk: state["version"] is None or chunk.version == state["version"]),
        ("allow_generated", lambda chunk: state["allow_generated"] or chunk.metadata.get("content_origin") != "generated"),
        ("course_code", lambda chunk: state["code"] is None or chunk.metadata.get("course_code") == state["code"]),
        ("field", lambda chunk: state["field"] is None or chunk.metadata.get("field") == state["field"]),
        ("program_variant", lambda chunk: state["program_variant"] is None
         or chunk.metadata.get("program_variant") == state["program_variant"]),
    )
    for name, include in predicates:
        candidates = tuple(chunk for chunk in candidates if include(chunk))
        counts[name] = len(candidates)
    return counts
