"""Quick CLI to test an LLM API key from .env (TEST_API_KEY by default) without exposing secrets."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


def _mask_key(key: str) -> str:
    if len(key) <= 8:
        return "***"
    return f"{key[:4]}...{key[-4:]}"


def _resolve_config(args: argparse.Namespace) -> tuple[str, str, str]:
    env_path = args.env_file or (ROOT / ".env")
    values = dotenv_values(env_path, interpolate=False, encoding="utf-8-sig") if env_path.is_file() else {}

    if args.source == "gemini":
        key = values.get("GEMINI_API_KEY") or ""
        base_url = values.get("GEMINI_BASE_URL") or ""
        model = values.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    elif args.source == "ofm":
        key = values.get("OFM_API_KEY") or ""
        base_url = "http://127.0.0.1:18900/v1"
        model = "nvidia/nemotron-3-ultra-550b-a55b:free"
    else:
        key = values.get("TEST_API_KEY") or ""
        base_url = values.get("TEST_BASE_URL") or ""
        model = values.get("TEST_MODEL") or DEFAULT_GEMINI_MODEL

    if args.key is not None:
        key = args.key
    if args.base_url is not None:
        base_url = args.base_url
    if args.model is not None:
        model = args.model

    return key.strip(), base_url.strip().rstrip("/"), model.strip()


def _call_direct_gemini(key: str, model: str, prompt: str, timeout: float) -> tuple[int, str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 64, "temperature": 0.0},
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-goog-api-key": key,
    }
    req = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with build_opener(ProxyHandler({})).open(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return resp.status, text.strip()


def _call_openai_compat(key: str, base_url: str, model: str, prompt: str, timeout: float) -> tuple[int, str]:
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 64,
        "temperature": 0.0,
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {key}",
    }
    req = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with build_opener(ProxyHandler({})).open(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
        return resp.status, str(text).strip()


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["test", "gemini", "ofm"], default="test",
                        help="Which .env key slot to read (default: test -> TEST_API_KEY)")
    parser.add_argument("--env-file", type=Path, help="Path to .env (default: project root .env)")
    parser.add_argument("--key", help="Override API key")
    parser.add_argument("--base-url", help="Override base URL (empty = direct Google Gemini)")
    parser.add_argument("--model", help="Override model name")
    parser.add_argument("--prompt", default="Reply with OK only.", help="Prompt to send")
    parser.add_argument("--timeout", type=float, default=20.0, help="Request timeout in seconds")
    args = parser.parse_args(argv)

    key, base_url, model = _resolve_config(args)
    if not key:
        print(f"ERROR: API key is empty for --source {args.source}. Paste your key into .env (TEST_API_KEY=...).")
        return 2

    target_host = urlsplit(base_url).netloc if base_url else "generativelanguage.googleapis.com"
    mode = "openai-compat" if base_url else "gemini-direct"
    print(f"Testing key={_mask_key(key)} | mode={mode} | host={target_host} | model={model}")

    started = time.perf_counter()
    try:
        if base_url:
            status, reply = _call_openai_compat(key, base_url, model, args.prompt, args.timeout)
        else:
            status, reply = _call_direct_gemini(key, model, args.prompt, args.timeout)
        elapsed = time.perf_counter() - started
        preview = " ".join(reply.split())[:160]
        print(f"PASS | HTTP {status} | {elapsed:.2f}s | reply={preview!r}")
        return 0
    except HTTPError as exc:
        elapsed = time.perf_counter() - started
        body = ""
        try:
            body = exc.read(512).decode("utf-8", errors="replace").replace(key, _mask_key(key))
        except Exception:
            pass
        print(f"FAIL | HTTP {exc.code} | {elapsed:.2f}s | detail={body.strip()[:200]}")
        return 1
    except (URLError, OSError, TimeoutError, KeyError, IndexError, ValueError) as exc:
        elapsed = time.perf_counter() - started
        msg = str(exc).replace(key, _mask_key(key))
        print(f"FAIL | {type(exc).__name__} | {elapsed:.2f}s | {msg}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
