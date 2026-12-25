"""Slow Lookup turns must not hold up the rest of the site. The model here is a fake that only waits."""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI

from app.hus import router as hus_router
from app.hus.v2 import model_call
from app.schemas.hus import HUSChatReply
from app.services import hus_service
from app.services.lookup_turns import LookupBusy, TurnGate

PRODUCTION_THREADS = 6  # asyncio's own pool on the 2-CPU production machine
QUESTION = {"question": "Môn Giải tích 1 mấy tín chỉ?", "major": "mathematics", "version": "QD3565-2023"}


class SlowRuntime:
    def __init__(self, seconds):
        self.seconds, self.running, self.peak, self.answered = seconds, 0, 0, 0
        self._lock = threading.Lock()

    def chat(self, request, *, account_id, conversation_id=None):
        with self._lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        time.sleep(self.seconds)
        with self._lock:
            self.running -= 1
            self.answered += 1
        return HUSChatReply(mode="basic_chat", reply="ok")


def app_with(runtime, monkeypatch):
    async def account(request):
        # The real sign-in check uses the shared pool as well.
        return await asyncio.to_thread(lambda: "student")

    monkeypatch.setattr(hus_router, "_resolve_account_id", account)
    monkeypatch.setattr(hus_router, "current_runtime", lambda: runtime)
    app = FastAPI()
    app.include_router(hus_router.router)

    @app.get("/other-page")
    async def other_page():
        return await asyncio.to_thread(lambda: {"ok": True})

    return app


async def crowd(app, asking):
    """`asking` questions at once; meanwhile another page is opened again and again."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(PRODUCTION_THREADS))
    transport, waits = httpx.ASGITransport(app=app), []
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=60) as client:
        chats = [asyncio.create_task(client.post("/hus/chat", json=QUESTION)) for _ in range(asking)]
        await asyncio.sleep(0.1)
        while not all(chat.done() for chat in chats):
            began = time.perf_counter()
            assert (await client.get("/other-page")).status_code == 200
            waits.append(time.perf_counter() - began)
            await asyncio.sleep(0.02)
        replies = [chat.result() for chat in chats]
    assert {reply.status_code for reply in replies} == {200}
    busy = sum((reply.json().get("hus_answer") or {}).get("diagnostic", {}).get("code") == "busy" for reply in replies)
    return max(waits), busy


@pytest.mark.parametrize(("asking", "turned_away"), [(5, 0), (6, 0), (8, 0), (12, 0), (24, 0), (40, 16)])
def test_other_pages_stay_fast_however_many_ask(monkeypatch, asking, turned_away):
    runtime = SlowRuntime(1.0)
    monkeypatch.setattr(hus_service, "TURNS", TurnGate(8, 16, 20.0))
    slowest, busy = asyncio.run(crowd(app_with(runtime, monkeypatch), asking))
    print(f"asking={asking} other_page_slowest={slowest:.3f}s turned_away={busy}")
    assert slowest < 0.5, slowest
    assert (busy, runtime.answered, runtime.peak) == (turned_away, asking - turned_away, min(asking, 8))


def test_the_shared_pool_alone_would_block_other_pages(monkeypatch):
    """Control: with turns on the shared pool, as before, the measurement above does see the blocking."""

    class SharedPool:
        run = staticmethod(asyncio.to_thread)

    monkeypatch.setattr(hus_service, "TURNS", SharedPool())
    slowest, _ = asyncio.run(crowd(app_with(SlowRuntime(1.0), monkeypatch), 6))
    assert slowest > 0.6, slowest


def test_waiting_ends_with_busy_and_every_place_comes_back():
    async def scenario():
        gate, stop = TurnGate(1, 2, 0.2), threading.Event()
        first = asyncio.create_task(gate.run(stop.wait, 5))
        await asyncio.sleep(0.05)
        late, leaving = asyncio.create_task(gate.run(lambda: "late")), asyncio.create_task(gate.run(lambda: "leaving"))
        await asyncio.sleep(0.05)
        with pytest.raises(LookupBusy, match="full"):
            await gate.run(lambda: "third in line")
        leaving.cancel()
        with pytest.raises(LookupBusy, match="long"):
            await late
        with pytest.raises(asyncio.CancelledError):
            await leaving
        stop.set()
        assert await first is True
        assert await asyncio.gather(*(gate.run(lambda number=number: number) for number in range(3))) == [0, 1, 2]
        assert gate._free == 1 and not gate._line

    asyncio.run(scenario())


def test_a_place_is_kept_until_the_thread_ends_and_errors_give_it_back():
    async def scenario():
        gate, stop = TurnGate(1, 1, 2.0), threading.Event()
        gone = asyncio.create_task(gate.run(stop.wait, 5))
        await asyncio.sleep(0.05)
        gone.cancel()
        with pytest.raises(asyncio.CancelledError):
            await gone
        assert gate._free == 0  # the thread still works for the student who left
        following = asyncio.create_task(gate.run(int, "not a number"))
        await asyncio.sleep(0.05)
        assert not following.done()
        stop.set()
        with pytest.raises(ValueError):
            await following
        assert await gate.run(int, "7") == 7
        await asyncio.sleep(0.05)
        assert gate._free == 1

    asyncio.run(scenario())


def test_a_gate_serves_a_new_event_loop_after_the_old_one_closed():
    gate = TurnGate(1, 1, 1.0)
    assert asyncio.run(gate.run(int, "1")) == 1
    assert asyncio.run(gate.run(int, "2")) == 2


def test_model_threads_that_never_answer_delay_but_do_not_break_later_calls(monkeypatch):
    """All 32 model threads hang: a new call still ends at its limit, and works again once they are free."""
    pool, stop = ThreadPoolExecutor(32), threading.Event()
    monkeypatch.setattr(model_call, "_POOL", pool)
    for _ in range(32):
        pool.submit(stop.wait, 20)
    began = time.perf_counter()
    with pytest.raises(TimeoutError):
        model_call.timed_call("test", lambda value: value, "x", 0.3)
    assert time.perf_counter() - began < 1.0
    stop.set()
    assert model_call.timed_call("test", lambda value: value, "x", 2.0) == "x"
