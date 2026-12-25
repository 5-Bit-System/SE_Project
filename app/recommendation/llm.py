"""Adapter LLM tuy chon cho pipeline recommendation.

LLM chi duoc bat khi moi truong co API key va khong bi tat bang
``RECOMMENDATION_LLM_ENABLED=false``. Moi provider deu tra ve du lieu JSON
de service tiep tuc validate; loi mang, loi schema hoac output la se fallback
ve deterministic ranking.
"""

import json
import logging
import random
from collections.abc import Callable, Collection
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.models import Course, RankingWeights, StructuredPreference
from app.services.api_key_manager import get_key_pool, key_status

logger = logging.getLogger(__name__)

MAX_KEYS_PER_MODEL = 3


def _redact_key(text: str, key: str) -> str:
    if not key or not isinstance(text, str):
        return text
    return text.replace(key, "[REDACTED_API_KEY]")


def redacted_error(exc: Exception, keys: Collection[str]) -> Exception:
    original = str(exc)
    text = original
    for key in keys:
        text = _redact_key(text, key)
    return exc if text == original else RuntimeError(text)


def next_google_key(
    settings: Settings, tried: Collection[str], rejected: Collection[str] = ()
) -> str | None:
    key = get_key_pool(settings).acquire({*tried, *rejected})
    if key or tried:
        return key
    # Google quotas are per model, so a resting key may still work on this one.
    resting = [
        k for k in settings.gemini_api_keys or (settings.gemini_api_key,) if k not in rejected
    ]
    return random.choice(resting) if resting else None


def _candidate_models(primary: str) -> list[str]:
    model_name = (primary or "gemini-3.5-flash-lite").removeprefix("models/").strip()
    if "lite" in model_name.lower():
        fallbacks = (
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-2.5-flash-lite",
        )
    else:
        fallbacks = (
            "gemini-3.5-flash",
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
        )
    ordered = [model_name]
    for alt in fallbacks:
        if alt not in ordered:
            ordered.append(alt)
    return ordered


class LLMPreferenceExtractor:
    """Boc provider ben ngoai thanh StructuredPreference."""

    def __init__(self, provider: Callable[[str], Any]):
        self.provider = provider

    def extract(self, goal: str) -> StructuredPreference:
        result = self.provider(goal)
        return StructuredPreference.model_validate(result)


class LLMRanker:
    """Boc provider xep hang; service se validate ma mon sau do."""

    def __init__(self, provider: Callable[[list[dict[str, Any]], str], Any]):
        self.provider = provider

    def rank(
        self,
        candidates: list[Course],
        goal: str,
        preference: StructuredPreference | None = None,
        weights: RankingWeights | None = None,
    ) -> Any:
        payload = [
            {
                "code": course.code,
                "name": course.name,
                "credits": course.credits,
                "block": course.block,
                "metadata": course.model_dump(),
            }
            for course in candidates
        ]
        # Giữ contract cũ cho caller gọi rank(candidates, goal) trực tiếp;
        # pipeline mới truyền thêm preference/weights để LLM nhận đủ context.
        context = goal
        if preference is not None or weights is not None:
            context = json.dumps(
                {
                    "goal": goal,
                    "preference": (preference or StructuredPreference()).model_dump(),
                    "ranking_weights": (weights or RankingWeights()).model_dump(),
                },
                ensure_ascii=False,
            )
        return self.provider(payload, context)


def _parse_json_response(text: str) -> Any:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        starts = [position for position in (cleaned.find("["), cleaned.find("{")) if position >= 0]
        if not starts:
            raise ValueError("LLM khong tra ve JSON")
        start = min(starts)
        ends = [
            position for position in (cleaned.rfind("]"), cleaned.rfind("}")) if position >= start
        ]
        if not ends:
            raise ValueError("LLM tra ve JSON khong day du")
        return json.loads(cleaned[start : max(ends) + 1])


def _google_text(
    model: str,
    api_key: str,
    prompt: str,
    *,
    timeout: float = 20.0,
    temperature: float = 0.1,
    json_response: bool = False,
) -> str:
    config: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": 1200}
    if json_response:
        config["responseMimeType"] = "application/json"
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": config,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    content = "".join(part.get("text", "") for part in parts)
    if not content:
        raise ValueError("LLM tra ve noi dung rong")
    return content.strip()


def _llm_text(prompt: str) -> str:
    settings = get_settings()
    api_key = settings.gemini_api_key
    base_url = settings.gemini_base_url
    model = settings.gemini_model
    if not api_key:
        raise RuntimeError("Recommendation LLM chua duoc cau hinh API key")

    if base_url and "generativelanguage.googleapis.com" not in base_url:
        if api_key in settings.gemini_api_keys:
            raise RuntimeError("GEMINI_API_KEY is required when GEMINI_BASE_URL is a proxy")
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        try:
            response = httpx.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.1,
                    "max_tokens": 1200,
                },
                timeout=20.0,
            )
            response.raise_for_status()
        except Exception as exc:
            if api_key and api_key in str(exc):
                raise RuntimeError(_redact_key(str(exc), api_key)) from None
            raise
        data = response.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not content:
            raise ValueError("LLM tra ve noi dung rong")
        return content.strip()

    pool = get_key_pool(settings)
    used: set[str] = set()
    rejected: set[str] = set()
    last_error: Exception | None = None
    for cur_model in _candidate_models(model):
        tried: set[str] = set()
        while len(tried) < MAX_KEYS_PER_MODEL:
            key = next_google_key(settings, tried, rejected)
            if key is None:
                break
            tried.add(key)
            used.add(key)
            try:
                return _google_text(cur_model, key, prompt)
            except httpx.TimeoutException as exc:
                last_error = exc
                logger.warning("Recommendation LLM %s timed out; trying fallback model.", cur_model)
                break
            except httpx.HTTPStatusError as exc:
                last_error = exc
                status = key_status(exc.response.status_code, exc.response.text)
                logger.warning("Recommendation LLM %s HTTP %s.", cur_model, status)
                if status == 400:
                    raise redacted_error(exc, used) from None
                if status in {401, 403}:
                    rejected.add(key)
                if not pool.report_status(key, status):
                    break
            except Exception as exc:
                raise redacted_error(exc, used) from None

    if last_error is not None:
        raise redacted_error(last_error, used) from None
    raise RuntimeError("Recommendation LLM khong phan hoi")


def configured_adapters(catalog=None) -> tuple[LLMPreferenceExtractor | None, LLMRanker | None]:
    """Tao adapter tu cau hinh runtime, khong goi LLM khi ham duoc import."""

    settings = get_settings()
    if not settings.recommendation_llm_enabled:
        return None, None
    if not settings.gemini_api_key:
        return None, None

    def preference_provider(goal: str) -> Any:
        prompt = (
            "Tra ve duy nhat mot JSON object cho preference hoc tap. "
            "Chi dung cac key raw_goal, workload, difficulty, orientation, "
            "interest_topics, career_goal, target_credits, target_course_count, "
            "course_type, prerequisite_tolerance. Gia tri phai nam trong schema. "
            f"Muc tieu sinh vien: {goal[:500]}"
        )
        result = _parse_json_response(_llm_text(prompt))
        return result.get("preference", result) if isinstance(result, dict) else result

    def ranking_provider(candidates: list[dict[str, Any]], context: str) -> Any:
        prompt = (
            "Xep hang cac mon hoc trong danh sach JSON duoi day. Chi tra ve JSON "
            "array cac object co key code, theo thu tu uu tien. Khong tao ma mon moi. "
            f"Context preference va weights: {context}\nDanh sach: "
            f"{json.dumps(candidates, ensure_ascii=False)}"
        )
        result = _parse_json_response(_llm_text(prompt))
        if isinstance(result, dict):
            return result.get("ranking", result.get("courses", result.get("recommendations", [])))
        return result

    if catalog is not None:
        from app.recommendation.feature_extractor import CatalogFeatureExtractor
        return CatalogFeatureExtractor(catalog), LLMRanker(ranking_provider)
    return LLMPreferenceExtractor(preference_provider), LLMRanker(ranking_provider)


__all__ = ["LLMPreferenceExtractor", "LLMRanker", "configured_adapters"]
