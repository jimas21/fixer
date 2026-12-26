"""Checks of what is said when an answer is no whole one (12-26): why it ended, which step failed and why, and the same in the log.
Fakes only: no engine, no model, no graphics card, no network.

    python desktop/run_tests.py reasons
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-reasons-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402

checks = failed = 0
SECRET = "walrus"                                        # stands in for words that may never be shown or logged


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


@contextlib.contextmanager
def swapped(*changes):
    real = [(o, n, getattr(o, n)) for o, n, _ in changes]
    try:
        for o, n, v in changes:
            setattr(o, n, v)
        yield
    finally:
        for o, n, v in reversed(real):
            setattr(o, n, v)


@contextlib.contextmanager
def logged():
    lines: list[str] = []
    tap = logging.Handler()
    tap.emit = lambda r: lines.append(r.getMessage())
    level = fd.log.level
    fd.log.addHandler(tap)
    fd.log.setLevel(logging.INFO)
    try:
        yield lines
    finally:
        fd.log.removeHandler(tap)
        fd.log.setLevel(level)


def words(frames) -> str:
    return "".join(f["v"] for f in frames if f["t"] == "text")


FINE = [{"choices": [{"delta": {"content": "Fine."}, "finish_reason": "stop"}]}]
CUT = [{"choices": [{"delta": {"content": "Half"}, "finish_reason": "length"}]}]
PICTURED = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}, {"type": "text", "text": "what is it?"}]}]


def engine(answers, run, lent=0, sticks=False, llama=None):
    """`run(emit)` with a faked engine under the real reader. `answers`: (status, what it says), an error, or stream pieces.
    `sticks`: the card is not given back. Returns (frames, the error)."""
    asked, frames = [], []

    class Reply:
        def __init__(self, a):
            self.status, self.a = a if isinstance(a, tuple) else (200, a)

        def read(self):
            return json.dumps({"error": {"message": self.a}}).encode()

        def __iter__(self):
            yield from (b"data: " + json.dumps(x).encode() + b"\n" for x in self.a)
            yield b"data: [DONE]\n"

    def request(*a, **k):
        asked.append(1)
        got = answers[min(len(asked), len(answers)) - 1]
        if isinstance(got, Exception):
            raise got
        return types.SimpleNamespace(close=lambda: None), Reply(got)
    m = types.SimpleNamespace(**{"lent": lent, "vision": True, "key": "k", "port": 1, "running": lambda: True, "asleep": False,
                                 "stop": lambda: None, **(llama or {})})
    m.take_back = lambda idle: None if sticks else setattr(m, "lent", 0)
    body = lambda p, port, cancel=None: ({"messages": p.get("_raw") or [], "max_tokens": 10}, {"start": {"context": 8000}}, True, False)  # noqa: E731
    with swapped((fd, "_llama_request", request), (fd, "_chat_body", body), (fd, "_fit_request", lambda *a: 0), (fd, "LLAMA", m),
                 (fd, "_room_for_chat", lambda *a, **k: False), (fd, "_pause", lambda *a: None), (fd.QUEUE, "busy", lambda: False)):
        try:
            run(frames.append)
            err = None
        except Exception as e:                           # noqa: BLE001
            err = e
    return frames, err


def case_each_refusal_has_its_own_words():
    def one(answers, raw=(), **k):
        refused: list = []
        p = {"_raw": list(raw), "_slot": fd.CHAT_SLOT, "_refused": refused}
        _, err = engine(answers, lambda emit: fd._chat_llama_once(p, emit, threading.Event(), 1), **k)
        return str(err), refused, err
    for said, status, line, kind in (
            (f"boom {SECRET}", 400, "The chat engine refused the request (400). Try again.", "other"),
            (f"boom {SECRET}", 503, "The chat engine refused the request (503). Try again.", "other"),
            ("RAM low", 500, "The computer is out of memory. Try again.", "memory"),
            ("failed to process image", 400, "The model could not read the picture. Try again.", "picture")):
        got, refused, err = one([(status, said)])
        check(got == line and set(refused) == {kind} and SECRET not in got, f"{status} {kind}: {got} {refused}")
    got, _, err = one([(400, "exceeds the context size")])
    check("too long" in got and "Start a new chat" in got and fd._because(err) == "the chat is too long for the model", f"too long: {got}")
    # a request with a picture while the card is lent: that is why, whatever the engine calls it
    with swapped((fd, "_without_pictures", lambda p: p)):
        with swapped((fd, "ENGINE_PAUSES", ())):
            blind = []
            p = {"_raw": PICTURED, "_slot": fd.CHAT_SLOT, "_refused": (refused := []), "_blind": blind}
            engine([(400, "x"), (400, "x"), FINE], lambda emit: fd._chat_llama_once(p, emit, threading.Event(), 1), lent=9, sticks=True)
            check(refused == ["card", "card"] and blind == ["card"], f"the card was lent: {refused} {blind}")
    with swapped((fd, "ENGINE_PAUSES", ())):             # out of RAM meanwhile: that is why, not the card
        p = {"_raw": PICTURED, "_slot": fd.CHAT_SLOT, "_refused": (refused := [])}
        engine([(500, "RAM low (2 MiB)"), FINE], lambda emit: fd._chat_llama_once(p, emit, threading.Event(), 1), lent=9)
        check(refused == ["memory"], f"the RAM, while the card is lent: {refused}")
    e = fd._EngineGaveUp()
    e.kind, e.status = "card", 400
    check(fd._refused_words(e) == "The graphics card is busy with a picture. Try again.", "its words")
    e = fd._gave_up("")
    check(str(e) == "The model hit a problem while answering. Try again." and fd._because(e) == "the model failed", "nothing known: that")
    got, _, err = one([TimeoutError()])
    check(got == "The model took too long. Try again." and err.kind == "late", f"no answer in time: {got}")
    got, _, err = one([OSError()], llama={"running": lambda: False})
    check(got.startswith("The model stopped unexpectedly") and err.kind == "gone", f"it is gone: {got}")
    got, _, err = one([OSError()], llama={"port": 2})
    check("switched" in got and err.kind == "switched", f"another one is there: {got}")


def answer(script, slot="chat:r", search=None, caps=("agent", "steps"), cancel=None, **swaps):
    """One answer through the real agent. `script(k, p, emit)`: the k-th request: words, or (tool, arguments)."""
    frames, n = [], [0]
    cancel = cancel or threading.Event()

    def model(p, emit, cancel_, port):
        n[0] += 1
        got = script(n[0] - 1, p, emit)
        if isinstance(got, str):
            emit({"t": "text", "v": got})
            return got, []
        return "", [{"id": f"c{n[0]}", "name": got[0], "arguments": json.dumps(got[1])}]
    with logged() as lines, swapped(
            (fd, "_chat_llama_once", model), (fd.LLAMA, "vision", True), (fd, "_pause", lambda *a: None),
            (fd, "_prompt_tokens", lambda *a, **k: (100, True)),
            (fd, "_web_results", search or (lambda q, k: [{"title": "T", "url": "https://a.example/", "content": "c"}])),
            *((ba, k, v) for k, v in swaps.items())):
        try:
            fd._chat_agent({"instructions": "me", "slot": slot, "caps": list(caps), "messages": [{"role": "user", "text": "hi"}]}, frames.append, cancel, 1)
            err = None
        except Exception as e:                           # noqa: BLE001
            err = e
    turn = [x for x in lines if x.startswith("chat turn:")]
    return types.SimpleNamespace(frames=frames, err=err, text=words(frames), turn=turn[-1] if turn else "", turns=len(turn), lines=lines,
                                 steps=[f["v"] for f in frames if f["t"] == "step" and "seconds" in f["v"]])


LOOK = ("web_search", {"query": SECRET})


def refuses(kind, status=400):
    e = fd._EngineGaveUp()
    e.kind, e.status = kind, status
    raise e


def case_the_line_under_a_failed_answer():
    for kind, says in (("card", "the graphics card is busy with a picture"), ("memory", "the computer is out of memory"),
                       ("other", "the chat engine refused the request (400)"), ("picture", "the model could not read the picture")):
        a = answer(lambda k, *_: refuses(kind) if k else LOOK)
        check(a.text == f"Stopped because {says} after 1 step: Searched the Web." and not a.err, f"{kind}: {a.text!r}")
        check("ended=failed" in a.turn and f"refused={kind} failed=none" in a.turn and SECRET not in str(a.lines), a.turn)

    def switched(k, *_):
        if k:
            raise fd._ModelAway("switched", "x")
        return LOOK
    check(answer(switched).text.startswith("Stopped because the chat model was switched after 1 step"), "switched")

    def later(k, p, emit):
        p["_refused"].append("card")
        return "Fine."
    a = answer(later)
    check(a.text == "Fine." and "ended=done" in a.turn and "refused=card" in a.turn, f"one that worked in the end is logged too: {a.turn}")

    def unseen(k, p, emit):
        p["_blind"].append("card")
        return "Fine."
    a = answer(unseen)
    check(a.text == "Fine.\n\nPicture not seen: the graphics card was busy.", f"answered without the picture: {a.text!r}")


def case_limits():
    a = answer(lambda k, p, emit: "All I have." if p["_closed"] else ("web_search", {"query": str(k)}), slot="chat:limit")
    check(a.text == "All I have.\n\n" + ba.STEP_LIMIT and "ended=limit" in a.turn, f"out of steps: {a.text!r} {a.turn}")
    a = answer(lambda k, p, emit: "ok" if k else LOOK)
    check(a.text == "ok" and "ended=done finish=none" in a.turn and "refused=none failed=none" in a.turn, f"an ordinary one gets no line: {a.turn}")

    def cut(k, p, emit):
        p["_end"]["finish"] = "length"
        return "More"
    a = answer(cut)
    check(a.text.endswith("\n\n" + fd.CUT_LINE) and a.text.count(fd.CUT_LINE) == 1 and "ended=length" in a.turn, f"cut for length: {a.text!r}")


def case_a_failed_tool():
    def down(q, n):
        raise fd.UserFacing("Web search isn't available right now.")
    a = answer(lambda k, *_: "Couldn't search." if k else LOOK, search=down)
    s = a.steps[-1]
    check(s["failed"] and s["what"] == f"Web search isn't available right now · {SECRET}" and s["title"] == "Searching the Web", f"its own row says why: {s}")
    check(a.text == "Couldn't search." and "ended=done" in a.turn and "failed=web_search" in a.turn, f"the model's words stay as they are: {a.text!r} {a.turn}")
    a = answer(lambda k, *_: "" if k else LOOK, search=down)
    check(a.text.endswith("\n\nSearching the Web failed (Web search isn't available right now).") and "ended=empty" in a.turn, f"no answer: which one failed: {a.text!r}")
    a = answer(lambda k, *_: "" if k else LOOK, search=down, caps=("agent",))
    check("Searching the Web failed" in a.text and not a.steps and "failed=web_search" in a.turn, f"also for an app without steps: {a.text!r}")

    def boom(q, n):
        raise KeyError(SECRET)
    a = answer(lambda k, *_: "ok" if k else ("web_search", {"query": "a"}), search=boom)
    check(a.steps[-1]["what"] == "no answer (KeyError) · a", f"a fault of the program: only its kind: {a.steps[-1]}")

    # one that takes the answer down with it
    def falls(self, args):
        raise KeyError(SECRET)
    with swapped((fd.fixer_self.Turn, "tool", falls)):
        a = answer(lambda k, *_: LOOK if not k else ("change_code", {"path": "a.py", "find": "a", "replace": "b"}), slot="chat:falls")
    check(not a.err and a.text == "Stopped because Changing Its Code failed (KeyError) after 1 step: Searched the Web.", f"which tool: {a.text!r} {a.err!r}")
    check(a.steps[-1].get("failed") and a.steps[-1]["what"] == "KeyError · a.py" and a.turns == 1, f"its row: {a.steps[-1:]}")
    check("ended=failed" in a.turn and "refused=none failed=change_code" in a.turn and SECRET not in str(a.lines) + a.text, a.turn)

    # words that were written for him stay whole, and as they are
    told = "There is no room left on this computer for the change you asked for, by 12 GB. Remove a model of my choice, or yours."

    def says(self, args):
        raise fd.UserFacing(told)
    with swapped((fd.fixer_self.Turn, "tool", says)):
        a = answer(lambda k, *_: LOOK if not k else ("change_code", {"path": "a.py", "find": "a", "replace": "b"}), slot="chat:says")
    check(not a.err and a.text == f"Stopped because Changing Its Code failed after 1 step: Searched the Web. {told}", f"in full: {a.text!r} {a.err!r}")

    def fault(k, *_):
        if k:
            raise KeyError(SECRET)
        return LOOK
    a = answer(fault, slot="chat:fault")
    check("ended=failed" in a.turn and "refused=none" in a.turn, f"a fault of the program is not the engine's: {a.turn}")


def case_reasons_in_a_few_words():
    for got, why in (("That didn't work: no such page. Try another way, or tell me what failed.", "no such page"),
                     ("That didn't work", ""), ("Not done.", ""), ("That didn't work (OSError).", "OSError"),
                     ("Not done: the project is isolated.", "the project is isolated"),
                     ("Not changed, none of the 3 edits: in edit 2 that text occurs 0 times. Read it.", "in edit 2 that text occurs 0 times"),
                     ("Not run: I am asked first whether its tests may run. Go on.", "you are asked first whether its tests may run"),
                     ("Not opened: only links from me or my notes.", "only links from you or your notes"),
                     ("Not done: I/O error in my_code.py.", "I/O error in my_code.py"),
                     ("There is no file a.py.", "There is no file a.py")):
        check(ba._why(got) == why, f"{got!r}: {ba._why(got)!r}")
    out: list = []
    s = ba.Steps(out.append)
    long = "Not done: " + "the disk is very full " * 10 + "now. More."
    s.did(ba.step_of("change_file", {"path": "a.py"}), 1, True, long)
    v = out[-1]["v"]
    check(len(v["what"]) < 75 and "… · a.py" in v["what"] and v["text"].endswith("now") and v["title"] == "Changing a File", f"a long one is cut, and opens: {v}")
    for name, head, what in (("terminal", "Exit code 2 after 1.0 s. Job abc123.\n\n1: x", "Exit code 2 · npm test"),
                             ("terminal", "Stopped after 2.0 minutes, still running. Job abc123.", "Stopped after 2.0 minutes · npm test"),
                             ("terminal", "Exit code 0 after 1.0 s. Job abc123.", "npm test"),
                             ("run_code", "Exit code 1 after 1.0 s. 2 of 5 tests failed: a, b.", "2 of 5 tests failed · tests")):
        step = s.begin(ba.step_of(name, {"command": "npm test", "what": "tests"}))
        s.end(step, head)
        check(out[-1]["v"]["what"] == what and "failed" not in out[-1]["v"], f"a program that ended badly did run: {out[-1]['v']}")
    s.end(s.begin(ba.step_of("terminal", {"command": "npm test"})), "Not done: no.", True)
    check(out[-1]["v"]["failed"] and out[-1]["v"]["what"] == "no · npm test", f"one that never ran: {out[-1]['v']}")


def case_a_chat_without_tools():
    def run(answers, cancel=None, **k):
        with logged() as lines, swapped((fd, "_effort", lambda *a: "off"), (fd, "_answering", lambda: "none"), (fd, "_model_settings", lambda *a: {})):
            frames, err = engine(answers, lambda emit: fd._chat_llama({"messages": [{"role": "user", "text": "hi"}], "_slot": fd.CHAT_SLOT}, emit,
                                                                      cancel or threading.Event(), 1), **k)
        return words(frames), err, next((x for x in lines if x.startswith("chat turn:")), ""), frames
    said, err, turn, _ = run([CUT])
    check(said == "Half\n\n" + fd.CUT_LINE and "ended=length" in turn, f"cut: {said!r} {turn}")
    said, err, turn, _ = run([(400, SECRET)])
    check(str(err) == "The chat engine refused the request (400). Try again." and "ended=failed" in turn and "refused=other" in turn, f"{err} {turn}")
    gone = threading.Event()
    gone.set()
    said, err, turn, frames = run([FINE], gone)
    check(said.endswith("Stopped.") and frames[-1].get("closing") is True and "ended=stopped" in turn, f"stopped: {said!r}")


def case_what_writes_for_the_program_gets_the_models_words_alone():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="PNG")
    png, stop = buf.getvalue(), threading.Event()
    pic = base64.b64encode(png).decode()
    callers = {
        "a writer": lambda c: fd._ask_writer(1, "s", "a cat", c),
        "enhance": lambda c: fd.enhance_prompt("a cat on a chair", False, None, c),
        "enhance an edit": lambda c: fd.enhance_prompt("make it blue", True, pic, c),
        "rewrite": lambda c: fd._rewrite_checked(1, "s", "a cat on a chair", c),
        "a change": lambda c: fd.refine_plan({"base_prompt": "a cat", "prompt": "a blue cat", "change": "blue"}, "", c),
        "a painted spot": lambda c: fd.paint_plan({"prompt": "a cat", "change": "blue", "image": pic, "mask": pic}, c),
        "a look": lambda c: fd.look_at_picture(png, "a cat", c),
        "a photo described": lambda c: fd.describe_photo(pic, True, c),
        "macros": lambda c: fd._brain_chat("s", "x", c),
        "songs": lambda c: fd._llm_json("s", "x", c)}
    real = fd._chat_llama
    replies = {"cut": "soft window light, a woven", "cut json": '{"prompt": "soft window light over a woven chair", "description": "a wov',
               "whole": '{"prompt": "a cat", "missing": ""}', "like a look-up": '{"tool": "lookup", "wha'}
    for name, call in callers.items():
        for kind, reply in replies.items():
            for ends in ("length", "stopped"):
                stop.clear()
                heard, slots, asked = [], [], []

                def spy(p, emit, cancel, port):
                    got: list = []
                    heard.append(got)
                    slots.append(p.get("_slot"))
                    return real(p, lambda f: (got.append(f), emit(f)), cancel, port)

                def model(p, emit, cancel, port):
                    asked.append(1)
                    emit({"t": "text", "v": reply})
                    p["_end"]["finish"] = "length" if ends == "length" else "stop"
                    if ends == "stopped":
                        stop.set()
                    return reply, []
                out = []
                with swapped((fd, "_chat_llama", spy), (fd, "_chat_llama_once", model), (fd, "_enhance_port", lambda: 1), (fd, "_effort", lambda *a: "off"),
                             (fd, "_answering", lambda: "none"), (fd, "_model_settings", lambda *a: {}),
                             (fd, "LLAMA", types.SimpleNamespace(vision=True, running=lambda: True, port=1, paused_for="", repo="", lent=0))):
                    out.append(call(stop))
                check(asked and len(asked) == len(heard) and all(words(g) == reply and len(g) == 1 for g in heard) and set(slots) == {fd.PROMPT_SLOT},
                      f"{name}, {kind}, {ends}: {[words(g) for g in heard]} {slots}")
                check(not any(x in str(out) for x in (fd.CUT_LINE, "Stopped", fd.LOOKUP_FAIL_TEXT)), f"{name}, {kind}, {ends}: {out}")
    # an error stays one, also after Stop: it is no answer with nothing in it
    for stopped in (False, True):
        stop.clear()

        def fails(*a):
            if stopped:
                stop.set()
            raise fd._EngineGaveUp("x")
        with swapped((fd, "_chat_llama_once", fails)):
            try:
                fd._ask_writer(1, "s", "x", stop)
                check(False, "a writer that failed says so")
            except fd._EngineGaveUp:
                check(True, "")
            check(fd._brain_chat("s", "x", stop) is None, "none")


def main():
    for case in (case_each_refusal_has_its_own_words, case_the_line_under_a_failed_answer, case_limits, case_a_failed_tool,
                 case_reasons_in_a_few_words, case_a_chat_without_tools, case_what_writes_for_the_program_gets_the_models_words_alone):
        try:
            case()
        except Exception as e:                           # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(False, f"{case.__name__} stopped: {e.__class__.__name__}")


main()
shutil.rmtree(TMP, ignore_errors=True)
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
