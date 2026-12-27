"""Checks of how an answer goes on and ends (12-26): Stop frees it whatever a tool is doing, it ends in words, long work says where
it is, and the shared locks are held for no longer than they must be. Scripted models and made-up tools; the folders are real
ones, in a throwaway place. No live Fixer, no engine, no internet.

    python desktop/run_tests.py turn_end"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import types
from pathlib import Path

LAB = os.path.realpath(tempfile.mkdtemp(prefix="fixer-turn-test-"))
os.environ.update(FIXER_HOME=os.path.join(LAB, "install"), FIXER_COMFY="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import fixer_box as box  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_term as term  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall as wall  # noqa: E402
import fixer_work as fw  # noqa: E402

ROOT = Path(os.environ["FIXER_HOME"])
checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", str(what)[:1500])


class swapped:
    """Attributes set for the length of a block: (object, name, value), ..."""

    def __init__(self, *what):
        self.what = what

    def __enter__(self):
        self.old = [(o, n, getattr(o, n)) for o, n, _ in self.what]
        for o, n, v in self.what:
            setattr(o, n, v)

    def __exit__(self, *_):
        for o, n, v in reversed(self.old):
            setattr(o, n, v)


class Record:
    def __init__(self):
        self.rows, self.said = [], []

    def kept(self, tool, args, result, outside):
        self.rows.append(tool)
        self.said.append(result)


class Tools:
    """Stands for fixer_hands.Hands: `does(name, args, self)` is what a call does."""
    names = frozenset({"terminal", "settings"})

    def __init__(self, does, cancel):
        self.does, self.cancel, self.frames, self.began = does, cancel, [], []
        self.emit = self.frames.append

    def call(self, name, args, read_outside=False, links=None):
        self.began.append(name)
        return self.does(name, args, self), False

    def late(self, done):
        return [], ""


class Job:
    """Stands for fixer_self.Turn: a part ends when its room is used up, and there is always another."""
    job_on, now = False, {}

    def __init__(self, parts=99):
        self.notes, self.parts = [], parts

    left = lambda self: 0  # noqa: E731
    in_time = lambda self: True  # noqa: E731
    progress = lambda self, args: "Looking at my own code"  # noqa: E731
    wrap = lambda self: "(Added automatically: keep notes now.)"  # noqa: E731

    def go_on(self):
        self.parts -= 1
        return self.parts >= 0

    def own(self, args):
        self.notes.append(args)
        return "Kept as note 1."


def spec(name):
    return ba._fn(name, "x", {"command": ba._s("x")})


def go(script, does=lambda n, a, h: "Exit code 0 after 0.1 s.", cancel=None, tools=("terminal", "settings"), **more):
    """One answer of a scripted model: words, a list of (tool, arguments), or (words, that list, thinking)."""
    cancel, saw, closed = cancel or threading.Event(), [], []
    hands, record, frames = Tools(does, cancel), Record(), []

    def emit(f):
        frames.append(f)
        hands.frames.append(f)

    def turn(msgs, offered, last, quiet=False):
        saw.append(json.loads(json.dumps(msgs)))
        closed.append(last)
        step = script(saw[-1], last) if callable(script) else script[min(len(saw), len(script)) - 1]
        words, calls, mind = step if isinstance(step, tuple) else (step, [], "") if isinstance(step, str) else ("", step, "")
        if words and not quiet:
            emit({"t": "text", "v": words})
        return words, [{"id": f"c{len(saw)}_{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(calls)], mind
    back = ba.run([{"role": "user", "content": "do it"}], [spec(n) for n in tools], turn, None, None, None, emit, cancel,
                  hands=hands, record=record, steps=ba.Steps(emit), **more)
    return types.SimpleNamespace(back=back, saw=saw, closed=closed, frames=hands.frames, record=record.rows, kept=record.said, began=hands.began, cancel=cancel,
                                 text="".join(f["v"] for f in frames if f["t"] == "text"), hands=hands,
                                 status=[f["v"] for f in hands.frames if f["t"] == "status"], steps=[f["v"] for f in hands.frames if f["t"] == "step"])


RUN = ("terminal", {"command": "npm test"})


# ---------------------------------------------------------------- Stop

def case_stop_frees_the_answer():
    cancel, let_go, inside = threading.Event(), threading.Event(), threading.Event()

    def stuck(name, args, hands):
        inside.set()
        let_go.wait(20)                                  # hears no Stop, as a wait for a lock would not
        hands.emit({"t": "status", "v": "too late"})
        return "Exit code 0 after 9.0 s."
    threading.Thread(target=lambda: (inside.wait(10), time.sleep(0.3), cancel.set()), daemon=True).start()
    t = time.monotonic()
    got = go([[RUN, RUN], "never"], stuck, cancel)
    took = time.monotonic() - t
    n = len(got.frames)
    let_go.set()
    time.sleep(0.4)
    check(took < 3 and got.back is None, f"the answer is free at once: {took:.1f} s")
    check(got.began == ["terminal"] and len(got.saw) == 1, f"what was next in line never begins: {got.began}")
    # 12-26: the call that was running is on record, so what it wrote stays unknown to later answers; nothing of what it gave
    check(got.record == ["terminal"] and got.kept == [ba.STOPPED] and not any("seconds" in s for s in got.steps),
          f"it is on record as stopped: {got.record} {got.kept} {got.steps}")
    check(len(got.frames) == n and "too late" not in got.status, "and what is left behind is not heard any more")
    check("Finished" not in got.text and "circles" not in got.text, f"no closing words after Stop: {got.text!r}")
    cancel = threading.Event()

    def ends_with_stop(name, args, hands):
        cancel.set()
        return "Stopped."
    got = go([[RUN], "never"], ends_with_stop, cancel)
    check(got.record == ["terminal"] and got.kept == [ba.STOPPED] and len(got.saw) == 1, "also one that comes back with the Stop")


def case_what_runs_is_said():
    def slow(name, args, hands):
        time.sleep(0.5)
        hands.emit({"t": "status", "v": "Running: npm test"})
        time.sleep(0.8)
        return "Exit code 0 after 1.0 s."
    with swapped((ba, "TOLD_S", 0.2), (ba, "_long", lambda s: f"{s:.1f} sec")):
        got = go([[RUN], "Done."], slow)
    check(got.status[0] == "Running a Command", f"from the first moment: {got.status}")
    check(got.status[1].startswith("Running a Command · 0.") and any(s.startswith("Running: npm test · ") for s in got.status), f"with the time: {got.status}")
    check(not any(s.count(" sec") > 1 for s in got.status), f"the time once: {got.status}")
    check((ba._long(9), ba._long(65), ba._long(120)) == ("9 sec", "1 min 5 sec", "2 min"), "as the app writes it")

    def bad(name, args, hands):
        raise KeyError("x")
    try:
        go([[RUN], "Done."], bad)
        check(False, "an error of a tool is raised where it was called")
    except KeyError:
        check(True, "")


def case_a_yes_can_be_stopped():
    cancel, let_go, inside, frames = threading.Event(), threading.Event(), threading.Event(), []
    done = []

    def approved(part, ctx, also=None):
        inside.set()
        let_go.wait(20)
        ctx.emit({"t": "text", "v": "too late"})
        done.append(part["path"])
        return "Exit code 0."
    parts = [{"do": "terminal", "path": x, "args": {"command": "npm test"}} for x in ("a", "b")]
    ask = {"id": "x", "parts": parts, "saves": [], "ok": [], "pid": ""}
    hands = fh.Hands("chat:a", "default", "", "yes", fs.Turn("chat:a", "yes", frames.append), frames.append, cancel, None)
    with swapped((term, "approved", approved)):
        threading.Thread(target=lambda: (inside.wait(10), time.sleep(0.2), cancel.set()), daemon=True).start()
        t = time.monotonic()
        got = hands.answer("yes", ask, False)
        check(time.monotonic() - t < 3 and got is True, f"his yes lets go on Stop, and no answer carries on: {got!r}")
        check(frames[0] == {"t": "status", "v": "Running a Command"}, f"it says what it does: {frames[:2]}")
        let_go.set()
        time.sleep(0.4)
        check(done == ["a"] and not any(f["t"] == "text" for f in frames), f"the next part never begins: {done} {frames}")
        hands = fh.Hands("chat:a", "default", "", "yes", fs.Turn("chat:a", "yes", frames.append), frames.append, threading.Event(), None)
        got = hands.answer("yes", ask, False)
        check(isinstance(got, fh.Note) and done == ["a", "a", "b"], f"without Stop all of it, in order: {done}")


def answered(does, parts, stop_in=None, shows=None):
    """His yes to `parts`, carried out by `does(part, ctx, also)`; Stop once `stop_in` is set. (what the answer gives, its frames, let go)."""
    cancel, frames, slot = threading.Event(), [], "chat:" + os.urandom(3).hex()
    hands = fh.Hands(slot, "default", "", "yes", fs.Turn(slot, "yes", frames.append), frames.append, cancel, None)
    hands.shows = shows
    if stop_in:
        threading.Thread(target=lambda: (stop_in.wait(10), time.sleep(0.2), cancel.set()), daemon=True).start()
    with swapped((fh, "_hand", lambda do: types.SimpleNamespace(approved=does, OUTSIDE=do in ("get", "place", "link")))):
        got = hands.answer("yes", {"id": "x", "parts": parts, "saves": [], "ok": [], "pid": ""}, False)
    return got, frames, slot


def case_stop_leaves_the_mark_and_no_open_step():
    inside, let_go, steps = threading.Event(), threading.Event(), ba.Steps(lambda f: None)
    rows: list = []
    steps.emit = rows.append

    def shows(name, args):
        step = steps.begin(ba.step_of(name, args))
        return lambda said: steps.end(step, said if ba._worked(name, args, said) else "That didn't work")

    def stuck(part, ctx, also=None):
        inside.set()
        let_go.wait(20)
        return "Fetched."
    get, sets, run = {"do": "get", "item": "a", "path": "a"}, {"do": "set", "path": "x"}, {"do": "terminal", "path": "chat", "args": {"command": "x"}}
    got, _, slot = answered(stuck, [get], inside, shows)
    check(got is True and fs.is_outside(slot), "stopped while it fetches: the chat counts as having read from outside, as what is left behind still brings it in")
    check(len(rows) == 2 and "seconds" in rows[-1]["v"] and rows[-1]["v"].get("failed") is True, f"its step is over, and claims nothing: {rows}")

    def second(part, ctx, also=None):
        return stuck(part, ctx) if part["do"] == "terminal" else "Fetched."
    inside.clear()
    check(fs.is_outside(answered(second, [get, run], inside)[2]), "so does a part that was over before the Stop")
    inside.clear()
    check(not fs.is_outside(answered(stuck, [sets], inside)[2]), "one that brings nothing in marks nothing")
    inside.clear()
    check(not fs.is_outside(answered(stuck, [run, get], inside)[2]), "nor does one that never began")
    let_go.set()


def case_stop_during_an_install():
    inside, let_go, applied, unapproved = threading.Event(), threading.Event(), [], []
    part = {"do": "self", "kind": "install", "path": "install", "digest": "d"}

    def kernel(command, limit=0):
        inside.set()
        let_go.wait(20)
        return {"ok": True, "suites": 3, "candidate": "c1"}

    def begins(command):                                 # Stop comes just as it starts
        applied.append(command)
        inside.set()
        time.sleep(0.6)
    texts = lambda frames: [f for f in frames if f["t"] == "text"]  # noqa: E731
    with swapped((fs, "_kernel", kernel), (fs, "changed", lambda *a: False), (fu, "work_approve", lambda *a, **k: None),
                 (fu, "work_unapprove", lambda: unapproved.append(1)), (fu, "spawn_kernel", applied.append)):
        over = threading.Event()

        def install(p, ctx, also=None):
            try:
                return fs.approved(p, ctx)
            finally:
                over.set()
        got, frames, _ = answered(install, [part], inside)
        check(got is True and texts(frames) == [{"t": "text", "v": "Stopped. Nothing was installed.", "closing": True}], f"it says that nothing was installed: {frames}")
        let_go.set()
        check(over.wait(10) and not applied and unapproved == [1], f"and nothing is, once the check it left behind ends: {applied}")
        got, frames, _ = answered(install, [part])
        check(applied == [["apply", "c1"]] and "Installing now" in texts(frames)[-1]["v"], f"without Stop it goes in: {frames}")
        applied.clear()
        inside.clear()
        with swapped((fs, "_kernel", lambda *a, **k: {"ok": True, "suites": 3, "candidate": "c1"}), (fu, "spawn_kernel", begins)):
            got, frames, _ = answered(install, [part], inside)
        check(applied == [["apply", "c1"]] and len(texts(frames)) == 1 and "Installing now" in texts(frames)[0]["v"] and texts(frames)[0].get("closing"),
              f"a Stop that comes too late is not told as one that worked: {frames}")


def case_an_update_waits_for_what_was_stopped():
    seen = [{"chatting": 0, "stopping": 1}, {"chatting": 0, "stopping": 1}, {"chatting": 0, "stopping": 0}, {}]
    asked = []

    def state(port):
        asked.append(seen[min(len(asked), len(seen) - 1)])
        return asked[-1]
    with swapped((fu, "_fx", lambda: types.SimpleNamespace(state=state, port_open=lambda p: True)), (fu, "_knob", lambda name, default: 0.01)):
        check(fu._wait_idle(10) and len(asked) == 4, f"until its tool has let go: {len(asked)}")
        seen[:], asked[:] = [{"stopping": 1}], []
        check(not fu._wait_idle(0.1), "but not for ever")


# ---------------------------------------------------------------- it ends in words, and says where it is

def case_ends_in_words():
    got = go([("Let me look.", [RUN], ""), "", "All good."])
    check(got.text.endswith("All good.") and got.closed == [False, False, True], f"asked once more for words: {got.text!r} {got.closed}")
    check(ba.SAY_IT in got.saw[-1][-1]["content"] and got.saw[-1][-1]["role"] == "user", "by the computer's own line")
    got = go([("Let me look.", [RUN], ""), ""])
    check(got.text.endswith(ba.NO_ANSWER) and len(got.saw) == 3, f"else one plain line, also after early words: {got.text!r}")
    got = go([""])
    check(got.text and len(got.saw) == 2, f"and when nothing was said at all: {got.text!r}")
    got = go(lambda msgs, last: [("nothing", {})])
    check(got.closed[-2:] == [True, True] and got.closed.count(True) == 2 and got.text, f"a closed round that calls again: {got.closed}")
    got = go(lambda msgs, last: ("It is nearly done.", [RUN], "") if last and ba.SAY_REST not in str(msgs) else "The rest." if last else [("nothing", {})])
    check(got.text.endswith("It is nearly done.\n\nThe rest."), f"words with such a call are finished: {got.text!r}")
    check(got.saw[-1][-2] == {"role": "assistant", "content": "It is nearly done."} and ba.SAY_REST in got.saw[-1][-1]["content"],
          f"and the model sees them, before it is asked to go on: {got.saw[-1][-2:]}")
    got = go(lambda msgs, last: ("It is whole.", [RUN], "") if last and ba.SAY_REST not in str(msgs) else "" if last else [("nothing", {})])
    check(got.text.strip().endswith("It is whole."), f"or stand as they are: {got.text!r}")
    got = go(["Hello."])
    check(got.text == "Hello." and len(got.saw) == 1, "an answer in words is one round")
    state = {k: 0 for k in ("spent",)} | {"read_web": False, "seen_outside": False, "known": ba.Links(), "asked_which": False}
    got = go([""], resume=dict(state))
    check(got.text == "" and len(got.saw) == 1, "a look at a finished picture may have nothing to add")
    got = go([[RUN], "", "Fixed."], resume=dict(state))
    check(got.text == "Fixed.", f"but not once it did something: {got.text!r}")


def case_long_work_says_where_it_is():
    with swapped((ba, "SPOKE_S", -1.0)):
        got = go([[RUN, RUN], [RUN], "Done."])
    check(got.text == "So far: Ran a Command (2).\n\nSo far: Ran a Command.\n\nDone.", f"after a while without words: {got.text!r}")
    got = go([[RUN], "Done."])
    check(got.text == "Done.", "not before")
    with swapped((ba, "SPOKE_S", -1.0)):
        got = go([[RUN], "Done."], lambda n, a, h: "Not done: no.")
    check(got.text == "Done.", f"what did not work is not told as done: {got.text!r}")

    def part(words, note):
        job = Job(1)

        def model(msgs, last):
            if "keep notes now" in str(msgs[-1]["content"]):
                return (words, [("my_code", {"action": "note", "text": note})] if note else [], "")
            return [RUN]
        got = go(model, lambda n, a, h: "x" * 15_000, job=job, own=job.own, room=60_000, tools=("terminal", "my_code"))
        return got, job
    got, job = part("Two tests pass. The third is next. And more besides.", "tests/a.py line 3: fixed")
    check(got.back and got.text == "Two tests pass. The third is next.\n\n", f"at the end of a part, two sentences: {got.text!r}")
    check(ba.PROGRESS in str(got.saw[-1][-1]["content"]) and job.notes[0]["text"].startswith("tests/a.py"), "asked for in the round that keeps the notes")
    check(got.back["said"] == ["Two tests pass. The third is next."], "and they count as said in the next part")
    got, _ = part("", "Fixed the reader. The writer is next. Then the tests.")
    check(got.text == "Fixed the reader. The writer is next.\n\n", f"a model that only notes: {got.text!r}")
    got, _ = part("", "")
    check(got.text.startswith("So far: Ran a Command"), f"one that does neither: {got.text!r}")


def case_the_list_goes_on():
    out: list = []
    s = ba.Steps(out.append)
    with swapped((ba, "STEP_MOST", 3)):
        for i in range(3):
            s.did({"kind": "web", "title": f"t{i}", "what": "", "text": "old"}, 0)
        check(s.count() == "", "a list that tells it all needs no count")
        a = s.begin({"kind": "think", "title": "Thinking", "what": ""})
        check(out[-1]["v"]["id"].endswith("-3") and out[-1]["v"]["text"] == "" and s.count() == " · 4 steps", f"the last row again, without the old text: {out[-1]}")
        s.end(a)
        check("text" not in out[-1]["v"] and "seconds" in out[-1]["v"], f"its end leaves the thinking in it: {out[-1]}")
        b, c = (s.begin({"kind": "code", "title": x, "what": ""}) for x in "bc")
        n = len(out)
        s.end(b)
        check(len(out) == n, "one that ends behind a later one does not take its place")
        s.end(c)
        check(out[-1]["v"]["title"] == "c" and "seconds" in out[-1]["v"], "the later one does")
        check(len({f["v"]["id"] for f in out}) == 3, "no more rows than that")
        line = ba.Line(out.append, s)
        line.frame({"t": "thought", "v": "hm"})
        check([f["v"] for f in out if f["t"] == "status"][-1] == "Working · 7 steps" and out[-1] == {"t": "thought", "v": "hm"}, f"the line says how many: {out[-3:]}")
    check(ba.Steps(out.append, False).begin({"kind": "web", "title": "x", "what": ""}) is None, "an app that knows no steps gets none")


def case_old_thinking_goes():
    mind = "m" * 2000
    got = go(lambda msgs, last: "Done." if len(msgs) > 40 or last else ("", [RUN], mind), lambda n, a, h: "ok", room=30_000)
    had = [sum("reasoning_content" in m for m in msgs) for msgs in got.saw]
    check(max(had) <= 2 * ba.MINDS and had[-1] >= 1, f"the thinking of the last few rounds: {had}")
    check(got.saw[-1][-2].get("reasoning_content") == mind, "the newest is always there")
    check(got.text == "Done." and len(got.saw) >= 20, f"and it ends no work: {len(got.saw)} rounds")
    got = go(lambda msgs, last: "Done." if last or len(msgs) > 12 else ("", [RUN], "m" * 20_000), lambda n, a, h: "ok", room=30_000)
    check(not got.closed[-1] and got.text == "Done.", f"nor does thinking at length: {got.closed}")


# ---------------------------------------------------------------- the locks

def elsewhere(f):
    """What f gives on another thread."""
    got = []
    t = threading.Thread(target=lambda: got.append(f()), daemon=True)
    t.start()
    t.join(20)
    return got[0] if got else None


def free(lock) -> bool:
    return bool(elsewhere(lambda: lock.acquire(timeout=0.05) and (lock.release() or True)))


def case_starting():
    opened, ended, started = [], [], []
    cancel = threading.Event()

    class Grant:
        def __init__(self, d, stop=None, run=None):
            opened.append((d, stop, free(term._LOCK)))

        def end(self):
            ended.append(1)

    def begin(argv, cwd, env, **k):
        started.append(argv)
        raise wall.Off("not here")

    def start(**k):
        try:
            term.start(["x"], "x", slot="chat:a", mode="default", pid="", cwd=ROOT, env={}, minutes=1, folders=["f"], cancel=cancel, **k)
        except term.Trouble as e:
            return str(e)
    with swapped((wall, "Grant", Grant), (wall, "ready", lambda: None), (wall, "start", begin), (wall, "close_reading", lambda d: None)):
        check(start() == "not here" and opened == [("f", cancel, True)] and ended == [1], f"folders are opened without the lock, and heard Stop: {opened}")
        with swapped((term, "MOST", 1)):
            check(start(background=True) == "not here" and not term.JOBS, "a start that fails holds no place")
            term.JOBS["other"] = term.Job("x", "chat:a", "default", "", ROOT, True)
            check("run in the background already" in start(background=True) and len(opened) == 2, "one that is being started counts")
            term.JOBS.clear()
        cancel.set()
        check(start() == "stopped" and len(started) == 2 and len(ended) == len(opened), f"after Stop nothing starts, and its folders are shut: {len(started)} {ended}")
    check(not term.JOBS, "none of them is a job")


def case_waiting_for_a_lock():
    lock, cancel, let_go, has, lines = threading.RLock(), threading.Event(), threading.Event(), threading.Event(), []

    def holder():
        with term.held(lock, "projects") as more:
            more["files"] = 3000
            has.set()
            let_go.wait(20)
    with swapped((fu, "_log", lines.append), (wall, "SLOW_S", 0.3)):
        t = threading.Thread(target=holder, daemon=True)
        t.start()
        has.wait(5)
        threading.Timer(0.5, cancel.set).start()
        began = time.monotonic()
        try:
            with term.held(lock, "projects", cancel):
                check(False, "it is not free")
        except term.Trouble as e:
            check(str(e) == "stopped" and time.monotonic() - began < 3, "Stop ends the wait")
        threading.Timer(0.4, let_go.set).start()
        with term.held(lock, "projects"):
            pass
        t.join(5)
    check(any(x.startswith("terminal: waited for the projects lock") for x in lines) and any(
        x.startswith("terminal: held the projects lock") and x.endswith(", 3000 files") for x in lines), f"a long wait and a long hold are written down: {lines}")
    check(free(lock), "and it is free again")
    walked, lines[:] = [], []

    def value():
        with term.held(lock, "projects") as more:
            more["files"] = lambda: walked.append(1) or 1 / 0
            return "done"
    with swapped((fu, "_log", lines.append), (wall, "SLOW_S", -1)):
        check(value() == "done" and not walked and any("held the projects lock" in x for x in lines), f"nothing is counted for the log: {walked} {lines}")
    with swapped((fu, "_log", lambda x: 1 / 0), (wall, "SLOW_S", -1)):
        check(value() == "done" and free(lock), "and a log that fails costs nothing")


def case_a_change_that_waited():
    me = fs.Turn("chat:w", "do it", lambda f: None)
    work = fw.Work("chat:w", "default", me, lambda f: None, threading.Event(), held=dict)
    work.call("projects", {"action": "new", "name": "waits"})
    out, top = [], fw._at(work.turn.pid)
    with fw._LOCK:
        t = threading.Thread(target=lambda: out.append(work.call("change_file", {"path": "a.txt", "replace": "x"})[0]), daemon=True)
        t.start()
        time.sleep(0.3)
        check(not out, "it waits for the lock")
        work.cancel.set()
    t.join(10)
    check(out == ["Not done: stopped."] and not (top / "a.txt").exists(), f"after Stop nothing is written: {out}")


def case_states_are_kept_under_the_lock():
    had = []
    real = fw.snapshot

    def snapshot(pid, why, pin=False, cancel=None):
        had.append((why.partition(" ")[0], not free(fw._LOCK)))
        return real(pid, why, pin, cancel)

    def ran(work, argv, minutes, feed, label):
        (fw._at(work.turn.pid) / "made.txt").write_text("x", encoding="utf-8")
        return box.Ran(0, "exit", 0.1, "", 0, {"ran": 1})
    me = fs.Turn("chat:a", "do it", lambda f: None)
    work = fw.Work("chat:a", "default", me, lambda f: None, threading.Event(), held=dict)
    work.free = lambda: True
    check("is made" in work.call("projects", {"action": "new", "name": "demo"})[0], "a project")
    with swapped((fw, "snapshot", snapshot), (term, "run_python", ran)):
        got = work.call("run_code", {"what": "words", "text": "1"})[0]
        check("It wrote: made.txt" in got and had == [("before", True), ("after", True)], f"both states of a run, under the lock: {had} {got}")
        work.cancel.set()
        check("stopped" in work.call("run_code", {"what": "words", "text": "1"})[0] and len(had) == 2, "after Stop none")


def case_opening_and_shutting():
    HOME, beside = wall.HOME, Path(LAB) / "beside"
    inner = beside / "in"
    inner.mkdir(parents=True)
    for d in (beside, inner):
        (d / "a.txt").write_text("x", encoding="utf-8")
    book = lambda: json.loads((HOME / "wall" / "open.json").read_text(encoding="utf-8")) if (HOME / "wall" / "open.json").exists() else {}  # noqa: E731
    cancel, hold, has = threading.Event(), threading.Event(), threading.Event()

    def holder():
        with wall._book():
            has.set()
            hold.wait(20)
    threading.Thread(target=holder, daemon=True).start()
    has.wait(5)
    threading.Timer(0.4, cancel.set).start()
    began = time.monotonic()
    try:
        wall.Grant(beside, cancel)
        check(False, "somebody has the list")
    except wall.Off as e:
        check(str(e) == "stopped" and time.monotonic() - began < 3, f"Stop ends the wait for the list: {e}")
    hold.set()
    real, seen, lines = wall.left_open, [], []

    def while_looking(do):
        def look(folder, but=(), looked=None, stop=None):
            seen.append(sorted(book()))
            got = real(folder, but, looked, stop)
            wall.left_open = real
            do()
            return got
        return look
    # the list is free while a folder is looked through
    g = wall.Grant(beside)
    check(wall._low(wall._marked(beside)) and wall._low(wall._marked(inner / "a.txt")), "open")
    with swapped((wall, "left_open", while_looking(lambda: seen.append(elsewhere(wall.sweep)))), (wall, "SLOW_S", -1.0), (wall, "LOG", [lines.append])):
        g.end()
    check(seen == [[os.path.normcase(beside)], [os.path.normcase(beside)]], f"free, and the folder still on it: {seen}")
    check(any("looked through a folder for" in x and x.endswith(", 2 files") for x in lines) and not any("beside" in x for x in lines), f"numbers only: {lines}")
    shut = lambda: not wall.left_open(beside) and not book()  # noqa: E731
    check(shut() and not g.held, "and it is shut")
    # a folder in it that ends meanwhile, with a file in it that is marked by itself
    one, two = wall.Grant(beside), wall.Grant(inner)
    wall._mark(inner / "a.txt", wall._LOW.replace("OICI", ""))
    check(wall._low(wall._marked(inner / "a.txt")), "a file with a mark of its own")
    with swapped((wall, "left_open", while_looking(two.end))):
        one.end()
    check(shut(), f"two that end at once leave nothing open: {wall.left_open(beside)} {book()}")
    # somebody is given it meanwhile, and keeps it; or is done with it before the first is
    g, later = wall.Grant(beside), []
    with swapped((wall, "left_open", while_looking(lambda: later.append(wall.Grant(beside))))):
        g.end()
    check(wall._low(wall._marked(beside)) and list(book()) == [os.path.normcase(beside)], "it stays open to who came after")
    later[0].end()
    check(shut(), "until that ends")
    g = wall.Grant(beside)
    with swapped((wall, "left_open", while_looking(lambda: wall.Grant(beside).end()))):
        g.end()
    check(shut() and not g.held, f"or it ended first: {wall.left_open(beside)} {book()}")
    # deleted meanwhile
    g = wall.Grant(inner)
    with swapped((wall, "left_open", while_looking(lambda: shutil.rmtree(inner)))):
        g.end()
    check(not book() and not g.held, "a folder that is gone is off the list")


def main() -> int:
    for d in ("run", "self", "tools", "tmp", "Projects"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    try:
        want = sys.argv[1:]
        for name, case in list(globals().items()):
            if name.startswith("case_") and (not want or any(w in name for w in want)):
                try:
                    case()
                except Exception as e:                   # noqa: BLE001
                    check(False, f"{name}: {type(e).__name__}: {e} {traceback.format_exc()[-900:]}")
    finally:
        fw._wipe(Path(LAB))
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    done = main()
    sys.stdout.flush()
    os._exit(done)
