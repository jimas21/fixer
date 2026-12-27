"""Checks of a chat model run "from memory" (12-25): its engine in Ubuntu with the file on a RAM disk there, so it
leaves the card at once for a picture and is back in seconds. Ubuntu, the Windows engine, the card and the RAM are all
fakes: nothing real is started but small Python stand-ins.

    python desktop/run_tests.py from_memory
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

HOME = Path(tempfile.mkdtemp(prefix="fixer-memory-test-"))
os.environ["FIXER_HOME"] = str(HOME)
os.environ.setdefault("FIXER_COMFY", "0")
os.environ["FIXER_GLIMMER_SHARE_GB"] = "0"               # no pack here shares the card
sys.path.insert(0, str(Path(__file__).resolve().parent))

SMALL_FILE = "Muse-Glimmer-1.5-30B-STQ-2.50bpw-Attn3.50.basalt"
BIG_FILE = "Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt"
SMALL = "basalt/Muse-Glimmer-1.5-30B"
BIG = "basalt/Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50"

exe = HOME / "basalt" / "engine" / "basalt-v0.11.0" / "bin" / "basalt.exe"
exe.parent.mkdir(parents=True)
exe.write_bytes(b"")
(HOME / "basalt" / "model").mkdir(parents=True)
for name in (SMALL_FILE, BIG_FILE):
    (HOME / "basalt" / "model" / name).write_bytes(b"weights")
big = HOME / "basalt" / "model" / BIG_FILE
side = big.parent / (big.name + ".settings.json")
SETTINGS = '{"start": {"spec": 16, "from_memory": true}}'
side.write_text(SETTINGS, encoding="utf-8")

CHILD = HOME / "stand_in.py"
CHILD.write_text(r'''
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
role, mode, log = sys.argv[1], sys.argv[2], sys.argv[3]
def note(x):
    with open(log, "a", encoding="utf-8") as f:
        f.write(x + "\n")
note("start " + role)
if role == "hold":
    if mode == "fail": print("failed: no RAM disk", flush=True); sys.exit(1)
    if mode == "size": print("failed: the copy to memory is not complete", flush=True); sys.exit(1)
    if mode == "exit": sys.exit(3)
    if mode != "hang": print("held 42", flush=True)
    for line in sys.stdin: pass
    note("end hold"); os._exit(0)
port, spec = int(sys.argv[4]), sys.argv[5]
key = sys.stdin.readline().strip() if role == "run" else open(sys.argv[6]).read()
note(f"{role} spec {spec}")
if role == "run": note("first " + key)
if mode in ("room", "roomalways") and (spec != "0" or mode == "roomalways"):
    print("--max-context 32768 needs 1690 MiB, 1504 MiB available", flush=True); sys.exit(1)
if mode == "early": print("boom", flush=True); sys.exit(1)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        code, body = 200, b'{"loaded": true}'
        if self.path == "/props" and self.headers.get("Authorization") != "Bearer " + key: code = 401
        if self.path == "/health": note("health")
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def serve():
    if mode == "slow": time.sleep(1.5)
    if mode != "silent": ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
threading.Thread(target=serve, daemon=True).start()
if role != "run":
    while True: time.sleep(1)
for line in sys.stdin:
    if line.strip(): note("stdin " + line.strip())
note("end run"); os._exit(0)
''', encoding="utf-8")
LOG = HOME / "stand_in.log"

import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what, flush=True)


# ---- the fakes
MODE = {"hold": "ok", "run": "ok", "win": "ok"}
CARD = {"free": 15200.0}                                 # MiB free with no chat model on the card
RAM = [40.0]
asked: list = []                                         # every script asked for: (which, args, inside)
children: list = []
real_popen = subprocess.Popen


def stand_in(role: str, *more: str) -> list[str]:
    return [sys.executable, "-u", str(CHILD), role, MODE[role], str(LOG), *more]


def fake_ubuntu(script, *args, inside=None):
    which = "hold" if script is fd.UBUNTU_HOLD else "run"
    asked.append((which, list(args), inside))
    if which == "hold":
        return stand_in("hold")
    args = list(args)
    return stand_in("run", args[args.index("--port") + 1], args[args.index("--spec") + 1] if "--spec" in args else "-")


WORKS_IN: list = []


class Windows(real_popen):
    """basalt.exe is a stand-in too; everything else starts as it is."""

    def __init__(self, args, *a, **kw):
        if isinstance(args, list) and str(args[0]).endswith("basalt.exe"):
            args = stand_in("win", args[args.index("--port") + 1], args[args.index("--spec") + 1] if "--spec" in args else "-",
                            args[args.index("--api-key-file") + 1])
            WORKS_IN.append(kw.get("cwd"))               # the stand-in starts in the folder the engine would
            kw.pop("env", None)
        super().__init__(args, *a, **kw)
        if str(CHILD) in [str(x) for x in (args if isinstance(args, list) else [])]:
            children.append(self)


class Tracked(fd._InUbuntu):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        children.append(self)


pauses: list = []
real_sleep = time.sleep


def sleep(s):
    if s == 3:
        pauses.append(s)
        return
    real_sleep(s)


subprocess.Popen, time.sleep = Windows, sleep
fd._InUbuntu = Tracked
fd._ubuntu_command = fake_ubuntu
fd._reap_stray_basalt = lambda: None
fd._gpu_info = lambda: ("card", (900.0 if fd.LLAMA.running() else CARD["free"]) / 1024, 15.9)
fd._ram = lambda: (RAM[0], 64.0)
comfy: list = []
fd.COMFY.unload_card = lambda: comfy.append("off card")
fd.COMFY.free = lambda: comfy.append("free")
L, M = fd.LLAMA, fd.MEMORY
logged: list = []


class Lines(fd.logging.Handler):
    def emit(self, record):
        logged.append(record.getMessage())


fd.log.addHandler(Lines())


class Job:
    def __init__(self, on_card=True, enhance=False, op="image"):
        self.on_card, self.enhance, self.op, self.kind = on_card, enhance, op, "picture"
        self.payload, self.cancel, self.enhance_done = {}, threading.Event(), threading.Event()
        self.words_later = False


RUNNING: list = [None]
fd.QUEUE.running = lambda: RUNNING[0]
fd.QUEUE.waiting = lambda: []


def said() -> list[str]:
    real_sleep(0.3)
    return LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []


def count(what: str) -> int:
    return said().count(what)


def reset(model=BIG) -> None:
    L.stop_for_good()
    M.empty()
    L.linux_off = L.room_off = 0.0
    RUNNING[0] = None
    MODE.update(hold="ok", run="ok", win="ok")
    CARD["free"], RAM[0] = 15200.0, 40.0
    for x in (asked, logged, pauses, comfy):
        x.clear()
    real_sleep(0.2)
    LOG.unlink(missing_ok=True)


def start(model=BIG, status=None):
    return L.ensure(model, None, status or (lambda s: None))


# ---- two packings of one model, and off by default
packs = fd._chat_packs()
check(sorted(packs) == [SMALL, BIG] and packs[BIG] == big, f"both are models, the first keeps its id: {list(packs)}")
check(fd._from_memory(BIG) and not fd._from_memory(SMALL), "only the pack that asks")
entry = {i: fd._settings_entry(i, packs) for i in packs}
check(entry[SMALL]["name"] == "Muse Glimmer 1.5 30B" and entry[BIG]["name"] == "Muse Glimmer 1.5 30B STQ 3.00bpw Attn3.50"
      and entry[BIG].get("from_memory") is True and "from_memory" not in entry[SMALL], f"their names: {entry}")
fd._change_settings(packs[SMALL], {"start": {"context": 24576}})
fd._change_settings(packs[BIG], {"start": {"context": 40960}})
saved = json.loads(fd.sec.read_text(fd.MODEL_SETTINGS))
check(set(saved) >= {SMALL, BIG} and fd._chat_ctx(SMALL) == 24576 and fd._chat_ctx(BIG) == 40960, f"own settings: {saved}")
fd._change_settings(packs[SMALL], None)
fd._change_settings(packs[BIG], None)
start(SMALL)
check(not asked and L.running() and not L.linux, "without the setting nothing goes to Ubuntu")
check(WORKS_IN == [str(fd.BASALT_PRIVATE)], f"12-27: the Windows engine works in its private folder under run/, where what it writes is wiped: {WORKS_IN}")
for i in (SMALL, BIG):
    a = fd._basalt_args(exe, packs[i], 1, Path("k"))
    check("from_memory" not in " ".join(a) and str(packs[i]) in a, "the Windows flags are what they were")

# ---- 12-25: kept picture models give way before the long wait for another model's RAM
def before_the_wait(free: float, old_gb: float) -> list:
    reset()
    took, key_was, empty_was, ubuntu_was = [], M.key, M.empty, fd._ubuntu_command
    M.key, RAM[0] = ("old", int(old_gb * 1024 ** 3)), free
    M.empty = lambda why="": bool(RAM.__setitem__(0, 40.0)) if old_gb >= 4 else False   # enough: it comes back
    fd.COMFY.free = lambda: (took.append("free"), RAM.__setitem__(0, 40.0))

    def no_start(*a):
        raise FileNotFoundError
    fd._ubuntu_command = no_start
    try:
        M.fill(big, lambda: False)
    finally:
        M.key, M.empty, fd._ubuntu_command = key_was, empty_was, ubuntu_was
        fd.COMFY.free = lambda: comfy.append("free")
    return took


check(before_the_wait(1.0, 1.0) == ["free"], "pictures go before the long wait")
check(before_the_wait(1.0, 30.0) == [], "not when the old model is enough")

# ---- the flags in Ubuntu
a = fd._basalt_args(exe, big, 5, Path("C:/x/key"))
u = fd._ubuntu_args(a)
check(u == [x if x != str(big) else fd.UBUNTU_MODEL for x in a[1:a.index("--api-key-file")] + a[a.index("--api-key-file") + 2:]],
      f"the same flags, the RAM disk path, no program or key file: {u}")
check(not any("C:" in x or "\\" in x or "key" in x for x in u), f"no Windows path: {u}")
check(fd._in_ubuntu(Path(r"D:\FixerDesktop\basalt\model\x.basalt")) == "/mnt/d/FixerDesktop/basalt/model/x.basalt", "/mnt/d")

# ---- a start: one copy, the key by stdin, "loaded" only after /health
reset()
lines: list = []
start(status=lines.append)
got = said()
key = L.key
check(L.running() and L.linux and L.drafter and L.repo == BIG and M.holds(big), "loaded in Ubuntu")
check([x[0] for x in asked] == ["hold", "run"] and asked[1][2] == 42 and asked[0][1] == [fd._in_ubuntu(big), "7"],
      f"the holder, then the engine inside it: {asked}")
check("first " + key in got and "stdin loaded" in got and got.index("health") < got.index("stdin loaded"), f"stdin: {got}")
check(not any(key in str(x) for x in asked) and not any(key in x for x in logged) and key not in os.environ.values()
      and not fd.BASALT_KEY.exists(), "the key is nowhere else")
check(lines[-1] == "Loading Muse Glimmer 1.5 30B… about 10 s", f"an honest time for the copy: {lines}")
check(any(x.startswith("chat model file in memory: ") for x in logged)
      and any(x.startswith("the chat model runs from memory: loaded in ") and x.endswith("drafter on") for x in logged), f"{logged}")
check("run from memory in Ubuntu, drafter on" in fd._models_facts(""), "and it says so when asked")
check(fd._loading_line(big, True) == "Loading Muse Glimmer 1.5 30B…", "held: no time")
L.stop()
start()
check(count("start hold") == 1 and count("start run") == 2, "a second start of the same file doesn't copy")
L.stop()
os.utime(big, ns=(1, 1))
start()
check(count("start hold") == 2 and count("end hold") == 1, "a changed file is copied again")

# ---- a picture: it leaves, the file stays, it is back after a moment
reset()
start()
RUNNING[0] = job = Job(on_card=False)
took = time.monotonic()
L.lend()
took = time.monotonic() - took
check(not L.running() and L.stepped_aside == BIG and M.holds(big) and job.on_card and took < 2.5, f"left: {took:.1f}")
check(any(x.startswith("the chat model left the card in ") for x in logged), f"{logged}")
L.lend()
L.lend()                                                 # two more pictures in the line: nothing more to leave
RUNNING[0] = None
took = time.monotonic()
fd._card_back(time.monotonic())
took = time.monotonic() - took
check(L.running() and L.linux and L.stepped_aside is None and took < 8, f"back without the two minutes: {took:.1f}")
check(count("start run") == 2 and count("end run") == 1 and count("start hold") == 1, f"one leave, one return: {said()}")
check(any(x.startswith("the chat model is back on the card in ") for x in logged), f"{logged}")

# ---- a video, another model, leave, idle, free, forget, quit
reset()
start()
L.lend(9216)
check(not L.running() and M.proc is None and L.stepped_aside == BIG and "chat model file out of memory (video)" in logged,
      f"a video takes the RAM too: {logged}")
check(count("end run") == 1 and count("end hold") == 1, f"both ended: {said()}")
reset()
start()
L.lend()
L.lend(9216)                                             # no engine now, but the file is still held
check(M.proc is None and L.stepped_aside == BIG, "a video after a picture")
reset()
start()
start(SMALL)
check(L.repo == SMALL and not L.linux and M.proc is None and "chat model file out of memory (another model)" in logged,
      f"another chat model: {logged}")
reset()
start()
fd.ENGINE.unload = lambda: None
fd._leave_free()
check(not L.running() and M.holds(big), "leave keeps the file")


async def idle_once():
    real = asyncio.sleep
    turns = [0]

    async def fast(s, *a):
        turns[0] += 1
        await real(0.3 if turns[0] > 1 else 0)
    asyncio.sleep = fast
    try:
        gen = fd.idle_unloader(None)
        await gen.__anext__()
        await real(0.2)
        try:
            await gen.__anext__()
        except StopAsyncIteration:
            pass
    finally:
        asyncio.sleep = real


fd.LAST_USE = fd.LAST_CHAT = fd.LAST_SEEN = -1e9
fd.IDLE_UNLOAD, fd.FREE_AFTER_MIN, fd.LEFT_AT = 1, None, None
asyncio.run(idle_once())
check(M.proc is None and "chat model file out of memory (idle)" in logged, f"idle empties it: {logged}")
for what, act in (("free memory", fd._unload_everything),
                  ("forget", lambda: fd.job_forget({}, lambda f: None, threading.Event())),
                  ("quit", fd._shutdown_cleanup)):
    reset()
    fd.ENGINE.unload = fd.WORKER.stop = fd.COMFY.stop = lambda: None
    start()
    holder, engine = M.proc, L.proc
    try:
        act()
    except Exception as e:                               # noqa: BLE001
        check(False, f"{what}: {type(e).__name__}: {e}")
    check(M.proc is None and not L.running() and holder.poll() is not None and engine.poll() is not None,
          f"{what} ends both")

# ---- a picture that begins while the model loads
reset()
MODE["run"] = "slow"
errors: list = []


def chat():
    try:
        start()
    except fd.UserFacing as e:
        errors.append(str(e))


t = threading.Thread(target=chat)
t.start()
while not (L.starting and L.proc is not None):
    real_sleep(0.02)
L.lend()
t.join(20)
check(not L.running() and L.stepped_aside == BIG and errors, f"it gives way: {errors}")
MODE["run"] = "ok"
L.take_back(lambda: True)
check(L.running() and L.repo == BIG and L.stepped_aside is None, "and still comes back")

# ...and waits for a card that is freed late: the engine in Ubuntu was still loading, so L.linux was not set yet
reset()
MODE["run"] = "slow"
errors.clear()
usual_card = fd._gpu_info
freed: list = []                                         # when the engine had ended


def late_card():
    engine = next((c for c in reversed(children) if isinstance(c, Tracked) and c.poll() is None), None)
    if engine is not None and engine is watched:
        return "card", 6.0, 15.9
    freed.append(time.monotonic())
    return "card", (6.0 if time.monotonic() < freed[0] + 0.7 else CARD["free"] / 1024), 15.9


t = threading.Thread(target=chat)
t.start()
while not (L.starting and L.proc is not None):
    real_sleep(0.02)
watched, fd._gpu_info = L.proc, late_card
check(not L.linux, "still loading")
L.lend()
late = time.monotonic() - freed[0] if freed else 0.0
fd._gpu_info = usual_card
t.join(20)
check(late >= 0.65 and not L.running() and L.stepped_aside == BIG, f"waits until the card is free: {late:.2f}")

# ...a whole-card model that isn't from memory, still loading: ended and not brought back, as before
reset(SMALL)
MODE["win"] = "slow"
errors.clear()


def chat_small():
    try:
        start(SMALL)
    except fd.UserFacing as e:
        errors.append(str(e))


t = threading.Thread(target=chat_small)
t.start()
while not (L.starting and L.proc is not None):
    real_sleep(0.02)
L.lend()
t.join(20)
check(not L.running() and L.stepped_aside is None and errors, f"not from memory: as before: {L.stepped_aside} {errors}")
# ...and before its engine has started it is left alone
reset()
L.starting, L.wanted = True, SMALL
gen = L.gen
L.lend()
check(L.gen == gen and L.stepped_aside is None, "a load not yet running is left as it was")
L.starting, L.wanted = False, None

# ...one that takes the card while the file is being copied
reset()
real_fill = M.fill


def fill_then_picture(pack, gave_up):
    why = real_fill(pack, gave_up)
    RUNNING[0] = Job()
    return why


M.fill = fill_then_picture
try:
    start()
    check(False, "not beside a picture")
except fd.UserFacing as e:
    check("can't load while a picture or video is being made" in str(e) and L.stepped_aside == BIG and not L.running(), str(e))
del M.fill

# ---- a come-back refused by a new picture, and one overtaken by another model
reset()
start()
L.lend()
RUNNING[0] = Job()
answers = iter([True, False, False])
L.take_back(lambda: next(answers))
check(L.stepped_aside == BIG and not L.running(), "not lost")
RUNNING[0] = None
real_ensure = L.ensure


def overtaken(repo, choice, status, epoch=None):
    del L.ensure
    start(SMALL)
    raise fd.UserFacing("The chat model was stopped before it was ready. Try again.")


L.ensure = overtaken
answers = iter([True, False, False])
L.take_back(lambda: next(answers))
check(L.stepped_aside is None and L.repo == SMALL, "another model was loaded meanwhile: dropped")

# ---- a chat during a picture waits; during a video it is told why
reset()
RUNNING[0] = Job()
fd.QUEUE.busy = lambda: RUNNING[0] is not None
heard: list = []
threading.Timer(0.6, lambda: RUNNING.__setitem__(0, None)).start()
fd._wait_for_the_card(BIG, heard.append, threading.Event())
check(heard == ["Finishing another job first…"] and RUNNING[0] is None, f"waits: {heard}")
start()
check(L.running(), "then starts")
reset()
RUNNING[0] = Job()
fd.VIDEO_BUSY.set()
heard = []
fd._wait_for_the_card(BIG, heard.append, threading.Event())
check(not heard, "no waiting for a video")
try:
    start()
    check(False, "refused during a video")
except fd.UserFacing as e:
    check("picture or video" in str(e), str(e))
fd.VIDEO_BUSY.clear()

# ---- improve my words: the model finishes them before it leaves
reset()
RUNNING[0] = job = Job(on_card=False, enhance=True)
fd.LAST_BRAIN = BIG
heard = []


def write_words():
    start()                                              # a stepped-aside model is fetched for them
    heard.append("written while running" if L.running() else "not running")
    job.enhance_done.set()


t = threading.Thread(target=write_words)
t.start()
fd._words_first(job, heard.append)
t.join(20)
check(job.enhance_done.is_set() and "written while running" in heard
      and any(isinstance(x, dict) and x["v"] == "Reading your description…" for x in heard), f"{heard}")
L.lend()
check(not L.running() and L.stepped_aside == BIG, "then it leaves")
job2 = Job(on_card=False, enhance=True)
job2.cancel.set()
took = time.monotonic()
fd._words_first(job2, lambda f: None)
check(time.monotonic() - took < 1, "Stop is respected")
fd.LAST_BRAIN = SMALL
os.environ["FIXER_GLIMMER_SHARE_GB"] = "13.6"            # it stays beside a picture: nothing to wait for
took = time.monotonic()
fd._words_first(Job(on_card=False, enhance=True), lambda f: None)
check(time.monotonic() - took < 1, "a model that isn't from memory: as before")
os.environ["FIXER_GLIMMER_SHARE_GB"] = "0"

# ---- improve my words, two pictures in the line while a third is drawing: nobody's words are lost
reset()
fd.LAST_BRAIN = BIG
RUNNING[0] = Job()                                       # one drawing: the model is off the card
asked_for: list = []
later: list = []
real_enhance = fd._enhance_job


def write(job):
    try:
        start()
        asked_for.append(job)
    except fd.UserFacing as e:
        asked_for.append(str(e))
    job.enhance_done.set()


fd._enhance_job = write
loop = SimpleNamespace(run_in_executor=lambda ex, f, *a: later.append(f))
two = [Job(on_card=False, enhance=True), Job(on_card=False, enhance=True)]
for j in two:
    fd._start_words(j, loop)
check(not later and not asked_for and all(j.words_later for j in two), "nothing is asked while they wait")
for j in two:
    RUNNING[0] = j
    fd._words_first(j, lambda f: None)
    check(asked_for[-1] is j and j.enhance_done.is_set(), f"written at its start: {asked_for}")
    L.lend()
    check(not L.running() and L.stepped_aside == BIG, "then the model leaves for its picture")
gone_job = Job(on_card=False, enhance=True)
gone_job.words_later = True
gone_job.cancel.set()
fd._words_first(gone_job, lambda f: None)
check(len(asked_for) == 2 and not L.running(), "a stopped job asks nothing")
fd.LAST_BRAIN = SMALL
other = Job(on_card=False, enhance=True)
fd._start_words(other, loop)
check(later == [write] and not other.words_later, "another model: written while it waits, as before")
fd._enhance_job = real_enhance

# ---- the engine's script ends its leader by pid too: the input can close before setsid has made the session
check('pkill -KILL -s "$pid"; kill -KILL "$pid"; }' in fd.UBUNTU_RUN, "a stop right at the start ends the engine")

# ---- room for the drafter
reset()
CARD["free"] = 14000.0
start()
check(L.running() and L.linux and not L.drafter and count("run spec 0") == 1 and count("start run") == 1
      and any(x.startswith("no room for the drafter: 14000 MiB of the card free, 14880 wanted") for x in logged), f"{logged}")
reset()
MODE["run"] = "room"
start()
check(L.linux and not L.drafter and count("run spec 16") == 1 and count("run spec 0") == 1 and not pauses
      and L.room_off > time.monotonic() + 500, f"a second try without it, no pause: {said()}")
L.stop()
MODE["run"] = "ok"
start()
check(not L.drafter and count("run spec 16") == 1, "not tried again for a while")
fd.Comfy._kill_locked(fd.COMFY)
L.stop()
start()
check(L.drafter, "the picture engine stopping: tried again")

# ---- every failure falls back to the Windows engine, once, and stays there a while
real_command = fake_ubuntu
for what, hold, run, says in (("no RAM disk", "fail", "ok", "no RAM disk"),
                              ("the copy", "size", "ok", "not complete"),
                              ("no Ubuntu", "exit", "ok", "exit code 3"),
                              ("too long", "hang", "ok", "took too long"),
                              ("ends early", "ok", "early", "did not load"),
                              ("never room", "ok", "roomalways", "did not load"),
                              ("not reachable", "ok", "silent", "did not load"),
                              ("no memory", "ok", "ok", "not enough memory"),
                              ("no Linux layer", "ok", "ok", "no Linux layer")):
    reset()
    MODE.update(hold=hold, run=run)
    os.environ["FIXER_MEMORY_FILL_S"] = "1" if hold == "hang" else "20"
    os.environ["FIXER_MEMORY_START_S"] = "2" if run == "silent" else "20"
    if what == "no memory":
        RAM[0] = 2.0
    if what == "no Linux layer":
        fd._ubuntu_command = lambda script, *a, inside=None: [str(HOME / "no-wsl.exe")]
    start()
    fd._ubuntu_command = real_command
    lost = [x for x in logged if x.startswith("the chat model can't run from memory: ")]
    check(L.running() and not L.linux and M.proc is None and len(lost) == 1 and says in lost[0]
          and L.linux_off > time.monotonic() + 500, f"{what}: {logged}")
    L.stop()
    asked.clear()
    start()
    check(L.running() and not asked, f"{what}: not tried again for 10 minutes")
    check(not L.quick(BIG), f"{what}: it behaves as any big model meanwhile")
del os.environ["FIXER_MEMORY_FILL_S"], os.environ["FIXER_MEMORY_START_S"]

# ---- ending closes the input before anything is killed; a stop during the copy returns at once
reset()
start()
order: list = []
proc = L.proc
real_close = proc.stdin.close
proc.stdin.close = lambda: (order.append("input closed"), real_close())
real_kill = real_popen.kill
real_popen.kill = lambda self: (order.append("killed"), real_kill(self))
proc.kill()
real_popen.kill = real_kill
check(order[0] == "input closed" and "killed" not in order and proc.poll() is not None, f"{order}")
reset()
MODE["hold"] = "hang"
errors = []
t = threading.Thread(target=chat)
t.start()
while M.proc is None:
    real_sleep(0.02)
took = time.monotonic()
L.stop()
t.join(10)
check(time.monotonic() - took < 2 and errors and M.proc is not None and M.proc.poll() is None,
      f"a stop during the copy returns at once and the copy goes on: {errors}")

# ---- what the chat says
reset()
check(fd._loading_line(big, False).startswith("Loading Muse Glimmer 1.5 30B"), "the Windows line")
for size, gb, want in ((14_900_000_000, "14.9 GB", "about 30 s"), (59_000_000_000, "59 GB", "about 120 s")):
    pack = SimpleNamespace(stem=big.stem, stat=lambda: SimpleNamespace(st_size=size, st_mtime_ns=1))
    check(fd._loading_line(pack, True) == f"Loading Muse Glimmer 1.5 30B… {want}", f"{gb}: {fd._loading_line(pack, True)}")

L.stop_for_good()
M.empty()
real_sleep(1.0)
check(all(c.poll() is not None for c in children) and len(children) > 10,
      f"nothing is left running: {sum(c.poll() is None for c in children)}")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
