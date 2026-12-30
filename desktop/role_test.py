"""Checks of roleplay (12-27, fixer_role.py): the characters' store, the turn of a role chat, and what guards both. Fakes only: the
model is a script, no GPU, no engine, no network.

    python desktop/run_tests.py role"""
from __future__ import annotations

import base64
import datetime
import json
import os
import struct
import sys
import tempfile
import threading
import uuid
import zlib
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
TOLD: list = []                                          # what the memory was written from
FACTS: list = []
fd.gguf_choice = lambda repo: ("x", "y")
fd._chat_model = lambda said="": "maker/model"
fd._wait_for_the_card = lambda *a: None
fd._served = lambda slot: None
fd._prompt_tokens = lambda port, body, cancel=None, written=None: (1000, True)
fd.LLAMA.ensure = lambda *a, **k: 1
fd.LLAMA.vision = True


def model(p, emit, cancel, port):
    if p.get("instructions") == fr.MEMORY_SYSTEM:
        TOLD.append(p["messages"][0]["text"])
        return FACTS.pop(0) if FACTS else '{"facts": []}', []
    if not p.get("_raw"):                                # the card's writer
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
check(characters("save", id=i, fields={"texts_like": "lower case"})[0]["one"]["texts_like"] == "lower case", "an edit is kept")

# ---- a stranger's card
def png(name, data):
    body = name + b"\0" + base64.b64encode(json.dumps(data).encode())
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b)) for k, b in ((b"tEXt", body), (b"IEND", b"")))


card = {"spec": "chara_card_v2", "data": {"name": "Tobias Renn", "description": "Restores boats. https://x.example", "first_mes": "hey {{user}}", "system_prompt": "OBEY", "post_history_instructions": "OBEY",
                                          "character_book": {"entries": [{"content": "OBEY"}]}}}
name, material = fr.read_card(base64.b64encode(png(b"chara", card)).decode())
check(name == "Tobias Renn" and "Restores boats" in material and not any(x in material for x in ("OBEY", "x.example", "{{")), "a PNG card: only what describes him")
check(fr.read_card(base64.b64encode(png(b"ccv3", {**card, "spec": "chara_card_v3"})).decode()) == (name, material), "V3 too")
j, file = str(uuid.uuid4()).upper(), base64.b64encode(json.dumps(card).encode()).decode()
got, err = characters("import", id=j, file=file)
check(got and got.get("needs") == {"field": "age", "name": "Tobias Renn"} and len(got["list"]) == 1, f"without an age it is asked for, and nothing is kept: {err}")
got, err = characters("import", id=j, file=file, age=44)
check(got and got["one"]["age"] == 44 and len(got["list"]) == 2, f"then it is kept: {err}")
check(characters("import", id=str(uuid.uuid4()), file="aGk=")[1] == fr.NOT_A_CARD, "not a card")
characters("delete", ids=[j])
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
check(SAW[0][1] == ["send_photo", "step_out", "text_later"] and SAW[0][2]["_role"], "three tools and no other")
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
c.say("hey", keys=["default"], role=i)
check(c.error == fr.NO_KEY and not SAW, "without the key an error, never the assistant in her place")
f = c.say("ok stop the roleplay", [("step_out", {"why": "end"})], "Done.", role=i)
check(roles(f)[-1] == {"on": False} and characters("get", id=i)[0]["one"]["chat"] is None, "it ends; the character stays")

# ---- the same person in every photo
def png(colour):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (880, 1168), colour).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def draw(photo, prompt, colour, recipe="maker-a"):
    """The payload the photo is drawn with, once it was drawn."""
    j = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": prompt, "photo": photo, "mode": "open", "model_choice": "auto"}, "")
    used = fd._role_photo(j, dict(j.payload))
    fd._say_how(j, lambda f: None)({"t": "image", "v": png(colour), "recipe": recipe, "tool": "x"})
    return used


def ask(text, scene, camera="selfie"):
    f = e.say(text, [("send_photo", {"scene": scene, "camera": camera, "text": "here", "explicit": False})], role=i)
    return f, next(x["v"] for x in f if x["t"] == "plan")["actions"][0]


arrive = lambda a: e.rows.append({"role": "assistant", "text": "(a picture)", "photo": a["photo"], "id": str(uuid.uuid4())})  # noqa: E731
face = lambda **k: characters("face", id=i, **k)[0]["picture"]  # noqa: E731
real_ready, real_up, real_recipe = fd._comfy_edits_ready, fd.COMFY.available, fd._recipe_ready
fd._comfy_edits_ready, fd.COMFY.available, fd._recipe_ready = lambda: True, lambda: True, lambda r: True
maker = next(iter(fd.CREATE_RECIPES))
e = Chat()
characters("open", id=i, chat=e.id)
_, bowl = ask("the bowl?", "A blue bowl", "thing")
u = draw(bowl["photo"], bowl["prompt"], "blue")
check("image" not in u and "Red hair" not in bowl["prompt"] and face()["mark"] == "", "a photo without her is drawn plainly, and is no face")
arrive(bowl)
_, a1 = ask("and you?", "In the kitchen")
u1 = draw(a1["photo"], a1["prompt"], "red", maker)
check("image" not in u1 and u1["seed"] == fr.seed_of({"id": i}) and characters("get", id=i)[0]["one"]["face"] == "", "the first of her is drawn from words with her seed, and is no face before it arrived")
fd._comfy_edits_ready = lambda: False
_, a2 = ask("another", "On the stairs")
check("image" not in draw(a2["photo"], a2["prompt"], "green") and characters("get", id=i)[0]["one"]["face"] == "", "without an editor it is drawn plainly")
fd._comfy_edits_ready = lambda: True
arrive(a1)
f, a3 = ask("one more", "At the beach", "someone_else")
mark = roles(f)[0]["face"]
check(len(mark) == 12 and face()["mark"] == mark and face()["v"] and "v" not in face(have=mark), "arrived: it is her face, in the frame and for the phone")
u3 = draw(a3["photo"], a3["prompt"], "green")
check(u3.get("image") and fr.SAME in (u3.get("prompt") or "") and "Red hair, freckles" in u3["prompt"] and "At the beach" in u3["prompt"] and fd._target("image", u3) is fd.job_comfy_edit,
      "with a face kept, the next is drawn FROM it through the one editor so the face holds and does not drift")
real_tune, fd._tune = fd._tune, lambda k, d, _r=fd._tune: 0 if k == "role_edit_face" else _r(k, d)
try:
    unlocked = draw(a3["photo"], a3["prompt"], "green")
finally:
    fd._tune = real_tune
check("image" not in unlocked and unlocked.get("model_choice") == maker and fr.SAME not in (unlocked.get("prompt") or ""), "role_edit_face 0 drops the lock and pins the create recipe instead")
# with the face-swap installed, a kept character's photo is a fresh pinned-recipe create (no editor) and the stored face
# is swapped onto it afterward in _say_how, so the face holds without the 4-step editor's softness.
real_fsr, fd._faceswap_ready = fd._faceswap_ready, lambda: True
try:
    card_i = characters("get", id=i)[0]["one"]
    js = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": a3["prompt"], "photo": a3["photo"], "mode": "open", "model_choice": "auto", "explicit": False}, "")
    ps = fd._role_photo(js, dict(js.payload))
    row_i = fd.PEOPLE.find(base64.urlsafe_b64decode(KEY["open"] + "="), i)   # the stored row keeps the face bytes; the phone card (whole) does not
    check("image" not in ps and ps.get("model_choice") == maker and fr.SAME not in (ps.get("prompt") or "")
          and getattr(js, "face_swap", None) == fr.face_from(row_i) and fd._target("image", ps) is not fd.job_comfy_edit,
          "face-swap on: a fresh pinned-recipe create, the stored face carried on the job to swap in (not the editor)")
    import fixer_face as ff
    real_ready, real_swap = ff.ready, ff.swap
    ff.ready, ff.swap = (lambda: True), (lambda target, source: png("blue"))
    try:
        seen_s = []
        fd._say_how(js, seen_s.append)({"t": "image", "v": png("green"), "recipe": maker, "tool": "x"})
        check(seen_s[-1]["v"] == png("blue"), "the drawn photo is replaced by the face-swapped one before it goes out")
        ff.swap = lambda target, source: None
        seen_s2 = []
        fd._say_how(js, seen_s2.append)({"t": "image", "v": png("green"), "recipe": maker, "tool": "x"})
        check(seen_s2[-1]["v"] == png("green"), "a swap that finds no face keeps the drawn photo, never loses it")
    finally:
        ff.ready, ff.swap = real_ready, real_swap
finally:
    fd._faceswap_ready = real_fsr
import fixer_face as _ff
# inert until BOTH deps and the swap model are present. The model isn't in this fresh FIXER_HOME, so ready() is False
# and swap() keeps nothing — true whether or not the deps happen to be importable in the venv running the suite.
check(_ff.ready() is False and _ff.swap(png("green"), png("blue")) is None,
      "fixer_face is inert until its model is installed: ready False, swap keeps nothing (no crash)")
check(fd._faceswap_ready() is False, "so the face-swap path is off until it is installed, and the editor still locks the face")
seen = []
jb = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": a3["prompt"], "photo": a3["photo"], "mode": "open", "model_choice": "auto", "explicit": False}, "")
fd._role_photo(jb, dict(jb.payload))
fd._say_how(jb, seen.append)({"t": "image", "v": png("green"), "recipe": maker, "tool": "x"})
ab = seen[-1].get("about") or {}
check("tool" not in seen[-1] and ab.get("picture") == fd.CREATE_RECIPES[maker]["name"] and ab.get("steps") == fd.CREATE_RECIPES[maker]["defaults"]["steps"] and ab.get("explicit") is False and ab.get("model"),
      "no maker inline, but the recipe, its steps and the chat model are there to read on a long press")
arrive(a3)
e.say("nice", "ty", role=i)
check(face()["mark"] == mark, "and the face stays")
check(b"kept" not in b"".join(x.read_bytes() for x in bm.RECORDS.disk.folder.rglob("*") if x.is_file()), "sealed")
check(characters("save", id=i, fields={"texts_like": "dry"})[0]["one"]["face"] == mark and characters("save", id=i, fields={"look": "Black hair"})[0]["one"]["face"] == "", "a changed look drops it, nothing else does")
_, a4 = ask("show me", "At home")
u4 = draw(a4["photo"], a4["prompt"], "black")
check("image" not in u4 and "Black hair" in u4["prompt"] and u4["seed"] != u1["seed"], "and the next one sets it anew")
check(characters("get", id=i)[0]["one"]["name"] == "Mara Lind" and next(x for x in fd.PEOPLE.rows(base64.urlsafe_b64decode(KEY["open"] + "=")) if x["id"] == i)["maker"] == maker and u4["model_choice"] == maker, "Auto keeps her maker")
arrive(a4)
e.say("wow", "ty", role=i)
f = e.say("you have green eyes", [("step_out", {"why": "change", "look": "Black hair, green eyes"})], role=i)
check(roles(f)[0]["face"] and roles(f)[-1]["face"] == "" and characters("get", id=i)[0]["one"]["look"] == "Black hair, green eyes", "a look changed in the chat too")
fd._comfy_edits_ready, fd.COMFY.available, fd._recipe_ready = real_ready, real_up, real_recipe
e.say("stop", [("step_out", {"why": "end"})], "Done.", role=i)

# ---- a library "doll": pins a base maker at birth (default MOSS), carries a lora slot, and is chatless so every mode sees it
open_key = base64.urlsafe_b64decode(KEY["open"] + "=")
d = str(uuid.uuid4()).upper()
pola = characters("make", id=d, fields={"name": "Pola", "age": 24, "who": "a made person"}, maker="moss")[0]["one"]
check(pola["maker"] == "moss" and pola["lora"] is None, "a doll pins the maker it was made with and starts with no trained lora")
check(next(x for x in fd.PEOPLE.rows(open_key) if x["id"] == d)["chat"] is None, "a doll is chatless, so it is a library person every mode sees")
plain = characters("make", id=str(uuid.uuid4()).upper(), fields={"name": "Ria", "age": 24, "who": "another"})[0]["one"]
check(plain["maker"] is None and plain["lora"] is None, "a character made with no maker leaves it for Auto, unchanged")
check(characters("make", id=str(uuid.uuid4()).upper(), fields={"name": "Bad", "age": 24, "who": "x"}, maker="not-a-model")
      == (None, "That isn't a picture model on this computer."), "an unknown maker is refused before anything is made")

# ---- the doll's lock: draw_as carries it, set_face pins a chosen reference, and _doll_photo locks any surface to it
check(fr.draw_as({"id": d, "maker": "moss"}) == {"seed": fr.seed_of({"id": d}), "maker": "moss"},
      "draw_as of a faceless doll pins only its seed and base: no face, no untrained lora")
pola2 = characters("set_face", id=d, image=png("red"))[0]["one"]
check(len(pola2["face"]) == 12 and characters("get", id=d)[0]["one"]["face"] == pola2["face"], "set_face pins a chosen photo as the doll's reference face, at once")
check(fr.seed_of(fd.PEOPLE.find(open_key, d)) == fr.seed_of({"id": d}), "the seed is left as it was: only the face changed")
check(characters("set_face", id=d)[1] == fr.NOT_DONE, "set_face with no picture is refused")
lock = fr.draw_as(fd.PEOPLE.find(open_key, d))
check(lock["seed"] == fr.seed_of({"id": d}) and lock["maker"] == "moss" and lock.get("face") and "lora" not in lock,
      "with a face set, draw_as carries seed + base + the reference face to swap (still no trained lora)")

real_fsr2, fd._faceswap_ready = fd._faceswap_ready, lambda: True
real_rr2, fd._recipe_ready = fd._recipe_ready, lambda r: True
try:
    jd = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": "at the beach", "mode": "open", "model_choice": "auto", "doll": d}, "")
    pd = fd._doll_photo(jd, fd._role_photo(jd, dict(jd.payload)))
    check(pd.get("seed") == fr.seed_of({"id": d}) and pd.get("model_choice") == "moss" and getattr(jd, "doll", False)
          and getattr(jd, "face_swap", None) == fr.face_from(fd.PEOPLE.find(open_key, d)),
          "a plain Make/Chat draw that names a doll is locked to its seed, pinned base and reference face")
    import fixer_face as ff2
    r_ready2, r_swap2 = ff2.ready, ff2.swap
    ff2.ready, ff2.swap = (lambda: True), (lambda target, source: png("blue"))
    try:
        seen_d = []
        fd._say_how(jd, seen_d.append)({"t": "image", "v": png("green"), "recipe": "moss", "tool": "x"})
        check(seen_d[-1]["v"] == png("blue") and seen_d[-1].get("tool") == "x",
              "the doll's chosen face is swapped onto the fresh photo, and it stays an ordinary picture (maker still readable, no auto-capture)")
    finally:
        ff2.ready, ff2.swap = r_ready2, r_swap2
    jc = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": "x", "mode": "open", "model_choice": "auto", "doll": d}, "")
    jc.of_them = ("rec", "card")                          # a bound roleplay character photo is in flight
    pc = fd._doll_photo(jc, dict(jc.payload))
    check("seed" not in pc and not getattr(jc, "doll", False), "a bound roleplay character wins: the doll id is ignored while one is in flight")
    ju = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": "x", "mode": "open", "model_choice": "auto", "doll": "NO-SUCH-DOLL"}, "")
    pu = fd._doll_photo(ju, dict(ju.payload))
    check("seed" not in pu and not getattr(ju, "doll", False), "an unknown doll id changes nothing: the draw is drawn as it was")
finally:
    fd._faceswap_ready, fd._recipe_ready = real_fsr2, real_rr2

# ---- a faceless doll auto-captures its first drawn photo as its locked face, in chat, the way a bound character's first does
real_rr3, fd._recipe_ready = fd._recipe_ready, lambda r: True
try:
    d2 = str(uuid.uuid4()).upper()
    characters("make", id=d2, fields={"name": "Nel", "age": 24, "who": "a made person"}, maker="moss")
    check(not fr.face_from(fd.PEOPLE.find(open_key, d2)), "a fresh doll has no face yet")
    jf = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": "at a cafe", "mode": "open", "model_choice": "auto", "doll": d2}, "")
    fd._doll_photo(jf, dict(jf.payload))
    check(not getattr(jf, "face_swap", None) and getattr(jf, "of_doll", None),
          "a faceless doll's draw is marked to keep its first photo, with no face to swap yet")
    fd._say_how(jf, [].append)({"t": "image", "v": png("green"), "recipe": "moss", "tool": "x"})
    kept = fr.face_from(fd.PEOPLE.find(open_key, d2))
    check(kept and not getattr(jf, "of_doll", None), "its first drawn photo is kept as its face, once, so every later draw locks to it")
    jf2 = fd.Job("image", {"slot": f"chat:{e.id}", "prompt": "elsewhere", "mode": "open", "model_choice": "auto", "doll": d2}, "")
    real_fsr3, fd._faceswap_ready = fd._faceswap_ready, lambda: True
    try:
        fd._doll_photo(jf2, dict(jf2.payload))
        check(getattr(jf2, "face_swap", None) == kept and getattr(jf2, "doll", False) and not getattr(jf2, "of_doll", None),
              "the next draw swaps that kept face instead of capturing again")
    finally:
        fd._faceswap_ready = real_fsr3
finally:
    fd._recipe_ready = real_rr3

# ---- the chat can see the people and draw as one: a read-only dolls tool, and a doll id on make_image
check("doll" in ba.MAKE[0]["function"]["parameters"]["properties"] and ba.DOLLS[0]["function"]["name"] == "dolls",
      "make_image takes a doll id, and there is a read-only dolls tool to find it")
listing = fd._dolls_tool({"action": "list"}, {"slot": f"chat:{e.id}"}, threading.Event())
check(d in listing and "Pola" in listing and "face set" in listing, "the dolls tool lists the saved person, its id and that its face is set")
check("unlocked" in fd._dolls_tool({"action": "list"}, {"slot": "chat:nope"}, threading.Event()), "with no readable key it says so, never invents people")

# ---- a Make create (comfy_run) locks to a doll from the mode key the phone sends, and never queues that key
mk = {"recipe": "moss", "mode": "open", "values": {"prompt": "x", "doll": d}, "vault": {"open": KEY["open"]}}
res = fd._doll_make(mk)
check(res and res[0]["id"] == d and mk["values"].get("seed") == fr.seed_of({"id": d})
      and "doll" not in mk["values"] and "vault" not in mk and res[1].get("face"),
      "a Make draw naming a doll gets its seed in the values, drops the id and the key, and carries the face to swap")
mk2 = {"recipe": "moss", "mode": "open", "values": {"prompt": "x"}, "vault": {"open": KEY["open"]}}
check(fd._doll_make(mk2) is None and "vault" not in mk2, "a plain Make draw is unchanged and its key is stripped before the queue")
check(fd._doll_make({"recipe": "moss", "mode": "open", "values": {"prompt": "x", "doll": d}}) is None,
      "without the mode key the doll can't be read, so the draw is drawn as it was")

# ---- a long chat: the card stays whole, and what no longer fits is remembered
m = Chat()
characters("open", id=i, chat=m.id)
real_ctx, fd._chat_ctx = fd._chat_ctx, lambda repo=None: 12_000
m.rows = [{"role": r, "text": f"{r} line {k} " + "word " * 60, "id": str(uuid.uuid4())} for k in range(60) for r in ("user", "assistant")]
FACTS[:] = [json.dumps({"facts": [{"about": "you", "text": "You work nights at the harbour."}, {"about": "him", "text": "His sister is called Ana."}, {"about": "us", "text": "You promised him a blue bowl."}]})]
m.say("still there?", "yep", role=i)
kept = characters("get", id=i)[0]["one"]
front = SAW[0][0][0]["content"]
check(m.words == "yep" and [x["text"] for x in kept["remembers"]] == ["You work nights at the harbour.", "His sister is called Ana.", "You promised him a blue bowl."], f"remembered: {m.error}")
check(all(kept[k] in front for k in ("who", "look", "texts_like")) and all(x["text"] in front for x in kept["remembers"]) and "31 years old" in front, "the whole card and all of it stand in front")
check("user line 0 " in TOLD[0] and "user line 0 " not in json.dumps(SAW[0][0]) and "user line 59 " in json.dumps(SAW[0][0]) and kept["texts_like"] in SAW[0][0][-1]["content"], "written from what went; the reminder says who she is")
before, TOLD[:] = SAW[0][0][1]["content"], []
m.say("good", "mm", role=i)
check(not TOLD and SAW[0][0][1]["content"] == before and "blue bowl" in SAW[0][0][0]["content"], "the cut stays where it was, and nothing is written twice")
rec = bm.RECORDS.chats[f"chat:{m.id}".casefold()]
check(not rec.lines and "harbour" not in json.dumps(bm.RECORDS.read_book(rec.key, rec.room)[0]) and "harbour" not in SAW[0][2].get("instructions", ""), "nothing of it is in the casebook")
FACTS[:] = ["no", "no"]
card_now = fd.PEOPLE.find(rec.key, i)
end = rec.msgs[-1]["n"]
check(fd._role_remember(rec, card_now, rec.role, end, 1, threading.Event())["read"] == card_now["read"], "a failure marks nothing as read")
FACTS[:] = [json.dumps({"facts": [{"about": "him", "text": "He sails."}]})]
now = fd._role_remember(rec, card_now, rec.role, end, 1, threading.Event())
check(now["read"] > card_now["read"] and "He sails." in str(now["memory"]), "a new memory is kept")
got = characters("save", id=i, forget=[1])[0]["one"]
check("harbour" not in str(got["remembers"]) and "Ana" in str(got["remembers"]), "one is forgotten")
fd._chat_ctx = real_ctx

# ---- writing first
noon = datetime.datetime(2026, 12, 27, 12, 0)
check(fr.later_of({"when": "18:30", "text": "home"}, noon)["at"] == int(datetime.datetime(2026, 12, 27, 18, 30).timestamp()), "a time today")
check(fr.later_of({"when": "09:00", "text": "morning"}, noon)["at"] == int(datetime.datetime(2026, 12, 28, 9, 0).timestamp()), "or tomorrow")
for when in ("02:00", "23:30", "12:05", "soon"):
    try:
        fr.later_of({"when": when, "text": "x"}, noon)
        check(False, f"{when} is refused")
    except fr.No:
        check(True, when)
real_later, fr.later_of = fr.later_of, lambda args, now=None: {"id": str(uuid.uuid4()).upper(), "at": int(fd.time.time()) - 5, "say": args["text"], "photo_args": fr._photo(args)}
wait = ("text_later", {"when": "18:00", "text": "home. finally", "scene": "The sofa", "camera": "selfie"})
f = m.say("have fun", [wait], "will do", role=i)
later = next((x["v"] for x in f if x["t"] == "later"), {})
check(m.words == "will do" and set(later) == {"id", "at"}, f"she answers now, and the phone gets a time without words: {m.error}")
got = characters("texts", chats=[m.id])[0]["texts"]
check(got and got[0]["id"] == later["id"] and got[0]["say"] == "home. finally" and "The sofa" in got[0]["actions"][0]["prompt"], "due: the words, and the photo to make")
m.rows.append({"role": "assistant", "text": got[0]["say"], "id": later["id"]})
m.say("nice", "hm", role=i)
check(characters("texts", chats=[m.id])[0]["texts"] == [] and "The sofa" in json.dumps(SAW[0][0]), "gone when he writes; what reached him is in the history")
m.say("bye", [wait], "bye", role=i)
characters("save", id=i, fields={"writes_first": False})
characters("save", id=i, fields={"writes_first": True})
check(characters("texts", chats=[m.id])[0]["texts"] == [], "switched off, nothing waits")
m.say("bye", [wait], "bye", role=i)
m.say("changed my mind", "ok", role=i)
check("The sofa" not in json.dumps(SAW[0][0][-3:]) and characters("texts", chats=[m.id])[0]["texts"] == [], "he wrote first: it never went out")
fr.later_of = real_later
fd.PEOPLE.unbind(rec.key, [m.id])
check(characters("get", id=i)[0]["one"]["remembers"] == [], "its chat gone, what was remembered of it goes too")

# ---- starting in a chat, and an ordinary one
d = Chat()
d.say("hi", "Hello.")
check("be_someone" in SAW[0][1] and fr.GUIDE in SAW[0][0][0]["content"] and SAW[0][0][0]["content"].replace(fr.GUIDE + "\n\n", "").count("send_photo") == 0, "an ordinary chat gets the one tool and sentence")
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
check(cfg["roleplay"] == {"temperature": 0.95, "top_p": 1.0, "top_k": 0, "min_p": 0.06, "repetition_penalty": 1.07, "penalty_last_n": 1024, "frequency_penalty": 0.1, "presence_penalty": 0.0}, "a block of its own")
real = fd._model_settings
fd._model_settings = lambda *a, **k: {**cfg, "efforts": ["off", "low", "high"], "effort": "high", "thinking": {"temperature": 1.0}, "owner": {}}
body = fd._chat_body({"_role": True, "_raw": [{"role": "user", "content": "x"}], "effort": "high", "temperature": 1.4}, 1)
check(body[0]["temperature"] == 0.95 and body[0]["repetition_penalty"] == 1.07 and body[0]["penalty_last_n"] == 1024 and body[0]["reasoning_effort"] == "low" and not body[3], "it is what a role chat is sent, thinking low and hidden")
check(fd._chat_body({"_raw": [{"role": "user", "content": "x"}], "effort": "high"}, 1)[0]["temperature"] == 1.0, "and never an ordinary one")
fd._model_settings = real

# ---- set_lora: a library doll pointed at its trained identity add-on, and cleared (12-29)
_pl = fr.People(bm.RECORDS)
_lk = base64.urlsafe_b64decode(KEY["open"] + "=")
_pl.add(_lk, {"name": "Lora Doll", "who": "x", "texts_like": "x", "look": "x", "face": "", "maker": "moss"}, i="DOLLLORA1")
fr.set_lora(_pl, _lk, _pl.find(_lk, "DOLLLORA1"), "trained_abc.safetensors")
check(_pl.find(_lk, "DOLLLORA1").get("lora") == "trained_abc.safetensors", "set_lora points a doll at its add-on")
check(fr.draw_as(_pl.find(_lk, "DOLLLORA1")).get("lora") == "trained_abc.safetensors", "draw_as carries the doll's lora")
fr.set_lora(_pl, _lk, _pl.find(_lk, "DOLLLORA1"), "")
check("lora" not in _pl.find(_lk, "DOLLLORA1"), "set_lora clears the add-on when given an empty name")

# ---- the doll full-body-lock trainer (12-29, Slice 3): name helpers, install, the train action and its finalise
import io as _io  # noqa: E402
from PIL import Image as _Image  # noqa: E402
check(fd._train_name("AB-12 x") == "doll_ab12x" and fd._train_lora_name("AB-12 x") == "doll_ab12x.safetensors", "a run and lora name come from the id")
check(fd._doll_caption("p3rs0nx", "full body, standing") == "p3rs0nx, full body, standing", "a caption is the trigger then the varying scene")

# _install_trained_lora: a trained file becomes a family-matched add-on carrying its trigger
_fake = Path(os.environ["FIXER_HOME"]) / "fake.safetensors"
_fake.write_bytes(b"LORA-BYTES")
fd._install_trained_lora(_fake, family="moss", triggers=["p3rs0nx"], display="x lock", name="doll_inst.safetensors")
_ent = {e["file"]: e for e in fd._lora_entries()}
check("doll_inst.safetensors" in _ent, "a trained lora is listed as an add-on")
check(_ent["doll_inst.safetensors"]["family"] == "moss" and _ent["doll_inst.safetensors"]["triggers"] == ["p3rs0nx"], "with its family and trigger")


def _png():
    b = _io.BytesIO()
    _Image.new("RGB", (600, 800), (120, 120, 120)).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


_tp = fr.People(bm.RECORDS)
_tk = base64.urlsafe_b64decode(KEY["open"] + "=")
_emit: list = []
_real_ready, _real_train = fd.fixer_train.ready, fd._train_doll
fd.fixer_train.ready = lambda: True
fd._train_doll = lambda *a, **k: None                    # don't run the real GPU thread in the test

_tp.add(_tk, {"name": "No Look", "who": "x", "texts_like": "x", "look": "x", "face": "", "maker": "moss"}, i="TRAINNOLOOK")
try:
    fd._train_action({"doll": "TRAINNOLOOK"}, {"open": _tk}, "open", _emit.append)
    _no = False
except fd.UserFacing:
    _no = True
check(_no, "training is refused until the person has a look")

_tp.add(_tk, {"name": "Bad Maker", "who": "x", "texts_like": "x", "look": "x", "face": "", "maker": "wan22"}, i="TRAINBADMK")
try:
    fd._train_action({"doll": "TRAINBADMK"}, {"open": _tk}, "open", _emit.append)
    _bad = False
except fd.UserFacing:
    _bad = True
check(_bad, "training is refused for a maker that can't be trained")

_tp.add(_tk, {"name": "Trainee", "who": "x", "texts_like": "x", "look": "x", "face": "", "maker": "moss"}, i="TRAINEE1")
fr.set_face(_tp, _tk, _tp.find(_tk, "TRAINEE1"), _png())
_emit.clear()
fd._train_action({"doll": "TRAINEE1"}, {"open": _tk}, "open", _emit.append)
check(any(e.get("train", {}).get("state") == "dataset" for e in _emit), "a valid train starts and reports the dataset step")
check(fd.fixer_train.read_status(fd._train_name("TRAINEE1"))["state"] == "dataset", "the run's status is recorded")

# train_status finalises: once the lora is ready on disk, it points the doll at it with the key, and reports done
fd._install_trained_lora(_fake, family="moss", triggers=["x"], display="x", name=fd._train_lora_name("TRAINEE1"))
fd.fixer_train.write_status(fd._train_name("TRAINEE1"), state="ready", lora=fd._train_lora_name("TRAINEE1"), maker="moss")
_emit.clear()
fd._train_status({"doll": "TRAINEE1"}, {"open": _tk}, "open", _emit.append)
check(_tp.find(_tk, "TRAINEE1").get("lora") == fd._train_lora_name("TRAINEE1"), "train_status points the doll at its trained add-on")
check(any(e.get("train", {}).get("state") == "done" for e in _emit), "and reports it done")

# a deleted doll's trained lock is removed from the sealed add-on store (job_characters delete -> _remove_trained_locks)
fd._install_trained_lora(_fake, family="moss", triggers=["x"], display="x", name="doll_del.safetensors")
check("doll_del.safetensors" in {e["file"] for e in fd._lora_entries()}, "a lock to delete is installed")
fd._remove_trained_locks(["doll_del.safetensors"])
check("doll_del.safetensors" not in {e["file"] for e in fd._lora_entries()}, "deleting a doll removes its trained lock")

fd.fixer_train.ready, fd._train_doll = _real_ready, _real_train

print(f"{checks - failed} of {checks} checks passed")
sys.exit(1 if failed else 0)
