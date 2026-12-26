"""Checks of the chat models (12-24): one engine for all of them, one folder of packs, the owner's named slots, which one
answers, each model's own settings, and what each is sent. Fakes only.

    python desktop/run_tests.py chat_models
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="fixer-models-test-"))
os.environ["FIXER_HOME"] = str(HOME)
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))


def engine(version: str, root: str = "basalt") -> Path:
    path = HOME / root / "engine" / f"basalt-v{version}" / "bin" / "basalt.exe"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def put(name: str, root: str = "basalt") -> Path:
    path = HOME / root / "model" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


QWEN_FILE, QWEN = "Qwen4-35B-A3B-Unbound-v1.2-GPTQ.basalt", "basalt/Qwen4-35B-A3B-Unbound-v1.2"
engine("0.10.0")
qwen = put(QWEN_FILE)                                    # there before the import: importing must write nothing

import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def refused(fn, what: str, says: str = "") -> None:
    try:
        fn()
        check(False, f"refused: {what}")
    except fd.UserFacing as e:
        check(says in str(e), f"{what}: {e}")


class Warned:
    def __init__(self):
        self.lines: list = []

    def __enter__(self):
        self.real, fd.log.warning = fd.log.warning, lambda msg, *a: self.lines.append(msg % a)
        return self.lines

    def __exit__(self, *exc):
        fd.log.warning = self.real


def slots(**p):
    out: list = []
    fd.job_chat_slots(p or {"action": "get"}, out.append, None)
    return out[-1]["chat_slots"]


def op(**p):
    out: list = []
    fd.job_model_settings(p, out.append, None)
    return out[-1]["model_settings"]


class Alive:
    pid = 0

    def poll(self): return None


class Cache:
    size_on_disk, repos = 0, []


L = fd.LLAMA
stops: list = []
L.stop = lambda: stops.append(1)
L._ask = lambda path, timeout: 501                       # an engine that can't sleep: the official one
fd.COMFY.unload_card = lambda: None
e, k = Path("e"), Path("k")

check(not fd.MODEL_SETTINGS.exists() and fd.LAST_BRAIN == fd.MOE_BRAIN, "importing writes nothing")

def flags(args):
    out, key = {}, None
    for a in args[2:]:
        if a.startswith("--"):
            key = a
            out[key] = None
        else:
            out[key] = a
    return out, len(args)


def same(got, want: list, what: str) -> None:
    check(flags(got) == flags(want) and got[:2] == want[:2], what + f": {got}")



def qwen_flags(exe: Path, reserve) -> list:
    return [str(exe), "serve", "--model", str(qwen), "--alias", "fixer", "--host", "127.0.0.1", "--port", "1",
            "--api-key-file", "k", "--health-loading", "503", "--kv", "nvfp4", "--max-context", "65536",
            "--max-running", "2", "--vision", "dynamic",
            *(["--vision-cache-mib", "0"] if "v0.10." not in exe.as_posix() and "v0." in exe.as_posix() else []),
            "--vram-elastic", "--conversation-cache-disk-mib", "0", "--ram-reserve-mib", "1024",
            "--totals-file", "none"] + (["--vram-reserve-mib", "8192"] if reserve else [])


# a settings file that can't be read is left alone, and nothing is saved over it
fd.MODEL_SETTINGS.write_text("{half a file", encoding="utf-8")
with Warned() as warned:
    got = slots()
    check([s["name"] for s in got["slots"]] == ["Default", "Open", "Private"] and got["active"] == "Default"
          and fd._chat_model() == QWEN, f"unreadable: the slots in memory: {got}")
    refused(lambda: op(action="set", model=QWEN, values={"effort": "low"}), "a setting over a broken file")
    refused(lambda: slots(action="set", active="NSFW"), "a slot over a broken file")
check(fd.sec.read_text(fd.MODEL_SETTINGS) == "{half a file" and len(warned) == 1, f"and it is as it was: {warned}")
fd.MODEL_SETTINGS.unlink()

# the first run: three slots on the one model there is, saved, so that a model added later changes nothing
check(fd._chat_model() == QWEN, "the one model answers")
saved = json.loads(fd.sec.read_text(fd.MODEL_SETTINGS))["chat_slots"]
check(saved == {"slots": [{"name": n, "model": QWEN} for n in ("Default", "Open", "Private")], "active": "Default"}, f"saved: {saved}")
aardvark = put("Aardvark-1B.basalt")
AARD = "basalt/Aardvark-1B"
check(list(fd._chat_packs()) == [AARD, QWEN] and fd._chat_model() == QWEN and fd._answering() == QWEN
      and fd._brain_name() == "Qwen4-35B-A3B-Unbound-v1.2", "a model added later doesn't take over")
aardvark.unlink()

# one engine for every model: the newest by version number
today = fd._basalt_args(*fd._basalt_files(), 1, k)
same(today, qwen_flags(HOME / "basalt" / "engine" / "basalt-v0.10.0" / "bin" / "basalt.exe", None), "Qwen4 on 0.10.0 as today")
engine("0.9.0")
check(fd._engine().parents[1].name == "basalt-v0.10.0", "0.10.0 is newer than 0.9.0")
# what still sits in basalt-trial is not looked at
engine("0.99.0", "basalt-trial")
put("Muse-Glimmer-1.5-30B-Unbound-STQ.basalt", "basalt-trial")
(HOME / "basalt-trial" / "on").write_text("basalt/Muse-Glimmer-1.5-30B-Unbound", encoding="utf-8")
check(list(fd._chat_packs()) == [QWEN] and fd._engine().parents[1].name == "basalt-v0.10.0"
      and fd._basalt_args(*fd._basalt_files(), 1, k) == today, "basalt-trial changes nothing")

put("Muse-Glimmer-1.5-30B-Unbound-STQ-2.50bpw-Attn3.00.basalt")
g_open = put("Muse-Glimmer-1.5-30B-OpenUncensored-STQ-2.50bpw-Attn3.00.basalt")
put("Some-New-Model-8B-NVFP4.basalt")
put("Mistral-5-Nano-NVFP4.basalt")
UNBOUND, OPEN = "basalt/Muse-Glimmer-1.5-30B-Unbound", "basalt/Muse-Glimmer-1.5-30B-OpenUncensored"
NEW, MISTRAL = "basalt/Some-New-Model-8B", "basalt/Mistral-5-Nano"
ALL = [MISTRAL, OPEN, UNBOUND, QWEN, NEW]
g = fd._chat_packs()[UNBOUND]
newest = engine("0.11.0")
check(sorted(fd._chat_packs()) == sorted(ALL), "every file is a model, whatever it is called")
check(all(fd._basalt_files(i) == (newest, fd._chat_packs()[i]) for i in ALL), "the newest engine runs every one")
same(fd._basalt_args(*fd._basalt_files(QWEN), 1, k), qwen_flags(newest, None), "Qwen4's flags don't change with the engine")

# 12-25: an engine built on this computer, beside the official one of the same version
here = engine("0.11.0-sleep")
mark = here.parent.parent / fd.LOCAL_BUILD
before = {i: fd._start_rows(fd._chat_packs()[i], {}) for i in ALL}
mark.write_text(json.dumps({"families": ["museglimmer"], "flags": ["--keep-sleep-ram"]}), encoding="utf-8")
check([fd._basalt_files(i)[0] for i in (UNBOUND, OPEN, QWEN, MISTRAL, NEW)] == [here, here, newest, newest, newest],
      "a local build runs the models it was built for, the release the others")
check(fd._engine() == newest and {i: fd._start_rows(fd._chat_packs()[i], {}) for i in ALL} == before, "nothing else changes")
os.environ["FIXER_LOCAL_ENGINE"] = "0"
check(fd._basalt_files(UNBOUND)[0] == newest, "local_engine 0: the release")
del os.environ["FIXER_LOCAL_ENGINE"]
for bad in ("not json", "[]", '{"families": "museglimmer"}'):
    mark.write_text(bad, encoding="utf-8")
    check(fd._basalt_files(UNBOUND)[0] == newest, f"a mark that says nothing usable: the release ({bad})")
mark.write_text('{"families": ["museglimmer"]}', encoding="utf-8")
later = engine("0.11.1")
check(fd._basalt_files(UNBOUND)[0] == later, "a newer release goes before an older local build")
later.unlink()

# it does not start: the official one, at once and for an hour, with one line in the log; "room" is not its fault
tried: list = []


def fails(how):
    def once(repo, *a):
        exe = fd._basalt_files(repo)[0]
        tried.append((exe.parents[1].name, L.tight))
        if exe == here or how == "room" and len(tried) < 2:
            gone = fd.UserFacing("no")
            gone.engine = exe
            if how != "too long":
                gone.ended_early = how
            raise gone
        return 7
    return once


real_wait, fd.time.sleep = fd.time.sleep, lambda s: None
for how in ("other", "too long"):
    tried.clear()
    L._start_once = fails(how)
    with Warned() as lines:
        port = L._start(UNBOUND, None, lambda s: None)
    check(port == 7 and tried == [("basalt-v0.11.0-sleep", False), ("basalt-v0.11.0", False)] and len(lines) == 1
          and "basalt-v0.11.0-sleep" in lines[0], f"{how}: {tried} {lines}")
    check(fd._basalt_files(UNBOUND)[0] == newest, "and the release for the next hour")
    fd.ENGINE_OFF.clear()
tried.clear()
L._start_once = fails("room")
try:
    L._start(UNBOUND, None, lambda s: None)
except fd.UserFacing:
    pass
check(tried == [("basalt-v0.11.0-sleep", False), ("basalt-v0.11.0-sleep", True)] and not fd.ENGINE_OFF, f"room: {tried}")
newest.unlink()
older = HOME / "basalt" / "engine"
hidden = [f for f in older.glob("*/bin/basalt.exe") if f != here]
for f in hidden:
    f.unlink()
check(not fd._local_build_failed(here, g) and fd._basalt_files(UNBOUND)[0] == here, "the only engine there is stays in use")
for f in (newest, *hidden):
    f.write_bytes(b"")
del L._start_once
fd.time.sleep, L.tight = real_wait, False
mark.unlink()
here.unlink()

# what a deploy ends: Fixer's engines, not one under test beside them
import fixerctl as fx  # noqa: E402

R = r"C:\FixerDesktop"
ours = R + r"\basalt\engine\basalt-v0.11.0-sleep"
test = R + r"\basalt\build\basalt-sleep"
for exe, cmd, want in ((ours + r"\bin\basalt.exe", ours + r"\bin\basalt.exe serve", True),
                       (ours + r"\.venv\Scripts\python.exe", rf"python -m serve.server --engine-bin {ours}\bin\basalt.exe", True),
                       (test + r"\bin\basalt.exe", test + r"\bin\basalt.exe serve", False),
                       # its .venv is a link into the official folder, so its python's own path is there
                       (ours + r"\.venv\Scripts\python.exe", rf"python -m serve.server --engine-bin {test}\bin\basalt.exe", False)):
    check(fx.is_leftover(5000, exe, cmd, 1, R, set()) == want, f"a deploy ends it: {want}: {exe} {cmd}")

# which model answers what the phone asks for
slots(action="set", slots=[{"name": "SFW", "model": QWEN}, {"name": "Uncensored", "model": OPEN},
                           {"name": "NSFW", "model": UNBOUND}], active="SFW")
for said, want, what in ((None, QWEN, "nothing"), ("", QWEN, "empty"), ("slot:nsfw", UNBOUND, "a slot"),
                         ("slot:Uncensored", OPEN, "another"), ("slot:nobody", QWEN, "an unknown slot"), (OPEN, OPEN, "an id"),
                         (fd.MOE_BRAIN, QWEN, "today's app's built-in id"), (fd.QWEN36_BRAIN, QWEN, "an older one"),
                         ("basalt/Gone-1", QWEN, "an id that is not there"), (7, QWEN, "not text")):
    check(fd._chat_model(said) == want, f"{what}: {fd._chat_model(said)}")
check(fd._slot_name("slot:nsfw", UNBOUND) == "NSFW" and fd._slot_name(None, QWEN) == "SFW"
      and fd._slot_name(OPEN, OPEN) == "Uncensored" and fd._slot_name(NEW, NEW) == "", "the slot an answer is for")
slots(action="set", active="nsfw")
check(fd._chat_model(fd.MOE_BRAIN) == UNBOUND and slots()["active"] == "NSFW", "the active slot answers the rest")
gone = g_open.read_bytes()
g_open.unlink()
with Warned() as warned:
    check(fd._chat_model("slot:uncensored") == MISTRAL and fd._chat_model("slot:uncensored") == MISTRAL, "a missing one: any model")
check(len(warned) == 1 and "Uncensored" in warned[0], f"said once: {warned}")
got = slots(action="set", slots=[{"name": "SFW", "model": QWEN}, {"name": "Rough", "model": OPEN},
                                 {"name": "NSFW", "model": UNBOUND}])
check(got["slots"][1] == {"name": "Rough", "model": OPEN} and OPEN not in got["models"], "renamed while its file is away")
g_open.write_bytes(gone)
check(fd._chat_model("slot:rough") == OPEN, "and it is back when the file is")

# the slots operation
stops.clear()
L.proc, L.repo = Alive(), QWEN
op(action="set", model=UNBOUND, values={"effort": "low"})
eight = [{"name": f"S{i}", "model": None} for i in range(8)]
got = slots(action="set", slots=eight, active="S7")
check(got["slots"] == eight and got["active"] == "S7" and got["max"] == 8 and sorted(got["models"]) == sorted(ALL), f"eight: {got}")
got = slots(action="set", slots=[{"name": " Last ", "model": NEW}, {"name": "S7", "model": None}])
check(got["slots"] == [{"name": "Last", "model": NEW}, {"name": "S7", "model": None}] and got["active"] == "S7",
      f"reordered, assigned, the active one kept: {got}")
got = slots(action="set", active="Last")
check(got["active"] == "Last" and fd._chat_model() == NEW, "the active one chosen")
before = fd.MODEL_SETTINGS.read_bytes()
for bad, what in (({"slots": []}, "no slot"), ({"slots": eight + [{"name": "S9"}], "active": "S0"}, "nine"),
                  ({"slots": "SFW"}, "not a list"), ({"slots": ["SFW"]}, "not slots"),
                  ({"slots": [{"name": "  "}], "active": " "}, "a blank name"), ({"slots": [{"name": "x" * 25}]}, "a long name"),
                  ({"slots": [{"name": "a\nb"}]}, "a line break"), ({"slots": [{"name": 3}]}, "a number"),
                  ({"slots": [{"name": "Last"}, {"name": "last"}]}, "twice"),
                  ({"slots": [{"name": "Last", "model": "basalt/Nope"}]}, "a model that isn't there"),
                  ({"slots": [{"name": "Last", "model": 4}]}, "not an id"), ({"active": "Nobody"}, "an unknown active"),
                  ({"active": 2}, "a number as active"),
                  ({"slots": [{"name": "Renamed", "model": NEW}]}, "the active one renamed, none sent"), ({}, "nothing")):
    refused(lambda: slots(action="set", **bad), what)
    check(fd.MODEL_SETTINGS.read_bytes() == before, f"and nothing saved: {what}")
refused(lambda: slots(action="reset"), "an unknown action")
check(not stops and json.loads(fd.sec.read_text(fd.MODEL_SETTINGS))[UNBOUND] == {"effort": "low"}, "model settings survive, nothing is stopped")
op(action="reset", model=UNBOUND)
slots(action="set", slots=[{"name": "SFW", "model": QWEN}, {"name": "Uncensored", "model": OPEN},
                           {"name": "NSFW", "model": UNBOUND}], active="SFW")

# the engine changes model only when the next chat needs another pack
started: list = []
L._start = lambda repo, *a: started.append(repo) or 2
L.proc, L.repo, L.port, L.on_gpu = Alive(), QWEN, 1, True
check(L.ensure(QWEN, None, lambda s: None) == 1 and L.ensure(fd.MOE_BRAIN, None, lambda s: None) == 1
      and L.ensure("slot:sfw", None, lambda s: None) == 1 and not started, "the same pack, under any name: no restart")
check(L.ensure("slot:nsfw", None, lambda s: None) == 2 and started == [UNBOUND], f"another pack starts: {started}")
del L._start

# while a model loads, it is the one asked about, not the active slot's
slots(action="set", active="NSFW")
seen: list = []


def slow(repo, *a):
    L.starting = True
    stops.clear()
    lender = threading.Thread(target=L.lend)             # a picture: it waits for this load before lending
    lender.start()
    time.sleep(0.3)
    loading, L.wanted = L.wanted, None                   # ...which ends here, as _start does it
    lender.join(10)
    L.wanted = loading
    op(action="set", model=QWEN, values={"start": {"context": 40960}})
    seen.extend([fd._answering(), L.stepped_aside, len(stops)])
    L.starting = False
    return 3


L._start_once, L.proc, L.repo, L.port, L.stepped_aside = slow, Alive(), None, None, None
L._start(QWEN, None, lambda s: None)
check(seen == [QWEN, None, 1] and L.wanted is None, f"a lend and a context change during a load: {seen}")
del L._start_once
L.proc = None
op(action="reset", model=QWEN)

# a picture: a model leaves the card, or stays beside it, and comes back when the picture is done
starts: list = []
L.proc, L.repo, L.port, L.stepped_aside = Alive(), UNBOUND, 1, None
L.stop = lambda: (stops.append(2), setattr(L, "proc", None))
L.ensure = lambda repo, *a: starts.append(repo)
shares = fd._shares_card
check(fd._dense() and shares(), "a small Glimmer shares the card")
L.lend()
check(L.proc is not None and L.stepped_aside is None, "it stays for a picture")
L.lend(9216)
check(L.proc is None and L.stepped_aside == UNBOUND, "but leaves for a video")
L.proc, L.stepped_aside = Alive(), None
fd._shares_card = lambda repo=None: False                 # a pack too big to share
L.lend()
check(stops[-1] == 2 and L.stepped_aside == UNBOUND, "it steps aside for a picture")
L.take_back(lambda: False)
check(not starts, "not back while there is more to draw")
L.take_back(lambda: True)
check(starts == [UNBOUND] and L.stepped_aside is None, "and comes back after")
del L.ensure
fd._shares_card = shares
busy, fd.QUEUE.busy = fd.QUEUE.busy, lambda: True
L.proc = None
refused(lambda: L.ensure(UNBOUND, None, lambda s: None), "a chat during a picture says why, and the way out", "Qwen4")
fd.QUEUE.busy = busy

first, second = (fd._basalt_args(e, g, 1, k, None, t) for t in (False, True))
check(first[first.index("--spec") + 1] == "16" and second[second.index("--spec") + 1] == "0",
      "the second try leaves the drafter out")
at = first.index("--spec") + 1
check(first[:at] + first[at + 1:] == second[:at] + second[at + 1:] and "--vram-reserve-mib" in first, "and changes nothing else")
new = fd._basalt_args(*fd._basalt_files(NEW), 1, k)
check(fd._dense(OPEN) and fd._dense(NEW) and "--kv" not in new and "--vram-elastic" not in new,
      "an unknown model sits on the card whole and gets no flags it may not take")

# 12-24: every model's own settings. The start flags of the two families in use are those they had before, flag for flag
for reserve in (None, 8192):
    same(fd._basalt_args(e, qwen, 1, k, reserve), qwen_flags(e, reserve), f"Qwen4's flags, reserve {reserve}")
for tight in (False, True):
    same(fd._basalt_args(e, g, 1, k, 8192, tight),
         ["e", "serve", "--model", str(g), "--alias", "fixer", "--host", "127.0.0.1", "--port", "1",
          "--api-key-file", "k", "--health-loading", "503", "--kv", "int8", "--max-context", "192144",
          "--max-running", "1", "--spec", "0" if tight else "16", "--vision", "dynamic", "--conversation-cache-mib", "6144",
          "--conversation-cache-disk-mib", "0", "--vram-reserve-mib", "300", "--totals-file", "none"],
         f"Glimmer's flags, tight {tight}")
# several conversations parked in RAM: only when a model's settings ask for it
check("--conversation-cache-mib" not in fd._basalt_args(e, qwen, 1, k), "no conversation cache flag unless asked for")
_ms = fd._model_settings
fd._model_settings = lambda **kw: {**_ms(**kw), "start": {**_ms(**kw)["start"], "conversation_cache_mib": 4096}}
check(flags(fd._basalt_args(e, g, 1, k))[0].get("--conversation-cache-mib") == "4096", "a settings file can park conversations in RAM")
fd._model_settings = _ms
m = fd._chat_packs()[MISTRAL]
got = flags(fd._basalt_args(e, m, 1, k, 8192))[0]
check(got.get("--stall-seconds") == "300" and "--stall-seconds" not in flags(fd._basalt_args(e, qwen, 1, k))[0],
      "Mistral gets longer before the engine calls it stuck (its first read took 77 s here); Qwen4 does not")
check(got["--kv"] == "fp8" and "--vram-elastic" not in got and "--vram-reserve-mib" not in got and got["--max-running"] == "1"
      and got["--ram-reserve-mib"] == "1024" and "--vision" not in got and fd._chat_ctx(MISTRAL) == 32768,
      f"Mistral's flags (no pictures, little RAM kept back: the whole model has to fit in RAM here): {got}")


def fabricated(name: str, meta: str) -> Path:
    path = fd.BASALT_DIR / "model" / name
    body = meta.encode()
    head = struct.pack("<8sIIQBB6s32s", b"BASALTMF", 2, 1, 192 + len(body), 0, 0, b"", b"")
    path.write_bytes(head + struct.pack("<64sQQ32sB15s", b"meta", 192, len(body), b"", 0, b"") + body)
    return path


# what the pack says it is beats its name; a file that says nothing goes by its name
q = fabricated("Odd-Name-1.basalt", '{"general.architecture": "qwen4exp", "tokenizer.chat_protocol": "qwen4"}')
check(fd._family(q) == "qwen4", "the family is read from the pack")
check(fd._family(fabricated("Odd-Name-2.basalt", '{"general.architecture":"museglimmer"}')) == "museglimmer", "and Glimmer's")
check(fd._family(fabricated("Qwen4-looking.basalt", '{"general.architecture":"llama"}')) == "", "another architecture is not guessed at")
check(fd._family(qwen) == "qwen4" and fd._family(g) == "museglimmer" and fd._family(m) == "mistral5", "else the name says")
check(fd._family(Path("nowhere/Muse-Glimmer-x.basalt")) == "museglimmer", "no file: the name, and no error")

# the file beside the pack over the family, the owner over both, and back again
ODD = "basalt/Odd-Name-1"
side = q.parent / (q.name + ".settings.json")
side.write_text('{"maker":"Somebody","effort":"low","thinking":{"temperature":0.5},"start":{"context":40960},"stock":false}',
                encoding="utf-8")
c = fd._model_settings(ODD)
check(c["maker"] == "Somebody" and c["effort"] == "low" and c["thinking"]["temperature"] == 0.5 and c["thinking"]["top_p"] == 0.95
      and c["start"]["context"] == 40960 and c["start"]["kv"] == "nvfp4" and c["stock"] is False, "the sidecar beats the family")

stops.clear()
L.proc, L.repo, L.stop = None, ODD, lambda: stops.append(4)
got = op(action="set", model=ODD, values={"effort": "xhigh", "thinking": {"temperature": 0.9, "penalty_last_n": 512}})[0]
check(got["current"]["effort"] == "xhigh" and got["current"]["thinking"]["temperature"] == 0.9
      and got["current"]["thinking"]["penalty_last_n"] == 512 and got["developer"]["effort"] == "low"
      and got["developer"]["thinking"]["temperature"] == 0.5 and "thinking.temperature" in got["changed"]
      and got["keys"]["context"] == {"min": 16384, "max": 131072} and got["stock"] is False and "twin" not in got,
      f"the owner beats the sidecar: {got}")
before = fd.sec.read_text(fd.MODEL_SETTINGS)
for bad in ({"thinking": {"temperature": 3}}, {"thinking": {"top_k": 1.5}}, {"thinking": {"mirostat": 1}}, {"effort": "max"},
            {"start": {"kv": "fp8"}}, {"nonsense": 1}, {"thinking": {"temperature": 0.2}, "start": {"context": 1}},
            {"thinking": {"temperature": True}}):
    refused(lambda: op(action="set", model=ODD, values=bad), f"{bad}")
    check(fd.sec.read_text(fd.MODEL_SETTINGS) == before, f"and nothing saved: {bad}")
refused(lambda: op(action="set", model=UNBOUND, values={"not_thinking": {"temperature": 0.5}}), "Glimmer has no not-thinking")
got = op(action="set", model=ODD, values={"effort": None, "thinking": {"temperature": None}})[0]
check(got["current"]["effort"] == "low" and got["current"]["thinking"]["temperature"] == 0.5, "null = the developer's again")
got = op(action="reset", model=ODD)[0]
check(got["current"] == got["developer"] and got["changed"] == [], "reset restores all of it")

# 12-25: the start values beside what the maker recommends: shown, never used, and left out where nothing is stated
rows = {r["key"]: r for r in got["start_rows"]}
check(rows["kv"] == {"key": "kv", "label": "Memory Format", "set": "NVFP4", "recommended": "INT8"}
      and rows["vision"]["set"] == rows["vision"]["recommended"] == "On" and rows["ram_reserve_mib"]["set"] == "1 GB"
      and "recommended" not in rows["ram_reserve_mib"] and "spec" not in rows and "recommended_context" not in got,
      f"Qwen4's family: {got['start_rows']}")
kept = side.read_text(encoding="utf-8")
before = fd._basalt_args(Path("e"), q, 1, Path("k"))
side.write_text(json.dumps({**json.loads(kept), "recommended": {"context": 65536, "spec": 16, "spare_mib": 300, "kv": 8, "odd": 1}}),
                encoding="utf-8")
got = op(action="get", model=ODD)[0]
rows = {r["key"]: r for r in got["start_rows"]}
check(got["recommended_context"] == 65536 and got["current"]["start"] == {"context": 40960} == got["developer"]["start"]
      and rows["spec"] == {"key": "spec", "label": "Drafting", "set": "Automatic", "recommended": "16"}
      and rows["spare_mib"]["recommended"] == "300 MB" and rows["kv"]["recommended"] == "INT8" and "odd" not in rows,
      f"the file beside the pack says what its maker recommends: {got}")
check(fd._basalt_args(Path("e"), q, 1, Path("k")) == before, "and nothing of it reaches the engine")
side.write_text(kept, encoding="utf-8")
# the advice added beside the installed packs: added to what a settings file already holds, it shows and changes nothing else
for path, name, advice, shown in (
        (q, ODD, {"context": 65536}, {}),
        (q, ODD, {"context": 131072, "ram_reserve_mib": 4096, "spare_mib": 300},
         {"kv": "INT8", "vision": "On", "ram_reserve_mib": "4 GB", "spare_mib": "300 MB"}),
        (g, UNBOUND, {"context": 131072}, {"kv": "INT8"})):
    file = path.parent / (path.name + ".settings.json")
    had = file.read_text(encoding="utf-8") if file.exists() else None
    plain, args = op(action="get", model=name)[0], fd._basalt_args(Path("e"), path, 1, Path("k"))
    file.write_text(json.dumps({**json.loads(had or "{}"), "recommended": advice}), encoding="utf-8")
    got = op(action="get", model=name)[0]
    rows = {r["key"]: r["recommended"] for r in got["start_rows"] if "recommended" in r}
    check(got["recommended_context"] == advice["context"] and shown.items() <= rows.items()
          and got["current"] == plain["current"] and got["developer"] == plain["developer"]
          and fd._basalt_args(Path("e"), path, 1, Path("k")) == args, f"advice {advice} for {name}: {got}")
    if had is None:
        file.unlink()
    else:
        file.write_text(had, encoding="utf-8")
check({"key": "vision", "label": "Photos", "set": "Off"} in fd._start_rows(m, {}), "Mistral starts without photos, and the page says so")
rows = {r["key"]: r["set"] for r in op(action="get", model=UNBOUND)[0]["start_rows"]}
check(rows == {"kv": "INT8", "spec": "16", "vision": "On", "spare_mib": "300 MB", "conversation_cache_mib": "6 GB"},
      f"Glimmer's, as the engine is really started: {rows}")

# only a start flag restarts the engine, and only for the model that is loaded
L.proc = Alive()
op(action="set", model=ODD, values={"thinking": {"top_p": 0.9}})
check(not stops, "a sampling change restarts nothing")
op(action="set", model=UNBOUND, values={"start": {"context": 24576}})
check(not stops, "nor another model's context")
op(action="set", model=ODD, values={"start": {"context": 49152}})
check(stops == [4] and fd._chat_ctx(ODD) == 49152, "a context change restarts the loaded one")
op(action="reset", model=ODD)
op(action="reset", model=UNBOUND)

# how much a model can hold is its own: Glimmer more than the rest
most = {i: op(action="get", model=i)[0]["keys"]["context"]["max"] for i in (UNBOUND, ODD, MISTRAL)}
check(most == {UNBOUND: 192144, ODD: 131072, MISTRAL: 131072}, f"each model's own range: {most}")
got = op(action="set", model=UNBOUND, values={"start": {"context": 192144}})[0]
check(got["current"]["start"]["context"] == 192144 and fd._chat_ctx(UNBOUND) == 192144, "set at the top, kept and used")
refused(lambda: op(action="set", model=UNBOUND, values={"start": {"context": 192145}}), "over Glimmer's", "between 16384 and 192144")
refused(lambda: op(action="set", model=QWEN, values={"start": {"context": 131073}}), "over the others'", "131072")
op(action="reset", model=UNBOUND)
g_side = g.parent / (g.name + ".settings.json")
g_side.write_text('{"start":{"context":65536}}', encoding="utf-8")
check(fd._chat_ctx(UNBOUND) == 65536, "a settings file beside the pack still wins")
g_side.unlink()

every = {x["id"]: x for x in op(action="get")}
check(set(every) == set(fd._chat_packs()), "get without a model: every chat model")
for i in every:
    got = op(action="set", model=i, values={"thinking": {"temperature": 0.3}})[0]
    check(got["id"] == i and got["current"]["thinking"]["temperature"] == 0.3, f"settings by id: {i}")
    op(action="reset", model=i)
op(action="set", model=QWEN, values={"effort": "xhigh"})
check(fd._model_settings(pack=qwen)["effort"] == "xhigh" and fd._model_settings(pack=q)["effort"] == "low",
      "settings for one model touch only its own pack")
op(action="reset", model=QWEN)

# the app's list
L.proc, L.repo = Alive(), QWEN
listed = {x["id"]: x for x in fd._installed_models() if x["kind"] == "chat"}
check(set(listed) == set(fd._chat_packs()) and listed[QWEN]["slots"] == ["SFW"] and listed[UNBOUND]["slots"] == ["NSFW"]
      and listed[NEW]["slots"] == [] and listed[QWEN]["in_use"] and not listed[NEW]["in_use"], f"listed: {listed}")
check(listed[ODD]["stock"] is False and listed[QWEN]["stock"] is None
      and listed[QWEN]["efforts"] == ["off", "low", "high", "xhigh"] and listed[UNBOUND]["effort"] == "xhigh", "their settings")
out: list = []
fd.job_installed({}, out.append, None)
sent_list = {x["id"]: x for x in out[-1]["installed"]}
check("stock" not in sent_list[QWEN] and sent_list[ODD]["stock"] is False and sent_list[NEW]["slots"] == []
      and not any("twin" in x for x in sent_list.values()), f"sent: {sent_list}")


# what each model is sent
L.proc = None


class Reply:
    status = 200

    def __iter__(self):
        yield b'data: {"choices":[{"delta":{"reasoning_content":"hmm"}}]}'
        yield b'data: {"choices":[{"delta":{"content":"ok"}}]}'
        yield b"data: [DONE]"


class Conn:
    def close(self): pass


def sent(model, **p):
    L.repo = model
    bodies, frames, thought = [], [], []
    fd._llama_request = lambda port, method, path, body=None, **kw: (                  # only the chat itself is kept
        bodies.append(json.loads(body)) if path == "/v1/chat/completions" else None, (Conn(), Reply()))[1]
    fd._chat_llama_once({"messages": [{"role": "user", "text": "hi"}], "_thought": thought, **p},
                        frames.append, threading.Event(), 1)
    check(thought == ["hmm"], "the thinking is counted, shown or not")
    return bodies[0], any(f["t"] == "thought" for f in frames)


real_request = fd._llama_request
b, shown = sent(QWEN, think=True, temperature=0.3)
check(shown and b["reasoning_effort"] == "high" and b["chat_template_kwargs"] == {"enable_thinking": True}
      and (b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (1.0, 0.95, 20, 0.0)
      and b["max_tokens"] == 9500 and "penalty_last_n" not in b, f"Qwen thinking: {b}")
b, shown = sent(QWEN, think=False, temperature=0.3, top_p=0.1)
check(not shown and "reasoning_effort" not in b and b["chat_template_kwargs"] == {"enable_thinking": False}
      and (b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (0.3, 0.8, 20, 1.5) and b["max_tokens"] == 1500,
      f"Qwen not thinking, with the slider: {b}")
b, shown = sent(QWEN, effort="xhigh")
check(shown and b["reasoning_effort"] == "xhigh", "the phone's effort")
b, _ = sent(QWEN, temperature=0.2, top_p=0.5, top_k=5, presence_penalty=0.0, _slot=fd.PROMPT_SLOT)
check((b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (0.2, 0.5, 5, 0.0), f"a writer's numbers win: {b}")
op(action="set", model=QWEN, values={"not_thinking": {"temperature": 0.4}})
b, _ = sent(QWEN, temperature=0.9)
check(b["temperature"] == 0.4, "the owner's per-model number beats the slider")
op(action="reset", model=QWEN)
b, shown = sent(QWEN, think=True, messages=[{"role": "user", "text": "tools\n\nMy message: more real"}])
check(not shown and b["chat_template_kwargs"] == {"enable_thinking": False}, "a photo turn doesn't think")
b, shown = sent(UNBOUND, think=True, temperature=0.3)
check(shown and b["reasoning_effort"] == "xhigh" and "chat_template_kwargs" not in b
      and (b["temperature"], b["top_p"], b["top_k"]) == (1.0, 0.95, 64) and "presence_penalty" not in b, f"Glimmer: {b}")
b, shown = sent(UNBOUND, think=False)
check(not shown and b["reasoning_effort"] == "low" and b["max_tokens"] == 9500, f"Glimmer's least: {b}")
op(action="set", model=UNBOUND, values={"effort": "low"})
b, shown = sent(UNBOUND, think=True)
check(shown and b["reasoning_effort"] == "low", "Think on at the lowest level still shows it")
op(action="reset", model=UNBOUND)
b, _ = sent(MISTRAL, think=True)
check(b["reasoning_effort"] == "high" and (b["temperature"], b["top_p"], b["min_p"]) == (1.0, 1.0, 0.005), f"Mistral: {b}")
b, _ = sent(NEW, think=True)
check("reasoning_effort" not in b and b["chat_template_kwargs"] == {"enable_thinking": True}
      and not {"temperature", "top_p", "top_k", "presence_penalty"} & set(b), f"unknown: the pack's own: {b}")

# and the settings reading says exactly that request
seen_ = {}
b, _ = sent(QWEN, effort="off", think=False, temperature=0.3, slot="chat:r", _sent=seen_)
got = fd.lookup_facts(["settings"], {"effort": "off", "think": False, "_sent": seen_})
check("- Effort: Off (no thinking for this answer)" in got and "(temperature) 0.3, " in got and "(presence_penalty) 1.5" in got
      and f"thinking included: {b['max_tokens']} tokens" in got and "hi" not in seen_.values() and "messages" not in seen_, f"the reading: {got}")

# a new effort level in a long chat: the opening stays, less thinking is a limit (B2)
real_count, size = fd._prompt_tokens, [50000]
fd._prompt_tokens = lambda port, body, cancel=None, written=None: (size[0], True)


def chat_(model, effort, chat="chat:k", slot=fd.CHAT_SLOT, **p):
    b, shown = sent(model, effort=effort, _slot=slot, slot=chat, _raw=[dict(m) for m in RAW_], **p)
    return b.get("reasoning_effort"), b.get("chat_template_kwargs"), b.get("reasoning_budget_tokens"), shown, b


RAW_ = [{"role": "system", "content": "me"}, {"role": "user", "content": "hi"}]
L.key = "start-1"
fd.EFFORT_READ.clear()
a = chat_(UNBOUND, "xhigh")
b_, c_, d_ = chat_(UNBOUND, "low"), chat_(UNBOUND, "medium"), chat_(UNBOUND, "xhigh")
check(a[:4] == ("xhigh", None, None, True) and b_[:3] == ("xhigh", None, 2048) and c_[:3] == ("xhigh", None, 8192)
      and d_[:3] == ("xhigh", None, None), f"Glimmer: the level read stays: {[x[:3] for x in (a, b_, c_, d_)]}")
check(chat_(UNBOUND, "low", chat="chat:other")[:3] == ("low", None, None), "another chat: plain")
check(chat_(UNBOUND, "low", slot=fd.PROMPT_SLOT)[:3] == ("low", None, None), "the writer's slot: plain")
chat_(UNBOUND, "xhigh")
L.key = "start-2"
check(chat_(UNBOUND, "low")[:3] == ("low", None, None), "another engine start: plain")
fd.EFFORT_READ.clear()
chat_(UNBOUND, "low")
a, b_ = chat_(UNBOUND, "high"), chat_(UNBOUND, "low")
check(a[:3] == ("high", None, None) and b_[:3] == ("high", None, 2048), "more thinking is written in; less is then free")
fd.EFFORT_READ.clear()
size[0] = 5000
chat_(UNBOUND, "xhigh")
check(chat_(UNBOUND, "low")[:3] == ("low", None, None), "a short chat: as before")
size[0] = 50000
fd.EFFORT_READ.clear()
chat_(QWEN, "high")
a = chat_(QWEN, "off")
check(a[:4] == ("high", {"enable_thinking": True}, 1, False) and a[4]["temperature"] == 0.7, f"Qwen then off: {a[:4]}")
fd.EFFORT_READ.clear()
chat_(QWEN, "high")
chat_(QWEN, "off", _sent=seen_)
got = fd.lookup_facts(["settings"], {"effort": "off", "_sent": seen_})
check("- Effort: Off (no thinking for this answer)" in got and "still says High" in got and "limit of 1 tokens" in got, f"and it is told: {got}")
fd.EFFORT_READ.clear()
chat_(QWEN, "off")
check(chat_(QWEN, "high")[:3] == ("high", {"enable_thinking": True}, None), "off first, then high: plain high")
fd.EFFORT_READ.clear()
size[0] = 20000                                          # its context is 32,768
chat_(NEW, "on")
check(chat_(NEW, "off")[:3] == (None, {"enable_thinking": False}, None), "an unknown model: as before")
fd.EFFORT_READ.clear()
chat_(UNBOUND, "xhigh")
tune = fd._tune
fd._tune = lambda key, d: 0 if key == "think_most_low" else tune(key, d)
check(chat_(UNBOUND, "low")[2] == 1, "a limit of 0 would mean no limit: at least 1")
fd._tune = tune
fd.EFFORT_READ.clear()
fd._prompt_tokens = real_count
del L.key

# the date: in the template's own place for a model that has one, seen to be there
DAY, SHORT, FULL = "2026-12-25", "me\n\nToday is Friday.", "me\n\nToday is Friday 25 December 2026."
RAW = [{"role": "system", "content": SHORT}, {"role": "user", "content": "hi"}]
real_json, template = fd._engine_json, {"prompt": f"Current date: {DAY}\nme\n\nToday is Friday."}
fd._engine_json = lambda port, path, body, timeout=8: (
    None if template["prompt"] is None else template if path == "/apply-template" else {"tokens": [1, 2, 3]})


def dated(model, **p):
    return sent(model, _raw=[dict(m) for m in RAW], **p)[0]


b = dated(UNBOUND, _day=DAY)
check(b["chat_template_kwargs"] == {"current_date": DAY} and b["messages"][0]["content"] == SHORT, f"Glimmer with the day: {b}")
b = dated(QWEN, _day=DAY, think=True)
check(b["chat_template_kwargs"] == {"enable_thinking": True} and b["messages"][0]["content"] == SHORT, f"Qwen gets no date: {b}")
b = dated(UNBOUND)
check("chat_template_kwargs" not in b, "without a day the request is as before")
both = {"chat_template_kwargs": {"enable_thinking": False}, "messages": [dict(m) for m in RAW]}
fd._date_the_template(1, both, None, "museglimmer", DAY)
check(both["chat_template_kwargs"] == {"enable_thinking": False, "current_date": DAY}, "added to what is there, not in its place")
fd.DATE_SEEN.clear()
template["prompt"] = None                                # the engine can't write it out: the whole date this once
b = dated(UNBOUND, _day=DAY)
check(b["messages"][0]["content"] == FULL and not fd.NO_DATE and not fd.DATE_SEEN, f"not seen, not judged: {b}")
template["prompt"] = "me, and my message says nothing of dates"
for n in (1, 2):
    b = dated(UNBOUND, _day=DAY)
    check(b["messages"][0]["content"] == FULL and "chat_template_kwargs" not in b and fd.NO_DATE == {"museglimmer"},
          f"a template without the date: the whole date from us, request {n}: {b}")
check(fd._day_line("museglimmer", DAY) == "Today is Friday 25 December 2026.", "and from then on")
fd.NO_DATE.clear()
fd.DATE_SEEN.clear()
check(fd._day_line("museglimmer", DAY) == "Today is Friday." and fd._day_line("", DAY) == fd._day_line("qwen4", DAY)
      == "Today is Friday 25 December 2026.", "an unknown family gets the whole date")
fd._engine_json = real_json
fd._llama_request = real_request

# what it knows about itself names the model answering, its maker and the slot it answers for
L.proc, L.repo = None, None
slots(action="set", active="NSFW")
fd._card_by_process = lambda: {}
facts, about = fd._models_facts("NSFW"), fd._about("NSFW")
check('Muse-Glimmer-1.5-30B-Unbound, made by Meta' in facts and '"NSFW" slot' in facts and "uncensored" not in facts.split("\n")[1],
      f"the facts: {facts.splitlines()[:3]}")
check('Muse-Glimmer-1.5-30B-Unbound, an open model made by Meta, answering for my "NSFW" slot, running' in about
      and "uncensored" not in about, f"about: {about}")
check("uncensored" not in fd._about() and "slot" not in fd._about().split(" running on")[0], "no slot: none named")

# and the slot travels from the phone's "model" field to what the model reads
slots(action="set", active="SFW")
L.ensure = lambda repo, *a: (setattr(L, "repo", repo), 1)[1]
real_once, real_facts = fd._chat_llama_once, fd.lookup_facts
asked: list = []


def once(p, emit, cancel, port):
    asked.append(p)
    emit({"t": "text", "v": "ok"})
    return "ok", []


fd._chat_llama_once = once
def names_it(frames: list) -> bool:
    """One frame says which model writes the answer, before any of its words."""
    told = [i for i, f in enumerate(frames) if f.get("t") == "info" and "model_name" in f]
    words = [i for i, f in enumerate(frames) if f.get("t") == "text"]
    return (len(told) == 1 and frames[told[0]]["model"] == UNBOUND and (not words or told[0] < words[0])
            and frames[told[0]]["model_name"] == "Muse Glimmer 1.5 30B Unbound")


replied: list = []
fd.job_chat({"model": "slot:NSFW", "caps": ["agent"], "agent_text": "what are you?", "personality": "Be brief.",
             "messages": [{"role": "user", "text": "what are you?"}]}, replied.append, threading.Event())
check(names_it(replied), f"the agent's answer names its model: {replied}")
system = asked[0]["_raw"][0]["content"]
check(not any(x in system for x in ("Muse-Glimmer", "made by Meta", '"NSFW"')) and fd.LAST_BRAIN == UNBOUND,
      f"the model, its maker and the mode are not in every message: {system[-600:]}")
told = fd.lookup_facts(["yourself"], asked[0])
check('Muse-Glimmer-1.5-30B-Unbound, an open model made by Meta, answering for my "NSFW" slot' in told,
      f"they are there when it looks itself up: {told}")
check('"Night owl" slot' in fd.lookup_facts(["yourself"], {"_for": "Night owl"}), "a renamed mode too")
# the date once: a model whose template says it gets the weekday from us
check(system.splitlines()[-1].startswith("Today is ") and len(system.splitlines()[-1].split()) == 3 and asked[0]["_day"],
      f"the weekday alone: {system.splitlines()[-1]}")

topics: list = []


def looks(p, emit, cancel, port):
    asked.append(p)
    emit({"t": "text", "v": '{"tool": "lookup", "what": ["models"]}' if len(asked) == 1 else "ok"})
    return "", []


asked.clear()
fd._chat_llama_once, fd.lookup_facts = looks, lambda what, p: topics.append(p.get("_for")) or "facts"
replied = []
fd.job_chat({"model": "slot:NSFW", "messages": [{"role": "user", "text": "what are you?"}]}, replied.append, threading.Event())
check(names_it(replied), f"the older way names its model too: {replied}")
check(topics == ["NSFW"], f"the look-up is told: {topics}")
fd._chat_llama_once, fd.lookup_facts = real_once, real_facts
del L.ensure

# the app opening: the model asked for, which an enhance or a resume then uses too
L.proc, L.repo = None, None
L.ensure = lambda repo, *a: 1
frames: list = []
fd.job_brain_warm({"brain": "slot:nsfw"}, frames.append, threading.Event())
check(fd.LAST_BRAIN == UNBOUND and frames[0]["brain_state"] == "off" and "config" in frames[0], f"warm: {frames[0]}")
del L.ensure

# any model can be removed, its settings file with it, the last one too; slots and changes stay
(fd.MODELS / "hub").mkdir(parents=True, exist_ok=True)
stops.clear()
L.proc, L.repo, L.stop = Alive(), ODD, lambda: (stops.append(5), setattr(L, "proc", None), setattr(L, "repo", None))
got: list = []
op(action="set", model=ODD, values={"effort": "high"})
fd.job_remove_model({"model": ODD}, got.append, None)
check(stops == [5] and not q.exists() and not side.exists() and ODD not in fd._chat_packs() and got[-1]["removed"] == ODD,
      "the loaded one is stopped, then gone with its settings file")
check(json.loads(fd.sec.read_text(fd.MODEL_SETTINGS))[ODD] == {"effort": "high"}, "the owner's changes stay")
for i in list(fd._chat_packs()):
    fd.job_remove_model({"model": i}, got.append, None)
check(not fd._chat_packs() and stops == [5] and [s["model"] for s in slots()["slots"]] == [QWEN, OPEN, UNBOUND],
      "the last one too, and the slots keep their models")

# with no model on disk
check(fd._chat_model() is None and fd._brain_name() == "no chat model" and fd._basalt_files() is None, "none: said so")
refused(lambda: fd.job_chat({"model": "slot:sfw", "messages": [{"role": "user", "text": "hi"}]}, lambda f: None,
                            threading.Event()), "a chat with no model", fd.NO_CHAT_MODEL)
for repo in ("basalt/x", None):
    refused(lambda: fd.gguf_choice(repo), f"no download for {repo}", fd.NO_CHAT_MODEL)
fd.LAST_BRAIN, L.paused_for = "basalt/x", None
check(fd._enhance_port() is None, "no model: no enhance")
L.paused_for, L.resume_wanted = "video", True
L.resume()
L.stepped_aside = "basalt/x"
L.take_back(lambda: True)
check(L.stepped_aside is None and not L.paused_for, "resume and take_back just leave it")
frames.clear()
fd.job_brain_warm({}, frames.append, threading.Event())
check(frames[0]["brain_state"] == "off" and "config" in frames[0] and frames[-1]["brain_state"] == "off", f"warm: {frames}")
put(QWEN_FILE)
for exe in (HOME / "basalt" / "engine").glob("*/bin/basalt.exe"):
    exe.unlink()
refused(lambda: fd.gguf_choice(QWEN), "no engine", fd.NO_ENGINE)

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
