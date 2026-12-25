"""Checks of the model trial (12-23): the switch by exact words, the usual model left as it was, and a model that can't share the card
leaving it for a picture. Fakes only.

    python desktop/run_tests.py trial
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["FIXER_HOME"] = tempfile.mkdtemp(prefix="fixer-trial-test-")
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def put(folder: Path, engine: str, pack: str) -> None:
    for f in (folder / "engine" / engine / "bin" / "basalt.exe", folder / "model" / pack):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")


said: list = []
put(fd.BASALT_DIR, "basalt-v0.10.0", "Qwen4-35B-A3B-Unbound-v1.2-GPTQ.basalt")
usual = fd._basalt_args(*fd._basalt_files(), 1, Path("k"))
check(fd._trial_said("use glimmer", said.append) and "isn't on your computer" in said[-1]["v"] and not fd.TRIAL_ON.exists(), "nothing to switch to: said")
put(fd.TRIAL_DIR, "basalt-v0.11.0", "Muse-Glimmer-1.5-30B-Unbound-STQ-2.50bpw-Attn3.00.basalt")
check(not fd._dense() and "Qwen4" in fd._brain_name(""), "there, but not on: the usual model answers")
for words in ("what is glimmer?", "use glimmer for this picture", "should I use qwen"):
    check(not fd._trial_said(words, said.append), f"no switch: {words}")
stops: list = []
fd.LLAMA.stop = lambda: stops.append(1)
check(fd._trial_said("Use Glimmer.", said.append) and stops == [1], "the exact words switch, and the old model leaves")
check(fd._dense() and fd._brain_name("") == "Muse-Glimmer-1.5-30B-Unbound" and fd._brain_maker() == "Meta", "it knows what it is now")
args = fd._basalt_args(*fd._basalt_files(), 1, Path("k"))
check("--vram-elastic" not in args and "int8" in args and "0.11" in args[0], "its own engine and settings")

# a picture: it leaves the card, and comes back when the picture is done
class Alive:
    pid = 0
    def poll(self): return None


L = fd.LLAMA
starts: list = []
L.proc, L.repo, L.port = Alive(), "r", 1
L.stop = lambda: (stops.append(2), setattr(L, "proc", None))
L.ensure = lambda repo, *a: starts.append(repo)
fd.COMFY.unload_card = lambda: None
shares = fd._shares_card
check(shares(), "a small Glimmer shares the card")
L.lend()
check(L.proc is not None and L.stepped_aside is None, "it stays for a picture")
L.lend(9216)
check(L.proc is None and L.stepped_aside == "r", "but leaves for a video")
L.proc, L.stepped_aside = Alive(), None
fd._shares_card = lambda repo=None: False                 # a pack too big to share
L.lend()
check(stops[-1] == 2 and L.stepped_aside == "r", "it steps aside for a picture")
L.take_back(lambda: False)
check(not starts, "not back while there is more to draw")
L.take_back(lambda: True)
check(starts == ["r"] and L.stepped_aside is None, "and comes back after")
del L.ensure
fd._shares_card = shares
busy, fd.QUEUE.busy = fd.QUEUE.busy, lambda: True
try:
    L.ensure("r", None, lambda s: None)
    check(False, "a chat during a picture must say why it waits")
except fd.UserFacing as e:
    check("Qwen4" in str(e), "a chat during a picture says why, and the way out")
fd.QUEUE.busy = busy
check(fd._trial_said("use qwen", said.append) and not fd._dense(), "back")
check(fd._basalt_args(*fd._basalt_files(), 1, Path("k")) == usual, "the usual model starts exactly as before")

# 12-23: plug and play. A file dropped in is a model of its own, whatever it is called; taken out, it is gone
UNBOUND, OPEN = "basalt/Muse-Glimmer-1.5-30B-Unbound", "basalt/Muse-Glimmer-1.5-30B-OpenUncensored"
L.proc = None
L.stop = lambda: stops.append(3)
put(fd.TRIAL_DIR, "basalt-v0.11.0", "Muse-Glimmer-1.5-30B-OpenUncensored-STQ-2.50bpw-Attn3.00.basalt")
put(fd.TRIAL_DIR, "basalt-v0.11.0", "Some-New-Model-8B-NVFP4.basalt")
check(set(fd._drop_ins()) == {UNBOUND, OPEN, "basalt/Some-New-Model-8B"}, "every file is listed")
check(fd._basalt_files(OPEN)[1].name.startswith("Muse-Glimmer-1.5-30B-OpenUncensored"), "the one named is the one that runs")
check(fd._basalt_files(UNBOUND)[1].name.startswith("Muse-Glimmer-1.5-30B-Unbound"), "and the other is still itself")
check(fd._dense(OPEN) and not fd._dense("basalt/Some-New-Model-8B"), "whole-card settings only for Glimmers")
fd.TRIAL_ON.touch()
check(fd._switched_to() == UNBOUND, "an empty switch file from before means Unbound")
stops.clear()
fd._app_picked(UNBOUND)
check(not stops, "picking what is already chosen restarts nothing")
fd._app_picked(OPEN)
check(stops == [3] and fd._switched_to() == OPEN and fd._brain_name("") == "Muse-Glimmer-1.5-30B-OpenUncensored", "swap between two Glimmers")
(fd.MODELS / "hub").mkdir(parents=True, exist_ok=True)
got: list = []
fd._remove_drop_in({"id": OPEN, "name": "x"}, got.append)
check(OPEN not in fd._drop_ins() and UNBOUND in fd._drop_ins() and fd._switched_to() is None, "removing one leaves the others")
check("Qwen4" in fd._basalt_files(OPEN)[1].name, "a removed model that is still picked falls back to the usual one")

g = fd._drop_ins()[UNBOUND]
first, second = (fd._basalt_args(Path("e"), g, 1, Path("k"), None, t) for t in (False, True))
check(first[first.index("--spec") + 1] == "0" and second[second.index("--spec") + 1] == "0", "no drafter: its room is the pictures'")
check(first == second and "--vram-reserve-mib" in first, "and changes nothing else")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
