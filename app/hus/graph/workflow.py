"""Compiled LangGraph HUS RAG workflow, checkpointer history ops, and zero-LLM retrieve."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.hus.citations import CitationResolver
from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
from app.hus.f2_lookup import lookup_f2_course_facts, lookup_f2_program_facts
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.retriever import HUSHybridRetriever, HUSRetrievalScope
from app.hus.graph.state import MAX_REWRITES, HUSRAGState
from app.hus.rag_loader import HUSRAGData
from app.hus.retrieval import _body
from app.hus.text_utils import COURSE_FIELD_TERMS, extract_group_keys, requested_text, tokens
from app.schemas.hus import (
    HUSAnswer,
    HUSChatMessage,
    HUSChatReply,
    HUSChatSessionSummary,
    HUSCitation,
    HUSDiagnostic,
    HUSQuestion,
    HUSRetrievalBundle,
    HUSRetrievedChunk,
)

ALL_MAJORS = ("mathematics", "mathematics_informatics", "computer_science", "data_science")


def thread_id_for(account_id: str, major: str, conversation_id: UUID | None = None) -> str:
    """Scope every checkpoint to the authenticated account and selected major."""
    clean_acc = str(account_id or "").strip()
    clean_major = str(major or "").strip()
    if not clean_acc or not clean_major:
        raise ValueError("account_id and major are required for thread_id")
    scope = f"hus:{clean_acc}:{clean_major}"
    return f"{scope}:{conversation_id}" if conversation_id else scope


def build_hus_rag_graph(
    nodes: HUSGraphNodes, *, checkpointer: BaseCheckpointSaver
) -> CompiledStateGraph:
    """Compile the Corrective RAG StateGraph bound to the provided checkpointer."""
    builder = StateGraph(HUSRAGState)
    builder.add_node("input_guard", nodes.input_guard)
    builder.add_node("llm_router", nodes.llm_router)
    builder.add_node("blocked_or_clarify", nodes.blocked_or_clarify)
    builder.add_node("f2_lookup", nodes.f2_lookup)
    builder.add_node("hybrid_retrieve", nodes.hybrid_retrieve)
    builder.add_node("grade_documents", nodes.grade_documents)
    builder.add_node("rewrite_query", nodes.rewrite_query)
    builder.add_node("no_information", nodes.no_information)
    builder.add_node("generate_answer", nodes.generate_answer)
    builder.add_node("finalize_citations", nodes.finalize_citations)

    builder.add_edge(START, "input_guard")

    def _after_guard(state: HUSRAGState) -> str:
        route = state.get("route")
        if route == "basic":
            return END
        if route in {"out_of_scope", "clarify"}:
            return "blocked_or_clarify"
        if state.get("fast_path") and route == "f2":
            return "f2_lookup"
        return "llm_router"

    builder.add_conditional_edges(
        "input_guard", _after_guard, [END, "blocked_or_clarify", "f2_lookup", "llm_router"]
    )

    def _after_router(state: HUSRAGState) -> str:
        route = state.get("route")
        if route == "f2":
            return "f2_lookup"
        if route in {"f1", "f3"}:
            return "hybrid_retrieve"
        return "blocked_or_clarify"

    builder.add_conditional_edges(
        "llm_router", _after_router, ["f2_lookup", "hybrid_retrieve", "blocked_or_clarify"]
    )

    def _after_f2(state: HUSRAGState) -> str:
        if state.get("status") != "answered":
            return "blocked_or_clarify"
        return "finalize_citations" if state.get("fast_path") else "generate_answer"

    builder.add_conditional_edges(
        "f2_lookup", _after_f2, ["generate_answer", "finalize_citations", "blocked_or_clarify"]
    )
    builder.add_edge("hybrid_retrieve", "grade_documents")

    def _after_grade(state: HUSRAGState) -> str:
        if state.get("graded_docs"):
            return "generate_answer"
        if int(state.get("rewrite_count") or 0) < MAX_REWRITES:
            return "rewrite_query"
        return "no_information"

    builder.add_conditional_edges(
        "grade_documents", _after_grade, ["generate_answer", "rewrite_query", "no_information"]
    )
    builder.add_edge("rewrite_query", "hybrid_retrieve")
    builder.add_edge("generate_answer", "finalize_citations")
    builder.add_edge("finalize_citations", END)
    builder.add_edge("blocked_or_clarify", END)
    builder.add_edge("no_information", END)

    return builder.compile(checkpointer=checkpointer)


def invoke_chat(
    graph: CompiledStateGraph,
    request: HUSQuestion,
    *,
    account_id: str,
    conversation_id: UUID | None = None,
    release_identity: dict[str, Any] | None = None,
) -> HUSChatReply:
    """Invoke the compiled graph in the selected conversation."""
    config = {"configurable": {"thread_id": thread_id_for(account_id, request.major, conversation_id)}}
    if conversation_id is not None and not graph.get_state(config).values:
        config["metadata"] = {
            "hus_conversation_scope": thread_id_for(account_id, request.major),
            "hus_conversation_title": " ".join(request.question.split())[:120],
        }
    state = graph.invoke({"request": request.model_dump()}, config=config)

    if state.get("mode") == "basic_chat":
        return HUSChatReply(mode="basic_chat", reply=str(state.get("reply") or ""))

    route = state.get("route")
    dataset = route if route in {"f1", "f2", "f3"} else None
    raw_diag = state.get("diagnostic")
    diagnostic = HUSDiagnostic.model_validate(raw_diag) if isinstance(raw_diag, dict) else None
    citations = [HUSCitation.model_validate(c) for c in (state.get("citations") or [])]
    facts: dict[str, Any] = dict(state.get("response_facts") or {})
    if state.get("course_code"):
        facts.setdefault("course_code", state["course_code"])
    if state.get("field"):
        facts.setdefault("field", state["field"])
    identity = release_identity or {}
    hus_answer = HUSAnswer(
        reply=str(state.get("reply") or ""),
        status=state.get("status") or "no_information",
        dataset=dataset,
        major=request.major,
        version=state.get("version") or request.version,
        citations=citations,
        facts=facts,
        warnings=list(state.get("warnings") or []),
        release_id=identity.get("release_id"),
        release_sha256=identity.get("release_sha256"),
        generated_reference_allowed=request.allow_generated_reference,
        diagnostic=diagnostic,
    )
    gen_mode = state.get("generation_mode") if hus_answer.status == "answered" else None
    return HUSChatReply(
        mode="hus_rag",
        reply=hus_answer.reply,
        hus_answer=hus_answer,
        generation_mode=gen_mode,
    )


def get_thread_history(
    graph: CompiledStateGraph, *, account_id: str, major: str, conversation_id: UUID | None = None
) -> list[HUSChatMessage]:
    """Read persisted UI messages directly from the LangGraph checkpointer state."""
    config = {"configurable": {"thread_id": thread_id_for(account_id, major, conversation_id)}}
    snapshot = graph.get_state(config)
    values = getattr(snapshot, "values", None) or {}
    raw_messages = values.get("messages") or []
    result: list[HUSChatMessage] = []
    for msg in raw_messages:
        if isinstance(msg, HumanMessage):
            role = "user"
        elif isinstance(msg, AIMessage):
            role = "assistant"
        else:
            continue
        extra = getattr(msg, "additional_kwargs", None) or {}
        result.append(
            HUSChatMessage(
                role=role,
                reply=str(msg.content),
                citations=list(extra.get("citations") or []),
                generation_mode=extra.get("generation_mode"),
                timestamp=extra.get("timestamp"),
            )
        )
    return result


def list_thread_history(
    graph: CompiledStateGraph, checkpointer: BaseCheckpointSaver, *, account_id: str, major: str
) -> list[HUSChatSessionSummary]:
    scope = thread_id_for(account_id, major)
    sessions = {}
    for item in checkpointer.list(None, filter={"source": "input", "hus_conversation_scope": scope}, limit=50):
        thread_id = item.config["configurable"]["thread_id"]
        if not thread_id.startswith(f"{scope}:"):
            continue
        conversation_id = UUID(thread_id.removeprefix(f"{scope}:"))
        sessions.setdefault(conversation_id, HUSChatSessionSummary(
            id=conversation_id, title=item.metadata["hus_conversation_title"]
        ))
    history = get_thread_history(graph, account_id=account_id, major=major)
    legacy = next((entry for entry in history if entry.role == "user"), None)
    result = list(sessions.values())
    if legacy:
        result.append(HUSChatSessionSummary(id=None, title=" ".join(legacy.reply.split())[:120]))
    return result


def clear_thread_history(
    checkpointer: BaseCheckpointSaver, *, account_id: str, major: str | None = None,
    conversation_id: UUID | None = None,
) -> None:
    """Delete one major thread or all four major threads for an account from the checkpointer."""
    if conversation_id is not None and major is None:
        raise ValueError("major is required when deleting a conversation")
    targets = [major.strip()] if (isinstance(major, str) and major.strip()) else list(ALL_MAJORS)
    for target_major in targets:
        checkpointer.delete_thread(thread_id_for(account_id, target_major, conversation_id))


def retrieve_hybrid_bundle(
    data: HUSRAGData,
    resolver: CitationResolver,
    request: HUSQuestion,
    *,
    vector_store: Any = None,
    top_k: int = 5,
) -> HUSRetrievalBundle:
    """Zero-LLM hybrid (Cosine pgvector + Vietnamese BM25) retrieval + deterministic F2 lookup."""
    if type(top_k) is not int or not 1 <= top_k <= 20:
        raise ValueError("top_k must be an integer between 1 and 20")

    programs = data.program_scopes()
    default_versions = {v for m, v in programs.values() if m == request.major}
    version = request.version or next((v for m, v in programs.values() if m == request.major), None)
    norm_q = requested_text(request.question) or " ".join(tokens(request.question))

    scoped_courses = data.f2_courses(major=request.major, version=version) if version else ()
    resolved_courses = resolve_course_details(
        request.question,
        scoped_courses,
        major_aliases=DEFAULT_MAJOR_ALIASES,
        field_terms=COURSE_FIELD_TERMS,
    )
    if request.course_code and version and all(c["course_code"] != request.course_code for c in resolved_courses):
        explicit = data.get_f2_course(request.course_code, major=request.major, version=version)
        if explicit is not None:
            resolved_courses.append(
                {"course_code": explicit.course_code, "course_name": explicit.course["course_name"], "match_type": "code"}
            )
            resolved_courses.sort(key=lambda item: item["course_code"])

    resolved_code = (
        request.course_code
        if request.course_code
        else (resolved_courses[0]["course_code"] if len(resolved_courses) == 1 else None)
    )
    group_key = request.group_key or next(iter(extract_group_keys(request.question)), None)

    structured_data: dict[str, Any] = {}
    if resolved_code and version:
        c_facts = lookup_f2_course_facts(data, course_code=resolved_code, major=request.major, version=version)
        if c_facts:
            structured_data["course"] = c_facts
    elif len(resolved_courses) > 1:
        structured_data["candidate_courses"] = resolved_courses
    if version:
        p_facts = lookup_f2_program_facts(
            data, major=request.major, version=version, group_key=group_key, field=request.field, include_group_courses=bool(group_key)
        )
        if p_facts:
            structured_data["program"] = p_facts

    if request.dataset in {"f1", "f3"}:
        target_datasets: tuple[str, ...] = (request.dataset,)
        intent_source = "explicit"
    elif request.dataset == "f2":
        target_datasets = ()
        intent_source = "explicit"
    else:
        target_datasets = (
            ("f3", "f1") if (resolved_code and request.allow_generated_reference) else ("f1",)
        )
        intent_source = "hybrid"

    chunk_index: dict[str, Any] = {}
    for ds in target_datasets:
        for ch in data.chunks(ds, major=request.major, allow_generated=(ds == "f3")):
            chunk_index[ch.chunk_id] = ch

    collected_docs = []
    seen_ids: set[str] = set()
    for ds in target_datasets:
        if ds == "f3" and not request.allow_generated_reference:
            continue
        scope = HUSRetrievalScope(
            dataset=ds,  # type: ignore[arg-type]
            major=request.major,
            version=None if (ds == "f1" and version in default_versions) else version,
            course_code=resolved_code if ds == "f3" else None,
            field=request.field if request.dataset != "auto" else None,
            program_variant=request.program_variant,
            allow_generated=request.allow_generated_reference,
            top_k=top_k,
        )
        query = f"{request.question} {resolved_code}" if (ds == "f3" and resolved_code) else request.question
        for doc in HUSHybridRetriever(data=data, scope=scope, vector_store=vector_store).invoke(query):
            cid = doc.metadata["chunk_id"]
            if cid not in seen_ids:
                seen_ids.add(cid)
                collected_docs.append(doc)
            if len(collected_docs) >= top_k:
                break
        if len(collected_docs) >= top_k:
            break

    top_k_chunks: list[HUSRetrievedChunk] = []
    for idx, doc in enumerate(collected_docs[:top_k], 1):
        cid = doc.metadata["chunk_id"]
        chunk = chunk_index.get(cid)
        citation = resolver.chunk(chunk, _body(chunk), idx) if chunk is not None else None
        top_k_chunks.append(
            HUSRetrievedChunk(
                rank=idx,
                chunk_id=cid,
                dataset=doc.metadata["dataset"],
                major=doc.metadata["major"],
                version=str(doc.metadata.get("version") or version or ""),
                field=doc.metadata.get("field"),
                course_code=doc.metadata.get("course_code"),
                course_name=doc.metadata.get("course_name"),
                title=doc.metadata.get("title"),
                body=doc.page_content,
                score=float(doc.metadata.get("score") or 0.0),
                matched_terms=list(doc.metadata.get("matched_terms") or []),
                review_status=doc.metadata.get("review_status"),
                content_origin=doc.metadata.get("content_origin"),
                citation=citation,
            )
        )

    identity = data.release_identity
    primary_ds = (
        request.dataset
        if request.dataset in {"f1", "f2", "f3"}
        else (top_k_chunks[0].dataset if top_k_chunks else ("f2" if structured_data else None))
    )
    return HUSRetrievalBundle(
        question=request.question,
        normalized_question=norm_q,
        major=request.major,
        version=version,
        dataset=primary_ds,
        field=request.field,
        intent_source=intent_source if (top_k_chunks or structured_data) else "none",
        intent_confidence=1.0 if (top_k_chunks or structured_data) else 0.0,
        resolved_course_code=resolved_code,
        resolved_courses=resolved_courses,
        top_k=top_k,
        top_k_chunks=top_k_chunks,
        structured_data=structured_data,
        release_id=identity["release_id"],
        release_sha256=identity["release_sha256"],
    )
