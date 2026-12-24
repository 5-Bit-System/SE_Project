"""Key rotation tests for the HUS chat model and embeddings; no network."""

from __future__ import annotations

import threading
from collections import Counter
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from google.genai import errors, types

from app.hus.graph import llm
from app.hus.graph.schemas import RouteDecision
from app.hus.graph.vector_store import _is_rate_limit_error
from app.services.api_key_manager import get_key_pool

PRIMARY = "gemini-3.5-flash-lite"
ROUTE_ARGS = {"route": "f2", "field": "credits", "standalone_query": "MAT3507 có bao nhiêu tín chỉ?"}


class FakeGoogle:
    """Replaces google.genai.Client; `fail` maps (key, model) to an exception or None."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.fail = lambda key, model: None

    def __call__(self, **_):
        def handle(respond):
            def call(*, model, config, **_):
                name = model.removeprefix("models/")
                api_key = config.http_options.headers["x-goog-api-key"]
                self.calls.append((api_key, name))
                if exc := self.fail(api_key, name):
                    raise exc
                return respond(config)

            return call

        return SimpleNamespace(
            aio=None,
            close=lambda: None,
            models=SimpleNamespace(generate_content=handle(self._chat), embed_content=handle(self._embed)),
        )

    @staticmethod
    def _chat(config):
        if config.tools or config.response_json_schema or config.response_schema:
            name = "RouteDecision"
            if config.tools:
                part = types.Part(function_call=types.FunctionCall(name=name, args=ROUTE_ARGS))
            else:
                part = types.Part(text=RouteDecision(**ROUTE_ARGS).model_dump_json())
        else:
            part = types.Part(text="ok")
        content = types.Content(role="model", parts=[part])
        return types.GenerateContentResponse(candidates=[types.Candidate(content=content, finish_reason="STOP")])

    @staticmethod
    def _embed(config):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.0] * 1024)])


def _error(code, status="ERR"):
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "status": status, "message": "boom"}})


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr("langchain_google_genai.chat_models.Client", fake)
    monkeypatch.setattr("langchain_google_genai.embeddings.Client", fake)
    return fake


def _settings(count=3):
    # Unique keys give each test its own process-wide pool.
    keys = tuple(f"key{i}-{uuid4().hex}" for i in range(count))
    return SimpleNamespace(
        gemini_api_key=keys[0],
        gemini_api_keys=keys if count > 1 else (),
        hus_rag_llm_model=PRIMARY,
        hus_rag_llm_enabled=True,
    )


def test_calls_rotate_over_keys_across_models_built_from_same_settings(google):
    settings = _settings()
    answer, router = llm.build_chat_model(settings), llm.build_chat_model(settings, temperature=0.0)
    for model in (answer, router, answer, router):
        assert model.invoke("hi").content == "ok"
    k = settings.gemini_api_keys
    assert google.calls == [(key, PRIMARY) for key in (k[0], k[1], k[2], k[0])]


@pytest.mark.parametrize(
    "exc", [_error(429, "RESOURCE_EXHAUSTED"), _error(401), _error(403), _error(400, "API_KEY_INVALID")]
)
def test_rejected_key_moves_to_next_key_on_same_model_and_rests(google, exc):
    settings = _settings()
    bad, second, third = settings.gemini_api_keys
    google.fail = lambda key, model: exc if key == bad else None
    model = llm.build_chat_model(settings)
    for _ in range(3):
        assert model.invoke("hi").content == "ok"
    assert google.calls == [(key, PRIMARY) for key in (bad, second, third, second)]


def test_single_key_still_falls_back_to_other_models(google):
    settings = _settings(1)
    google.fail = lambda key, model: _error(429) if model == PRIMARY else None
    model = llm.build_chat_model(settings)
    assert model.invoke("hi").content == "ok"
    assert model.invoke("hi").content == "ok"
    expected = [(settings.gemini_api_key, name) for name in (PRIMARY, "gemini-flash-lite-latest")]
    assert google.calls == expected * 2


@pytest.mark.parametrize("exc", [_error(404), _error(503), httpx.ReadTimeout("slow")])
def test_model_problem_skips_to_next_model_without_trying_other_keys(google, exc):
    settings = _settings()
    google.fail = lambda key, model: exc if model == PRIMARY else None
    assert llm.build_chat_model(settings).invoke("hi").content == "ok"
    assert [name for _, name in google.calls] == [PRIMARY, "gemini-flash-lite-latest"]
    assert get_key_pool(settings).acquire(settings.gemini_api_keys[1:]) == settings.gemini_api_keys[0]


def test_a_daily_quota_rests_the_key_for_that_model_only(google):
    settings = _settings()
    spent = errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})
    google.fail = lambda key, model: spent if model == PRIMARY else None
    model = llm.build_chat_model(settings)
    assert model.invoke("hi").content == "ok"
    assert Counter(name for _, name in google.calls) == {PRIMARY: 3, "gemini-flash-lite-latest": 1}
    google.calls.clear()
    # Every key is known to be used up, so no time is lost on this model; the keys still work for the next one.
    assert model.invoke("hi").content == "ok"
    assert [name for _, name in google.calls] == ["gemini-flash-lite-latest"]


def test_attempts_are_bounded_when_every_key_is_exhausted(google):
    google.fail = lambda key, model: _error(429)
    with pytest.raises(Exception, match="429"):
        llm.build_chat_model(_settings(10)).invoke("hi")
    per_model = Counter(name for _, name in google.calls)
    assert max(per_model.values()) == llm.MAX_KEYS_PER_MODEL
    assert len(per_model) == 4


def test_structured_output_rotates(google):
    settings = _settings()
    bad = settings.gemini_api_keys[0]
    google.fail = lambda key, model: _error(429) if key == bad else None
    chain = llm.ROUTER_PROMPT | llm.build_chat_model(settings).with_structured_output(RouteDecision)
    inputs = dict.fromkeys(llm.ROUTER_PROMPT.input_variables, "x")
    for _ in range(2):
        assert chain.invoke(inputs).route == "f2"
    assert google.calls == [(key, PRIMARY) for key in settings.gemini_api_keys]


def test_concurrent_calls_penalise_only_the_rejected_key(google):
    settings = _settings(6)
    bad = settings.gemini_api_keys[2]
    barrier = threading.Barrier(6)

    def fail(key, model):
        if len(google.calls) <= 6:
            barrier.wait(timeout=5)
        return _error(429) if key == bad else None

    google.fail = fail
    model = llm.build_chat_model(settings)
    replies = []
    threads = [threading.Thread(target=lambda: replies.append(model.invoke("hi").content)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert replies == ["ok"] * 6
    pool, usable = get_key_pool(settings), set()
    while key := pool.acquire(usable):
        usable.add(key)
    assert usable == set(settings.gemini_api_keys) - {bad}


def test_embeddings_rotate_and_still_raise_recognised_rate_limit(google):
    settings = _settings()
    embeddings = llm.build_embeddings(settings)
    embeddings.embed_query("a")
    embeddings.embed_documents(["b"])
    assert [key for key, _ in google.calls] == list(settings.gemini_api_keys[:2])

    codes = dict(zip(settings.gemini_api_keys, (403, 429, 403), strict=True))
    google.fail = lambda key, model: _error(codes[key])
    with pytest.raises(Exception) as caught:
        embeddings.embed_documents(["c"])
    assert _is_rate_limit_error(caught.value)


def test_real_client_sends_the_chosen_key(monkeypatch):
    sent = []

    def request_once(self, http_request, stream=False):
        sent.append(http_request.headers["x-goog-api-key"])
        raise _error(429)

    monkeypatch.setattr("google.genai._api_client.BaseApiClient._request_once", request_once)
    settings = _settings(2)
    with pytest.raises(Exception, match="429"):
        llm.build_embeddings(settings).embed_query("a")
    assert sent == list(settings.gemini_api_keys)


def test_redaction_covers_every_key():
    settings = _settings()
    text = " ".join(settings.gemini_api_keys)
    assert llm.redact_api_key(text, llm.configured_api_keys(settings)) == " ".join(["[REDACTED_API_KEY]"] * 3)
    assert "AIza" not in llm.redact_api_key("key=AIzaSyFakeFakeFake123", "")
