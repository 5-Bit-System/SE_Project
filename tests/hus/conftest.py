"""Shared LangGraph HUS RAG test fixtures, fake chat model, and auth helpers."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.graph.schemas import GradeDecision, RewrittenQuery, RouteDecision
from app.hus.text_utils import extract_course_codes, extract_group_keys, tokens


class FakeHUSChatModel:
    """Deterministic offline chat model double for LangGraph HUS RAG API tests."""

    def __init__(self, *, reply_override: str | Exception | None = None):
        self.reply_override = reply_override
        self.calls: list[str] = []

    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(prompt_value: Any) -> Any:
            self.calls.append(schema.__name__)
            text = str(prompt_value)
            if schema is GradeDecision:
                return GradeDecision(relevant_indices=[1, 2], sufficient=True, reason="matched")
            if schema is RewrittenQuery:
                return RewrittenQuery(rewritten_query="HUS chương trình đào tạo")
            if schema is RouteDecision:
                m = re.search(r"Câu hỏi hiện tại:\s*(.+)$", text, flags=re.DOTALL)
                q = (m.group(1).strip() if m else text).strip()
                norm = " ".join(tokens(q))
                codes = extract_course_codes(q)
                code = next(iter(codes), None)
                if not code:
                    det = re.search(r"Mã môn đã nhận diện sẵn từ câu hỏi:\s*([A-Z]{3}\d{4}[A-Z]?)", text)
                    if det:
                        code = det.group(1)
                gkeys = extract_group_keys(q)
                gkey = next(iter(gkeys), None)

                if any(p in norm for p in ("nen hoc", "xep thoi khoa bieu", "de tinh", "goi y mon", "hoc phi", "diem chuan")):
                    return RouteDecision(route="out_of_scope", standalone_query=q)
                if "phan tram" in norm or ("thi cuoi ky" in norm and "bao nhieu" in norm):
                    return RouteDecision(route="f3", field="official_assessment", course_code=code, standalone_query=q)
                if "goi y danh gia" in norm:
                    return RouteDecision(route="f3", field="suggested_assessment", course_code=code, standalone_query=q)
                if any(p in norm for p in ("noi dung", "hoc gi")):
                    return RouteDecision(route="f3", field="content", course_code=code, standalone_query=q)
                if "muc tieu" in norm and code:
                    return RouteDecision(route="f3", field="objectives", course_code=code, standalone_query=q)
                if "tien quyet" in norm or "hoc truoc" in norm:
                    return RouteDecision(route="f2", field="prerequisites", course_code=code, standalone_query=q)
                if ("tin chi" in norm or "may tin" in norm or "bao nhieu tin" in norm) and code:
                    return RouteDecision(route="f2", field="credits", course_code=code, standalone_query=q)
                if ("so tiet" in norm or "so gio" in norm) and code:
                    return RouteDecision(route="f2", field="hours", course_code=code, standalone_query=q)
                if gkey:
                    return RouteDecision(route="f2", field="group_rules", group_key=gkey, standalone_query=q)
                if any(p in norm for p in ("tong tin chi", "tong cong bao nhieu tin", "bao nhieu tin chi")) and not code:
                    return RouteDecision(route="f2", field="program_credits", standalone_query=q)
                if any(p in norm for p in ("nhom kien thuc", "cac nhom")):
                    return RouteDecision(route="f2", field="program_groups", standalone_query=q)
                if any(p in norm for p in ("bao nhieu mon", "dem so mon", "liet ke")):
                    fld = "program_course_list" if "liet ke" in norm else "program_course_count"
                    return RouteDecision(route="f2", field=fld, standalone_query=q)
                if any(p in norm for p in ("nghe nghiep", "viec lam", "ra truong")):
                    return RouteDecision(route="f1", field="careers", standalone_query=q)
                if any(p in norm for p in ("gioi thieu", "tong quan")):
                    return RouteDecision(route="f1", field="introduction", standalone_query=q)
                if "muc tieu" in norm:
                    return RouteDecision(route="f1", field="objectives", standalone_query=q)
                if code:
                    return RouteDecision(route="f2", field="course_info", course_code=code, standalone_query=q)
                return RouteDecision(route="clarify", standalone_query=q, clarification_reason="Hãy nêu rõ nội dung cần hỏi.")
            raise AssertionError(f"Unexpected schema {schema}")

        return RunnableLambda(_call)

    def invoke(self, prompt_value: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
        self.calls.append("generate")
        if isinstance(self.reply_override, Exception):
            raise self.reply_override
        if isinstance(self.reply_override, str):
            return AIMessage(content=self.reply_override)
        raw = str(prompt_value)
        m = re.search(r"Ngữ cảnh đã kiểm chứng:\n(.+)", raw, flags=re.DOTALL)
        snippet = (m.group(1).strip()[:500] if m else "Thông tin đã đối chiếu từ nguồn HUS.")
        return AIMessage(content=f"{snippet} [1]")


def hus_test_app():
    """Minimal FastAPI app mounting the unified HUS router for isolated API tests."""
    from fastapi import FastAPI

    from app.hus.router import router as hus_router

    app = FastAPI()
    app.include_router(hus_router)
    return app


def make_test_runtime(data=None, *, chat_model=None, checkpointer=None, asset_root=None):
    from app.services.hus_service import build_hus_runtime

    return build_hus_runtime(
        data=data,
        chat_model=FakeHUSChatModel() if chat_model is None else chat_model,
        checkpointer=MemorySaver() if checkpointer is None else checkpointer,
        vector_store=None,
        asset_root=asset_root,
    )


def auth_patch(account_id: str = "test-student"):
    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": account_id, "role": "student"})
    return patch.dict("sys.modules", {"app.auth.dependencies": mock_auth})


@pytest.fixture(scope="session")
def historical_v3_root(tmp_path_factory):
    """Reproduce the original selector from its receipt, independent of CURRENT."""
    source = Path("data/hus/rag")
    target = tmp_path_factory.mktemp("historical-v3") / "rag"
    target.mkdir()
    for path in source.iterdir():
        if path.name in {"CURRENT.json", "releases"}:
            continue
        if path.is_dir():
            shutil.copytree(path, target / path.name)
        else:
            shutil.copyfile(path, target / path.name)
    receipt = json.loads(Path("data/hus/qa/20261102/p01/reconciliation.json").read_bytes())
    pointer = receipt["release_pointer"]
    relative = pointer["release_path"]
    shutil.copytree(source / relative, target / relative)
    (target / "CURRENT.json").write_text(json.dumps(pointer), encoding="utf-8")
    return target


@pytest.fixture(scope="module")
def historical_v3_data(historical_v3_root):
    from app.hus.rag_loader import HUSRAGData

    return HUSRAGData.load_current(historical_v3_root)


@pytest.fixture(scope="session")
def browser_app():
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    from tools.run_hus_rag_demo import demo_server

    with demo_server() as base, sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, channel="chromium")
        except PlaywrightError:
            browser = playwright.chromium.launch(headless=True)
        yield browser, base
        browser.close()
