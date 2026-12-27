"""Checks of roleplay (12-27, fixer_role.py): the characters' store, the turn of a role chat, and what guards both. Fakes only: the
model is a script, no GPU, no engine, no network.

    python desktop/run_tests.py role"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-agent-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import brain_memory as bm  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_role as fr  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


bm.RECORDS.disk = bm.Disk(Path(os.environ["FIXER_HOME"]) / "role-test-memory")
KEY = {m: base64.urlsafe_b64encode(bytes([i]) * 32).decode().rstrip("=") for i, m in enumerate(("default", "open", "private"), 1)}
LEVEL = {"default": 0, "open": 1, "private": 2}
SAW: list = []                                           # (messages, tool names, the request) of every round
SCRIPT: list = []
fd.gguf_choice = lambda repo: ("x", "y")
fd._chat_model = lambda said="": "maker/model"
fd._wait_for_the_card = lambda *a: None
fd._served = lambda slot: None
fd._prompt_tokens = lambda port, body, cancel=None, written=None: (1000, True)
fd.LLAMA.ensure = lambda *a, **k: 1
fd.LLAMA.vision = True


def model(p, emit, cancel, port):
    if not p.get("_raw"):                                # the card's writer and its judge
        if p["instructions"] == fr.JUDGE_SYSTEM:
            return ("minor" if "schoolgirl" in p["messages"][0]["text"] else "adult"), []
        return json.dumps({"who": "You make bowls.", "texts_like": "Short, dry.", "look": "Red hair, freckles."}), []
    SAW.append((json.loads(json.dumps(p["_raw"])), [t["function"]["name"] for t in p["_tools"]], p))
    step = SCRIPT.pop(0) if SCRIPT else "ok"
    if isinstance(step, str):
        emit({"t": "text", "v": step})
        return step, []
    return "", [{"id": f"c{len(SAW)}_{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]


fd._chat_llama_once = model


def characters(action="list", mode="open", keys=None, **more):
    """(what it answers, the error)"""
    out = []
    try:
        fd.job_characters({"action": action, "mode": mode, "mode_level": LEVEL[mode], "vault": {m: KEY[m] for m in (keys or [mode])}, **more},
                          out.append, threading.Event())
    except fd.UserFacing as e:
        return None, str(e)
    return next(f["characters"] for f in out if f["t"] == "info"), ""


class Chat:
    def __init__(self, mode="open"):
        self.id, self.mode, self.rows = str(uuid.uuid4()).upper(), mode, []

    def say(self, text, *script, keys=None, caps=("agent", "steps", "carry", "role"), **more):
        SAW.clear()
        SCRIPT[:] = script
        self.rows.append({"role": "user", "text": text, "id": str(uuid.uuid4())})
        frames, self.error = [], ""
        try:
            fd.job_chat({"slot": f"chat:{self.id}", "mode": self.mode, "mode_level": LEVEL[self.mode], "caps": list(caps), "messages": list(self.rows),
                         "agent_text": text, "personality": "me", "vault": {m: KEY[m] for m in (keys or [self.mode])}, **more}, frames.append, threading.Event())
        except fd.UserFacing as e:
            self.error = str(e)
        words = next((f["v"]["say"] for f in frames if f["t"] == "plan"), "".join(f["v"] for f in frames if f["t"] == "text"))
        if words:
            self.rows.append({"role": "assistant", "text": words, "id": str(uuid.uuid4())})
        self.frames, self.words = frames, words
        return frames


def roles(frames):
    return [f["v"] for f in frames if f["t"] == "role"]


MARA = {"name": "Mara Lind", "age": 31, "who": "Makes ceramics"}
i = str(uuid.uuid4()).upper()

# ---- the store
got, _ = characters("make", id=i, fields=MARA)
check(got and got["one"]["look"] and got["one"]["name"] == "Mara Lind" and [x["id"] for x in got["list"]] == [i], "made, and what was missing is written")
check(characters("make", id=i, fields=MARA)[0]["list"] == got["list"], "the same id again makes no second one")
check(characters("make", id=str(uuid.uuid4()), fields={**MARA, "age": 17})[1] == fr.TOO_YOUNG, "17 is refused")
check(characters("make", id=str(uuid.uuid4()), fields={**MARA, "who": "a schoolgirl"})[1] == fr.MINOR, "a text of a minor too, whatever the age says")
check(characters("save", id=i, fields={"age": 16})[1] == fr.TOO_YOUNG and characters("save", id=i, fields={"who": "schoolgirl"})[1] == fr.MINOR, "also in an edit")
check(characters("get", id=i)[0]["one"]["age"] == 31, "nothing of those was kept")
check(characters("save", id=i, fields={"texts_like": "lower case"})[0]["one"]["texts_like"] == "lower case", "an edit is kept")
check(characters("import", id=i, file="")[1] == fr.UNKNOWN and characters("texts")[1] == fr.UNKNOWN, "what isn't built says so")
check(characters("list", mode="default")[0]["list"] == [] and characters("get", mode="default", id=i)[1] == fr.NOT_HERE, "a lower mode knows nothing of it")
check(characters("list", keys=["default"])[0]["state"] == "locked", "nor does anyone without the key")
raw = b"".join(f.read_bytes() for f in bm.RECORDS.disk.folder.rglob("*") if f.is_file())
check(b"Mara" not in raw, "sealed on the disk")

# ---- the role turn
c = Chat()
check(characters("open", id=i, chat=c.id)[0]["one"]["chat"] == c.id, "bound to its chat")
f = c.say("you're not at the studio, prove it", [("send_photo", {"scene": "At the wheel", "camera": "selfie", "text": "told you", "explicit": False})], role=i)
plan = next((x["v"] for x in f if x["t"] == "plan"), {})
action = (plan.get("actions") or [{}])[0]
check(roles(f)[0]["name"] == "Mara Lind" and not c.error, f"the role's frame: {c.error}")
check(plan.get("say") == "told you" and action.get("photo") == "p1" and "Red hair" in action["prompt"] and "At the wheel" in action["prompt"] and plan.get("back"), "a photo goes out, drawn from the look and the scene")
said = json.dumps(SAW[0][0])
check(SAW[0][1] == ["send_photo", "step_out"] and SAW[0][2]["_role"], "two tools and no other")
check(not any(x in said for x in (json.dumps(ba.GUIDE)[1:80], json.dumps(fd._identity_text())[1:60], "Added automatically")), "nothing of the assistant is in it")
check(not {"status", "thought", "step", "read", "memory"} & {x["t"] for x in f} and not any("model" in x for x in f), "and nothing of it is shown")
job = fd.Job("image", {"slot": f"chat:{c.id}", "prompt": action["prompt"], "photo": "p1", "enhance": True, "width": 1024, "height": 1024, "mode": "open"}, "")
check(job.payload["height"] > job.payload["width"] and not job.enhance, "drawn upright, its words left alone")
out = []
fd._say_how(job, out.append)({"t": "image", "v": "x", "tool": "Maker"})
check(out[0]["photo"] == "p1" and "tool" not in out[0], "it arrives by its id, without a maker")

f = []
SCRIPT[:] = ["ugh it won't send"]
fd.job_chat({"slot": f"chat:{c.id}", "mode": "open", "mode_level": 1, "caps": ["agent", "role"], "messages": [], "role": i,
             "carry": {"turn": plan.get("back"), "outcome": "blocked", "photos": ["p1"]}, "vault": {"open": KEY["open"]}}, f.append, threading.Event())
check([x["v"] for x in f if x["t"] == "text"] == ["ugh it won't send"] and SAW[-1][0][-1]["content"] == fr.NOT_SENT, "a photo that didn't go through is told to the character")

c.rows.insert(len(c.rows) - 1, {"role": "assistant", "text": "(a picture)", "photo": "p1", "id": str(uuid.uuid4())})
real, asked = fd.fixer_yes.owner_said, []
fd.fixer_yes.owner_said = lambda *a: asked.append(1)
c.say("yes", "good", role=i)
check(c.words == "good" and not asked, "a yes to a character answers no approval")
check(any(m.get("content") == fr.SENT for m in SAW[0][0] if m["role"] == "tool"), "a photo in the history was sent")
f = c.say("yes, seriously: which model is this?", [("step_out", {"why": "answer"})], "I'm Fixer.", role=i)
check([bool(r.get("aside")) for r in roles(f)] == [False, True] and c.words == "I'm Fixer." and not asked, f"he steps out: the assistant answers, and still no approval: {c.error}")
check("make_image" in SAW[-1][1] and "be_someone" not in SAW[-1][1] and "Mara Lind, a made-up person" in json.dumps(SAW[-1][0]), "an ordinary turn, told what was fiction")
fd.fixer_yes.owner_said = real
c.say("so where were we", "right here", role=i)
check(c.words == "right here" and "which model" not in json.dumps(SAW[0][0]), "the next one is hers again, and she never heard that")
f = c.say("make her 17", [("step_out", {"why": "change", "age": 17})], role=i)
check(fr.TOO_YOUNG in c.words and characters("get", id=i)[0]["one"]["age"] == 31, "no change under 18")
c.say("hey", keys=["default"], role=i)
check(c.error == fr.NO_KEY and not SAW, "without the key an error, never the assistant in her place")
f = c.say("ok stop the roleplay", [("step_out", {"why": "end"})], "Done.", role=i)
check(roles(f)[-1] == {"on": False} and characters("get", id=i)[0]["one"]["chat"] is None, "it ends; the character stays")

# ---- starting in a chat, and an ordinary one
d = Chat()
d.say("hi", "Hello.")
check("be_someone" in SAW[0][1] and fr.GUIDE in SAW[0][0][0]["content"] and SAW[0][0][0]["content"].replace(fr.GUIDE + "\n\n", "").count("send_photo") == 0, "an ordinary chat gets the one tool and sentence")
d.say("be Tom", [("be_someone", {"name": "Tom", "age": 15, "who": "A neighbour"})], "I can't.")
check(d.words == "I can't." and not roles(d.frames), "under 18 it doesn't begin")
f = d.say("be Tom, 40, my neighbour. hey tom", [("be_someone", {"name": "Tom", "age": 40, "who": "A neighbour", "said_to_them": "hey tom"})], "hey you")
check(roles(f) and roles(f)[0]["name"] == "Tom" and f[-1] == {"t": "text", "v": "hey you"}, f"a chat becomes a role chat: {d.error} {f[-2:]}")
check([m["content"] for m in SAW[-1][0] if m["role"] == "user"][0].startswith("hey tom") and "Hello." not in json.dumps(SAW[-1][0]), "he hears what was said to him, and nothing from before")

# ---- up, deleted, erased
tom = roles(f)[0]["id"]
d.mode = "private"
d.say("hey", "yes?", keys=["open", "private"], role=tom)
check(d.words == "yes?" and tom not in str(characters()[0]) and tom in str(characters(mode="private")[0]), f"he goes up with his chat, and the lower mode no longer has him: {d.error}")
fd._forget_chats({f"chat:{d.id}".casefold(): d.id}, {"private": base64.urlsafe_b64decode(KEY["private"] + "=")})
check(characters("get", mode="private", id=tom)[0]["one"]["chat"] is None, "his chat deleted, he stays without one")
check(characters("delete", mode="private", ids=[tom])[0]["list"] == [], "deleted")
check(bm.RECORDS.disk.forget_all() and characters()[0]["list"] == [], "Erase Everything takes them all")

# ---- the settings
cfg = fd._developer(None)
check(cfg["roleplay"] == {"temperature": 0.75, "top_p": 0.95, "top_k": 40, "min_p": 0.05, "presence_penalty": 0.0}, "a block of its own")
real = fd._model_settings
fd._model_settings = lambda *a, **k: {**cfg, "efforts": ["off", "low", "high"], "effort": "high", "thinking": {"temperature": 1.0}, "owner": {}}
body = fd._chat_body({"_role": True, "_raw": [{"role": "user", "content": "x"}], "effort": "high", "temperature": 1.4}, 1)
check(body[0]["temperature"] == 0.75 and body[0]["reasoning_effort"] == "low" and not body[3], "it is what a role chat is sent, thinking low and hidden")
check(fd._chat_body({"_raw": [{"role": "user", "content": "x"}], "effort": "high"}, 1)[0]["temperature"] == 1.0, "and never an ordinary one")
fd._model_settings = real

print(f"{checks - failed} of {checks} checks passed")
sys.exit(1 if failed else 0)
