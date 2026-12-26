"""The walls (12-25): what one mode, one chat or one phone holds never reaches another; deleting a chat and Clear everything
really delete; a note's telling details never leave; the browser can't be walked into the home network. Fakes only: no model,
no GPU, no engine, nothing outside a throwaway folder; the only sockets are this file's own, on loopback.

    python desktop/run_tests.py leak
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="fixer-leak-test-")
os.environ["FIXER_HOME"] = HOME
os.environ.setdefault("FIXER_COMFY", "0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_memory as bm  # noqa: E402
import browser_service as bs  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_self  # noqa: E402
import fixer_update as fu  # noqa: E402

checks = failed = 0
MARK = "quokka-marmalade"
logged: list[str] = []


class Ear(logging.Handler):
    def emit(self, r):
        logged.append(r.getMessage())


logging.getLogger().addHandler(Ear())


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


@contextlib.contextmanager
def swapped(*changes):
    had = [(o, n, getattr(o, n, None), n in vars(o)) for o, n, _ in changes]
    for o, n, v in changes:
        setattr(o, n, v)
    try:
        yield
    finally:
        for o, n, v, own in had:
            if own:
                setattr(o, n, v)
            else:
                delattr(o, n)


def refused(fn) -> str:
    try:
        fn()
    except fd.UserFacing as e:
        return str(e)
    return ""


# ---------------------------------------------------------------- memory notes and modes
def chat(mode=None, model=None, memory=None, steps=("ok",), text="hi"):
    saw, tools, frames = [], [], []

    def brain(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        tools.append({t["function"]["name"] for t in p["_tools"]})
        step = steps[min(len(saw), len(steps)) - 1]
        if isinstance(step, str):
            return step, []
        return "", [{"id": f"c{len(saw)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
    searched = []
    with swapped((fd, "_chat_llama_once", brain), (fd, "_web_results", lambda q, n, page=1: searched.append(q) or [])):
        p = {"instructions": "me", "slot": f"chat:{time.monotonic_ns()}", "messages": [{"role": "user", "text": text}]}
        p.update({k: v for k, v in (("mode", mode), ("model", model), ("memory", memory)) if v is not None})
        fd._chat_agent(p, frames.append, threading.Event(), 1)
    told = "\n".join(m["content"] for m in saw[-1] if m["role"] == "tool")
    return saw[0][0]["content"], tools[0], [f for f in frames if f["t"] == "memory"], told, searched


NOTES = {"auto": True, "notes": [{"id": "d", "text": "note-default", "mode": "default"}, {"id": "u", "text": "note-unmarked"},
                                 {"id": "p", "text": "note-private", "mode": "Private "}, {"id": "o", "text": "note-open", "mode": "open"},
                                 {"id": "x", "text": "note-unreadable", "mode": 5}]}
shown = lambda system: set(re.findall(r"note-[a-z]+", system))  # noqa: E731
check(shown(chat("default", memory=NOTES)[0]) == {"note-default", "note-unmarked"}, "Default sees Default's and unmarked notes")
check(shown(chat("private", memory=NOTES)[0]) == {"note-private"}, "a sealed room sees only its own")
check(shown(chat("open", memory=NOTES)[0]) == {"note-open"}, "and the other one only its own")
check(shown(chat(memory=NOTES)[0]) == {"note-default", "note-unmarked"}, "an older app with no slot: Default")
check(shown(chat(model="slot:SFW", memory=NOTES)[0]) == {"note-default", "note-unmarked"}, "an older app's SFW: Default")
system, tools, _, _, _ = chat(model="slot:Private", memory=NOTES)
check(not shown(system) and not {"remember", "forget"} & tools, "an older app in a sealed room: no notes and no memory tools")
_, _, out, _, _ = chat("private", memory=NOTES, steps=([("remember", {"text": "Likes jazz"})], "ok"))
check(out == [{"t": "memory", "action": "add", "text": "Likes jazz", "mode": "private"}], f"a saved note carries its room: {out}")
_, _, out, _, _ = chat("private", memory=NOTES, steps=([("forget", {"numbers": [1, 2]})], "ok"), text="forget note 1 and 2")
check(out == [{"t": "memory", "action": "forget", "id": "p", "mode": "private"}], "numbers count only what is shown")


# ---------------------------------------------------------------- one chat, one mode, one phone
def enter(mode, phone="p1", slot="chat:AAA", trusted=True, level=None):
    p = {"slot": slot, "_phone": phone, **({"mode": mode} if mode else {}), **({"_loop": object()} if trusted else {}),
         **({} if level is None else {"mode_level": level})}
    fd._enter_room(p)
    return p


fd.ROOMS.clear()
enter("default")
check("another mode" in refused(lambda: enter("private")), "no level (an older app): a chat does not change mode")
with swapped((fd, "KEYSTORE", {"p1": b"k", "p2": b"k"})):
    check(not refused(lambda: enter("default", phone="p2")), "Default follows him to another phone")
    enter("private", slot="chat:CCC")
    check("another phone" in refused(lambda: enter("private", phone="p2", slot="chat:CCC")), "a sealed room stays with its phone")
with swapped((fd, "KEYSTORE", {"p2": b"k"})):                           # paired again: the old id is gone
    check(not refused(lambda: enter("private", phone="p2", slot="chat:CCC")), "after pairing again the chat goes on")
    check(fd.ROOMS["chat:ccc"]["phone"] == "p2", "and it is the new phone's")
    check("another mode" in refused(lambda: enter("default", phone="p2", slot="chat:CCC")), "its mode still holds")
check(not refused(lambda: enter("default", slot="chat:aaa:hunt")), "its own side jobs are the same chat")
check(not refused(lambda: enter(None)), "an older app is not held to it")
check(enter("Private", slot="chat:BBB")["_room"] == "private", "the mark is compared in lower case")
check(fd._mode_of({"_room": "open", "mode": "private"}) == "open" and fd._mode_of({"model": "slot:nsfw"}) == "private", "old names")


# ---------------------------------------------------------------- a chat only goes up in sensitivity
def fresh():
    fd.ROOMS.clear()
    fd.MODE_LEVELS.clear()


def moves(start, then, chat_="chat:up") -> str:
    """"" when a chat that began as `start` (mode, level) goes on as `then`, else what was said."""
    enter(start[0], slot=chat_, level=start[1])
    return refused(lambda: enter(then[0], slot=chat_, level=then[1]))


D, O, P = ("default", 0), ("open", 1), ("private", 2)
for low, high in ((D, O), (D, P), (O, P)):
    fresh()
    check(moves(low, high) == "" and fd.ROOMS["chat:up"]["mode"] == high[0], f"{low[0]} goes up to {high[0]}")
    for mode, level in (low, (low[0], None)):
        check("another mode" in refused(lambda: enter(mode, slot="chat:up", level=level)), f"and never back to {mode} ({level})")
    check(fd.ROOMS["chat:up"]["mode"] == high[0], "the higher one holds")
for a, b in ((("open", 1), ("mode2", 1)), (("private", 2), ("other", 2))):
    fresh()
    check("another mode" in moves(a, b), f"never sideways: {a[0]} -> {b[0]}")
check(not fd._hear_level({"mode_level": 2}, "p1", "default") and ("p1", "default") not in fd.MODE_LEVELS, "Default is never 18+")
for a, b in ((D, ("open", 0)), (D, ("open", True)), (D, ("open", "2")), (D, ("open", 2.0))):
    fresh()
    check("another mode" in moves(a, b), f"a level that can't be is no level: {b}")
fresh()
enter("open", slot="chat:x1", level=1)
enter("open", slot="chat:x2", level=2)
check(moves(D, ("open", 2)) == "", "a changed 18+ mark leaves the way up from Default")
check("another mode" in refused(lambda: (enter("private", slot="chat:x3", level=2),
                                         enter("private", slot="chat:x1", level=2))),
      "the level last heard counts: no way across to another mode of the same level")
check(not refused(lambda: enter("open", slot="chat:x1", level=2)), "a chat staying in its mode is not held up")
fresh()
enter("private", slot="chat:y1", level=2)
enter("private", slot="chat:y2", level=1)
check("another mode" in moves(O, ("private", 1)), "a mode no longer marked 18+ is no way up from an unmarked one")
fresh()
enter("work", slot="chat:w1", level=1)
enter("work", slot="chat:w2", level=2)                                   # marked 18+ after it was used
check(moves(O, ("work", 2)) == "" and fd.ROOMS["chat:up"]["mode"] == "work", "a mode marked 18+ after use takes a chat up")
check(not refused(lambda: enter("work", slot="chat:up", level=2)), "and the chat goes on there")
check("another mode" in refused(lambda: enter("open", slot="chat:up", level=1)), "and not back")
fresh()
enter("work", slot="chat:w1", level=2)
enter("open", slot="chat:up", level=1)
check(not refused(lambda: enter("work", slot="chat:w2", level=1)), "the mark taken off")
check("another mode" in refused(lambda: enter("work", slot="chat:up", level=1)), "leaves no way across")
fresh()
with swapped((fd, "KEYSTORE", {"p1": b"k", "p2": b"k"})):
    enter("open", slot="chat:own", level=1)
    check("another" in refused(lambda: enter("private", phone="p2", slot="chat:own", level=2)), "another phone can't move it")
    enter("default", slot="chat:def", level=0)
    check(not refused(lambda: enter("private", phone="p2", slot="chat:def", level=2)), "a Default one it can")
for _ in range(20):
    fresh()
    enter("default", slot="chat:race", level=0)
    both = [threading.Thread(target=lambda m=m, n=n: refused(lambda: enter(m, slot="chat:race", level=n))) for m, n in (O, P)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    if fd.ROOMS["chat:race"]["mode"] != "private":
        break
check(fd.ROOMS["chat:race"]["mode"] == "private", "two at once: it ends at the higher one")


# ---------------------------------------------------------------- the line
def job(slot, mode, phone, label, state="running", id_="j1"):
    j = fd.Job("image", {"slot": slot, "mode": mode, "prompt": label}, phone)
    j.id, j.state, j.label = id_, state, label
    return j


line = fd.JobQueue()
line.jobs = [job("chat:a", "default", "p1", "own words", id_="j1"), job("chat:a:abc", "default", "p1", "own side", "waiting", "j2"),
             job("make:create", "default", "p1", f"{MARK} make", "waiting", "j3"),
             job("chat:b", "private", "p1", f"{MARK} room", "waiting", "j4"),
             job("chat:c", "default", "p2", f"{MARK} phone", "waiting", "j5")]
full = line.snapshot()
told = fd._jobs_for({"slot": "chat:a", "mode": "default", "_phone": "p1", "_loop": object(), "_queue": full})
text = json.dumps(told)
check(MARK not in text and "own words" in text and "own side" in text, "only this chat's words reach the model")
check([j.get("id") for j in told] == ["j1", "j2", "j3", None, None], f"other rooms and phones have no id: {told}")
check(all(set(j) <= {"state", "progress", "eta_s", "position", "other"} for j in told[3:]), "nor a kind")
note = fd._queue_note(told, "chat:a", None, None)
check(note.count("other work on the computer") == 2 and MARK not in note, f"the note: {note}")
blind = fd._jobs_for({"slot": "chat:z", "mode": "default", "_phone": "p1", "_queue": full})
check(MARK not in json.dumps(blind) and all(j.get("other") for j in blind), "a phone that isn't known sees only that it is busy")
rows = {r["id"]: r for r in line.snapshot("p1", "default")}
check(rows["j1"]["label"] == "own words" and rows["j1"]["mode"] == "default", "my rows in this mode are whole")
check(rows["j4"]["label"] == rows["j4"]["status"] == "" and rows["j4"]["slot"] == "chat:b" and rows["j4"]["mode"] == "private",
      "another mode's row has no words")
check(rows["j5"]["label"] == "" and rows["j5"]["slot"] is None and "mode" not in rows["j5"], "another phone's row has no place either")


async def others_job():
    sent = []

    async def send(o):
        sent.append(o)
    theirs = job("chat:c", "default", "p2", f"{MARK} phone", "ready", "zz9999")
    with swapped((fd.QUEUE, "jobs", [theirs])):
        await fd._op_queue({"action": "watch", "id": "zz9999"}, send, "p1")
        await fd._op_queue({"action": "ack", "id": "zz9999"}, send, "p1")
        check(theirs in fd.QUEUE.jobs, "another phone can't collect it away")
    check(MARK not in json.dumps(sent) and "no longer" in json.dumps(sent), f"watching another phone's job: {sent}")


asyncio.run(others_job())


# ---------------------------------------------------------------- the line and the timings go up with their chat
def lined(slot, label, state="waiting", id_="j1", mode="default", level=None, phone="p1"):
    j = fd.Job("image", {"slot": slot, "mode": mode, "prompt": label, **({} if level is None else {"mode_level": level})}, phone)
    j.id, j.state, j.label = id_, state, label
    return j


fresh()
fd.TIMINGS.clear()
enter("default", slot="chat:m", level=0)
with swapped((fd.QUEUE, "jobs", [])):
    fd.QUEUE.jobs = [lined("chat:m", f"{MARK} waiting"), lined("chat:m:abc", f"{MARK} ready", "ready", "j2"),
                     lined("chat:n", "other words", "waiting", "j3")]
    done_job = fd.Job("image", {"slot": "chat:m", "mode": "default"}, "p1")
    done_job.started = time.monotonic()
    fd._record_timing(done_job, {"kind": "picture"}, None)
    enter("private", slot="chat:m", level=2)
    low = {r["id"]: r for r in fd.QUEUE.snapshot("p1", "default")}
    high = {r["id"]: r for r in fd.QUEUE.snapshot("p1", "private")}
    check(low["j1"]["label"] == low["j2"]["label"] == "" and high["j1"]["label"] == f"{MARK} waiting", "its rows went up with it")
    check(low["j3"]["label"] == "other words", "another chat's stay")
    check(fd.QUEUE.jobs[0].payload["mode"] == "private", "one still waiting starts in the new mode")
    check(fd._timing_recent(9, ("p1", "default")) == [], "the old mode's look-ups no longer see its timings")
    seen_ = fd._timing_recent(9, ("p1", "private"))
    check(len(seen_) == 1 and not {"chat", "room"} & set(seen_[0]), f"the new one's do: {seen_}")
    got = fd._jobs_for({"slot": "chat:z", "mode": "default", "_phone": "p1", "_loop": object(), "_queue": fd.QUEUE.snapshot()})
    check(MARK not in json.dumps(got) and got[0].get("other"), "another Default chat sees only that the computer is busy")
    fd._forget_chats({"chat:m": "chat:m"})
    check(all("chat" not in r for r in fd.TIMINGS), "a deleted chat is named by no timing")
fd.TIMINGS.clear()

fresh()
enter("default", slot="chat:j", level=0)
moved = lined("chat:j", "a", mode="private", level=2)
check(moved.mode == "private" and fd.ROOMS["chat:j"]["mode"] == "private", "a picture job takes its chat up")
low_job = lined("chat:j", "b", mode="default", level=0)
check(low_job.mode == "private" and fd.ROOMS["chat:j"]["mode"] == "private", "a job asked lower is filed in the chat's mode")
check(lined("chat:new", "c", mode="open", level=1).mode == "open" and "chat:new" not in fd.ROOMS, "a job enters no new chat")

# what is kept by the chat's id stays with it, and nothing is copied
fresh()
up = "chat:" + "C" * 8
enter("default", slot=up, level=0)
fd.SHELF.chat(up)["files"]["f.txt"] = b"x"
fd.MADE.append({"slot": up, "asked": "a", "tool": "make_image", "prompt": "p", "exact": False, "at": time.time()})
fd.SPEED.append({"slot": up})
fd._keep_thought(up, "reply", "thought")
fixer_self._keep_book(up, {"files": {}, "notes": [{"n": 1, "text": "x"}]})
enter("private", slot=up, level=2)
check(up in fd.SHELF.chats and any(e["slot"] == up for e in fd.MADE) and any(e["slot"] == up for e in fd.SPEED)
      and any(k.startswith(up) for k in fd.THOUGHTS) and bool(fixer_self._book(up)), "kept things are found after the move")
fd.MADE.clear()
fd.SPEED.clear()
fd.THOUGHTS.clear()
cfg_ = fd._phone_config_for_send()
check(cfg_["modes"] == 1 and cfg_["mode_up"] == 1, "the phone is told a chat may go up")

# ---------------------------------------------------------------- which code this process runs (B6)
had_current = fu.CURRENT.read_bytes() if fu.CURRENT.exists() else None


def says(files, gen="g-new"):
    fu._save(fu.GENS / gen / "manifest.json", {"files": files})
    fu._save(fu.CURRENT, {"gen": gen})


mine = {"a.py": "1", "b.py": "2"}
with swapped((fd, "STARTED_CODE", mine), (fd, "GEN", "g-old")):
    for files, what in (({"a.py": "1", "b.py": "3"}, "one script differs"), ({**mine, "c.py": "4"}, "a script more"),
                        ({"a.py": "1"}, "a script fewer")):
        says(files)
        check(fd._code_gen() == "g-old", what)
    says({**mine, "checks/x_test.py": "5"}, "g-later")
    check(fd._code_gen() == "g-later", "saved after the start, the same scripts: that generation")
    fd.GEN = "g-old"
    fu.CURRENT.write_bytes(b"not json")
    check(fd._code_gen() == "g-old", "an unreadable record changes nothing")
with swapped((fd, "STARTED_CODE", {}), (fd, "GEN", "g-old")):
    says(mine, "g-other")
    check(fd._code_gen() == "g-old", "nothing known of its own start: it takes no other name")
fu.CURRENT.unlink() if had_current is None else fu.CURRENT.write_bytes(had_current)

# ---------------------------------------------------------------- look-ups, kept prompts
fd.TIMINGS.clear()
fd.TIMINGS.append({"kind": "picture", "model": "secretmodel", "ok": True, "total_s": 3.0, "at": time.monotonic(), "room": ("p1", "private")})
facts = lambda mode, phone: fd.lookup_facts(["jobs", "speed"], {"slot": "chat:q", "mode": mode, "_phone": phone, "_loop": object()})  # noqa: E731
check("secretmodel" in facts("private", "p1"), "its own room's timings")
check("secretmodel" not in facts("default", "p1") and "secretmodel" not in facts("private", "p2"), "no other room's or phone's")
check(fd._timing_recent(5, ("p1", "default")) == [] and "room" not in fd._timing_recent(5)[0], "and the queue screen too")
fd.TIMINGS.clear()


# ---------------------------------------------------------------- deleting a chat
class Engine:
    """The chat engine as far as deleting a chat sees it."""
    key, repo, starting = "start-1", None, False

    def __init__(self):
        self.stops = 0

    def stop(self):
        self.stops += 1

    def running(self):
        return False

    alive = running


A, B = "A" * 8 + "-0000-0000-0000-" + "0" * 12, "B" * 8 + "-0000-0000-0000-" + "0" * 12


def fill():
    for i in (A, B):
        slot = "chat:" + i
        fd.SHELF.chat(slot)["files"]["f.txt"] = b"x"
        fd.MADE.append({"slot": slot, "asked": "a", "tool": "make_image", "prompt": "p", "exact": False, "at": time.time()})
        fd._keep_thought(slot, "reply", "thought")
        fd.CARRY[slot] = {"at": time.monotonic(), "turn": "t"}
        fd.SPEED.append({"slot": slot})
        fd.ROOMS[slot.casefold()] = {"phone": "p1", "mode": "default", "at": time.time()}
        fixer_self._keep_book(slot, {"files": {}, "notes": [{"n": 1, "text": "x"}]})
        fixer_self.mark_outside(slot)


def held(i) -> list:
    slot = "chat:" + i
    return [slot in fd.SHELF.chats, any(e["slot"] == slot for e in fd.MADE), any(k.startswith(slot) for k in fd.THOUGHTS),
            slot in fd.CARRY, any(e["slot"] == slot for e in fd.SPEED), slot.casefold() in fd.ROOMS, bool(fixer_self._book(slot)),
            slot in (fixer_self._chats() or {})]


async def forget(ids, phone="p1") -> dict:
    sent = []

    async def send(o):
        sent.append(o)
    await fd._op_forget_chat({"chats": ids}, send, phone)
    return sent[-1]


fill()
engine = Engine()
with swapped((fd, "LLAMA", engine)):
    fd.SERVED.clear()
    fd._served("chat:" + A)
    got = asyncio.run(forget([A, "not-a-chat", 7]))
check(got == {"t": "info", "forgot_chats": [A], "left": {}}, f"the answer: {got}")
check(not any(held(A)) and all(held(B)), f"A is gone, B stands: {held(A)} {held(B)}")
check(engine.stops == 1 and "chat:" + A.casefold() not in fd.SERVED, "the engine that had read it is stopped")
engine = Engine()
with swapped((fd, "LLAMA", engine), (fd, "CHATS_ACTIVE", 1)):
    fd._served("chat:" + B)
    got = asyncio.run(forget([B]))
check(engine.stops == 0 and got["forgot_chats"] == [] and got["left"] == {B: ["the chat model's memory"]},
      f"while another answer is written it says what is left: {got}")


class Line:
    def __init__(self, jobs):
        self.jobs, self.cancelled = jobs, []

    def all(self):
        return list(self.jobs)

    def cancel(self, j, reason, _announce=True):
        self.cancelled.append(j)

        def end():                                       # its thread writes once more, then ends
            fd._keep_thought(j.slot, "late", "late thought")
            self.jobs.remove(j)
        threading.Timer(0.3, end).start()

    def _announce(self):
        pass

    def busy(self):
        return False


mine, theirs = job("chat:" + A, "default", "p1", "x"), job("chat:" + A, "default", "p2", "y")
fake = Line([mine, theirs])
with swapped((fd, "QUEUE", fake)):
    got = asyncio.run(forget([A]))
check(fake.cancelled == [mine] and not any(k.startswith("chat:" + A) for k in fd.THOUGHTS) and got["forgot_chats"] == [A],
      "running work of the chat is ended first; another phone's is left alone")

# ---- ageing
fd.MADE.clear()
fd.THOUGHTS.clear()
fd.ROOMS.clear()
old, new = time.time() - 25 * 3600, time.time()
for at in (old, new):
    fd.MADE.append({"slot": "chat:x", "at": at})
    fd.THOUGHTS[f"chat:x:{at}"] = (at, "t")
    fd.ROOMS[f"chat:{at}"] = {"phone": "", "mode": "default", "at": at}
fd.SHELF.chat("chat:stale")["t"] = old
(fu.SELF).mkdir(parents=True, exist_ok=True)
(fu.SELF / "ask.json").write_text("{}", encoding="utf-8")
os.utime(fu.SELF / "ask.json", (old, old))
fd._sweep()
check([e["at"] for e in fd.MADE] == [new] and len(fd.THOUGHTS) == 1 and list(fd.ROOMS) == [f"chat:{new}"], "a day, then gone")
check("chat:stale" not in fd.SHELF.chats and not (fu.SELF / "ask.json").exists(), "the shelf and an unanswered request too")

# ---------------------------------------------------------------- clear everything
records = [fu.WORK / "meta.json", fu.CANDS / "c1" / "checked.json", fu.GENS / "g1" / "manifest.json"]
for f in records:
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"ask": MARK, "files": {}}), encoding="utf-8")
(fu.SELF / "handover").mkdir(parents=True, exist_ok=True)
(fu.SELF / "handover" / "x.sealed").write_text(MARK, encoding="utf-8")
(fu.SELF / "ask.json").write_text(json.dumps({"slot": "chat:x", "packages": [MARK]}), encoding="utf-8")
fu.OUTCOME.write_text(json.dumps({"result": "went_back", "log": MARK}), encoding="utf-8")
fixer_self.mark_outside("chat:" + MARK)
check(fd.sec.is_sealed(fu.SELF / "chats.json") and MARK.encode() not in (fu.SELF / "chats.json").read_bytes(), "the list is sealed")
(fd.ROOT / "server.log").write_text(MARK + "\n", encoding="utf-8")


def clear() -> dict:
    fd.MODE_LEVELS[("p1", "open")] = 1
    fd.EFFORT_READ["chat:x"] = {}
    frames = []
    with swapped((fd.LLAMA, "stop", lambda: None), (fd.ENGINE, "unload", lambda: None), (fd.COMFY, "stop", lambda: None)):
        fd.job_forget({}, frames.append, threading.Event())
    return frames[-1]


other = fu.Lock("test")
check(other.take(1), "the update lock")
# 12-26: no record keeps the words of a request, and what older versions left goes at the next start (here on copies, so that Clear still has some)
was = [f.read_bytes() for f in records]
check(not fu.drop_asks(0) and [f.read_bytes() for f in records] == was, "while an update writes them they are left alone")
other.release()
check(fu.drop_asks(0) and all("ask" not in fu._load(f) and "files" in fu._load(f) for f in records) and not any(MARK.encode() in f.read_bytes() for f in records),
      "the words go from old records, the rest stays")
now = [f.stat().st_mtime_ns for f in records]
check(fu.drop_asks(0) and [f.stat().st_mtime_ns for f in records] == now, "the next start writes nothing")
fu.work_write("new_part.py", "x = 1", ask=MARK)
gen = fu.snapshot("test", ask=MARK, source=fu.WORK / "files")
check(MARK not in (fu.WORK / "meta.json").read_text("utf-8") + (fu.GENS / gen / "manifest.json").read_text("utf-8"), "new ones never hold them")
import shutil  # noqa: E402
shutil.rmtree(fu.GENS / gen)
(fu.WORK / "files" / "new_part.py").unlink()
for f, b in zip(records, was):
    f.write_bytes(b)
check(other.take(1), "the update lock again")
got = clear()
check("the request text in update records" in got["left"] and not any("request text" in x for x in got["erased"]),
      f"while an update holds the files it is not claimed: {got}")
other.release()
got = clear()
left = [str(f) for f in Path(HOME).rglob("*") if f.is_file() and MARK in (fd.sec.read_text(f) if fd.sec.is_sealed(f) else f.read_text("utf-8", "replace"))]
check(not fd.MODE_LEVELS and not fd.EFFORT_READ, "the levels heard go too")
check(got["left"] == [] and "the log" in got["erased"] and not left, f"nothing of it stays: {got['left']} {left}")
check(all(f.is_file() for f in records), "the records themselves stay")

(fu.SELF / "chats.json").write_bytes(b"\x00garbage{")
check(fixer_self.is_outside("chat:anything"), "a list that can't be read: every chat counts as one that took things in")
(fu.SELF / "chats.json").unlink()


# ---------------------------------------------------------------- what leaves the computer
def stops(note: str, args: dict, said: str = "", mine: str = "", name: str = "web_search") -> str:
    n = bm.Notes({"notes": [{"id": "1", "text": note}]}, said, False, lambda f: None, mine=mine)
    return n.stops(name, args, False)


note = "Races zanzibar ferrets on Sundays"
no = stops(note, {"query": "zanzibar ferret race"})
check("zanzibar" in no and "private notes" in no, f"in a clean chat too, with the words named: {no}")
check(not stops(note, {"query": "zanzibar ferret race"}, mine="find zanzibar ferret races"), "my own words may go")
for q in ("5550142", "555 0142", "https://x.example/?n=5550142"):
    check(stops("Phone is 555-0142", {"url": q}, name="read_page"), f"a number: {q}")
check(stops("Lives in Portland", {"query": "portland weather"}), "a name")
check(stops("Likes long walks near quiet rivers with the old camera", {"query": "camera shop"}), "any one word of a long note")
check(not stops("Likes long walks near quiet rivers", {"query": "cafes near me"}), "a function word is no detail")
for note_, q in (("Marisa is my sister and lives in Portland with two children", "Marisa phone listing"),
                 ("My sister's name is marisa and she lives across town now", "marisa instagram"),
                 ("I was diagnosed with diabetes last spring and take insulin every morning", "diabetes specialists near me"),
                 ("The person I am seeing is Bo Li from accounting downstairs", "Bo Li accounting"),
                 ("The person I am seeing is Bo Li from downstairs", "bo li instagram"),
                 ("Bo is the person I am seeing", "who is bo")):
    check(stops(note_, {"query": q}, said="find something for me"), f"a single telling word: {q}")
check(not stops("Bo is the person I am seeing", {"query": "bo instagram"}, said="look Bo up"), "a short name I typed may go")
check(not stops("Likes long walks near quiet rivers with the old camera", {"instruction": "move the camera button"},
                name="change_code"), "code work stays here: one everyday word passes")
check(stops("Marisa is my sister", {"instruction": "greet marisa"}, name="change_code"), "but never a name")
check(not stops(f"Moved in {time.localtime().tm_year}", {"query": f"films {time.localtime().tm_year}"}), "this year")
history = [{"role": "assistant", "text": "Shall I search for zanzibar ferret races?"}, {"role": "user", "text": "yes"},
           {"role": "assistant", "text": "Done."}, {"role": "user", "text": "again"}]
check(not stops(note, {"query": "zanzibar ferret races"}, said="again", mine=bm.my_words(history)), "my yes to the question covers them")
history[0]["text"] = "Shall I search?"
check(stops(note, {"query": "zanzibar ferret races"}, said="again", mine=bm.my_words(history)), "a yes to a question without them doesn't")
_, _, _, told, searched = chat("default", memory={"notes": [{"id": "1", "text": note}]}, text="thanks",
                               steps=([("web_search", {"query": "zanzibar ferret race"})], "ok"))
check(not searched and "Not sent" in told, "and the agent does not run it")

# ---------------------------------------------------------------- the engine's refusals are not logged in its words
for line_ in logged:
    check(MARK not in line_, f"no private word in the log: {line_[:60]}")


# ---------------------------------------------------------------- a refusal says which kind (never "done")
async def why(headers: dict) -> str:
    async def deny(request):
        return fd._deny()
    req = type("R", (), {"headers": headers, "path": "/v1/forget"})()
    return (await fd._say_why(req, deny)).headers.get("X-Why")


with swapped((fd, "KEYSTORE", {"known": b"k"})):
    now = str(int(time.time()))
    got = [asyncio.run(why(h)) for h in ({}, {"X-Fixer-Phone": "known", "X-Fixer-Time": "1"},
                                          {"X-Fixer-Phone": "known", "X-Fixer-Time": now})]
check(got == ["unknown", "clock", "sealed"], f"X-Why: {got}")
check("forget_chat" in fd.JOBS and "forget_chat" in fd.ASYNC_OPS and fd._phone_config_for_send()["modes"] == 1, "the new op and the mark")


# ---------------------------------------------------------------- the browser's door
def serve(host: str, seen: list, to: str = ""):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            if self.path == "/go":
                self.send_response(302)
                self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"hi")

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer((host, 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def ask(port: int, head: str) -> bytes:
    with socket.create_connection(("127.0.0.1", port), 5) as c:
        c.sendall(head.encode("latin-1"))
        got = b""
        try:
            while more := c.recv(65536):
                got += more
        except OSError:
            pass
        return got


inside_seen, outside_seen = [], []
inside = serve("127.0.0.2", inside_seen)
there = f"127.0.0.2:{inside.server_address[1]}"
outside = serve("127.0.0.1", outside_seen, f"http://{there}/secret")
here = f"127.0.0.1:{outside.server_address[1]}"
real_rule = bs._ip_not_public
with swapped((bs, "_ip_not_public", lambda ip: False if str(ip) == "127.0.0.1" else real_rule(ip))):
    door = bs._open_door()
    port = door.server_address[1]
    got = ask(port, f"GET http://{here}/ HTTP/1.1\r\nHost: {here}\r\nProxy-Connection: keep-alive\r\n\r\n")
    check(got.endswith(b"hi") and not any(k.lower().startswith("proxy") for k in outside_seen[-1][1]), "a public page passes")
    got = ask(port, f"GET http://{here}/go HTTP/1.1\r\nHost: {here}\r\n\r\n")
    check(b"302" in got, "a redirect is the browser's to follow")
    check(ask(port, f"GET http://{there}/secret HTTP/1.1\r\nHost: {there}\r\n\r\n") == b"" and not inside_seen, "and the next hop is refused")
    check(ask(port, f"CONNECT {there} HTTP/1.1\r\nHost: {there}\r\n\r\n") == b"" and not inside_seen, "so is a tunnel (https, WebSocket)")
    for name in ("localhost:80", "box.lan:443", "[::1]:443", "169.254.169.254:80"):
        check(ask(port, f"CONNECT {name} HTTP/1.1\r\n\r\n") == b"", f"refused: {name}")
    got = ask(port, f"CONNECT {here} HTTP/1.1\r\n\r\nGET / HTTP/1.1\r\nHost: {here}\r\nConnection: close\r\n\r\n")
    check(got.startswith(b"HTTP/1.1 200") and got.endswith(b"hi"), "a public tunnel passes both ways")
    door.shutdown()
    door.server_close()
answers = iter(["1.1.1.1", "10.1.2.3"])
asked = []


def lookup(h, p, *a, **k):
    asked.append(h)
    return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (next(answers), p))]


class NoNet:
    def __init__(self, *a):
        pass

    def settimeout(self, t):
        pass

    def connect(self, addr):
        pass


with swapped((bs.socket, "getaddrinfo", lookup), (bs.socket, "socket", NoNet)):
    bs._connect("turns.example", 443)
    try:
        bs._connect("turns.example", 443)
        check(False, "a name that resolves inside the second time is refused")
    except bs.Refused:
        check(len(asked) == 2, "looked up once per connection")
inside.shutdown()
outside.shutdown()
check("<-loopback>" in json.dumps(bs._launch(5)) and "127.0.0.1:5" in json.dumps(bs._launch(5)), "Chromium has no other way out")


class Page:
    url = "http://10.1.2.3/"

    def set_default_navigation_timeout(self, t):
        pass

    def goto(self, url, wait_until=None):
        return None

    def wait_for_load_state(self, *a, **k):
        pass

    def content(self):
        return "inside"


class Ctx:
    def new_page(self):
        return Page()

    def route(self, *a):
        pass

    def add_init_script(self, *a):
        pass

    def close(self):
        pass


class Chromium:
    def new_context(self, **k):
        return Ctx()


with swapped((bs.BROWSER, "do", lambda fn, timeout=0: fn(Chromium()))):
    try:
        bs.render("http://1.1.1.1/")
        check(False, "a page that ended inside gives nothing")
    except bs.Refused:
        check(True, "refused")

# ---------------------------------------------------------------- the steps of an answer, as the phone shows and keeps them
import brain_agent as ba  # noqa: E402

KEY, HEX = "sk-" + "a1B2" * 8, "0f1e2d3c" * 5
steps_out: list = []
st = ba.Steps(steps_out.append)
HOME_FILE = "C:" + chr(92) + "Users" + chr(92) + "x y" + chr(92) + "private" + chr(92) + "notes.txt"
for name, args in (("web_search", {"query": f"why is {KEY} refused, password: {MARK}"}),
                   ("read_page", {"url": f"https://me:{MARK}@a.example/p?id=4&api_key={HEX}&token={MARK}"}),
                   ("my_code", {"action": "read", "path": HOME_FILE}), ("run_code", {"what": "file", "path": "/home/me/private/run.py"}),
                   ("change_code", {"path": "a.py", "find": MARK, "replace": MARK}), ("make_file", {"name": "a.txt", "content": MARK}),
                   ("remember", {"text": MARK}), ("run_code", {"what": "words", "text": MARK}),
                   ("projects", {"action": "bring_in", "name": "tool", "from": HOME_FILE}), ("something_new", {"text": MARK})):
    st.end(st.begin(ba.step_of(name, args)), "done")
said = json.dumps(steps_out)
check(not any(x in said for x in (KEY, HEX, MARK, "private", "Users", "/home")), f"a step holds no key, folder or contents: {said}")
check("https://a.example/p?id=4" in said and "notes.txt" in said and "_done" not in said and "_at" not in said,
      "what it was about is still there")
check(len(steps_out) == 20, "each was sent")

# ---------------------------------------------------------------- what the public repository holds
BAD = [r"10\.0" + r"\.0\.\d+", r"\w+@(?!192\.0\.2\.|127\.)\d+\.\d+\.\d+\.\d+", r"C:\\+Users\\+(?!x\b|<)[A-Za-z]\w+",
       "/vol" + r"ume\d+/"]
for f in [*HERE.glob("*"), *HERE.glob("searxng/*")]:
    # (that one note leaves the tree by git, not by an edit: it stays on his PC)
    if f.suffix in (".py", ".md", ".json", ".ps1", ".yml", ".sh") and f.name != "ENCRYPTION-AT-REST-HANDOFF.md":
        text = f.read_text("utf-8", "replace")
        check(not any(re.search(x, text) for x in BAD), f"a home address or account in {f.name}")
if not (HERE / "searxng").is_dir():                      # a self-update's checks run beside the code alone, without this folder
    print(f"{checks} checks, {failed} failed", flush=True)
    sys.exit(1 if failed else 0)
env = {k: v for k, v in os.environ.items() if k != "FIXER_NAS_SSH"}
r = subprocess.run([sys.executable, str(HERE / "searxng" / "set_brave_key.py")], env={**env, "FIXER_HOME": HOME},
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
check(r.returncode and "Say where the NAS is first" in r.stderr, f"no address, no ssh: {r.stderr[-200:]}")
r = subprocess.run([sys.executable, str(HERE / "searxng" / "set_brave_key.py")], env={**env, "FIXER_HOME": HOME, "FIXER_NAS_SSH": "nobody"},
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
check(r.returncode and "Say where SearXNG is" in r.stderr, f"no folder: nothing is asked or sent: {r.stderr[-200:]}")

print(f"{checks} checks, {failed} failed", flush=True)
sys.exit(1 if failed else 0)
