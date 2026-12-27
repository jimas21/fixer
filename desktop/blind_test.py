"""Checks of Compare, the blind test of picture makers and editors (12-26, fixer_blind.py): the sealed words and
pictures, the runner in the real line, the phone's `compare` op, reveal and erasing. The jobs are stand-ins: no card, no
ComfyUI, no chat model, no network, nothing outside a throwaway folder.

    python desktop/run_tests.py blind
"""
from __future__ import annotations

import asyncio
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
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-blind-test-")
os.environ["FIXER_HOME"] = TMP
os.environ["FIXER_COMFY"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_blind as fb  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_secure as sec  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
WORD = "quokka-marmalade"                                # in every word to draw and every instruction
LOGGED: list[str] = []


class Ear(logging.Handler):
    def emit(self, r):
        LOGGED.append(r.getMessage())


logging.getLogger().addHandler(Ear())
logging.getLogger("fixer").setLevel(logging.INFO)


def check(cond, msg: str):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


# ------------------------------------------------------------------ stand-ins

SETTINGS = {"blind_test": 1, "trial_makers": 1, "blind_idle_s": 0}
_real_tune = fd._tune
fd._tune = lambda k, d: SETTINGS.get(k, _real_tune(k, d))
fd._comfy_stop_now = lambda: None
fd.COMFY.free = lambda: None
fd._parked = lambda repo: False
fd._figures = lambda: {}
NAMES = [r["name"] for r in fd.TRIAL_RECIPES.values()]
NAMES_OF = {m: r["name"] for m, r in fd.TRIAL_RECIPES.items()}
EDIT_NAMES = list(fb.EDITORS.values())
MISSING = {"trial-ming"}
PAIRED = {"p1", "p2"}
HOST = fd.BLIND.host
HOST.ready = lambda rid: rid not in MISSING
HOST.editor_ready = lambda e: e != "moss"
HOST.edit_recipe = lambda: "krea2"
HOST.paired = lambda phone: phone in PAIRED
DRAWN: list[tuple[str, dict]] = []                       # every job the runner asked for
PLAN: dict = {}                                          # what the next job does instead


def picture(mark: str) -> str:
    """A PNG that carries its maker's name the way a ComfyUI result carries its workflow."""
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("prompt", mark)
    buf = io.BytesIO()
    Image.new("RGBA", (64, 96), (hash(mark) % 250, 20, 30, 255)).save(buf, format="PNG", pnginfo=info)
    return base64.b64encode(buf.getvalue()).decode()


def fake_target(op, payload):
    def run(p, emit, cancel):
        DRAWN.append((op, dict(p)))
        if during := PLAN.pop("during", None):
            during()
        if PLAN.get("slow"):
            end = time.monotonic() + 3
            while not cancel.is_set() and time.monotonic() < end:
                emit({"t": "progress", "v": 0.5})
                time.sleep(0.02)
            return
        if PLAN.get("fail", 0) > 0:
            PLAN["fail"] -= 1
            raise fd.UserFacing("boom")
        if op == "image":
            who = p["model_choice"]
            name = fd.TRIAL_RECIPES[who]["name"]
        else:
            who, name = p["recipe"], fb.EDITORS[p["values"]["editor"]]
        if PLAN.get("wrong") == who:
            who = "krea2"
        emit({"t": "image", "v": picture(name), "seed": 1, "recipe": who, "tool": name})
    return run


REAL_TARGET = fd._target


def fake_writer(job):
    job.enhanced, job.enhance_state = job.payload["prompt"] + " and more " + WORD, "on"
    job.enhance_done.set()


fd._target = fake_target
fd._enhance_job = fake_writer


@contextlib.asynccontextmanager
async def line():
    fd.QUEUE, fd.GPU = fd.JobQueue(), asyncio.Lock()
    agen = fd.queue_runner(None)
    await agen.__anext__()
    try:
        yield
    finally:
        with contextlib.suppress(StopAsyncIteration):
            await agen.__anext__()
        await asyncio.sleep(0.05)


async def draw(limit: int = 500) -> int:
    n = 0
    while n < limit and await fd.BLIND.tick():
        n += 1
    return n


# ------------------------------------------------------------------ the phone

SAID: list[dict] = []                                    # every frame the phone got before the reveal
LEVELS = {"default": 0, "open": 1, "private": 2}


def ask(action: str, phone="p1", mode="default", keep=True, **more) -> list[dict]:
    frames: list[dict] = []
    p = {"action": action, "mode": mode, "mode_level": LEVELS[mode], "_phone": phone, **more}
    fd.job_compare(p, frames.append, threading.Event())
    if keep:
        SAID.extend(frames)
    return frames


def refused(action: str, **more) -> str:
    try:
        ask(action, **more)
    except fd.UserFacing as e:
        return str(e)
    return ""


def state(**more) -> dict:
    return ask("state", **more)[-1]["compare"]


def index() -> dict:
    return fd.BLIND._load(fb.INDEX)


def files() -> list[str]:
    return sorted(f.name for f in fd.BLIND.folder.iterdir()) if fd.BLIND.folder.is_dir() else []


def sheet_of(sid: str) -> dict:
    return next(s for s in index()["sheets"] if s["id"] == sid)


def header(frames) -> dict | None:
    return next((f["sheet"] for f in frames if f.get("t") == "info" and "sheet" in f), None)


def judge(mode="default", best=None, limit=99) -> list[dict]:
    """Picks on every sheet that is ready; returns their headers."""
    seen = []
    while len(seen) < limit and (h := header(ask("next", mode=mode))):
        if h["kind"] == "edits":
            ask("pick", mode=mode, sheet=h["id"], grades={x: "good" if x == "A" else "bad" for x in h["letters"]})
        else:
            ask("pick", mode=mode, sheet=h["id"], best=best(h) if best else h["letters"][:1], unusable=[], marks={})
        seen.append(h)
    return seen


def seal_file(kind: str, items, name="given.json") -> tuple[int, Path]:
    f = Path(TMP) / name
    f.write_text(json.dumps(items), encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = fb.main([kind, str(f)])
    check(WORD not in out.getvalue(), "the helper never prints the words")
    return code, f


SUBJECTS = [{"name": f"Subject {i}", "text": f"{WORD} number {i}", "adult": False} for i in range(1, 6)] + [
    {"name": "Nude", "text": "", "adult": True}, {"name": "Explicit", "text": "", "adult": True}]
CASES = [{"source": "pick", "instruction": f"make it night {WORD}"}, {"source": "1/A", "instruction": f"add a hat {WORD}"},
         {"source": "pick", "instruction": f"adult change {WORD}", "adult": True},
         {"source": "99/A", "instruction": f"never there {WORD}"}]
MAKERS = [m for m in fd.TRIAL_RECIPES if m not in MISSING]


# ------------------------------------------------------------------ cases

def case_off_and_helper():
    SETTINGS["blind_test"] = 0
    code, given = seal_file("subjects", SUBJECTS)
    check(code == 0 and given.is_file() and files() == [fb.SUBJECTS], f"sealed, and nothing else: {files()}")
    check(WORD.encode() not in (fd.BLIND.folder / fb.SUBJECTS).read_bytes(), "the words are not readable in the store")
    check(state() == {"exists": False, "ready": 0, "judged": 0, "total": 0, "drawing": False, "paused": False,
                      "needs": [], "can_reveal": False, "revealed": False}, "off: no test")
    check(ask("next")[-1]["compare"]["exists"] is False and fd.BLIND.there() is False and files() == [fb.SUBJECTS],
          "off: every action says so, the flag is false, nothing is made")
    out: list = []
    fd.job_config({}, out.append, threading.Event())
    check(out[0]["config"]["compare"] is False, "off: the config flag is false")
    SETTINGS["blind_test"] = 1
    check(fd.BLIND.there() is True, "on, with a test: the flag is true")
    check(seal_file("subjects", [{"name": "x"}])[0] == 1 and seal_file("edits", [{"source": "x", "instruction": "y"}])[0] == 1,
          "a list in another form is not taken")
    check("compare" in fd.JOBS and "compare" in fd.IMMEDIATE and "compare" not in fd.QUEUED_OPS, "compare never waits")
    check("self/blind" in sec.ENCRYPTED and fd.BLIND.folder in sec.NAMELESS, "its folder is encrypted and erase-proof")


async def case_round():
    async with line():
        # the runner gives way
        with fd.ANSWERS_LOCK:
            fd.ANSWERS["chat:x"] = [{}]
        check(await fd.BLIND.tick() is False and not DRAWN, "an answer is running: nothing is drawn")
        fd.ANSWERS.clear()
        SETTINGS["blind_idle_s"], fd.ANSWERED_AT = 20, time.monotonic()
        check(await fd.BLIND.tick() is False and not DRAWN, "and for a while after it")
        SETTINGS["blind_idle_s"] = 0
        SETTINGS["trial_makers"] = 0
        check(await fd.BLIND.tick() is False and not DRAWN, "trial makers off: nothing is drawn")
        SETTINGS["trial_makers"] = 1
        # first pictures, before any phone looked
        check(await draw(3) == 3, "it draws before the phone ever opens it")
        check(seal_file("subjects", SUBJECTS)[0] == 1, "words can't be swapped under a test")
        check(seal_file("edits", CASES)[0] == 0 and fb.EDITS in files(), "edit cases can be added")
        first = DRAWN[0][1]
        check(DRAWN[0][0] == "image" and first["model_choice"] == "trial-krea2" and (first["width"], first["height"],
              first["longest"]) == (1024, 1536, 1536) and first["seed"] == fb.SEEDS[0] and first["slot"] == "blind"
              and first["label"] == "Compare" and first["ack"] is True and "safe" not in first
              and first["prompt"].startswith(WORD), f"an ordinary image job: {sorted(first)}")
        check(not fd.QUEUE.jobs and not fd.QUEUE.held(), "each result is collected at once")
        check(not fd._timing_recent(50, ("p1", None)), "no phone sees what these jobs took")
        s = state()
        check(s["exists"] and s["total"] == 14 + 4 and s["judged"] == 0 and s["needs"] == ["Nude", "Explicit"]
              and s["drawing"] and not s["paused"] and not s["can_reveal"], f"the state: {s}")
        check(index()["phone"] == "p1" and state(phone="p2")["exists"] is False, "the first to open it has it")
        check(state(mode="open")["exists"] is True, "a more sensitive mode of that phone sees it too")
        # Stop in Queue
        PLAN["slow"] = True
        ticking = asyncio.create_task(fd.BLIND.tick())
        while not (j := fd.QUEUE.running()) or j.progress is None:
            await asyncio.sleep(0.01)
        row = next(r for r in fd.QUEUE.snapshot("p1", "default") if r["id"] == j.id)
        check(row["progress"] is None and "eta_s" not in row and row["label"] == "" and row["age_s"] == 0,
              f"its row in Queue says nothing of the maker: {row}")
        fd.QUEUE.cancel(j)
        await ticking
        PLAN.clear()
        while fd.QUEUE.jobs:
            await asyncio.sleep(0.01)
        n = len(DRAWN)
        check(state()["paused"] is True and await draw() == 0 and len(DRAWN) == n, "Stop pauses the runner")
        ask("start")
        PLAN["slow"], PLAN["during"] = True, fd._QUITTING.set     # the server quits for a restart: it stops every job
        ticking = asyncio.create_task(fd.BLIND.tick())
        while not (j := fd.QUEUE.running()) or j.progress is None:
            await asyncio.sleep(0.01)
        fd.QUEUE.stop_all("stop_all", drop_held=True)
        await ticking
        fd._QUITTING.clear()
        PLAN.clear()
        while fd.QUEUE.jobs:
            await asyncio.sleep(0.01)
        check(state()["paused"] is False, "a restart does not pause it")
        n = len(DRAWN)
        check(ask("start")[-1]["compare"]["paused"] is False, "start goes on")
        check(ask("pause")[-1]["compare"]["paused"] is True and await draw() == 0, "pause holds it")
        ask("start")
        # a failure waits for the rest; three in a row pause
        PLAN["fail"] = 3
        await draw(3)
        check(state()["paused"] is True and not any(c.get("x") for s in index()["sheets"] for c in s["cells"].values()),
              "three failures in a row pause, and no picture is given up")
        ask("start")
        await draw(2)
        # a restart: the same store, a new runner
        old = fd.BLIND
        fd.BLIND = fb.Blind(old.folder, HOST)
        check(await draw(7) == 7, "a restart goes on from the store")
        PLAN["wrong"] = "trial-yogi"
        await draw()
        PLAN.clear()
    done = [(p["model_choice"], p["seed"], p["prompt"].split(" and more")[0]) for _, p in DRAWN]
    stored = sum(1 for s in index()["sheets"] for c in s["cells"].values() if c.get("f"))
    ordinary = len(MAKERS) - 1                            # yogi drew as another one
    check(stored == ordinary * 5 * 2 and len(DRAWN) == stored + 2 + 3 + 1, f"nothing is redrawn: {stored} of {len(DRAWN)}")
    firsts = [x for x in done if x[1] == fb.SEEDS[0]]
    check([x[0] for x in done[:3]] == ["trial-krea2"] * 3 and len({x[2] for x in done[:3]}) == 3,
          "maker by maker inside a block")
    later = [i for i, x in enumerate(done) if x[2] in (f"{WORD} number 4", f"{WORD} number 5") and x[1] == fb.SEEDS[0]]
    second = [i for i, x in enumerate(done) if x[1] == fb.SEEDS[1]]
    check(min(later) > 3 and min(second) > max(later) and firsts, "three subjects, then the others, then the second seed")
    seeds2 = [p for _, p in DRAWN if p["seed"] == fb.SEEDS[1]]
    pairs = {(x[0], x[2]) for x in done}
    written = sum(p["enhance"] for _, p in DRAWN)
    check(all(p["prompt"].count(" and more ") == 1 for _, p in DRAWN) and len(pairs) <= written <= len(pairs) + 5
          and sum(not p["enhance"] for p in seeds2) > len(seeds2) - 5,
          "the words are written once per subject and maker and used again for the second seed")
    check(index()["stopped"] == [fd.TRIAL_RECIPES["trial-yogi"]["name"]] and MISSING == {"trial-ming"}
          and "trial-ming" not in done and index()["left"] == [fd.TRIAL_RECIPES["trial-ming"]["name"]],
          "a maker that drew as another is paused; a missing one is left out")


async def case_judging_and_adult():
    s = state()
    check(s["ready"] == 10 and s["judged"] == 0 and not s["drawing"], f"ten sheets ready: {s}")
    check(refused("reveal") == "Judge or skip the sheets that are left first.", "no reveal with sheets left")
    frames = ask("next")
    h = header(frames)
    pics = [f for f in frames if f.get("t") == "image"]
    check(frames[0]["compare"]["exists"] and h["number"] == 1 and h["of"] == 18 and h["kind"] == "makers"
          and h["has_source"] is False and h["title"] == "Subject 1" and len(h["letters"]) == len(MAKERS) - 1
          and [p["letter"] for p in pics] == h["letters"], f"state, header, pictures: {h}")
    from PIL import Image
    for p in pics:
        raw = base64.b64decode(p["v"])
        im = Image.open(io.BytesIO(raw))
        check(im.format == "JPEG" and not im.getexif() and "comment" not in im.info and "icc_profile" not in im.info
              and b"MOSS" not in raw and b"Krea" not in raw, "a served picture is pixels alone")
    for f in files():
        if f not in (fb.INDEX, fb.EDITS, fb.SUBJECTS):
            check((fd.BLIND.folder / f).read_bytes()[:3] != b"\xff\xd8\xff", "no picture is readable in the store")
    again = ask("next", have=[], got={h["id"]: h["letters"][:-1]})
    check(header(again)["id"] == h["id"] and [f["letter"] for f in again if f.get("t") == "image"] == h["letters"][-1:],
          "a dropped line sends only the missing letters")
    check(header(ask("next", have=[h["id"]]))["number"] == 2, "what the phone has is passed over")
    check(refused("back") and refused("pick", sheet=h["id"], best=["Z"]) and refused("pick", sheet="nope", best=["A"])
          and refused("pick", sheet=h["id"], marks={"A": ["Nose"]}), "what doesn't fit is refused")
    ask("pick", sheet=h["id"], best=["A", "B"], unusable=["C"], marks={"C": ["Hands"]})
    before = json.dumps(index(), sort_keys=True)
    ask("pick", sheet=h["id"], best=["B", "A"], unusable=["C"], marks={"C": ["Hands"]})
    check(json.dumps(index(), sort_keys=True) == before, "the same pick twice is harmless")
    back = ask("back")
    check(header(back)["id"] == h["id"] and len([f for f in back if f.get("t") == "image"]) == len(h["letters"]),
          "back shows the sheet just judged")
    ask("pick", sheet=h["id"], best=["A"], unusable=[], marks={})
    check(sheet_of(h["id"])["pick"]["best"] == ["A"], "and it can be changed")
    ask("pick", sheet=h["id"], best=["A", "B"], unusable=["C"], marks={"C": ["Hands"]})
    kept = len(files())
    two = header(ask("next"))
    ask("pick", sheet=two["id"], skip=True)
    check(len(files()) == kept - (len(h["letters"]) - 2), "the sheet before goes, except what an edit may start from")
    check(refused("pick", sheet=h["id"], best=["C"]), "a sheet further back can't be changed")
    ask("pick", sheet=h["id"], best=["A", "B"], unusable=["C"], marks={"C": ["Hands"]})   # (the same: a lost reply)
    check(index()["last"] == two["id"], "and saying it again moves nothing")
    # the adult subjects
    for bad in ({"mode": "default"}, {"mode": "open"}, {"mode": "private", "safe": True}):
        check(refused("subject", name="Nude", text=WORD, **bad) == fb.NOT_ADULT_HERE, f"words refused from {bad}")
    check(refused("subject", mode="private", name="Subject 1", text=WORD), "only an adult subject takes words")
    s = ask("subject", mode="private", name="Nude", text=f"nude {WORD}")[-1]["compare"]
    check(s["needs"] == ["Explicit"] and index()["level"] == 2, f"typed from an 18+ mode: {s}")
    check(state()["exists"] is False and state(mode="open")["exists"] is False and ask("next")[-1]["compare"]["exists"]
          is False, "from a less sensitive mode the test is gone")
    check(state(mode="private", phone="p2")["exists"] is False, "and another phone never had it")


async def case_adult_edits_and_reveal():
    async with line():
        await draw()
        judged = judge("private")
        s = state(mode="private")
        check(s["judged"] == 12 and s["needs"] == ["Explicit"], f"the adult sheets too: {s}")
        check([h for h in judged if h["title"] == "Nude"], "adult sheets come")
        n = len(DRAWN)
        await draw()
    edits = [p for op, p in DRAWN[n:] if op == "comfy_run"]
    v = edits[0]["values"]
    check(len(edits) == 3 * 2 and {p["values"]["editor"] for p in edits} == {"qwen", "qwen-explicit"}
          and v["plain_paint"] is True and v["image_mode"] == "edit" and v["count"] == 1 and v["image"]
          and edits[0]["recipe"] == "krea2" and edits[0]["slot"] == "blind", f"each case to each editor ({len(edits)})")
    cases = index()["edits"]
    check([c["state"] for c in cases] == ["made", "made", "made", "dropped"], f"a source that isn't there: {cases}")
    check(state(mode="private", safe=True)["ready"] == 2, "18+ off: the adult sheet waits")
    frames = ask("next", mode="private")
    h = header(frames)
    check(h["kind"] == "edits" and h["has_source"] is True and WORD in h["title"]
          and [f["letter"] for f in frames if f.get("t") == "image"] == ["source", *h["letters"]], f"source first: {h}")
    check(refused("reveal", mode="private"), "edit sheets must be judged too")
    judge("private")
    s = state(mode="private")
    check(s["can_reveal"] and s["ready"] == 0 and s["judged"] == 15, f"all judged: {s}")
    d = index()
    want: dict = {}
    for sh in d["sheets"]:
        if sh["kind"] != "makers" or not sh["pick"] or sh["pick"]["skip"]:
            continue
        for letter, m in sh["letters"].items():
            key = fd.TRIAL_RECIPES[m]["name"] + (" (adult)" if sh["adult"] else "")
            row = want.setdefault(key, [0.0, 0, 0])
            row[0] += 1 / len(sh["pick"]["best"]) if letter in sh["pick"]["best"] else 0
            row[1] += letter in sh["pick"]["unusable"]
            row[2] += 1
    before = json.dumps([f for f in SAID if f.get("t") != "image"])
    pictures_said = [{k: x for k, x in f.items() if k != "v"} for f in SAID if f.get("t") == "image"]
    text = before + json.dumps(pictures_said)
    secret = [*NAMES, *EDIT_NAMES, "trial-", "Ming", "Qwen", "MOSS", "Krea", str(fb.SEEDS[0]), str(fb.SEEDS[1]), "secs",
              "seed", "recipe", "model", ".json", *[f for f in files() if len(f) > 15]]
    check(not [x for x in secret if x in text], f"no frame before reveal names a maker, seed, time or file: "
          f"{[x for x in secret if x in text]}")
    frames = ask("reveal", mode="private", keep=False)
    s, res = frames[-2]["compare"], frames[-1]["results"]
    got = {r["name"]: [r["best"], r["unusable"], r["shown"]] for r in res["rows"] if not r["name"].startswith("Edit:")}
    check(s["revealed"] and s["judged"] == 15 and s["total"] == 14 + 3 and not s["can_reveal"], f"revealed: {s}")
    check(got == {k: [round(b, 2), u, n] for k, (b, u, n) in want.items()} and any(k.endswith("(adult)") for k in got),
          f"points with ties shared, adult sheets in their own rows: {got}")
    edit_rows = [r for r in res["rows"] if r["name"].startswith("Edit:")]
    check(sum(r["shown"] for r in edit_rows) == 6 and sum(r["best"] + r["unusable"] for r in edit_rows) == 6, "editors")
    notes = " ".join(res["notes"])
    check("Ming-Image 0.2" in notes and "MOSS-Image edit" in notes and "Stopped early" in notes
          and fd.TRIAL_RECIPES["trial-yogi"]["name"] in notes and "Not drawn: Explicit." in notes
          and "Hands 1" in notes and "Edit cases not drawn: 1." in notes, f"the notes: {res['notes']}")
    left = index()
    check(files() == [fb.INDEX] and WORD not in json.dumps(left) and "key" not in left and "sheets" not in left,
          "after reveal only names and numbers are kept")
    check(ask("reveal", mode="private", keep=False)[-1]["results"] == res, "and they can be looked at again")
    check(len(ask("next", mode="private", keep=False)) == 1 and refused("start", mode="private")
          and state(mode="private")["revealed"], "nothing more to judge")
    check(seal_file("subjects", SUBJECTS)[0] == 1, "a new list waits for the erase")
    check(ask("erase", mode="private", phone="p2")[-1]["compare"]["exists"] is False and files(), "not another phone's to erase")
    check(ask("erase", mode="private")[-1]["compare"]["exists"] is False and files() == [] and not fd.BLIND.there(),
          "erase leaves nothing")


def case_the_real_jobs():
    """What the runner asks for, run by the real job: the editor asked for draws, and says so in the words it is checked by."""
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGB", (64, 96), (1, 2, 3)).save(png, format="PNG")
    graphs: list = []

    async def drew(wf, emit, cancel, **_):
        graphs.append(wf)
        return png.getvalue()
    saved = (fd._comfy_run, fd.COMFY.ensure_current, fd._room_for_pictures, fd._worker_alive, fd._qwen_edit_ready,
             fd._moss_edit_ready, fd._lora_entries)
    fd._comfy_run, fd.COMFY.ensure_current = drew, lambda status=None: None
    fd._room_for_pictures, fd._worker_alive, fd._lora_entries = lambda: None, lambda: False, lambda: []
    fd._qwen_edit_ready, fd._moss_edit_ready = lambda explicit=False: True, lambda: True
    try:
        seal_file("subjects", SUBJECTS)
        d = fd.BLIND._index()
        source = fd.BLIND._put(d, fb._clean_jpeg(picture("x")))
        for who in MAKERS:
            op, payload = fd.BLIND._payload(d, {"kind": "makers", "s": 0, "k": 0}, who)
            check(REAL_TARGET(op, payload) is fd.job_comfy_image and fd._safe_payload(op, payload) is payload,
                  f"{who}: the job the runner asks for is that maker's own")
        for editor, name in fb.EDITORS.items():
            sheet = {"kind": "edits", "title": f"make it night {WORD}", "src": source}
            op, payload = fd.BLIND._payload(d, sheet, editor)
            out: list = []
            fd._TL.rec = fd._new_timing_record("edit")
            try:
                fd.JOBS[op](payload, out.append, threading.Event())
            finally:
                fd._TL.rec = None
            img = [f for f in out if f.get("t") == "image"]
            check(len(img) == 1 and img[0]["tool"] == name and WORD in json.dumps(graphs[-1]), f"{editor}: drawn by {name}")
    finally:
        (fd._comfy_run, fd.COMFY.ensure_current, fd._room_for_pictures, fd._worker_alive, fd._qwen_edit_ready,
         fd._moss_edit_ready, fd._lora_entries) = saved
        fd.BLIND.erase()


async def case_through_the_door():
    """A sealed request as the phone sends it: the computer says which phone it is, never the request itself."""
    import struct

    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    key = os.urandom(32)
    saved = (fd.KEYSTORE.get, fd.KEYSTORE.pending)
    fd.KEYSTORE.get, fd.KEYSTORE.pending = lambda phone: key if phone in PAIRED else None, lambda phone: False
    app = web.Application()
    app.router.add_post("/v1/{op}", fd.handle)

    async def call(client, payload) -> list[dict]:
        stamp = str(int(time.time()))
        aad = f"{fd.PROTOCOL}|compare|p1|{stamp}"
        r = await client.post("/v1/compare", data=fd.seal(key, json.dumps(payload).encode(), aad.encode()),
                              headers={"X-Fixer-Phone": "p1", "X-Fixer-Time": stamp})
        raw, frames, at = await r.read(), [], 0
        while at < len(raw):
            n = struct.unpack(">I", raw[at:at + 4])[0]
            frames.append(json.loads(fd.unseal(key, raw[at + 4:at + 4 + n], f"{aad}|{len(frames)}".encode())))
            at += 4 + n
        return frames
    try:
        seal_file("subjects", SUBJECTS)
        async with TestClient(TestServer(app)) as client:
            frames = await call(client, {"action": "state", "mode": "default", "mode_level": 0, "_phone": "p2"})
            check([f["t"] for f in frames] == ["info", "done"] and frames[0]["compare"]["exists"]
                  and index()["phone"] == "p1", f"the phone that signed it has the test: {frames}")
            frames = await call(client, {"action": "subject", "mode": "default", "mode_level": 0, "name": "Nude",
                                         "text": "x"})
            check(frames == [{"t": "error", "v": fb.NOT_ADULT_HERE}], f"a refusal is a plain error frame: {frames}")
    finally:
        fd.KEYSTORE.get, fd.KEYSTORE.pending = saved
        fd.BLIND.erase()


async def case_no_editor():
    """Edit cases but no editor on the computer: no edit round, and the reveal is not held up."""
    saved = HOST.editor_ready
    HOST.editor_ready = lambda e: False
    try:
        seal_file("subjects", SUBJECTS[:1])
        seal_file("edits", CASES[:1])
        async with line():
            state()
            await draw()
            judge()
            s = state()
            check(s["can_reveal"] and s["total"] == s["judged"] == 2 and not s["drawing"], f"nothing left to wait for: {s}")
            res = ask("reveal", keep=False)[-1]["results"]
            check("Edit cases not drawn: 1." in res["notes"] and any("MOSS-Image edit" in n for n in res["notes"]),
                  f"and it is said: {res['notes']}")
    finally:
        HOST.editor_ready = saved
        fd.BLIND.erase()


# ------------------------------------------------------------------ one model against itself (12-27)

GROUPS = [["trial-moss25", "trial-moss-card", "trial-moss-list"],
          ["trial-kromoss", "trial-kromoss-rec46", "trial-kromoss-rec32", "trial-kromoss-fast32"]]


@contextlib.contextmanager
def makers_named(value, missing=()):
    """local.json names these makers; `missing` of them are not on the computer. Every writing of the words differs."""
    real, writer, writes = fd._local_config, fd._enhance_job, [0]

    def written(job):
        writes[0] += 1
        job.enhanced, job.enhance_state = f"{job.payload['prompt']}, writing {writes[0]}", "on"
        job.enhance_done.set()
    fd._local_config, fd._enhance_job = lambda: {**real(), "blind_makers": value}, written
    MISSING.update(missing)
    try:
        yield
    finally:
        fd._local_config, fd._enhance_job = real, writer
        MISSING.difference_update(missing)
        fd.BLIND.erase()


def made_up_judging(best: tuple, unusable: tuple) -> list[dict]:
    seen = []
    while h := header(ask("next")):
        who = sheet_of(h["id"])["letters"]
        ask("pick", sheet=h["id"], best=[x for x, m in who.items() if m in best],
            unusable=[x for x, m in who.items() if m in unusable], marks={})
        seen.append({**h, "makers": set(who.values())})
    return seen


def named(rows) -> list[tuple]:
    return [(r["name"], r["best"], r["unusable"], r["shown"]) for r in rows]


async def case_each_model_against_itself():
    every = GROUPS[0] + GROUPS[1]
    with makers_named(GROUPS):
        seal_file("subjects", SUBJECTS[:2])
        check(HOST.makers() == every and fd.BLIND.holds() == every, f"the makers, list by list: {HOST.makers()}")
        SETTINGS["trial_makers"] = 0
        check(state()["total"] == 2 * 2 * 2, "before the first picture: a sheet per subject, seed and list")
        SETTINGS["trial_makers"] = 1
        n, said = len(DRAWN), len(SAID)
        async with line():
            state()
            await draw()
            jobs = [p for _, p in DRAWN[n:]]
            sheets = index()["sheets"]
            seen = made_up_judging(("trial-moss-card", "trial-kromoss-rec32"), ("trial-moss-list",))
            res = ask("reveal", keep=False)[-1]["results"]
        check(len(jobs) == 2 * 2 * 7 and len(sheets) == 8 and [set(s["cells"]) for s in sheets].count(set(GROUPS[0])) == 4
              and [set(s["cells"]) for s in sheets].count(set(GROUPS[1])) == 4, "a sheet holds one list's makers alone")
        for i in (1, 2):
            for group in GROUPS:
                mine = [p for p in jobs if p["model_choice"] in group and f"number {i}" in p["prompt"]]
                cells = {s: [p for p in mine if p["seed"] == s] for s in fb.SEEDS}
                check(len(mine) == 2 * len(group) and len({p["prompt"] for p in mine}) == 1
                      and all(len(c) == len(group) for c in cells.values())
                      and {(p["width"], p["height"], p["longest"]) for p in mine} == {(1024, 1536, 1536)},
                      f"subject {i}: the same words, seed and size for every cell of a sheet")
        turns = [p["model_choice"] in GROUPS[0] for p in jobs if p["seed"] == fb.SEEDS[0]]
        check(sum(a != b for a, b in zip(turns, turns[1:])) == 1, f"one model is drawn, then the other: {turns}")
        check(len(seen) == 8 and all(h["title"] in ("Subject 1", "Subject 2") and h["of"] == 8 and set(h) == {
            "id", "number", "of", "kind", "title", "letters", "has_source", "makers"} for h in seen)
            and sorted({len(h["letters"]) for h in seen}) == [3, 4], "the title is the subject's name, and nothing more")
        text = json.dumps([f for f in SAID[said:] if f.get("t") != "image"])
        check(not [x for x in (*NAMES, "trial-", "MOSS", "group") if x in text], "nothing before reveal says which")
        for group in GROUPS:
            h = next(h for h in seen if h["makers"] == set(group))
            print(f"  one sheet of {h['title']}: {h['letters']} = " + "; ".join(sorted(NAMES_OF[m] for m in h["makers"])))
        for row in named(res["rows"]):
            print("  result row:", row)
        check(named(res["rows"]) == [
            ("MOSS-Image, maker's card", 4, 0, 4), ("MOSS-Image, 25 steps", 0, 0, 4),
            ("MOSS-Image, 25 steps, standing list", 0, 4, 4),
            ("Kromoss, maker's settings and file", 4, 0, 4), ("Kromoss", 0, 0, 4), ("Kromoss, maker's file", 0, 0, 4),
            ("Kromoss, maker's settings", 0, 0, 4)],
            f"each list's rows together, in the setting's order, counted on its own sheets: {named(res['rows'])}")


async def case_lists_short_of_makers():
    files = ("trial-kromoss-rec32", "trial-kromoss-fast32")
    with makers_named(GROUPS, files):
        seal_file("subjects", SUBJECTS[:1])
        async with line():
            state()
            await draw()
            check([set(s["cells"]) for s in index()["sheets"]].count({"trial-kromoss", "trial-kromoss-rec46"}) == 2,
                  "a maker that isn't ready is left out of its list")
            made_up_judging((), ())
            res = ask("reveal", keep=False)[-1]["results"]
        check(f"Left out, files missing: {NAMES_OF[files[0]]}; {NAMES_OF[files[1]]}." in res["notes"],
              f"and it is said: {res['notes']}")
    with makers_named(GROUPS, (*files, "trial-kromoss-rec46")):
        seal_file("subjects", SUBJECTS[:1])
        async with line():
            check(state()["total"] == 2, "a list with one ready maker makes no sheets")
            await draw()
            check([set(s["cells"]) for s in index()["sheets"]] == [set(GROUPS[0])] * 2, "the other list is judged")
            made_up_judging((), ())
            res = ask("reveal", keep=False)[-1]["results"]
        check("Left out, nothing ready to set it against: Kromoss." in res["notes"] and len(res["rows"]) == 3,
              f"said as what it is: {res['notes']}")
    with makers_named([["trial-kromoss"], ["trial-moss25", "trial-ming"]]):
        seal_file("subjects", SUBJECTS[:1])
        async with line():
            s = state()
            check(await draw() == 0 and index()["makers"] is None and s["total"] == 0 and not s["drawing"]
                  and fd.BLIND.holds() == ["trial-kromoss", "trial-moss25", "trial-ming"],
                  f"no list with two ready: nothing is decided or drawn ({s})")
    with makers_named(["trial-moss25"]):                  # the flat list is as it was: one maker alone is drawn
        seal_file("subjects", SUBJECTS[:1])
        async with line():
            state()
            check(await draw() == 2 and "g" not in index()["sheets"][0] and HOST.groups() is None, "a flat list")
    with makers_named([["trial-moss25", "trial-moss-card", "trial-moss25"], ["trial-moss-card", "no-such", 3, []],
                       "trial-kromoss"]):
        check(HOST.groups() == [["trial-moss25", "trial-moss-card"], [], ["trial-kromoss"]],
              f"a maker is in one list, once: {HOST.groups()}")


async def case_erase_while_drawing():
    async with line():
        for what, how in (("its Erase", lambda: fd.BLIND.erase()),
                          ("Erase Everything's step", lambda: fd._erase_blind({"at": time.time()}, False)),
                          ("an Erase Everything begun", sec.erase_begins)):
            seal_file("subjects", SUBJECTS)
            await draw(1)
            kept = len(files())
            PLAN["during"] = how
            await fd.BLIND.tick()
            PLAN.clear()
            while fd.QUEUE.jobs:
                await asyncio.sleep(0.01)
            check(len(files()) == (kept if how is sec.erase_begins else 0), f"{what}, during a picture: {files()}")
            fd.BLIND.erase()
    seal_file("subjects", SUBJECTS)
    state()
    now = {"at": time.time(), "records": [], "stay": 0}
    check(fd.ERASE_STEPS["blind"][0](now, 1, False) and files() == [] and now["blind"], "Erase Everything takes it")
    said = fd._erase_said(now, {"blind": True})
    check("the picture comparison, with its pictures" in said["erased"], "and says so")
    check("the picture comparison, with its pictures" not in fd._erase_said({"records": [], "stay": 0}, {"blind": True})["erased"],
          "not when there was none")


def case_week_and_repair():
    seal_file("subjects", SUBJECTS)
    state()
    fd.BLIND.sweep()
    check(fb.INDEX in files(), "a test in use stays")
    PAIRED.discard("p1")
    check(state(phone="p2")["exists"] is True and index()["phone"] == "p2", "a phone paired anew takes it up")
    PAIRED.add("p1")
    d = index()
    d["touched"] = time.time() - fb.UNTOUCHED_S - 60
    fd.BLIND._save(d)
    SETTINGS["blind_test"] = 0
    fd._sweep()
    SETTINGS["blind_test"] = 1
    check(files() == [], f"a week untouched: erased, also while off ({files()})")


def case_log():
    text = "\n".join(LOGGED)
    check(LOGGED and WORD not in text and not [x for x in (*NAMES, *EDIT_NAMES, "trial-") if x in text],
          "the log holds no words and no maker's name")


if __name__ == "__main__":
    try:
        for name, case in list(globals().items()):
            if name.startswith("case_"):
                if asyncio.iscoroutinefunction(case):
                    asyncio.run(case())
                else:
                    case()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{CHECKS} checks, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
