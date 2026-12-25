"""Checks that chat replies and picture hunts run by themselves on the computer (12-23): the phone may vanish at any moment, and
gets exactly the part it missed. Fakes only: no model, no network, no GPU.

    python desktop/run_tests.py background
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("FIXER_HOME", tempfile.mkdtemp(prefix="fixer-bg-test-"))
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_files as bf  # noqa: E402
import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def text(frames) -> str:
    return "".join(f["v"] for f in frames if f["t"] == "text")


async def watch(job, after=0, stop_after=None, phone="me"):
    got = []

    async def send(f):
        if stop_after is not None and len([x for x in got if "n" in x]) >= stop_after:
            raise ConnectionResetError
        got.append(f)
    await fd._watch(job, send, phone, reattach=bool(after), after=after)
    return got


def start(op, work, slot="chat:a", phone="me"):
    fd.JOBS[op] = work
    job = fd.Job(op, {"slot": slot, "ack": True}, phone)
    fd.QUEUE.start_side(job, asyncio.get_running_loop())
    return job


async def ended(job, s=3):
    end = time.monotonic() + s
    while job.state == "running" and time.monotonic() < end:
        await asyncio.sleep(0.02)


async def case_reply_survives():
    words = [f"word{i} " for i in range(300)]

    def reply(p, emit, cancel):
        emit({"t": "agent"})
        for w in words:
            emit({"t": "text", "v": w})
            time.sleep(0.002)
        emit({"t": "plan", "v": {"actions": []}})
    job = start("chat", reply)
    first = await watch(job, stop_after=3)                # the phone is gone after three frames
    check(job.state == "running", "the reply goes on without the phone")
    check(fd.CHATS_ACTIVE == 1, "and counts as use, so nothing is unloaded under it")
    check(fd.QUEUE.running() is None and not fd.QUEUE.busy(), "it never stands in the line of pictures")
    await ended(job)
    check(job.state == "ready" and fd.CHATS_ACTIVE == 0, "finished and held")
    seen = max(f["n"] for f in first if "n" in f)
    rest = await watch(job, after=seen)
    check(text(first) + text(rest) == "".join(words), "back again, the phone has every word once")
    check(rest[-1] == {"t": "done"} and any(f["t"] == "plan" for f in rest), "and what it decided to do")
    check(len([f for f in first + rest if f["t"] == "text"]) < 40, "in few pieces")
    fd.QUEUE.ack(job)
    check(fd.QUEUE.find(job.id) is None, "collected: nothing is kept")


async def case_stop():
    gone = threading.Event()

    def reply(p, emit, cancel):
        emit({"t": "text", "v": "a"})
        cancel.wait(5)
        gone.set()
    job = start("chat", reply)
    await asyncio.sleep(0.1)
    fd.QUEUE.cancel(fd.QUEUE.find(job.id))
    await asyncio.sleep(0.2)
    check(gone.is_set() and job not in fd.QUEUE.side, "my Stop really stops it")
    job = start("chat", reply)
    check(fd.QUEUE.stop_all() == 1, "so does stop everything")
    await asyncio.sleep(0.1)


async def case_failure():
    def reply(p, emit, cancel):
        raise fd.UserFacing("The model is off.")
    job = start("chat", reply)
    await ended(job)
    got = await watch(job, after=0)
    check(got[-1] == {"t": "error", "v": "The model is off."}, "a failure while away is told on return")
    fd.QUEUE.ack(job)


async def case_hunt_beside():
    frames = []

    def hunt(p, emit, cancel):
        for i in range(5):
            if cancel.wait(0.05):
                return
            emit({"t": "file", "v": "x" * 10, "name": str(i)})
        emit({"t": "info", "hunt": "done"})
    fd.JOBS["hunt"] = hunt
    p = {"slot": "chat:a", "_phone": "me", "_loop": asyncio.get_running_loop(), "safe": True}
    fd._start_hunt(p, {"looking_for": "rackets", "queries": ["x"]}, frames.append)
    await asyncio.sleep(0.02)
    job = fd.QUEUE.find(frames[0]["id"])
    check(frames[0]["t"] == "started" and job and job.slot == "chat:a:hunt" and job.payload["safe"] is True, "a hunt starts beside the chat")
    check([j["kind"] for j in fd.QUEUE.snapshot("me")] == ["hunt"] and "picture hunt" in fd._queue_note(fd.QUEUE.snapshot(), "chat:a"), "the chat can see and stop it")
    chat = start("chat", lambda p, emit, cancel: emit({"t": "text", "v": "hi"}))
    await ended(chat)
    check(chat.state == "ready" and job.state == "running", "and talk on meanwhile")
    fd._start_hunt(p, {"looking_for": "red rackets", "queries": ["x"]}, frames.append)
    await asyncio.sleep(0.1)
    check(job.state == "gone" and fd.QUEUE.find(frames[1]["id"]), "a changed hunt replaces it")
    job = fd.QUEUE.find(frames[1]["id"])
    await ended(job)
    got = await watch(job, after=2)
    check([f["n"] for f in got if "n" in f] == [3, 4, 5, 6] and len(job.results) == 4, "what the phone has is neither sent nor held again")
    check([f["n"] for f in await watch(job, after=3, phone="other") if "n" in f] == [4, 5, 6] and len(job.results) == 4, "another phone can't drop it")
    for j in list(fd.QUEUE.side):
        fd.QUEUE.ack(j)
    check(not fd.QUEUE.side, "all collected")


async def case_waits_for_the_brain():
    """The chat model is lent to a picture: the hunt waits instead of turning everything down."""
    import hands_test_fakes as h
    env = h.Env()
    env.replies = 0

    def judge(*a):
        env.replies += 1
        return "" if env.replies == 1 else '{"1": 9}'
    env.judge = judge
    d, _, out = h.desk(env)
    real, d.cancel = d.cancel, type("C", (), {"is_set": lambda s: False, "wait": lambda s, t: False})()
    said = await asyncio.get_running_loop().run_in_executor(None, d.hunt, {"looking_for": "x", "queries": ["racket"], "count": 1})
    check("Delivered 1" in said and env.replies == 2, "a look nobody could take is taken again")


async def main():
    for case in (case_reply_survives, case_stop, case_failure, case_hunt_beside, case_waits_for_the_brain):
        try:
            await case()
        except Exception as e:                           # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(False, f"{case.__name__} stopped: {e.__class__.__name__}")


asyncio.run(main())
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
