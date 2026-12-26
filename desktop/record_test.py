"""Checks of the long chat (12-25): the computer's record of a chat, the front that stays put, what is left out of a chat that
is too long, look_back, and deleting while an answer is being written. Fakes only: no engine, no card.

    python desktop/run_tests.py record
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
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

# ---------------------------------------------------------------- 3. size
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

left = [f for f in Path(HOME).rglob("*") if f.is_file() and MARK.encode() in f.read_bytes()]
check(not left and not any(MARK in x for x in logged), f"nothing of a chat is written or logged: {left}")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
