"""Checks of the hand-over between the chat model and pictures (12-25): holding the loan, warm-ups, loading at a mode
pick, the order after a video, small jobs, words being improved, and keeping the chat model after he leaves. Fakes only:
no card, no engine, no ComfyUI.

    python desktop/run_tests.py handoff
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="fixer-handoff-test-"))
os.environ["FIXER_HOME"] = str(HOME)
os.environ.setdefault("FIXER_COMFY", "0")
os.environ["FIXER_GLIMMER_SHARE_GB"] = "0.000001"        # 1000 bytes: SMALL stays beside a picture, BIG leaves
sys.path.insert(0, str(Path(__file__).resolve().parent))

QWEN = "basalt/Qwen4-35B-A3B-Unbound-v1.2"
SMALL = "basalt/Muse-Glimmer-1.5-30B"
BIG = "basalt/Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50"
exe = HOME / "basalt" / "engine" / "basalt-v0.11.0" / "bin" / "basalt.exe"
exe.parent.mkdir(parents=True)
exe.write_bytes(b"")
(HOME / "basalt" / "model").mkdir(parents=True)
for name, size in (("Qwen4-35B-A3B-Unbound-v1.2-GPTQ.basalt", 10),
                   ("Muse-Glimmer-1.5-30B-STQ-2.50bpw-Attn3.50.basalt", 10),
                   ("Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt", 2000)):
    (HOME / "basalt" / "model" / name).write_bytes(b"x" * size)

import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what, flush=True)


def knob(name: str, value=None) -> None:
    if value is None:
        os.environ.pop("FIXER_" + name.upper(), None)
    else:
        os.environ["FIXER_" + name.upper()] = str(value)


# ---- the fakes
class Proc:
    pid = 0
    returncode = 0

    def __init__(self, *a, **kw):
        self.gone = False

    def poll(self):
        return 0 if self.gone else None

    def wait(self, *a):
        self.gone = True

    def kill(self):
        self.gone = True


class Stuck:
    """An engine a test only pretends to have."""

    def poll(self):
        return None


calls: list = []                                         # what was done, in order
engine_args: list = []
CARD = [15.0]
RAM = [40.0]
fd._gpu_info = lambda: ("card", CARD[0], 15.9)
fd._ram = lambda: (RAM[0], 64.0)
fd._reap_stray_basalt = lambda: None
fd._wipe_basalt_private = lambda: None
fd.subprocess.run = lambda *a, **k: None                 # (taskkill)


def popen(args, *a, **kw):
    engine_args.append(list(args))
    return Proc()


fd.subprocess.Popen = popen
fd._JOB.add = lambda p: None
fd._engine_words = lambda proc: ([], threading.Event())
fd._basalt_loaded = lambda port: True
fd._llama_key_proof = lambda port, key: True
fd.gguf_choice = lambda repo: ([], "w", None)
fd.COMFY.unload_card = lambda: calls.append("unload")
fd.COMFY.free = lambda: calls.append("free")
fd.COMFY.ensure_current = lambda *a: None
fd.ENGINE.unload = lambda: calls.append("helper off")
fd.WORKER.run = lambda op, *a: calls.append("run " + op)
L = fd.LLAMA
real_resize, real_lend, real_take_back = L._resize, L.lend, L.take_back
L._resize = lambda mib: calls.append(("resize", mib)) or True
real_ask = L._ask
L._ask = lambda path, timeout: 501                       # an engine that can't sleep: the official one
logs: list = []


def reset() -> None:
    L.stop_for_good()
    fd.QUEUE = fd.JobQueue()
    fd.CHATS_ACTIVE = fd.ANSWERING = 0
    fd.LEFT_AT = fd.LEFT_KEPT = None
    fd.VIDEO_BUSY.clear()
    fd.LAST_BRAIN = QWEN
    for x in (calls, engine_args):
        x.clear()
    for name in ("basalt_hold", "basalt_back_s", "basalt_lend_mib", "warm_pictures", "load_on_pick",
                 "leave_chat_minutes", "enhance_wait_s"):
        knob(name)


def load(repo=QWEN) -> None:
    L.ensure(repo, None, lambda s: None)


def reserve() -> str | None:
    a = engine_args[-1]
    return a[a.index("--vram-reserve-mib") + 1] if "--vram-reserve-mib" in a else None


def resizes() -> list:
    return [c[1] for c in calls if isinstance(c, tuple) and c[0] == "resize"]


def running(job) -> None:
    job.state = "running"
    fd.QUEUE.jobs = [job]


def job(op="image", **p):
    return fd.Job(op, {"prompt": "x", **p}, "p1")


def until(cond, secs=5.0) -> bool:
    end = time.monotonic() + secs
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return bool(cond())


def bg(fn, *a):
    t = threading.Thread(target=fn, args=a, daemon=True)
    t.start()
    return t


# ---- F: words being written are not cut off
reset()
check(fd._leaves_card(BIG) and not fd._leaves_card(SMALL) and not fd._leaves_card(QWEN), "which model leaves the card")
for repo, waits in ((BIG, True), (QWEN, False), (SMALL, False)):
    fd.LAST_BRAIN = repo
    j = job()
    j.enhance, said = True, []
    j.enhance_done.clear()
    t = bg(fd._words_first, j, said.append)
    time.sleep(0.6)
    check(t.is_alive() == waits, f"words of {repo} waited for: {waits}")
    j.enhance_done.set()
    t.join(5)
fd.LAST_BRAIN = BIG
j = job()
j.enhance = True
j.enhance_done.clear()
t = bg(fd._words_first, j, lambda f: None)
time.sleep(0.4)
j.cancel.set()
t.join(3)
check(not t.is_alive(), "the wait for words ends on Stop")

reset()
load(BIG)
fd.ANSWERING = 1
t = bg(L.lend)
time.sleep(1.2)
check(L.running(), "a lend waits for an answer being written")
fd.ANSWERING = 0
t.join(5)
check(not L.running() and L.stepped_aside == BIG, "then the model leaves")

reset()
load(BIG)
fd.ANSWERING = 1
clock, real_mono, real_sleep = [1000.0], time.monotonic, time.sleep
time.monotonic = lambda: clock[0]
time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
try:
    L.lend()
finally:
    time.monotonic, time.sleep = real_mono, real_sleep
check(not L.running() and 90 <= clock[0] - 1000 < 100, f"the wait is bounded: {clock[0] - 1000}")

reset()
load()
fd.ANSWERING = 1
said = []
t = bg(L.pause, "video", said.append)
time.sleep(0.6)
check(L.running() and "Finishing another answer first…" in said, "a pause waits for a reply")
fd.ANSWERING = 0
t.join(5)
check(not L.running() and L.paused_for == "video", "then pauses")

# ---- E: small jobs leave the picture engine's cache alone
reset()
for op in ("cutout", "upscale"):
    calls.clear()
    fd._in_worker(op)({}, lambda f: None, threading.Event())
    check(calls == ["unload", "run " + op], f"{op} unloads the card only: {calls}")
calls.clear()
fd._in_worker("image")({}, lambda f: None, threading.Event())
check(calls[0] == "free", f"the helper's pictures still free: {calls}")

real = fd.COMFY.running, fd.COMFY._get
fd.COMFY.running, fd.COMFY._get = lambda: True, lambda path: {"queue_running": []}
RAM[0] = 0.5
calls.clear()
freed = fd.COMFY.free
fd.COMFY.free = lambda: (calls.append("free"), RAM.__setitem__(0, 40.0))
fd._in_worker("cutout")({}, lambda f: None, threading.Event())
check(calls == ["unload", "free", "run cutout"], f"short of RAM it still frees: {calls}")
fd.COMFY.free = freed
RAM[0] = 40.0
posted: list = []
real_post, fd.COMFY._post = fd.COMFY._post, lambda *a, **k: posted.append(a)
fd.COMFY.warmed.add("krea2")
fd.Comfy.free(fd.COMFY)
check(not fd.COMFY.warmed and posted, "free forgets what was warmed")
fd.COMFY.running, fd.COMFY._get = real
fd.COMFY._post = real_post

# ---- A: holding the loan
reset()
load()
check(reserve() is None and L.rest == 0, f"default start flags: {engine_args[-1]}")
for _ in range(3):
    L.lend()
check(resizes() == [8192] and L.lent == 8192, f"default: one hand-over for three pictures: {calls}")
calls.clear()
knob("basalt_back_s", 1)
fd._card_back(time.monotonic())
check(resizes() == [None] and "unload" in calls and L.lent == 0, f"default: the card comes back: {calls}")

reset()
knob("basalt_hold", 1)
load()
check(reserve() == "8192" and L.rest == 8192 and L.lent == 0, f"held from the start: {engine_args[-1]}")
L.lend()
L.lend()
calls_before = list(calls)
L.take_back(lambda: True)
check(resizes() == [] and calls == calls_before, f"holding: pictures never resize or unload: {calls}")
calls.clear()
L.lend(9216)
L.lend()
check(resizes() == [9216, 8192] and L.lent == 0, f"after a video, back to the share: {calls}")
calls.clear()
L.lend(9216)
L.take_back(lambda: True)
check(resizes() == [9216, None] and L.lent == 0, f"after a video with nothing next: {calls}")

reset()
knob("basalt_hold", 1)
load(SMALL)
check(L.rest != 8192, "holding is only for a model that can lend")

reset()
j = job()
j.on_card = True
running(j)
load()
check(L.short and reserve() == "8192", "a start beside a picture under way is a short one")
fd.QUEUE.jobs = []
engine_args.clear()
L.take_back(lambda: True)
check(len(engine_args) == 1 and not L.short and reserve() is None, "and starts over once it is done")

# a waiting job (not on the card yet) does not make the start short
reset()
j = job()
running(j)
load()
check(not L.short, "a job still waiting is not drawing")

# a long wait for the card ends when a newer picture has taken over
reset()
load()
knob("basalt_back_s", 600)
t = bg(fd._card_back, time.monotonic())
time.sleep(0.3)
fd.CARD_WANTED = time.monotonic()
t.join(3)
check(not t.is_alive(), "a superseded card-back thread ends")

# ---- G: how long the chat model stays after he leaves
freed_with: list = []
real_leave = fd._leave_free
fd._leave_free = lambda *a: freed_with.append(a)


async def leaving() -> None:
    fd.GPU = asyncio.Lock()
    reset()
    fd.FREE_AFTER_MIN = 5
    fd.LEFT_AT = 1000.0
    check(await fd._leave_check(1300.0) and freed_with == [()] and fd.LEFT_AT is None, f"default: {freed_with}")
    freed_with.clear()
    knob("leave_chat_minutes", 15)
    fd.LEFT_AT = 2000.0
    check(await fd._leave_check(2300.0) and freed_with == [(True,)], f"first everything else: {freed_with}")
    check(not await fd._leave_check(2600.0) and freed_with == [(True,)], "the chat model is kept")
    check(await fd._leave_check(2900.0) and freed_with == [(True,), ()] and fd.LEFT_AT is None, f"then it goes: {freed_with}")
    freed_with.clear()
    fd.LEFT_AT = 4000.0
    await fd._leave_check(4300.0)
    fd.LEFT_AT = None
    check(not await fd._leave_check(9000.0) and freed_with == [(True,)], "coming back cancels the second step")
    freed_with.clear()
    fd.FREE_AFTER_MIN = 0
    fd.LEFT_AT = 100.0
    check(not await fd._leave_check(1e6) and not freed_with, "never still means never")
    fd.FREE_AFTER_MIN = 20
    fd.LEFT_AT = 100.0
    check(await fd._leave_check(1300.0) and freed_with == [()], f"shorter than the grace changes nothing: {freed_with}")
    fd.FREE_AFTER_MIN = None


asyncio.run(leaving())
fd._leave_free = real_leave
reset()
load()
fd._leave_free(True)
check(L.running(), "keep_chat leaves the chat model running")
fd._leave_free()
check(not L.running(), "and without it the model stops")

# ---- D: one disk
order: list = []
real_ensure, real_warm = L.ensure, fd._warm_pictures


def slow_ensure(repo, *a):
    order.append("chat start")
    time.sleep(0.3)
    order.append("chat done")
    L.proc, L.repo, L.port = Stuck(), repo, 1
    return 1


L.ensure = slow_ensure
fd._warm_pictures = lambda rid: order.append(f"picture {rid}")

reset()
order.clear()
L.paused_for, L.resume_wanted = "video", True
fd.COMFY.last_picture = "krea2"
fd._after_job("video", None)
check(until(lambda: len(order) == 3) and order == ["chat start", "chat done", "picture krea2"],
      f"after a video: chat, then picture: {order}")
L.proc = None

reset()
order.clear()
L.paused_for, L.resume_wanted = "video", True
fd._after_job("video", "picture")
check(order == ["chat start", "chat done"], f"a picture waiting waits for the chat model: {order}")
L.proc = None

reset()
order.clear()
L.stepped_aside = SMALL
fd._after_job("video", "picture")
check(order == ["chat start", "chat done"] and L.stepped_aside is None, f"the small Glimmer is back at once: {order}")
L.proc = None

reset()
order.clear()
L.stepped_aside = BIG
fd._after_job("video", "picture")
check(not order and L.stepped_aside == BIG, "one that leaves for pictures stays off when a picture is next")

reset()
order.clear()
L.paused_for, L.resume_wanted = "video", True
fd._after_job("video", "video")
check(not order and L.paused_for == "video", "video after video loads nothing")

L.ensure, fd._warm_pictures = real_ensure, real_warm
ids: list = []
# a picture waits for a chat model that is loading; a video does not
reset()
load()
L.wanted = QWEN
calls.clear()
t = bg(L.lend)
time.sleep(0.6)
check(t.is_alive() and resizes() == [], "a picture waits for a loading chat model")
L.wanted = None
t.join(5)
check(resizes() == [8192], "then lends")
L.wanted = QWEN
t = bg(L.lend, 9216)
t.join(3)
check(not t.is_alive(), "a video does not wait for it")
L.wanted = None


# a warm-up gives way to a chat load; a real job is never put aside
async def give_way() -> None:
    reset()
    loop = asyncio.get_running_loop()
    warm = fd.Job("warm", {"for": "make"}, "")
    warm.loop = loop
    running(warm)

    async def runner():
        while not warm.cancel.is_set():
            await asyncio.sleep(0.02)
        fd.QUEUE.jobs.remove(warm)

    real_stop, fd._comfy_stop_now = fd._comfy_stop_now, lambda: None
    task = loop.create_task(runner())
    await loop.run_in_executor(None, load)
    check(warm.cancel.is_set() and L.running(), "a warm-up makes way for the chat model")
    await task
    real_job = job()
    real_job.loop, real_job.on_card = loop, True
    running(real_job)
    await loop.run_in_executor(None, fd._warm_ups_aside)
    check(not real_job.cancel.is_set(), "a real job is never put aside")
    fd._comfy_stop_now = real_stop


asyncio.run(give_way())

# ---- B: warm pictures after the chat model
reset()
lined: list = []


class Loop:
    def call_soon_threadsafe(self, fn, *a):
        lined.append(a[0])


real = (fd.COMFY.available, fd._recipe_ready, fd._picture_recipe, fd._recipe_id, fd.COMFY.running)
fd.COMFY.available, fd._recipe_ready = lambda: True, lambda r: True
fd.COMFY.running = lambda: False
fd._picture_recipe = lambda p: fd.CREATE_RECIPES["krea2"]
emitted: list = []


def warm_chat() -> None:
    lined.clear()
    fd.QUEUE.loop = Loop()
    fd.job_brain_warm({}, emitted.append, threading.Event())


fd.COMFY.last_picture = None
warm_chat()
check(L.running() and not lined, "default: the chat model only")
knob("warm_pictures", 1)
warm_chat()
check(len(lined) == 1 and lined[0].kind == "ahead" and lined[0].hidden
      and lined[0].payload == {"for": "make", "model": "Comfy-Org/Krea-2", "safe": True}, f"then pictures: {lined}")
adult = next((r for r in fd._adult_models() if r in fd.COMFY_RECIPES.values()), None)
if adult:
    fd.COMFY.last_picture = adult
    warm_chat()
    check(len(lined) == 1 and lined[0].payload["model"] == "Comfy-Org/Krea-2", "never an 18+ model at app open")
    fd.COMFY.last_picture = None
    lined.clear()
    fd._warm_pictures(adult)
    check(not lined, "and never read back")
lined.clear()
fd.LAST_BRAIN = BIG
fd._warm_pictures("krea2")
check(not lined, "not beside a model that leaves")
fd.LAST_BRAIN = QWEN
RAM[0] = 12.0
fd._warm_pictures("krea2")
check(not lined, "not when RAM is short")
RAM[0] = 40.0
fd.COMFY.running, fd.COMFY.last_recipe = lambda: True, "krea2"
fd._warm_pictures("krea2")
check(not lined, "already loaded is not read again")
fd.COMFY.last_recipe = None
fd.COMFY.running = lambda: False
L.stop_for_good()
real_ensure = L.ensure


def fails(*a):
    raise fd.UserFacing("no")


L.ensure = fails
warm_chat()
check(not lined, "nothing when the chat load failed")
L.ensure = real_ensure

# the picked picture model is the one warmed
reset()
ran: list = []


async def fake_run(wf, emit, cancel):
    ran.append(wf)


real_run, fd._comfy_run = fd._comfy_run, fake_run
real_flow, fd._warmup_workflow = fd._warmup_workflow, lambda rid: rid
fd.COMFY.warmed.clear()
fd.job_comfy_warm({"model": "Comfy-Org/Krea-2", "model_choice": "moss"}, lambda f: None, threading.Event())
check(ran == ["moss"], f"the picked model: {ran}")
fd._comfy_run, fd._warmup_workflow = real_run, real_flow
fd.COMFY.available, fd._recipe_ready, fd._picture_recipe, fd._recipe_id, fd.COMFY.running = real

# ---- an unload from the card forgets what was held, so the next warm-up reads it again
def nothing_held(how: str, act) -> None:
    reset()
    fake, running_was, post_was = fd.COMFY.unload_card, fd.COMFY.running, fd.COMFY._post
    have = fd.COMFY.available, fd._recipe_ready
    del fd.COMFY.unload_card                                 # the real one
    fd.COMFY.running, fd.COMFY._post = lambda: True, lambda *a, **k: None
    fd.COMFY.available, fd._recipe_ready = lambda: True, lambda r: True
    fd.COMFY.last_recipe = "krea2"
    fd.COMFY.warmed.add("krea2")
    try:
        act()
        check(fd.COMFY.last_recipe is None and not fd.COMFY.warmed and fd.COMFY.last_picture == "krea2",
              f"{how}: nothing counts as loaded, the last picture model is remembered")
        lined.clear()
        fd.QUEUE.loop = Loop()
        fd._warm_pictures("krea2")
        check(len(lined) == 1, f"{how}: the app-open warm-up reads it again")
    finally:
        fd.COMFY.unload_card, fd.COMFY.running, fd.COMFY._post = fake, running_was, post_was
        fd.COMFY.available, fd._recipe_ready = have


def left() -> None:
    fake = fd.COMFY.free
    del fd.COMFY.free                                        # the real one: leaving drops the RAM copies too
    try:
        fd._leave_free()
    finally:
        fd.COMFY.free = fake


nothing_held("leaving", left)
nothing_held("a cut-out", lambda: fd._in_worker("cutout")({}, lambda f: None, threading.Event()))
nothing_held("the card back", lambda: fd.COMFY.unload_card())

# ---- 12-25: off the card, kept in RAM
def real_comfy(body, answer, settings=()):
    """body(sent) with the real unload_card / leave_ram; the guard's page answers `answer` (None = it has none)."""
    reset()
    sent: list = []
    was = fd.COMFY.unload_card, fd.COMFY.running, fd.COMFY._post, fd._ram_guard_mib, fd.COMFY.free
    del fd.COMFY.unload_card
    fd.COMFY.running = lambda: True
    fd.COMFY._post = lambda path, b, timeout=30: (sent.append((path, b)), answer if path == "/fixer-card" else None)[1]
    fd._ram_guard_mib = lambda: 2048
    for k, v in settings:
        knob(k, v)
    fd.COMFY.last_recipe = "krea2"
    fd.COMFY.warmed.add("krea2")
    try:
        body(sent)
    finally:
        fd.COMFY.unload_card, fd.COMFY.running, fd.COMFY._post, fd._ram_guard_mib, fd.COMFY.free = was
        for k, _ in settings:
            knob(k)
        fd.COMFY.ram_gb = 0.0
        fd.COMFY.warmed.clear()


def kept(sent):
    check(fd.COMFY.unload_card() is True and fd.COMFY.last_recipe == "krea2" and "krea2" in fd.COMFY.warmed
          and fd.COMFY.ram_gb == 12.0, "unload keeps what was read")
    check(sent == [("/fixer-card", {"card": True, "leave_free_mib": 6144})], f"the floor is the guard plus the spare: {sent}")


def emptied(sent):
    check(fd.COMFY.unload_card() is True and fd.COMFY.last_recipe is None and not fd.COMFY.warmed,
          "nothing left counts as not loaded")


def old_guard(sent):
    check(fd.COMFY.unload_card() is False and [p for p, _ in sent] == ["/fixer-card", "/free"]
          and fd.COMFY.last_recipe is None and fd.COMFY.ram_gb == 0, f"an old guard falls back to /free: {sent}")


def as_before(sent):
    check(fd.COMFY.unload_card() is False and sent == [("/free", {"unload_models": True, "free_memory": False})]
          and fd.COMFY.leave_ram(8) is False and len(sent) == 1, f"pictures_keep_ram 0 is as before: {sent}")


def waiting(sent):
    fd.COMFY.ram_gb = 9.0
    check(fd.COMFY.unload_card() is False and [p for p, _ in sent] == ["/fixer-card"] and fd.COMFY.ram_gb == 9.0
          and fd.COMFY.last_recipe == "krea2", f"a running job: no /free is sent: {sent}")


def dropped(sent):
    fd.COMFY.free = type(fd.COMFY).free.__get__(fd.COMFY)
    fd.COMFY.ram_gb = 12.0
    fd.COMFY.free()
    check(fd.COMFY.ram_gb == 0 and fd.COMFY.last_recipe is None and not fd.COMFY.warmed
          and sent == [("/free", {"unload_models": True, "free_memory": True})], f"the full free drops everything: {sent}")


real_comfy(kept, {"done": True, "ram_mib": 12288})
real_comfy(emptied, {"done": True, "ram_mib": 200})
real_comfy(old_guard, None)
real_comfy(as_before, {"done": True, "ram_mib": 12288}, settings=[("pictures_keep_ram", 0)])
real_comfy(waiting, {"done": False, "ram_mib": 0, "waiting": True})
for how, act in (("free my computer", lambda: fd._unload_everything()),
                 ("a video", lambda: (setattr(fd.LLAMA, "paused_for", None), fd._after_job("video", "chat"))),
                 ("the phone's free time", lambda: fd._leave_free())):
    def full(sent, act=act, how=how):
        fd.COMFY.free = type(fd.COMFY).free.__get__(fd.COMFY)
        fd.COMFY.ram_gb = 12.0
        act()
        check(fd.COMFY.ram_gb == 0 and ("/free", {"unload_models": True, "free_memory": True}) in sent
              and not any(p == "/fixer-card" for p, _ in sent), f"{how} drops everything: {sent}")
    real_comfy(full, {"done": True, "ram_mib": 12288})
real_comfy(dropped, None)


def left_kept(sent):
    fd._leave_free()
    check([p for p, _ in sent] == ["/fixer-card"] and sent[0][1]["card"] and fd.COMFY.ram_gb == 12.0,
          f"pictures_keep_after_leave 1: off the card, still in RAM: {sent}")


real_comfy(left_kept, {"done": True, "ram_mib": 12288}, settings=[("pictures_keep_after_leave", 1)])


def watch(free: float) -> list:
    asked, was = [], (fd.COMFY.leave_ram, fd._ram_guard_mib, RAM[0])
    fd.COMFY.leave_ram, fd._ram_guard_mib, RAM[0] = lambda gb: asked.append(gb), lambda: 2048, free
    try:
        fd._pictures_give_way()
    finally:
        fd.COMFY.leave_ram, fd._ram_guard_mib, RAM[0] = was
    return asked


check(watch(2.1) == [6.0], f"the watch gives way under the guard: {watch(2.1)}")
check(watch(8.0) == [], "and is quiet with room")


def taken_back(card_free: bool) -> list:
    slept, was = [], (fd.COMFY.unload_card, fd.time.sleep, L.running, L.port, L.lent, L._resize)
    fd.COMFY.unload_card, fd.time.sleep = lambda: card_free, slept.append
    L.running, L.port, L.lent, L._resize, L.stepped_aside = lambda: True, 1, 5000, lambda mib: True, None
    try:
        L.take_back(lambda: True)
    finally:
        fd.COMFY.unload_card, fd.time.sleep, L.running, L.port, L.lent, L._resize = was
    return slept


check(taken_back(True) == [], "take_back does not wait when the card is free")
check(taken_back(False) == [1.0], "take_back waits when it is not")

real = fd._leaves_card, fd._comfy_run, fd._warmup_workflow, fd.COMFY.available, fd._recipe_ready, fd.COMFY.ensure_current
fd._leaves_card, fd._comfy_run, fd._warmup_workflow = lambda *a: True, fake_run, lambda rid: rid
fd.COMFY.available, fd._recipe_ready, fd.COMFY.ensure_current = lambda: True, lambda r: True, lambda *a: None


def warmed_beside(sent):
    fd.COMFY.warmed.clear()
    fd.COMFY.last_recipe = None
    fd.job_comfy_warm({"model": "Comfy-Org/Krea-2", "model_choice": "moss"}, lambda f: None, threading.Event())
    check(fd.COMFY.last_recipe == "moss" and "moss" in fd.COMFY.warmed, "a whole-card warm-up counts as loaded")


real_comfy(warmed_beside, {"done": True, "ram_mib": 12288})
fd._leaves_card, fd._comfy_run, fd._warmup_workflow, fd.COMFY.available, fd._recipe_ready, fd.COMFY.ensure_current = real


def chat_ram(left_behind: bool, free: float = 1.0) -> list:
    """Another chat model on the Windows engine, with RAM short: what the picture engine is asked."""
    reset()
    asked = []
    was = fd.COMFY.leave_ram, RAM[0]
    fd.COMFY.leave_ram, RAM[0] = lambda gb: (asked.append(("leave", gb)), left_behind)[1], free
    calls.clear()
    try:
        L.ensure(QWEN, None, lambda s: None)
    finally:
        fd.COMFY.leave_ram, RAM[0] = was
    out = [c for c in calls if c == "free"] + asked
    L.stop_for_good()
    return out


got = chat_ram(True)
check(len(got) == 1 and got[0][0] == "leave", f"another chat model gets its RAM: {got}")
got = chat_ram(False)
check(got[:1] == ["free"], f"and all of it when the shortfall can't be given: {got}")

# a 13 GB pack with only the guard + 4 GB free beside kept pictures: its whole size is asked for first
real_size, real_guard = fd._pack_gb, fd._ram_guard_mib
fd._pack_gb, fd._ram_guard_mib = lambda pack: 13.0, lambda: 4096
got = chat_ram(True, free=8.0)
check(got == [("leave", 18.0)], f"the model's size, the guard and 1 GB: {got}")
got = chat_ram(True, free=19.0)
check(got == [], f"with room for all of it nothing is taken: {got}")
fd._pack_gb, fd._ram_guard_mib = real_size, real_guard
check(abs(fd._pack_gb(Path(__file__)) - Path(__file__).stat().st_size / 1024 ** 3) < 1e-9
      and fd._pack_gb(Path(__file__).with_name("no such pack")) == fd.BASALT_RAM_GB, "the pack's size is its file's")

# ---- C: a mode pick loads its model
loaded: list = []
real_brain_warm, fd.job_brain_warm = fd.job_brain_warm, lambda p, *a: loaded.append(p["brain"])
reset()
packs = fd._chat_packs()


def slots(**p) -> None:
    fd.job_chat_slots(p, lambda f: None, None)


slots(action="set", slots=[{"name": "One", "model": QWEN}, {"name": "Two", "model": SMALL}], active="One")
slots(action="set", active="Two")
time.sleep(0.3)
check(not loaded, "default: a pick only saves")
knob("load_on_pick", 1)
slots(action="set", active="One")
check(until(lambda: loaded == [QWEN]), f"a pick loads: {loaded}")
loaded.clear()
slots(action="set", slots=[{"name": "Uno", "model": QWEN}, {"name": "Two", "model": SMALL}], active="Uno")
time.sleep(0.3)
check(not loaded, f"renaming a mode loads nothing: {loaded}")
fd.CHATS_ACTIVE = 1
slots(action="set", active="Two")
time.sleep(0.8)
check(not loaded, "it waits for a reply")
fd.CHATS_ACTIVE = 0
check(until(lambda: loaded == [SMALL]), f"then loads: {loaded}")
loaded.clear()
j = job()
running(j)
slots(action="set", active="Uno")
time.sleep(0.8)
check(not loaded, "and for a picture")
slots(action="set", active="Two")
fd.QUEUE.jobs = []
check(until(lambda: loaded == [SMALL]), "the last pick wins")
time.sleep(0.8)
check(loaded == [SMALL], f"only it: {loaded}")
loaded.clear()
video = job("video")
running(video)
L.stepped_aside = SMALL
slots(action="set", active="Uno")
check(until(lambda: L.stepped_aside == QWEN and fd.LAST_BRAIN == QWEN), "a pick during a video changes what comes back")
fd.QUEUE.jobs = []
check(until(lambda: loaded == [QWEN]), "and loads after it")
L.stepped_aside = None
fd.job_brain_warm = real_brain_warm


# ---- pictures in a row through the real line: one hand-over
async def in_a_row() -> None:
    reset()
    load()
    fd.GPU = asyncio.Lock()
    real = fd._target, fd._card_back
    fd._target = lambda op, payload: (lambda p, emit, cancel: time.sleep(0.05))
    backs: list = []
    fd._card_back = lambda *a: backs.append(a)
    agen = fd.queue_runner(None)
    await agen.__anext__()
    loop = asyncio.get_running_loop()
    for n in range(3):
        fd.QUEUE.submit(fd.Job("image", {"prompt": "x", "slot": f"s{n}"}, "p1"), loop)
    for _ in range(100):
        await asyncio.sleep(0.05)
        if backs:
            break
    check(resizes() == [8192] and len(backs) == 1, f"three pictures, one hand-over: {calls} {len(backs)}")
    fd._target, fd._card_back = real
    try:
        await agen.__anext__()
    except StopAsyncIteration:
        pass


asyncio.run(in_a_row())


# a warm-up ahead of the first picture borrows no card, so nothing is taken back and unloaded after it
async def warm_in_line() -> None:
    reset()
    load()
    calls.clear()                                            # (the start unloads)
    knob("basalt_back_s", 1)
    fd.GPU = asyncio.Lock()
    real = fd._target
    fd._target = lambda op, payload: (lambda p, emit, cancel: calls.append("warm runs"))
    agen = fd.queue_runner(None)
    await agen.__anext__()
    loop = asyncio.get_running_loop()

    def ahead():
        j = fd.Job("warm", {"for": "make"}, "")
        j.kind = "ahead"
        return j

    fd.QUEUE.submit(ahead(), loop)
    await asyncio.sleep(2.0)                                 # past the card-back wait
    check(calls == ["warm runs"], f"a warm-up neither borrows the card nor unloads: {calls}")
    calls.clear()
    L.wanted = QWEN
    fd.QUEUE.submit(ahead(), loop)
    await asyncio.sleep(0.6)
    check(not calls, "and it waits for a chat model that is loading")
    L.wanted = None
    await asyncio.sleep(0.8)
    check(calls == ["warm runs"], f"then reads: {calls}")
    fd._target = real
    try:
        await agen.__anext__()
    except StopAsyncIteration:
        pass


asyncio.run(warm_in_line())

# ---- 12-25: an engine that can sleep leaves the card without being ended
said_: list = []


class Lines(fd.logging.Handler):
    def emit(self, record):
        said_.append(record.getMessage())


fd.log.addHandler(Lines())
SLEEP, WAKE = [200], [200]                               # what it answers, in order; the last one stays


def ask(path, timeout):
    calls.append(path)
    todo = SLEEP if path == "/sleep" else WAKE
    code = todo.pop(0) if len(todo) > 1 else todo[0]
    if code == 200:
        CARD[0] = 14.5 if path == "/sleep" else 2.5
    return code


def sleeper(sleep=(200,), wake=(200,), repo=BIG) -> tuple:
    """A model loaded, with an engine that answers like this. Gives its process, key and port."""
    reset()
    for name in ("engine_sleep", "engine_sleep_keep_ram", "video_ram_gb", "memory_back_s"):
        knob(name)
    SLEEP[:], WAKE[:], RAM[0], CARD[0], L._ask = list(sleep), list(wake), 60.0, 2.5, ask
    load(repo)
    L.card_gb = 12.0
    fd.LAST_BRAIN = repo
    for x in (calls, engine_args, said_):
        x.clear()
    return L.proc, L.key, L.port


def same_engine(was) -> bool:
    return (L.proc, L.key, L.port) == was and not engine_args and L.alive()


was = sleeper()
j = job()
running(j)
L.lend()
check(L.asleep and not L.running() and same_engine(was) and L.repo == BIG and L.stepped_aside == BIG and j.on_card
      and calls == ["/sleep"], f"a picture: asleep, not ended: {calls}")
check(sum("went to sleep" in x and "13.4 -> 1.4 GB" in x for x in said_) == 1, f"one line, seconds and card: {said_}")
check(L.state() == "off" and fd._parked(BIG) and fd._card_busy(BIG), "a job has the card: off, as before")
fd.QUEUE.jobs = []
check(L.state() == "ready" and not L.starting, "the card is free: ready, never loading")
L.lend()
check(calls == ["/sleep"] and L.asleep, "a second picture finds it asleep")
said_.clear()
L.take_back(lambda: True)
check(L.running() and same_engine(was) and L.stepped_aside is None and calls[1:] == ["unload", "unload", "/wake"]
      and sum("woke in" in x for x in said_) == 1, f"back without a load, picture models off the card first: {calls} {said_}")
check(L.quick(BIG), "from now on it counts as one that is back in seconds")

# a chat wakes it; its own record of the conversation is the same engine's
was = sleeper()
fd.EFFORT_READ["c1"] = {"engine": L.key, "level": "high", "tokens": 1}
L.lend()
port = L.ensure(BIG, None, lambda s: None)
check(port == was[2] and same_engine(was) and L.running() and L.stepped_aside is None
      and fd.EFFORT_READ["c1"]["engine"] == L.key, "a message wakes it with what it held")
fd.EFFORT_READ.clear()

# a chat while the picture is drawn: waits for it, never wakes under it
was = sleeper()
j = job()
running(j)
L.lend()
try:
    L.ensure(BIG, None, lambda s: None)
    check(False, "refused while a picture is drawn")
except fd.UserFacing as err:
    check("while a picture" in str(err) and "/wake" not in calls and L.asleep, "refused while a picture is drawn")
said = []
t = bg(fd._wait_for_the_card, BIG, said.append, threading.Event())
time.sleep(0.5)
check(t.is_alive() and said == ["Finishing another job first…"], "a chat waits those seconds")
fd.QUEUE.jobs = []
t.join(3)
check(not t.is_alive(), "until it is done")
# ...and one that came between the check and the wake
running(j)
real_busy, fd._card_busy = fd._card_busy, lambda repo: False
try:
    L.ensure(BIG, None, lambda s: None)
    check(False, "a picture took the card first")
except fd.UserFacing:
    check(L.asleep and L.stepped_aside == BIG and "/wake" not in calls, "a picture that took the card first keeps it")
fd._card_busy = real_busy

# the words of the next picture are asked for at its own start, when it can wake for them
j2 = job()
fd._start_words(j2, None)
check(j2.words_later, "words wait for the job's own start")

# every refusal: today's way
for codes, tries, what in (((501,), 1, "can't"), ((404,), 1, "doesn't know the request"), ((503,), 1, "no memory for it"),
                           ((0,), 1, "no answer")):
    sleeper(sleep=codes)
    L.lend()
    check(not L.alive() and L.stepped_aside == BIG and calls.count("/sleep") == tries, f"{what}: unloaded as before: {calls}")
    L.take_back(lambda: True)
    check(L.running() and len(engine_args) == 1 and "/wake" not in calls, f"{what}: and loaded again")
was = sleeper(sleep=(409, 409, 200))
L.lend()
check(L.asleep and calls.count("/sleep") == 3 and same_engine(was), "a request still ending: asked again")
sleeper(sleep=(409,))
clock, real_mono, real_sleep = [1000.0], time.monotonic, time.sleep
time.monotonic, time.sleep = lambda: clock[0], lambda s: clock.__setitem__(0, clock[0] + s)
try:
    L.lend()
finally:
    time.monotonic, time.sleep = real_mono, real_sleep
check(not L.alive() and 10 <= clock[0] - 1000 < 12, f"one that doesn't end: ten seconds, then unloaded: {clock[0] - 1000}")
sleeper(sleep=(501,))
check(not L._sleep() and not L._sleep() and calls == ["/sleep"] and L.can_sleep is False and not said_,
      f"one that can't is asked once in a start: {calls}")
sleeper()
knob("engine_sleep", 0)
L.lend()
check(not L.alive() and "/sleep" not in calls, "engine_sleep 0: as before")
sleeper()
real_proc = L.proc
L._ask = lambda path, timeout: (L.stop(), 200)[1]
check(not L._sleep() and not L.asleep and L.proc is None, "stopped while it went to sleep: it stays stopped")

# waking: a full card is tried again, then a load
was = sleeper(wake=(503, 503, 200))
L.lend()
said = []
L.ensure(BIG, None, said.append)
check(L.running() and same_engine(was) and calls.count("/wake") == 3 and calls.count("unload") == 3
      and said == ["Waiting for the computer to be free…"], f"a full card: tried again: {calls} {said}")
for codes, what in (((503,), "a card that stays full"), ((0,), "no answer"), ((500,), "a fault")):
    was = sleeper(wake=codes)
    knob("basalt_back_s", 1)
    L.lend()
    began = time.monotonic()
    L.ensure(BIG, None, lambda s: None)
    check(L.running() and L.proc is not was[0] and L.key != was[1] and len(engine_args) == 1 and not L.asleep
          and time.monotonic() - began < 4 and any("did not wake" in x for x in said_), f"{what}: loaded again: {calls} {said_}")
sleeper()
L.lend()
L.proc.gone = True
check(not L.asleep and L.state() == "off", "an engine that died asleep")
L.ensure(BIG, None, lambda s: None)
check(L.running() and len(engine_args) == 1 and "/wake" not in calls, "is loaded again")
sleeper()
L.lend()
L._ask = lambda path, timeout: (L.stop_for_good(), 0)[1]
try:
    L.ensure(BIG, None, lambda s: None)
    check(False, "a leave during a wake")
except fd.UserFacing:
    check(not L.alive() and not engine_args, "a leave during a wake: gone, and nothing is loaded")

# a video needs the RAM a sleeping model holds
sleeper()
RAM[0] = 50.0
L.lend(9216)
check(not L.alive() and "/sleep" not in calls and L.stepped_aside == BIG, "a video, too little memory: unloaded as before")
sleeper()
L.lend(9216)
check(L.asleep, "a video, memory enough: asleep")
sleeper()
L.lend()
RAM[0] = 41.0
L.lend(9216)
check(not L.alive() and L.stepped_aside == BIG, "asleep since a picture, then a video without the memory: unloaded")
sleeper()
RAM[0] = 30.0
L.lend(9216, ram=False)
check(L.asleep, "making a voice takes only the card")

# the come-back after the last job is quick, and nothing holds an idle one for ever
sleeper()
L.lend()
began = time.monotonic()
fd._card_back(time.monotonic())
check(L.running() and time.monotonic() - began < 3, "back a second after the last picture, not after two minutes")
sleeper()
L.lend()
L.ensure(QWEN, None, lambda s: None)
check(L.repo == QWEN and L.running() and len(engine_args) == 1 and "/wake" not in calls, "another model: the sleeping one ends")
sleeper()
L.lend()
check(L.alive() and [m["in_use"] for m in fd._installed_models() if m["id"] == BIG] == [True], "asleep is in use")
fd._leave_free()
check(not L.alive() and not L.asleep, "he left: everything goes")

# the elastic model is never asked
sleeper(repo=QWEN)
L.lend()
check(resizes() == [8192] and "/sleep" not in calls, f"Qwen4 lends as before: {calls}")

# --keep-sleep-ram: only when asked for, and only to a build that has it
mark = exe.parent.parent / fd.LOCAL_BUILD
mark.write_text('{"families": ["museglimmer"], "flags": ["--keep-sleep-ram"]}', encoding="utf-8")
reset()
load(BIG)
check("--keep-sleep-ram" not in engine_args[-1], "off by default")
reset()
knob("engine_sleep_keep_ram", 1)
load(BIG)
check(engine_args[-1][-1] == "--keep-sleep-ram", "on when asked for")
mark.unlink()
reset()
load(BIG)
check("--keep-sleep-ram" not in engine_args[-1], "never to the official engine")
knob("engine_sleep_keep_ram")

# the request itself, against a small server
import http.server  # noqa: E402

heard: list = []


class Engine(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        heard.append((self.path, self.headers.get("Authorization"), self.headers.get("Content-Type"),
                      self.rfile.read(int(self.headers.get("Content-Length") or 0))))
        self.send_response(503)
        self.end_headers()
        self.wfile.write(b'{"status": "no ram"}')

    def log_message(self, *a):
        pass


server = http.server.HTTPServer(("127.0.0.1", 0), Engine)
bg(server.serve_forever)
sleeper()
L.port = server.server_address[1]
check(real_ask("/sleep", 5) == 503 and heard == [("/sleep", f"Bearer {L.key}", "application/json", b"{}")], f"{heard}")
server.shutdown()
server.server_close()
check(real_ask("/wake", 5) == 0, "nobody there: no answer")
L.port = None
check(real_ask("/wake", 5) == 0, "stopped: no answer")

print(f"{checks} checks, {failed} failed")
L.stop_for_good()
sys.exit(1 if failed else 0)
