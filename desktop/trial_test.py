"""Checks of the model trial (12-23): the switch by exact words, the usual model left as it was, and a model that can't share the card
leaving it for a picture. Fakes only.

    python desktop/run_tests.py trial
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import threading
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
new = fd._basalt_args(*fd._basalt_files("basalt/Some-New-Model-8B"), 1, Path("k"))
check(fd._dense(OPEN) and fd._dense("basalt/Some-New-Model-8B") and "--kv" not in new and "--vram-elastic" not in new,
      "an unknown model sits on the card whole and gets no flags it may not take")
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


# 12-24: every model's own settings. The start flags of the two families in use are those they had before, flag for flag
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


e, k = Path("e"), Path("k")
qwen = fd._pack_in(fd.BASALT_DIR)[1]
for reserve in (None, 8192):
    same(fd._basalt_args(e, qwen, 1, k, reserve),
         ["e", "serve", "--model", str(qwen), "--alias", "fixer", "--host", "127.0.0.1", "--port", "1",
          "--api-key-file", "k", "--health-loading", "503", "--kv", "nvfp4", "--max-context", "65536",
          "--max-running", "2", "--vision", "dynamic", "--vram-elastic", "--ram-reserve-mib", "4096",
          "--conversation-cache-disk-mib", "0", "--totals-file", "none"] + (["--vram-reserve-mib", "8192"] if reserve else []),
         f"Qwen4's flags, reserve {reserve}")
for tight in (False, True):
    same(fd._basalt_args(e, g, 1, k, 8192, tight),
         ["e", "serve", "--model", str(g), "--alias", "fixer", "--host", "127.0.0.1", "--port", "1",
          "--api-key-file", "k", "--health-loading", "503", "--kv", "int8", "--max-context", "32768",
          "--max-running", "1", "--spec", "0", "--vision", "dynamic", "--vram-reserve-mib", "256", "--totals-file", "none"],
         f"Glimmer's flags, tight {tight}")

put(fd.TRIAL_DIR, "basalt-v0.11.0", "Mistral-5-Nano-NVFP4.basalt")
MISTRAL = "basalt/Mistral-5-Nano"
m = fd._drop_ins()[MISTRAL]
got = flags(fd._basalt_args(e, m, 1, k, 8192))[0]
check(got["--kv"] == "fp8" and "--vram-elastic" not in got and "--vram-reserve-mib" not in got and got["--max-running"] == "1"
      and got["--ram-reserve-mib"] == "4096" and fd._chat_ctx(MISTRAL) == 32768, f"Mistral's flags: {got}")


def fabricated(name: str, meta: str) -> Path:
    path = fd.TRIAL_DIR / "model" / name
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
      and c["start"]["context"] == 40960 and c["start"]["kv"] == "nvfp4" and not c["stock"], "the sidecar beats the family")


def op(**p):
    out: list = []
    fd.job_model_settings(p, out.append, None)
    return out[-1]["model_settings"]


stops.clear()
L.proc, L.repo, L.stop = None, ODD, lambda: stops.append(4)
got = op(action="set", model=ODD, values={"effort": "xhigh", "thinking": {"temperature": 0.9, "penalty_last_n": 512}})[0]
check(got["current"]["effort"] == "xhigh" and got["current"]["thinking"]["temperature"] == 0.9
      and got["current"]["thinking"]["penalty_last_n"] == 512 and got["developer"]["effort"] == "low"
      and got["developer"]["thinking"]["temperature"] == 0.5 and "thinking.temperature" in got["changed"]
      and got["keys"]["context"] == {"min": 16384, "max": 131072}, f"the owner beats the sidecar: {got}")
before = fd.MODEL_SETTINGS.read_text(encoding="utf-8")
for bad in ({"thinking": {"temperature": 3}}, {"thinking": {"top_k": 1.5}}, {"thinking": {"mirostat": 1}}, {"effort": "max"},
            {"start": {"kv": "fp8"}}, {"nonsense": 1}, {"thinking": {"temperature": 0.2}, "start": {"context": 1}},
            {"thinking": {"temperature": True}}):
    try:
        op(action="set", model=ODD, values=bad)
        check(False, f"refused: {bad}")
    except fd.UserFacing:
        check(fd.MODEL_SETTINGS.read_text(encoding="utf-8") == before, f"and nothing saved: {bad}")
try:
    op(action="set", model=UNBOUND, values={"not_thinking": {"temperature": 0.5}})
    check(False, "Glimmer has no settings for not thinking")
except fd.UserFacing:
    pass
got = op(action="set", model=ODD, values={"effort": None, "thinking": {"temperature": None}})[0]
check(got["current"]["effort"] == "low" and got["current"]["thinking"]["temperature"] == 0.5, "null = the developer's again")
got = op(action="reset", model=ODD)[0]
check(got["current"] == got["developer"] and got["changed"] == [], "reset restores all of it")

# only a start flag restarts the engine, and only for the model that is loaded
fd.TRIAL_ON.write_text(ODD, encoding="utf-8")
L.proc = Alive()
op(action="set", model=ODD, values={"thinking": {"top_p": 0.9}})
check(not stops, "a sampling change restarts nothing")
op(action="set", model=UNBOUND, values={"start": {"context": 24576}})
check(not stops, "nor another model's context")
op(action="set", model=ODD, values={"start": {"context": 49152}})
check(stops == [4] and fd._chat_ctx(ODD) == 49152, "a context change restarts the loaded one")
op(action="reset", model=ODD)
op(action="reset", model=UNBOUND)

# the usual model is itself even while a drop-in is switched on
usual_id = fd.DEFAULT_BRAIN
got = op(action="set", model=usual_id, values={"effort": "xhigh"})[0]
check(got["id"] == usual_id and got["name"].startswith("Qwen4") and fd._model_settings(pack=qwen)["effort"] == "xhigh"
      and fd._model_settings(pack=q)["effort"] == "low", "settings for the usual brain touch only its own pack")
op(action="reset", model=usual_id)
every = {x["id"]: x for x in op(action="get")}
check(set(every) == {usual_id, *fd._drop_ins()}, "get without a model: every chat model")

# stock and twin
put(fd.TRIAL_DIR, "basalt-v0.11.0", "Muse-Glimmer-1.5-30B-STQ-2.50bpw.basalt")
STOCK = "basalt/Muse-Glimmer-1.5-30B"
listed = {x["id"]: x for x in fd._installed_models() if x["kind"] == "chat"}
check(listed[STOCK]["stock"] and not listed[UNBOUND]["stock"] and listed[STOCK]["twin"] == UNBOUND
      and listed[UNBOUND]["twin"] == STOCK and listed[usual_id]["twin"] is None
      and listed[usual_id]["efforts"] == ["off", "low", "high", "xhigh"] and listed[STOCK]["effort"] == "xhigh", f"stock and twin: {listed}")
fd._app_picked(STOCK)
check(fd._brain_changed() == "" and fd._brain_maker() == "Meta", "a stock model isn't called uncensored")


# what each model is sent
L.proc, L.repo = None, None                             # nothing loaded: the pick alone says who answers
class Reply:
    status = 200

    def __iter__(self):
        yield b'data: {"choices":[{"delta":{"reasoning_content":"hmm"}}]}'
        yield b'data: {"choices":[{"delta":{"content":"ok"}}]}'
        yield b"data: [DONE]"


class Conn:
    def close(self): pass


def sent(model, **p):
    fd._app_picked(model)
    bodies, frames, thought = [], [], []
    fd._llama_request = lambda port, method, path, body=None, **kw: (bodies.append(json.loads(body)), (Conn(), Reply()))[1]
    fd._chat_llama_once({"messages": [{"role": "user", "text": "hi"}], "_thought": thought, **p},
                        frames.append, threading.Event(), 1)
    check(thought == ["hmm"], "the thinking is counted, shown or not")
    return bodies[0], any(f["t"] == "thought" for f in frames)


b, shown = sent(usual_id, think=True, temperature=0.3)
check(shown and b["reasoning_effort"] == "high" and b["chat_template_kwargs"] == {"enable_thinking": True}
      and (b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (1.0, 0.95, 20, 0.0)
      and b["max_tokens"] == 9500 and "penalty_last_n" not in b, f"Qwen thinking: {b}")
b, shown = sent(usual_id, think=False, temperature=0.3, top_p=0.1)
check(not shown and "reasoning_effort" not in b and b["chat_template_kwargs"] == {"enable_thinking": False}
      and (b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (0.3, 0.8, 20, 1.5) and b["max_tokens"] == 1500,
      f"Qwen not thinking, with the slider: {b}")
b, shown = sent(usual_id, effort="xhigh")
check(shown and b["reasoning_effort"] == "xhigh", "the phone's effort")
b, _ = sent(usual_id, temperature=0.2, top_p=0.5, top_k=5, presence_penalty=0.0, _slot=fd.PROMPT_SLOT)
check((b["temperature"], b["top_p"], b["top_k"], b["presence_penalty"]) == (0.2, 0.5, 5, 0.0), f"a writer's numbers win: {b}")
op(action="set", model=usual_id, values={"not_thinking": {"temperature": 0.4}})
b, _ = sent(usual_id, temperature=0.9)
check(b["temperature"] == 0.4, "the owner's per-model number beats the slider")
op(action="reset", model=usual_id)
b, shown = sent(usual_id, think=True, messages=[{"role": "user", "text": "tools\n\nMy message: more real"}])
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
b, _ = sent("basalt/Some-New-Model-8B", think=True)
check("reasoning_effort" not in b and b["chat_template_kwargs"] == {"enable_thinking": True}
      and not {"temperature", "top_p", "top_k", "presence_penalty"} & set(b), f"unknown: the pack's own: {b}")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
