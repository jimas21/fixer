"""Checks of how one chat answer ends (12-26): a stopped or replaced one says how far it came and the next goes on from there, a
new message waits for the old answer, an engine that fails is asked again, and what the room for a reply cut off goes on. Fakes
only: no engine, no model, no graphics card, no network.

    python desktop/run_tests.py turn_server
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-turn-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_memory as bm  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_yes as fy  # noqa: E402

checks = failed = 0
PIC = "/9j/4AAQSkZJRgABAQ=="
SECRET = "walrus"                                        # stands in for words that may never be in the log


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


def say(words, **more):
    return {"choices": [{"delta": {"content": words}, **more}]}


def think(words):
    return {"choices": [{"delta": {"reasoning_content": words}}]}


def call(args, name="web_search", **more):
    return {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": name, "arguments": args}}]}, **more}]}


DONE = "[DONE]"
END = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
TOO_LONG = {"choices": [{"delta": {}, "finish_reason": "length"}]}


def engine(answers: list, p: dict, cancel=None, lent=0, busy=None, on_pause=None, thinks=True):
    """One request through the real reader. `answers`: what the engine does each time: a list of stream pieces, or (status, what it
    says). Returns (what came of it or the error, the frames, the bodies sent, what was slept, how often the card came back)."""
    bodies, frames, slept, back = [], [], [], []
    cancel = cancel or threading.Event()

    class Reply:
        def __init__(self, answer):
            self.status, self.answer = (answer[0], answer[1]) if isinstance(answer, tuple) else (200, answer)

        def read(self):
            return json.dumps({"error": {"message": self.answer}}).encode()

        def __iter__(self):
            for x in self.answer:
                yield (b"data: " + (x if x == DONE else json.dumps(x)).encode() + b"\n") if x != "error" else b"error: " + SECRET.encode() + b"\n"

    def request(port, method, path, body=None, **k):
        bodies.append(json.loads(body))
        return types.SimpleNamespace(close=lambda: None), Reply(answers[min(len(bodies), len(answers)) - 1])

    def body_of(p_, port, cancel_=None):
        off = not p_.get("think")
        return {"messages": p_.get("_raw") or p_.get("messages") or [], "max_tokens": 10}, {"start": {"context": 8000}}, off, thinks and not off

    def sleep(s):
        slept.append(s)
        if on_pause:
            on_pause(cancel)
    llama = types.SimpleNamespace(lent=lent, vision=True, key="k", port=1, running=lambda: True, asleep=False)

    def take_back(idle):
        back.append(idle())
        llama.lent = 0
    llama.take_back = take_back
    with swapped((fd, "_llama_request", request), (fd, "_chat_body", body_of), (fd, "_fit_request", lambda *a: 0),
                 (fd, "_room_for_chat", lambda *a, **k: False), (fd, "LLAMA", llama), (fd.time, "sleep", sleep),
                 (fd.QUEUE, "busy", busy or (lambda: False))):
        try:
            got = fd._chat_llama_once(p, frames.append, cancel, 1)
        except Exception as e:                           # noqa: BLE001
            got = e
    return got, frames, bodies, slept, back


def words(frames) -> str:
    return "".join(f["v"] for f in frames if f["t"] == "text")


def case_refusals():
    ok = [say("Fine."), END, DONE]
    with logged() as lines:
        got, frames, bodies, slept, _ = engine([(400, f"bad {SECRET}"), (500, "RAM low (2 MiB)"), ok], {})
    check(got == ("Fine.", []) and len(bodies) == 3 and words(frames) == "Fine.", f"a refusal at the start is tried again: {got}")
    check(sum(slept[:10]) < sum(slept[10:]), "with growing pauses")
    check(any("(400, other," in x for x in lines) and any("(500, memory," in x for x in lines) and SECRET not in str(lines), f"one word for its kind, never what it said: {lines}")
    got, _, bodies, _, _ = engine([(400, "the request exceeds the available context size")], {})
    check(isinstance(got, fd._TooLong) and len(bodies) == 1, "a chat that is too long is not tried again")
    got, _, bodies, _, _ = engine([(400, "x")], {})
    check(isinstance(got, fd._EngineGaveUp) and got.final and len(bodies) == 3, f"three tries, then it is said: {len(bodies)}")
    check([fd._refusal_kind(x) for x in ("failed to process image", "out of memory while reading an image", "n_ctx context", "boom")]
          == ["picture", "memory", "context", "other"], "the kinds")
    # thinking is no word of the reply
    mind: list = []
    got, frames, bodies, _, _ = engine([[think("bad "), "error"], [think("good"), *ok]], {"think": True, "_thought": mind})
    check(got == ("Fine.", []) and mind == ["good"], f"it had only thought: again, and that try's thinking is gone: {got} {mind}")
    got, frames, bodies, _, _ = engine([[say("Half"), "error"], ok], {})
    check(isinstance(got, fd._EngineGaveUp) and len(bodies) == 1 and words(frames) == "Half", "words that are out are not said twice")
    # Stop ends the pause
    got, _, bodies, slept, _ = engine([(400, "x")], {}, on_pause=lambda c: c.set())
    check(got == ("", []) and len(bodies) == 1 and len(slept) == 1, f"Stop ends the pause at once: {got} {slept}")


def case_pictures_wait_for_the_card():
    ok = [say("A cat."), END, DONE]
    raw = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}, {"type": "text", "text": "what is it?"}]}]
    left = [3]

    def busy():
        left[0] -= 1
        return left[0] >= 0
    got, frames, bodies, _, back = engine([(400, "no"), ok], {"_raw": raw, "_slot": fd.CHAT_SLOT}, lent=8192, busy=busy)
    check(got[0] == "A cat." and back == [True] and len(bodies) == 2, f"it waits until nothing is drawn, takes the card back, looks again: {got} {back}")
    check([f["v"] for f in frames if f["t"] == "status"] == ["Waiting for the computer to be free…"], "and says it waits")
    blind: list = []
    got, _, bodies, _, back = engine([(400, "no")] * 4 + [ok], {"_raw": raw, "_slot": fd.CHAT_SLOT, "_blind": blind}, lent=8192)
    check(got[0] == "A cat." and "image_url" not in json.dumps(bodies[-1]) and fd.NOT_SEEN in json.dumps(bodies[-1]) and "what is it?" in json.dumps(bodies[-1])
          and all("image_url" in json.dumps(b) for b in bodies[:-1]) and blind, f"else a line stands for the picture: {len(bodies)}")
    check("image_url" in json.dumps(raw), "the answer's own messages keep it")
    got, _, bodies, _, back = engine([(400, "no")], {"_raw": raw, "_slot": fd.PROMPT_SLOT}, lent=8192, busy=lambda: True)
    check(isinstance(got, fd._EngineGaveUp) and not back and len(bodies) == 3, "a writer's request never waits for a picture job, nor judges without the picture")
    got, _, bodies, _, back = engine([(400, "no"), ok], {"_raw": raw, "_slot": fd.CHAT_SLOT}, lent=8192, busy=lambda: True, on_pause=lambda c: c.set())
    check(got == ("", []) and not back and len(bodies) == 1, "Stop ends that wait")


def case_how_a_reply_ends():
    end: dict = {}
    engine([[say("Fine."), END, DONE]], {"_end": end})
    check(end == {"finish": "stop"}, f"the reason is kept: {end}")
    got, _, bodies, _, _ = engine([[think("a")], [say("All."), END]], {"_thought": []})
    check(got[0] == "All." and len(bodies) == 2, "a stream that breaks off is tried again; one with a reason and no [DONE] is whole")
    got = engine([[say("Half")]], {})[0]
    check(isinstance(got, fd._EngineGaveUp), "half a reply that breaks off is no answer")
    engine([[call('{"query": "a'), TOO_LONG, DONE]], {"_end": end})
    check(end == {"finish": "length", "cut_call": True}, f"a call cut in the middle: {end}")
    engine([[call('{"query": "a"}'), TOO_LONG, DONE]], {"_end": end})
    check(end == {"finish": "length", "cut_call": False}, "one that arrived whole")
    # the second try without thinking
    seen: list = []
    real = fd._chat_llama_try

    def spy(p, *a):
        seen.append((p.get("think"), p.get("_no_thinking")))
        return real(p, *a)
    with swapped((fd, "_chat_llama_try", spy)):
        got = engine([[think("hm"), END, DONE], [say("Yes."), END, DONE]], {"think": True, "_thought": []})[0]
    check(got[0] == "Yes." and seen == [(True, None), (False, True)], f"thought and said nothing: again, really without: {seen}")
    cfg = {"efforts": ["off", "low", "high"], "family": "f", "owner": {}, "thinking": {}, "not_thinking": {}, "effort": "high"}
    with swapped((fd, "_model_settings", lambda *a, **k: cfg), (fd, "_effort", lambda asks, c: "off"), (fd, "_level_read", lambda *a: "high")):
        long = fd._chat_body({"messages": [{"text": "hi"}]}, 1)[0]
        none = fd._chat_body({"messages": [{"text": "hi"}], "_no_thinking": True}, 1)[0]
    check(long["chat_template_kwargs"]["enable_thinking"] and long["reasoning_budget_tokens"] == 1, "a long chat keeps its level")
    check(none["chat_template_kwargs"] == {"enable_thinking": False} and "reasoning_budget_tokens" not in none and "reasoning_effort" not in none,
          f"but not in that try: {none}")


def answer(script, text="hi", slot="chat:t", history=(), cancel=None, caps=("agent", "steps"), search=None):
    """One answer through the real agent. `script(k, p, emit, end)`: what the model does in its k-th request, counted from 0."""
    frames, saw = [], []
    cancel = cancel or threading.Event()

    def model(p, emit, cancel_, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        got = script(len(saw) - 1, p, emit, p["_end"])
        if isinstance(got, str):
            emit({"t": "text", "v": got})
            return got, []
        return "", [{"id": f"c{len(saw)}", "name": got[0], "arguments": got[1] if isinstance(got[1], str) else json.dumps(got[1])}]
    with logged() as lines, swapped(
            (fd, "_chat_llama_once", model), (fd.LLAMA, "vision", True), (fd, "_pause", lambda *a: None),
            (fd, "_prompt_tokens", lambda *a, **k: (100, True)),
            (fd, "_web_results", search or (lambda q, n: [{"title": "T", "url": "https://a.example/", "content": "c"}]))):
        try:
            fd._chat_agent({"instructions": "me", "slot": slot, "caps": list(caps), "messages": [*history, {"role": "user", "text": text}]},
                           frames.append, cancel, 1)
            err = None
        except Exception as e:                           # noqa: BLE001
            err = e
    turn = [x for x in lines if x.startswith("chat turn:")]
    return types.SimpleNamespace(frames=frames, saw=saw, err=err, text=words(frames), turn=turn[-1] if turn else "", turns=len(turn))


LOOK = ("web_search", {"query": SECRET})


def broken(*_):
    raise fd._EngineGaveUp("The model hit a problem while answering. Try again.")


def case_a_failed_round():
    a = answer(lambda k, *_: LOOK if k == 0 else broken() if k == 1 else "It is five.")
    check(a.text == "It is five." and a.saw[1] == a.saw[2] and not a.err, f"the failed round again, from the same messages: {a.text!r}")
    check("ended=done" in a.turn and "rounds=2" in a.turn, a.turn)
    a = answer(lambda k, *_: LOOK if k == 0 else broken())
    check(a.text == "Stopped because the model failed after 1 step: Searched the Web." and not a.err, f"what was done stays: {a.text!r}")
    check("ended=failed" in a.turn and "tools=web_search rounds=1" in a.turn and len(a.saw) == 3 and SECRET not in a.turn, f"{a.turn} {len(a.saw)}")
    a = answer(broken)
    check(isinstance(a.err, fd._EngineGaveUp) and not a.text and "ended=failed" in a.turn and a.turns == 1, f"in the first round it is an error, and logged: {a.turn}")

    def half(k, p, emit, end):
        if k == 0:
            return LOOK
        if k == 1:
            emit({"t": "text", "v": "x" * 300})
            broken()
        return "and the rest."
    a = answer(half)
    check(a.text == "x" * 300 + " and the rest." and a.saw[2][-2:] == [{"role": "assistant", "content": "x" * 300}, {"role": "user", "content": fd.CUT_WORDS}],
          f"words that are out: it goes on from them: {a.text[290:]!r}")

    def long(k, *_):
        if k:
            raise fd._TooLong("too long")
        return LOOK
    a = answer(long)
    check(a.text.startswith("Stopped because the chat is too long for the model after 1 step") and len(a.saw) == 2, "a chat that got too long is not asked again")


def case_cut_for_size():
    def words_cut(k, p, emit, end):
        if k == 0:
            end["finish"] = "length"
            return "The first part of"
        return "the answer."
    a = answer(words_cut)
    check(a.text == "The first part of the answer." and len(a.saw) == 2 and "ended=done" in a.turn, f"one more round goes on: {a.text!r}")

    def always(k, p, emit, end):
        end["finish"] = "length"
        return "More"
    a = answer(always)
    check(len(a.saw) == 2 and "ended=length finish=length" in a.turn, f"one, not for ever: {a.turn}")

    def call_cut(k, p, emit, end):
        if k == 0:
            end.update(finish="length", cut_call=True)
            return "make_file", '{"name": "a.txt", "content": "aaa'
        return "In two parts then."
    a = answer(call_cut)
    check(a.saw[1][-1] == {"role": "user", "content": fd.CUT_CALL} and a.text == "In two parts then.", f"it is told that its call was cut: {a.saw[1][-1]}")


def case_stopped():
    for why, says, ended in (("cancelled", "Stopped", "stopped"), ("replaced", "Stopped for a newer message", "replaced")):
        slot = f"chat:{why}"
        cancel = threading.Event()
        fd.ENDINGS[cancel] = {"why": None, "after": []}

        def script(k, *_):
            if k == 2:
                fd.ENDINGS[cancel]["why"] = why
                cancel.set()
                return ""
            return LOOK if k == 0 else ("web_search", {"query": "b"})
        a = answer(script, "first", slot, cancel=cancel)
        line = f"{says} after 2 steps: Searched the Web (2)."
        last = [f for f in a.frames if f["t"] == "text"][-1]
        check(a.text == line and last.get("closing") is True, f"it says that and how far it came: {a.text!r}")
        check(f"ended={ended}" in a.turn, a.turn)
        old = {"role": "user", "text": "first"}
        b = answer(lambda *_: "ok", "go on", slot, history=[old])
        check(line in b.saw[0][-1]["content"] and b.saw[0][-1]["content"].endswith("go on") and fd.ENDED_EARLY not in json.dumps(b.saw[0])
              and sum(m.get("name") == "web_search" for m in b.saw[0]) == 2, f"the next answer knows it, beside the calls: {b.saw[0][-1]}")
        rec = bm.RECORDS.chats[slot]
        again = bm.ChatRecord(slot, rec.room, "")
        again.unpack(json.loads(json.dumps(rec.pack())))
        check(fd._ended_line(again, 1) == line, "it is kept with the chat's record")
        c = answer(lambda *_: "ok", "go on", slot, history=[old, {"role": "assistant", "text": line}])
        check(json.dumps(c.saw[0]).count(says + " after") == 1, "said once when the phone has the line too")
        d = answer(lambda *_: "ok", "first", slot)
        check(not fd._ended_line(rec, 1) and d.text == "ok", "the same message sent again starts clean")
    cancel = threading.Event()

    def slow(q, n):
        cancel.set()
        time.sleep(0.3)
        return []
    a = answer(lambda *_: LOOK, slot="chat:slow", cancel=cancel, search=slow, caps=("agent",))
    check(a.text == "Stopped." and not a.err, f"a step that didn't end is not counted: {a.text!r}")

    def dies(*_):
        cancel.set()
        raise OSError
    cancel = threading.Event()
    a = answer(dies, cancel=cancel)
    check(not a.err and a.text == "Stopped." and "ended=stopped" in a.turn, "whatever breaks while it stops is no failure")
    a = answer(lambda *_: "")
    check("ended=empty" in a.turn, a.turn)


def case_only_asked():
    """A step that only asked him is none of those done."""
    for caps in (("agent", "steps"), ("agent",)):
        cancel = threading.Event()

        def script(k, *_):
            if k == 2:
                cancel.set()
                return ""
            return LOOK if k == 0 else ("my_code", {"action": "read", "path": "a.py"})
        with swapped((fd.fixer_self.Turn, "tool", lambda self, args: "Waits for my yes. Say so.")):
            a = answer(script, slot=f"chat:asks{len(caps)}", cancel=cancel, caps=caps)
        check(a.text == "Stopped after 1 step: Searched the Web.", f"{caps}: {a.text!r}")
    # whatever that step is called
    send, title = fd.brain_agent.Steps._send, fd._asked_title()

    def reworded(self, step, *args, **more):
        return send(self, {**step, "title": "Other Words"} if step["title"] == title else step, *args, **more)
    cancel = threading.Event()
    with swapped((fd.fixer_self.Turn, "tool", lambda self, args: "Waits for my yes. Say so."), (fd.brain_agent.Steps, "_send", reworded)):
        a = answer(script, slot="chat:asksanew", cancel=cancel)
    check(title and any(f["t"] == "step" and f["v"]["title"] == "Other Words" for f in a.frames) and a.text == "Stopped after 1 step: Searched the Web.", f"reworded: {title!r} {a.text!r}")


def chat_job(slot, script, cancel=None, messages=None, caps=("agent", "steps"), ensure=None, more=(), **payload):
    """One message through the whole job, as the phone sends it. `ensure`: what loading the model does."""
    frames, saw, cancel = [], [], cancel or threading.Event()

    def model(p, emit, cancel_, port):
        saw.append(json.loads(json.dumps(p.get("_raw") or [])))
        got = script(len(saw) - 1, p, emit, p["_end"])
        if isinstance(got, str):
            emit({"t": "text", "v": got})
            return got, []
        return "", [{"id": f"c{len(saw)}", "name": got[0], "arguments": json.dumps(got[1])}]
    with logged() as lines, swapped(
            (fd, "_chat_llama_once", model), (fd.LLAMA, "vision", True), (fd, "_pause", lambda *a: None), (fd, "_prompt_tokens", lambda *a, **k: (100, True)),
            (fd, "_web_results", lambda q, n: [{"title": "T", "url": "https://a.example/", "content": "c"}]),
            (fd, "_chat_model", lambda named=None: "a/b"), (fd, "gguf_choice", lambda repo: ("x", "y")), (fd, "_wait_for_the_card", lambda *a: None),
            (fd, "_engine_news", lambda: ""), (fd, "_unseen", lambda *a: "The model was switched.\n\n"),
            (fd.LLAMA, "ensure", ensure or (lambda *a: 1)), *more):
        err = None
        try:
            fd.job_chat({"slot": slot, "caps": list(caps), "agent_text": "hi", "personality": "me", "instructions": "me",
                         "messages": messages or [{"role": "user", "text": "hi"}], **payload}, frames.append, cancel)
        except Exception as e:                           # noqa: BLE001
            err = e
    return types.SimpleNamespace(slot=slot, frames=frames, saw=saw, err=err, text=words(frames), turns=[x for x in lines if x.startswith("chat turn:")],
                                 closing=[f["v"] for f in frames if f.get("closing")])


def case_the_thinking_is_found_again():
    """The next answer has the thinking of the one before, whatever stood in that one beside the model's words."""
    def thinks(k, p, emit, end):
        p["_thought"].append(f"idea {k}")
        return LOOK if k < 2 else "Five."

    def nothing(k, p, emit, end):
        p["_thought"].append(f"idea {k}")
        return LOOK if k < 2 else ""

    def cut(k, p, emit, end):
        p["_thought"].append(f"idea {k}")
        end["finish"] = "length"
        return "More"

    def stops(k, p, emit, end):
        p["_thought"].append(f"idea {k}")
        if k == 2:
            cancel.set()
            return ""
        return LOOK
    for name, script in (("progress", thinks), ("wordless", nothing), ("cut", cut), ("stopped", stops)):
        cancel = threading.Event()
        a = chat_job(f"chat:mind-{name}", script, cancel, more=((fd.brain_agent, "SPOKE_S", -1),))
        check(not a.err and a.text.startswith("The model was switched."), f"{name}: {a.err!r} {a.text!r}")
        if name == "progress":
            check("Searched the Web" in a.text and a.text.endswith("Five."), f"it says how far it is: {a.text!r}")
        if name == "wordless":
            check("ended=empty" in a.turns[0], f"no words of the model is still that: {a.turns}")
        for text in {a.text, "".join(f["v"] for f in a.frames if f["t"] == "text" and not f.get("closing"))}:      # (a Stop in the open chat: the line never arrives)
            history = [{"role": "user", "text": "hi"}, {"role": "assistant", "text": text}, {"role": "user", "text": "and?"}]
            b = chat_job(f"chat:mind-{name}", lambda *_: "ok", messages=history)
            check(b.saw and any("idea" in (m.get("reasoning_content") or "") for m in b.saw[0]), f"{name}: found by {text!r}")
    plan = fd._Shown(lambda f: None, threading.Event())
    for f in ({"t": "text", "v": "On it"}, {"t": "plan", "v": {"say": "All of it", "actions": []}}, {"t": "text", "v": "late"}):
        plan.frame(f)
    check(plan.words == "All of it", "a plan's words stand for all")


def case_stopped_before_the_model():
    """Wherever a stop comes before the model is asked: a closing line, and one line in the log."""
    for why, says in (("cancelled", "Stopped."), ("replaced", "Stopped for a newer message.")):
        for where in ("hand-over", "card", "load", "load fails", "fitting", "no tools"):
            cancel = threading.Event()
            fd.ENDINGS[cancel] = {"why": None, "after": []}

            def stop(*a, **k):
                fd.ENDINGS[cancel]["why"] = why
                cancel.set()
                return 1
            loaded = []

            def load(*a):
                loaded.append(1)
                if where in ("load", "load fails", "no tools"):
                    stop()
                if where == "load fails":
                    raise fd.UserFacing("It could not be loaded.")
                return 1
            real = fd._fit_chat
            more = {"hand-over": [(fd, "_older_ends", stop)], "card": [(fd, "_wait_for_the_card", stop)],
                    "fitting": [(fd, "_fit_chat", lambda *a: (stop(), real(*a))[1])]}.get(where, [])
            a = chat_job(f"chat:early-{why}-{where.replace(' ', '')}", lambda *_: "", cancel, ensure=load, more=more,
                         caps=() if where == "no tools" else ("agent", "steps"))
            check([x.strip() for x in a.closing] == [says], f"{where}, {why}: {a.closing} {a.err!r}")
            check(len(a.turns) == 1 and f"ended={fd._ended(cancel)}" in a.turns[0], f"{where}, {why}: one line in the log: {a.turns}")
            check(where not in ("hand-over", "card") or not loaded, f"{where}: no model is loaded for it")
            if where != "no tools":
                b = chat_job(a.slot, lambda *_: "ok", messages=[{"role": "user", "text": "hi"}, {"role": "user", "text": "go on"}])
                check(says in b.saw[0][-1]["content"] and fd.ENDED_EARLY not in json.dumps(b.saw[0]),
                      f"{where}, {why}: the next answer knows it: {b.saw[0][-1]}")
                c = chat_job(a.slot, lambda *_: "ok", messages=[{"role": "user", "text": "hi"}])
                check(says not in json.dumps(c.saw[0]), f"{where}, {why}: the same message sent again starts clean")
    a = chat_job("chat:early-none", lambda *_: "ok")
    check(not a.closing and len(a.turns) == 1 and "ended=done" in a.turns[0], f"an ordinary one has no such line: {a.closing} {a.turns}")
    cancel = threading.Event()
    a = chat_job("chat:early-short", lambda *_: "ok", cancel, more=((fd, "_from_record", lambda *x: cancel.set()),))
    check(not a.closing and not a.turns, "one the whole chat was asked for is no answer")
    cancel = threading.Event()
    a = chat_job("chat:early-carry", lambda *_: "ok", cancel, more=((fd, "_older_ends", lambda *x: cancel.set()),), carry={"turn": "x"})
    check(not a.closing and not a.turns, "a turn that goes on by itself ends without a word")


def case_an_early_end_is_noted_once():
    """What was written down already stays: the calls of an answer the model began, and a newer message that is in the record."""
    cancel, say = threading.Event(), lambda i, text: {"role": "user", "text": text, "id": f"m{i}", "rev": "1"}

    def script(k, *_):
        if k:
            cancel.set()
            return ""
        return LOOK
    a = chat_job("chat:noted-once", script, cancel, messages=[say(1, "first")])
    rec = bm.RECORDS.chats["chat:noted-once"]
    check(len(a.closing) == 1 and [x["tool"] for x in rec.work[1]] == ["web_search", fd.ENDED_EARLY], f"an end the model's own loop noted: {rec.work}")
    chat_job("chat:noted-late", lambda *_: "ok", messages=[say(1, "first"), say(2, "second")])
    rec, cancel = bm.RECORDS.chats["chat:noted-late"], threading.Event()
    chat_job("chat:noted-late", lambda *_: "ok", cancel, messages=[say(1, "first")], more=((fd, "_older_ends", lambda *x: cancel.set()),))
    check([m.get("id") for m in rec.msgs if m["role"] == "user"] == ["m1", "m2"], f"the newer message stays in the record: {rec.msgs}")
    cancel = threading.Event()
    chat_job("chat:noted-gone", lambda *_: "ok", cancel, more=((fd, "_older_ends", lambda *x: (bm.RECORDS.forget({"chat:noted-gone"}), cancel.set())),))
    check("chat:noted-gone" not in bm.RECORDS.chats, "a chat that was deleted gets no record")


def case_an_early_end_is_on_the_disk():
    """The note is written at once, not with the next answer; a chat that is deleted meanwhile, or erased, gets none."""
    saved, real = [], bm.RECORDS.save
    more = lambda cancel, does=lambda: None: ((fd, "_older_ends", lambda *x: (does(), cancel.set())), (bm.RECORDS, "save", lambda rec: (saved.append((rec.chat, json.dumps(rec.work), list(fd.ANSWERS))), real(rec))))  # noqa: E731
    cancel = threading.Event()
    chat_job("chat:early-disk", lambda *_: "ok", cancel, more=more(cancel))
    check(len(saved) == 1 and fd.ENDED_EARLY in saved[0][1] and "chat:early-disk" in saved[0][2] and "chat:early-disk" not in fd.ANSWERS, f"written, as an answer that others wait for: {saved}")
    saved.clear()
    cancel = threading.Event()
    chat_job("chat:early-dead", lambda *_: "ok", cancel, more=more(cancel, lambda: bm.RECORDS.kill("chat:early-dead")))
    check(not saved and "chat:early-dead" not in fd.ANSWERS, f"none of a deleted chat: {saved}")


def case_a_tool_carries_the_mark():
    """A tool runs in a thread of its own: after an erase it is still known as one of the answer from before."""
    saw = []

    def call(self, name, args, *_):
        saw.append((threading.current_thread() is not main, fd.sec.before_erase()))
        fd.sec.erase_begins()
        saw.append(fd.sec.before_erase())
        return "Nothing.", False
    main = threading.current_thread()
    fd.sec.marked(chat_job)("chat:marked", lambda k, *_: "ok" if k else ("fetch", {"action": "list"}), more=((fd.fixer_hands.Hands, "call", call),))
    check(saw == [(True, False), True], f"the thread has the answer's mark: {saw}")


def case_stop_while_his_yes_is_carried_out():
    """Stop during what his yes started: one closing line, one line in the log, and the next answer knows of it."""
    for why, says in (("cancelled", "Stopped."), ("replaced", "Stopped for a newer message.")):
        cancel, slot, inside = threading.Event(), f"chat:his-yes-{why}", threading.Event()
        fd.ENDINGS[cancel] = {"why": None, "after": []}

        def approved(part, ctx, also=None):
            inside.set()
            time.sleep(1)
            ctx.emit({"t": "text", "v": "too late"})
            return "Exit code 0."

        def stops():
            inside.wait(10)
            fd.ENDINGS[cancel]["why"] = why
            cancel.set()
        fd.fixer_yes.ask(slot, [{"do": "terminal", "path": "a", "args": {"command": "npm test"}}], "?", "it", [], [])
        threading.Thread(target=stops, daemon=True).start()
        asked = [{"role": "user", "text": "run it"}, {"role": "assistant", "text": "?"}, {"role": "user", "text": "yes"}]
        a = chat_job(slot, lambda *_: "never", cancel, messages=asked, more=((fd.fixer_term, "approved", approved),))
        check(inside.is_set() and not a.err and not a.saw, f"{why}: it was carried out and stopped, and no model is asked: {a.err!r} {a.saw}")
        check([x.strip() for x in a.closing] == [says] and "too late" not in a.text, f"{why}: one closing line: {a.closing} {a.text!r}")
        check(len(a.turns) == 1 and f"ended={fd._ended(cancel)}" in a.turns[0], f"{why}: one line in the log: {a.turns}")
        b = chat_job(slot, lambda *_: "ok", messages=[*asked, {"role": "user", "text": "and now?"}])
        check(b.saw and says in b.saw[0][-1]["content"], f"{why}: the next answer knows it: {b.saw and b.saw[0][-1]}")


async def case_one_after_the_other():
    order, frames = [], []

    def first(p, emit, cancel):
        emit({"t": "text", "v": "Half"})
        cancel.wait(5)
        time.sleep(0.5)
        emit({"t": "text", "v": "\n\nStopped for a newer message.", "closing": True})
        emit({"t": "text", "v": "late"})
        order.append("first over")

    def turn(p, emit, cancel):
        order.append("second begins")
    loop = asyncio.get_running_loop()

    async def follow(job, into):
        async def send(f):
            into.append(f)
        await fd._watch(job, send, "me")

    def job(work):
        fd.JOBS["chat"] = work
        j = fd.Job("chat", {"slot": "chat:a", "ack": True, "messages": []}, "me")
        fd.QUEUE.start_side(j, loop)
        return j
    real, chat = fd.JOBS["chat"], fd.job_chat
    try:
        with logged() as lines, swapped((fd, "_chat_turn", turn), (fd, "_from_record", lambda *a: order.append("record opened") or True)):
            a, seen, seen_b = job(first), [], []
            follower = asyncio.create_task(follow(a, seen))
            await asyncio.sleep(0.2)
            b = job(chat)
            watcher = asyncio.create_task(follow(b, seen_b))
            await asyncio.sleep(0.1)
            state = json.loads((await fd.local_state(None)).text)
            check((state["chatting"], state["stopping"], fd.CHATS_ACTIVE) == (1, 1, 2), f"status tells the two apart: {state['chatting']} {state['stopping']}")
            await asyncio.wait_for(asyncio.gather(follower, watcher), 6)
        check(order == ["first over", "record opened", "second begins"], f"the new one starts once the old one is over: {order}")
        check([f["v"] for f in seen_b if f["t"] == "status"] == ["Stopping…"], f"and says so meanwhile: {seen_b}")
        check(words(seen) == "Half\n\nStopped for a newer message." and seen[-1]["t"] == "error" and {"t": "info", "stopped": "replaced"} in seen,
              f"the old one's last line still arrives, and nothing after it: {seen}")
        check(any(x.startswith("chat job stopped: replaced, running after") for x in lines), f"why and how old: {lines}")
        # one that doesn't let go
        order.clear()
        hold = threading.Event()
        with swapped((fd, "HAND_OVER_S", 0.4), (fd, "_chat_turn", turn), (fd, "_from_record", lambda *a: True)):
            a = job(lambda p, emit, cancel: hold.wait(10))
            await asyncio.sleep(0.05)
            fd.QUEUE.cancel(a)                           # his Stop, then a new message
            began = time.monotonic()
            b = job(chat)
            while b.state == "running" and time.monotonic() - began < 5:
                await asyncio.sleep(0.02)
            check(order == ["second begins"] and 0.3 < time.monotonic() - began < 2, "never waited for without a limit")
            # replaced while it still waits
            order.clear()
            c = job(chat)
            await asyncio.sleep(0.05)
            d = job(chat)
            while d.state == "running" and time.monotonic() - began < 8:
                await asyncio.sleep(0.02)
            check(order == ["second begins"] and c.state == "gone", f"only the newest one is answered: {order}")
            hold.set()
            await asyncio.sleep(0.1)
    finally:
        fd.JOBS["chat"] = real
    check(fd.CHATS_ACTIVE == 0 and all(j.state != "running" for j in fd.QUEUE.side), "nothing is left running")


def case_his_yes():
    """What his yes starts is shown and logged before it is done."""
    when = []
    out: list = []

    class Emit(list):
        def append(self, f):
            when.append((f["t"], f["v"]["title"] if f["t"] == "step" else f.get("v")))
            super().append(f)
    out = Emit()
    parts = [{"do": "terminal", "command": SECRET, "args": {"command": SECRET}}]

    class Hands:
        shows = None

        def answer(self, text, ask, always):
            fy.close(ask["id"])
            when.append(("runs", ""))
            self.shows(*fh._call_of(parts[0]))("Exit code 0 after 1.0 s.\n\n1: ok")
            return True
    for caps, steps in ((["agent", "steps"], ["Running a Command", "Ran a Command"]), (["agent"], [])):
        when.clear()
        fy.ask("chat:yes", parts, "**Run this?**", "a command", [], [])
        with logged() as lines, swapped((fd, "_hands", lambda *a, **k: Hands()), (Hands, "shows", staticmethod(lambda n, a: lambda s: None))):
            fd._chat_turn({"slot": "chat:yes", "caps": caps, "messages": [{"role": "user", "text": "yes"}]}, out.append, threading.Event())
        check([x[1] for x in when if x[0] == "step"] == steps, f"{caps}: {when}")
        check(when[0] == ("status", "Working…") and (not steps or when.index(("step", steps[0])) < when.index(("runs", ""))), f"shown before it runs: {when}")
        mine = [x for x in lines if x.startswith("his answer:")]
        check(len(mine) == 2 and mine[0] == "his answer: yes to terminal" and mine[1].startswith("his answer: yes to terminal done in ") and SECRET not in str(lines),
              f"a line before and after, no words: {mine}")

    class Asks(Hands):
        def answer(self, text, ask, always):             # things have changed: the question again
            fy.close(ask["id"])
            return True
    when.clear()
    fy.ask("chat:yes", parts, "**Run this?**", "a command", [], [])
    with swapped((fd, "_hands", lambda *a, **k: Asks())):
        fd._chat_turn({"slot": "chat:yes", "caps": ["steps"], "messages": [{"role": "user", "text": "yes"}]}, out.append, threading.Event())
    check([x[1] for x in when if x[0] == "step"] == ["Running a Command", "Waits for Your Yes"], f"a step never claims what was not done: {when}")
    with logged() as lines:
        with contextlib.suppress(fd.UserFacing):
            fd._chat_turn({"slot": "chat:none", "messages": [{"role": "user", "text": "yes"}]}, out.append, threading.Event())
    check(not any(x.startswith("his answer:") for x in lines), "a yes to nothing is an ordinary message")


def case_what_his_yes_brought():
    """The agent hears it (12-27: it got his message as he had typed it, a bare yes), and the record keeps his own words."""
    class Yes(str):
        approved = True
    with swapped((fy, "owner_said", lambda *a: Yes("Not installed: " + SECRET))):
        a = chat_job("chat:brought", lambda *_: "ok", messages=[{"role": "user", "text": "yes"}], agent_text="yes")
    check(SECRET in a.saw[0][-1]["content"] and SECRET not in json.dumps(bm.RECORDS.chats["chat:brought"].msgs), f"{a.saw} {a.err}")


async def case_it_carries_on_by_itself():
    """12-27: a change to its own code went back. The computer begins an answer in that chat, once, as a reply that waits for the phone."""
    fs, fu, loop = fd.fixer_self, fd.fixer_update, asyncio.get_running_loop()
    saw, asked, hold = [], [], threading.Event()
    hold.set()

    def model(p, emit, cancel, port):
        saw.append(p["_raw"])
        hold.wait(10)
        emit({"t": "text", "v": "I put it right."})
        return "I put it right.", []

    def went_back(slot, **more):
        """What stands in the book when the version before runs again: the install was handed over from a message of his."""
        sent = {"slot": slot, "mode": "default", "mode_level": 0, "model": "slot:Default", "caps": ["agent", "steps", "carry"], "personality": "me", "vault": SECRET,
                "messages": [{"role": "user", "text": "change yourself\n(a photo is open)"}, {"role": "assistant", "text": "Ready."}, {"role": "user", "text": "yes"}],
                "_loop": loop, "_phone": "me", **more}
        fs._go(slot, fs._yes(fs._scope()), "c1", fd._how(sent))
        fu._outcome("went_back", "it did not answer", cand="c1")

    async def settled(s=6):
        await asyncio.sleep(0.05)                        # (a watch is started on the loop)
        end = time.monotonic() + s
        while (not fd.TRIES_WATCH.done() or fs.RUNS_NOW) and time.monotonic() < end:
            await asyncio.sleep(0.02)
    mine = lambda: [j for j in fd.QUEUE.side if j.op == "chat"]  # noqa: E731
    fd.KEYSTORE, keys = types.SimpleNamespace(get=lambda phone: b"k" if phone == "me" else None), fd.KEYSTORE
    was, wake, runner = fd.QUEUE.loop, fd.QUEUE.wake, fd.queue_runner(None)
    try:
        with logged(), swapped(
                (fu, "spawn_kernel", lambda c: asked.append(c) or 1), (fd, "TRIES_LOOK_S", 0.05), (fd, "_chat_llama_once", model), (fd.LLAMA, "vision", True),
                (fd, "_prompt_tokens", lambda *a, **k: (100, True)), (fd, "_chat_model", lambda named=None: "a/b"), (fd, "gguf_choice", lambda repo: ("x", "y")),
                (fd, "_wait_for_the_card", lambda *a: None), (fd, "_engine_news", lambda: ""), (fd, "_unseen", lambda *a: ""), (fd.LLAMA, "ensure", lambda *a: 1)):
            check(fd._how({"slot": "chat:a", "caps": ["agent"]}) == {}, "an app that does not take replies by themselves gets none")
            went_back("chat:Mine")
            how = fy.mends()["chat:Mine"]["how"]
            check(how["asked"] == "change yourself" and how["phone"] == "me" and how["caps"] == ["agent", "steps"] and SECRET not in json.dumps(how), f"what is kept for it: {how}")
            # the server starts again on the version before; not beside an answer to him
            fd.CHATS_ACTIVE += 1
            await runner.__anext__()
            await asyncio.sleep(0.4)
            check(not mine() and fy.mends()["chat:Mine"]["next"] == "say", "his own chats go first")
            fd.CHATS_ACTIVE -= 1
            await settled()
            jobs = mine()
            check(len(jobs) == 1 and (jobs[0].slot, jobs[0].phone, jobs[0].state) == ("chat:Mine", "me", "ready") and len(saw) == 1, f"one answer, in that chat, for that phone: {jobs}")
            got = []

            async def send(f):
                got.append(f)
            await fd._watch(jobs[0], send, "me", reattach=True)
            check("I put it right." in words(got) and any(f["t"] == "agent" for f in got), f"it waits for the phone, as any reply does: {got}")
            said = saw[0][-1]["content"]
            check("it did not answer" in said and "try 1 of 3" in said and "change yourself" in said and "I wrote nothing just now" in said, f"it is told why, and what he had asked for: {said}")
            check("chat:mine" not in bm.RECORDS.chats, "no message of his is made up in the chat's record")
            fd._watch_tries()
            await settled()
            check(len(mine()) == 1 and len(fy.mends()) == 1, "once, and in no other chat")
            # each time it goes back again: one more
            rec = fy.mends()["chat:Mine"]
            check("how" not in rec, "what it was begun with is not kept any longer")
            fs._go("chat:Mine", rec, "c2", how)
            fu._outcome("went_back", "again", cand="c2")
            await settled()                              # (the hand-over itself set the server looking)
            check(len(saw) == 2 and "try 2 of 3" in saw[1][-1]["content"] and len(fy.mends()["chat:Mine"]["runs"]) == 2, f"again after the next one: {len(saw)}")
            for j in mine():
                fd.QUEUE.ack(j)
            # he writes meanwhile: his message goes first, as with any answer that is running, and that one is not begun again
            hold.clear()
            went_back("chat:Meanwhile")
            await asyncio.sleep(0.6)
            check(len(saw) == 3 and fs.RUNS_NOW == {"chat:Meanwhile"}, "it runs")
            job = fd.Job("chat", {"slot": "chat:Meanwhile", "ack": True, "caps": ["agent"], "agent_text": "hi", "messages": [{"role": "user", "text": "hi"}],
                                  "personality": "me", "_loop": loop, "_phone": "me"}, "me")
            fd.QUEUE.start_side(job, loop)
            await asyncio.sleep(0.1)
            hold.set()
            await settled()
            while job.state == "running":
                await asyncio.sleep(0.02)
            check(len(saw) == 4 and "did NOT stay" in saw[3][-1]["content"] and "Fix the copy only if I ask" in saw[3][-1]["content"], f"his message is answered, and he is told: {saw[-1][-1]}")
            fd._watch_tries()
            await settled()
            check(len(saw) == 4, "nothing more by itself")
            # not for a phone that is not paired any more, nor in a chat that went to another mode; nor again when it could not be answered
            went_back("chat:Unpaired", _phone="gone")
            await settled()
            check(len(saw) == 4 and fy.mends()["chat:Unpaired"]["next"] == "tell", "a phone that is gone")
            fd.ROOMS["chat:moved"] = {"phone": "me", "mode": "private", "at": time.time()}
            went_back("chat:Moved")
            await settled()
            check(len(saw) == 4 and fy.mends()["chat:Moved"]["next"] == "tell", "a chat of another mode now")
            with swapped((fd, "_model_settings", lambda *a, **k: {"tools": False})):
                went_back("chat:Toolless")
                await settled()
            check(len(saw) == 4 and fy.mends()["chat:Toolless"]["next"] == "tell", "a model that has no tools")
            with swapped((fd.LLAMA, "ensure", lambda *a: 1 / 0)):
                went_back("chat:Broke")
                await settled()
            fd._watch_tries()
            await settled()
            check(len(saw) == 4 and fy.mends()["chat:Broke"]["next"] == "tell", "one that failed is left for his next message")
            check(len(asked) == 7 and all(c[0] == "apply" for c in asked), f"and nothing else was started: {asked}")
    finally:
        async for _ in runner:                           # (what it does when the server ends)
            pass
        fd.KEYSTORE, fd.QUEUE.loop, fd.QUEUE.wake = keys, was, wake


async def case_a_stopped_call_again():
    """12-27: a rule of its own stopped a call, and a change of that rule went in. The computer asks him "Try again" by itself, and his yes makes the call
    once, with no model either time."""
    fs, fu, loop = fd.fixer_self, fd.fixer_update, asyncio.get_running_loop()
    calls, said, hold = [], [], threading.Event()
    hold.set()
    args = {"id": "a/b/comfyui", "reason": "r"}

    class Shop:
        still = asks = False
        tool_names = {"suggest_skill"}

        def meant(self, ident):
            return {"id": ident, "digest": "0", "source": "kit"}

        def handle(self, name, a, slot, emit):
            calls.append((name, a, slot, {x.get("next") for x in fy.stops(slot)}))
            hold.wait(10)
            if self.still:
                return fs.stopped(slot, name, a, "Not offered.", ("skill_store.py", "_policy"), "It shows signs", shown="run.md line 4: x")
            if self.asks:
                fy.ask(slot, [{"do": "skill", "item": a["id"], "request": {"id": a["id"], "name": "comfyui", "commit": "0" * 40, "digest": "0", "dangers": 0}}], "Add it?", "Add it?", [], [])
                emit({"t": "text", "v": "**Add the skill?** Reply **yes** or **no**."})
                return "He has been shown the skill."
            return "The skills catalogue couldn't be used (OSError)."
    shop = Shop()

    def went_in(slot, tool="suggest_skill", a=args, result="installed", source="", rule="skill_store.py", **more):
        """What stands in the book when the new version runs: the call was stopped, and the change of its rule was handed over from a message of his."""
        me = fs.Turn(slot, "install the comfyui skill", lambda f: None, mends=True)
        (fu.ROOT / rule).write_text("def _policy():\n    return 1\n", encoding="utf-8")
        fs.stopped(slot, tool, a, "Not offered.", (rule, "_policy"), "It shows signs", label="Add the skill comfyui", source=source, me=me,
                   thing=shop.meant(a["id"]) if tool == "suggest_skill" else None)
        fu.work_clear()
        fu.work_write(rule, "def _policy():\n    return 2\n", by=slot)
        sent = {"slot": slot, "mode": "default", "mode_level": 0, "model": "slot:Default", "caps": ["agent", "steps", "carry"], "personality": "me",
                "messages": [{"role": "user", "text": "yes"}], "_loop": loop, "_phone": "me", **more}
        fs._go(slot, fs._yes(fs._scope(), 0, fs._then(slot)), "c1", fd._how(sent))
        if result == "installed":
            (fu.ROOT / rule).write_text(fu.work_read(rule), encoding="utf-8")
        fu._outcome(result, "", cand="c1", files=[rule])

    async def settled(s=6):
        await asyncio.sleep(0.05)
        end = time.monotonic() + s
        while (not fd.TRIES_WATCH.done() or fs.AGAIN_NOW or fs.RUNS_NOW) and time.monotonic() < end:
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)

    async def shown(slot) -> str:
        got = []

        async def send(f):
            got.append(f)
        job = next(j for j in fd.QUEUE.side if j.op == "chat" and j.slot == slot)
        await fd._watch(job, send, "me", reattach=True)
        fd.QUEUE.ack(job)
        said.append(got)
        return words(got)

    def reply(word, slot, came=None) -> str:
        """His message, as the server takes it; `came`: when it came in."""
        got = []
        try:
            fd._chat_turn({"slot": slot, "mode": "default", "mode_level": 0, "model": "slot:Default", "caps": ["agent", "steps", "carry"], "personality": "me",
                           "messages": [{"role": "user", "text": word}], "_phone": "me", "_came": came or time.time()}, got.append, threading.Event())
        except fd.UserFacing as e:                       # (it answered nothing, so it went on to a chat model, and there is none here)
            return f"to the model: {e}"
        return words(got)
    real = fd._skills

    def skills(*a, **k):
        got = real(*a, **k)
        got.shop = shop
        return got
    fd.KEYSTORE, keys = types.SimpleNamespace(get=lambda phone: b"k" if phone == "me" else None), fd.KEYSTORE
    was, wake, runner = fd.QUEUE.loop, fd.QUEUE.wake, fd.queue_runner(None)
    try:
        with logged(), swapped((fu, "spawn_kernel", lambda c: 1), (fd, "TRIES_LOOK_S", 0.05), (fd, "_skills", skills),
                               (fd, "_chat_llama_once", lambda *a: calls.append("a model") or ("", [])), (fd.LLAMA, "ensure", lambda *a: calls.append("a model") or 1)):
            shop.asks = True
            went_in("chat:Skill")
            # the server starts again, on the new version; not beside an answer to him
            fd.CHATS_ACTIVE += 1
            await runner.__anext__()
            await asyncio.sleep(0.4)
            check(not calls and fy.stops("chat:Skill")[0]["next"] == "run", "his own chats go first")
            fd.CHATS_ACTIVE -= 1
            await settled()
            check(calls == [("suggest_skill", args, "chat:Skill", {"now"})], f"the skill is shown for his yes, once, and no model: {calls}")
            text = await shown("chat:Skill")
            check("**Installed:** desktop/skill_store.py" in text and "**Try again:** Add the skill comfyui from `a/b/comfyui`?" in text
                  and text.index("**Try again:**") < text.index("**Add the skill?**"), f"what he sees, waiting for the phone: {text}")
            check(any(f["t"] == "agent" for f in said[-1]) and any(f["t"] == "step" for f in said[-1]), "with its step")
            s, asks = fy.stops("chat:Skill")[0], fy.open_asks("chat:Skill")
            check(s["next"] == "ask" and "how" not in s and len(asks) == 1 and asks[0]["what"] == "Try again: Add the skill comfyui from a/b/comfyui?"
                  and asks[0]["parts"][0]["do"] == "skill", f"one question, the skill's own, named with the whole source: {s} {asks}")
            check(fs.is_outside("chat:Skill") and fu.outcome()["seen"] and fs.outcome_note("chat:Skill") == "", "told once")
            fs.AGAIN_NOW.clear()                         # (another start)
            fd._watch_tries()
            await settled()
            check(len(calls) == 1, "never twice, a restart or not")
            fy.close(asks[0]["id"])                      # (answered)
            fd._watch_tries()
            await settled()
            check(fy.stops("chat:Skill")[0]["result"] == "you were asked" and len(calls) == 1, "and noted")
            # stopped again: why, and it ends there
            shop.still = True
            went_in("chat:Still")
            await settled()
            text = await shown("chat:Still")
            s = fy.stops("chat:Still")[0]
            check("**Stopped again:** It shows signs." in text and "run.md line 4: x" in text and "Nothing more is tried." in text and s["over"] and len(calls) == 2, f"a second refusal stops: {text} {s}")
            check(not fy.open_asks("chat:Still") and not fy.mends().get("chat:Still"), "no question and no further change comes of it")
            fd._watch_tries()
            await settled()
            check(len(calls) == 2, "nothing more by itself")
            # it did not work for another reason
            shop.still = shop.asks = False
            went_in("chat:Down")
            await settled()
            text = await shown("chat:Down")
            check("**Not done:** The skills catalogue couldn't be used" in text and fy.stops("chat:Down")[0]["result"] == "it did not work", f"told: {text}")
            # the hands: nothing before his yes, then the same rules, and the link as he gave it
            n = len(calls)
            link = {"action": "get", "link": "https://127.0.0.1/a.bin"}
            went_in("chat:Fetch", "fetch", link, source="him", rule="fixer_fetch.py")
            tried = []
            with swapped((fh.OF["fetch"], "look_up", lambda *a: tried.append(a) or (_ for _ in ()).throw(fd.fixer_fetch.ruled(fh.OF["fetch"].Trouble("only whole https links can be fetched"))))):
                await settled()
                text = await shown("chat:Fetch")
                check("**Try again:** Download from this link?\n`https://127.0.0.1/a.bin`" in text and not tried and fy.stops("chat:Fetch")[0]["next"] == "ask", f"it only asks: {text}")
                check(not any(f["t"] == "_asked" for f in said[-1]) and fy.open_asks("chat:Fetch")[0]["sent"] > 0, "noted as at the phone, and the note is not sent")
                text = reply("yes", "chat:Fetch")
            check("**Trying again:** Download" in text and "**Stopped again:**" in text and tried and fy.stops("chat:Fetch")[0]["over"], f"on his yes a download meets every rule again: {text}")
            # a yes that was on its way before the question got to the phone is about something else
            went_in("chat:Early", "fetch", link, source="him", rule="fixer_fetch.py")
            await settled()
            early = time.time()
            check(reply("yes", "chat:Early", early).startswith("to the model") and fy.stops("chat:Early")[0]["next"] == "ask" and fy.open_asks("chat:Early"),
                  "not before the phone has it")
            await asyncio.sleep(0.05)
            await shown("chat:Early")
            check(reply("yes", "chat:Early", early).startswith("to the model") and fy.stops("chat:Early")[0]["next"] == "ask", "nor one sent before it got there")
            await asyncio.sleep(0.05)
            check("Dropped." in reply("no", "chat:Early"), "one that came after it does")
            went_in("chat:No", "fetch", link, source="him", rule="fixer_fetch.py")
            await settled()
            await shown("chat:No")
            check("Dropped." in reply("no", "chat:No") and fy.stops("chat:No")[0]["result"] == "you said no" and len(tried) == 1, "his no")
            # not when the change went back; not for a phone that is gone; what the computer does not repeat is left to the chat
            went_in("chat:Back", result="stuck")
            await settled()
            check(len(calls) == n and not fy.stops("chat:Back")[0]["next"], "only after it is in for good")
            went_in("chat:Gone", _phone="gone")
            await settled()
            check(len(calls) == n and fy.stops("chat:Gone")[0]["next"] == "say", "a phone that is gone")
            went_in("chat:Command", "terminal", {"command": "x"})
            await settled()
            check(len(calls) == n and not fy.open_asks("chat:Command") and "Don't make that call unless my message asks" in fs.outcome_note("chat:Command"), "a command is left to the chat")
            went_in("chat:Listing", "fetch", {"action": "drop", "item": "x"})
            await settled()
            check(len(calls) == n and not fy.open_asks("chat:Listing") and fy.stops("chat:Listing")[0]["next"] == "say", "and so is anything of fetch but get")
            # cut off while it is at it: told, and not made again
            hold.clear()
            shop.asks = True
            went_in("chat:Cut")
            await asyncio.sleep(0.6)
            check(fs.AGAIN_NOW == {"chat:Cut"} and fy.stops("chat:Cut")[0]["next"] == "now" and fs.outcome_note("chat:Cut") == "", "it is at it")
            now = fy.stops("chat:Cut")[0]
            hold.set()
            await settled()
            fy.keep_stop("chat:Cut", now)                # (as the book is when the server ended in the middle)
            fd._watch_tries()
            await settled()
            check(len(calls) == n + 1 and "was cut off" in fs.outcome_note("chat:Cut") and fs.outcome_note("chat:Cut") == "", "said once, not made again")
            # the chat is deleted meanwhile
            went_in("chat:Deleted", result="stuck")
            check(fy.forget({"chat:deleted"}) and not fy.stops("chat:Deleted"), "with the chat goes what was stopped in it")
            check("a model" not in calls, "no model anywhere")
    finally:
        async for _ in runner:
            pass
        fd.KEYSTORE, fd.QUEUE.loop, fd.QUEUE.wake = keys, was, wake


async def case_only_the_computer_can():
    """A phone can't send a message as one that the computer began, on either way in."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    key, got = os.urandom(32), []
    app = web.Application()
    app.router.add_post("/v1/{op}", fd.handle)
    real = fd.JOBS["chat"]
    came, asked = [], []
    fd.JOBS["chat"] = lambda p, emit, cancel: (got.append({k for k in p if k.startswith("_")}), came.append(p["_came"]), emit({"t": "_asked", "v": "q1"}))
    try:
        with swapped((fd.KEYSTORE, "get", lambda phone: key), (fd.KEYSTORE, "pending", lambda phone: False), (fy, "delivered", asked.append)):
            async with TestClient(TestServer(app)) as client:
                for more in ({"background": True}, {}):
                    stamp = str(int(time.time()))
                    r = await client.post("/v1/chat", data=fd.seal(key, json.dumps({"slot": "chat:x", "messages": [], "_alone": 5.0, "_again": "x", "_came": 9e12, **more}).encode(), f"{fd.PROTOCOL}|chat|p1|{stamp}".encode()),
                                          headers={"X-Fixer-Phone": "p1", "X-Fixer-Time": stamp})
                    await r.read()
    finally:
        fd.JOBS["chat"] = real
    check(len(got) == 2 and not any({"_alone", "_again"} & k for k in got), f"{got}")
    check(len(came) == 2 and all(abs(time.time() - x) < 60 for x in came) and asked == ["q1", "q1"], f"when it came is the server's word: {came} {asked}")


async def case_a_question_arrives_with_its_frame():
    """A question that a kept message carries reached the phone when that message did: its own phone, live and when it connects again. The mark is
    not sent."""
    fd.QUEUE.loop = asyncio.get_running_loop()
    for phone, counts in (("me", True), ("other", False)):
        job, got, sent = fd.Job("work", {"slot": "chat:a"}, "me"), [], []

        async def send(o):
            sent.append(o)
        job.state = "running"
        job.publish({"t": "info", "hunt": "asked before", "_q": "w1"})
        with swapped((fy, "delivered", got.append)):
            watch = asyncio.create_task(fd._watch(job, send, phone, reattach=True))
            await asyncio.sleep(0.1)
            job.publish({"t": "info", "hunt": "asked now", "_q": "w2"})
            job.publish({"t": "_asked", "v": "w3"})
            for q in list(job.subs):
                q.put_nowait(fd._END)
            await asyncio.wait_for(watch, 20)
        words = [o.get("hunt") for o in sent if o.get("t") == "info"]
        check(words == ["asked before", "asked now"] and not any("_q" in o or o.get("t") == "_asked" for o in sent), f"{phone}: {sent}")
        check(got == (["w1", "w2", "w3"] if counts else []), f"{phone}: {got}")


async def main():
    for case in (case_refusals, case_pictures_wait_for_the_card, case_how_a_reply_ends, case_a_failed_round, case_cut_for_size, case_stopped,
                 case_only_asked, case_the_thinking_is_found_again, case_stopped_before_the_model,
                 case_an_early_end_is_noted_once, case_an_early_end_is_on_the_disk, case_a_tool_carries_the_mark, case_stop_while_his_yes_is_carried_out,
                 case_his_yes, case_one_after_the_other, case_what_his_yes_brought, case_it_carries_on_by_itself, case_a_stopped_call_again, case_only_the_computer_can,
                 case_a_question_arrives_with_its_frame):
        try:
            if asyncio.iscoroutinefunction(case):
                with swapped((fd, "_local_ok", lambda r: True)):
                    await case()
            else:
                case()
        except Exception as e:                           # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(False, f"{case.__name__} stopped: {e.__class__.__name__}")


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
