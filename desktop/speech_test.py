"""Checks of speaking and of making voices (12-25). Fakes only: neither Kokoro nor VoxCPM2 is run, no card, no network.

    python desktop/run_tests.py speech
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

os.environ.setdefault("FIXER_HOME", tempfile.mkdtemp(prefix="fixer-speech-test-"))
os.environ.setdefault("FIXER_COMFY", "0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_files as bf  # noqa: E402
import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def refused(fn) -> str:
    try:
        fn()
    except fd.UserFacing as e:
        return str(e)
    return ""


# ---------------------------------------------------------------- nothing is offered where there is no speaker
check("speech" not in fd._phone_config_for_send() and not fd.SPEAKER.available(), "no speaker: the phone hears nothing about it")
check(refused(lambda: fd.job_voices({}, None, None)) == fd.NO_SPEAKER, "and asking says so")

# ---------------------------------------------------------------- a stand-in for both programs
for f in ("kokoro/venv/Scripts/python.exe", "kokoro/model/kokoro-v1_0.pth", "kokoro/model/config.json",
          "kokoro/model/voices/af_heart.pt", "kokoro/model/voices/af_bella.pt", "kokoro/model/voices/zf_other.pt"):
    (fd.VOICE_DIR / f).parent.mkdir(parents=True, exist_ok=True)
    (fd.VOICE_DIR / f).write_bytes(b"x")
FLAT = base64.b64encode(b"\1\0" * 1000).decode()
real = {"kokoro": fd.KOKORO_RUN, "voxcpm": fd.VOXCPM_RUN}
fd.KOKORO_RUN = fd.VOICE_HEAD + r'''
import time
print("a library that prints")
say(ready=True, pid=os.getpid())
for line in sys.stdin.buffer:
    a = json.loads(line)
    if a["do"] == "say":
        if a["text"] == "Break.":
            say(error="ValueError")
            continue
        time.sleep(0.05)
        say(pcm=b64((a["text"][:20].encode() + b" " * 20)[:20] * 1000))
        say(pcm=b64(b"\0\0" * 24000))
    elif a["do"] in ("convert", "mix"):
        say(pack=b64(json.dumps({k: a[k] for k in a if k != "wav"}).encode()))
    say(end=True)
os._exit(0)
'''
fd.VOXCPM_RUN = fd.VOICE_HEAD + r'''
a = json.loads(sys.stdin.buffer.readline())
say(ready=True)
for n in range(a["takes"]):
    if a["description"] == "two only" and n == 2:
        say(error="OutOfMemoryError")
        break
    if a["description"] == "none":
        say(error="OutOfMemoryError")
        break
    say(wav=b64(f"wav {n} {a['description']}".encode()))
say(end=True)
os._exit(0)
'''
fd._voice_command = lambda tool, script: [sys.executable, "-P", str(script)]
for name, text in real.items():
    compile(text, name, "exec")                          # what is written out is Python
# the voice maker's real text with stand-ins for its libraries and the real numpy: a thread left reading stdin hangs that import
STUBS = Path(tempfile.mkdtemp(prefix="fixer-voxcpm-stubs-"))
(STUBS / "soundfile.py").write_text("import numpy\ndef write(f, w, rate, **k):\n    f.write(b'RIFF')\n")
(STUBS / "torch.py").write_text("class cuda:\n    is_available = staticmethod(lambda: True)\ndef manual_seed(n):\n    pass\n")
(STUBS / "voxcpm.py").write_text("class VoxCPM:\n    class tts_model:\n        sample_rate = 48000\n"
                                 "    from_pretrained = classmethod(lambda c, *a, **k: c())\n    def generate(self, **k):\n        return []\n")
fd._voice_command = lambda tool, script: [sys.executable, "-P", "-c",
                                          "import runpy, sys; sys.path.insert(0, sys.argv[1]); runpy.run_path(sys.argv[2])", str(STUBS), str(script)]
maker = fd._VoiceProgram("voxcpm", real["voxcpm"])
maker.tell({"description": "a voice", "words": "Hello.", "takes": 1, "seed": 1})
got = [maker.next(30) for _ in range(3)]
maker.end()
check([sorted(g) for g in got] == [["ready"], ["wav"], ["end"]], f"the voice maker gets through its imports to a take: {got}")
check("Thread" not in real["voxcpm"] and real["voxcpm"].count("sys.stdin") == 1, "no background read of stdin in it")
ps1 = Path(r"C:\FixerDesktop\voice\env.ps1")
if ps1.is_file():                                        # on his PC: everything env.ps1 sets for a run, the program gets too
    want = set(re.findall(r"\$env:(\w+)=", ps1.read_text(encoding="utf-8"))) - {"PIP_CACHE_DIR", "PIP_CONFIG_FILE", "PIP_DISABLE_PIP_VERSION_CHECK", "NEUTTS_TELEMETRY"}
    check(want <= set(fd._voice_env("kokoro")), f"the environment is env.ps1's: {want - set(fd._voice_env('kokoro'))}")
os.environ["HF_TOKEN"] = "secret"
env = fd._voice_env("kokoro")
check("HF_TOKEN" not in env and env["HF_HUB_OFFLINE"] == "1" and all(
    env[k].startswith(str(fd.VOICE_DIR / "kokoro")) for k in ("TEMP", "HOME", "HF_HOME", "LOCALAPPDATA")), "offline, inside its folder, without the sign-in")
os.environ.pop("HF_TOKEN")

# ---------------------------------------------------------------- the program
import psutil  # noqa: E402
prog = fd._VoiceProgram("kokoro", fd.KOKORO_RUN)
first = prog.next(30)
check(first.get("ready") and psutil.pid_exists(first["pid"]), f"it starts; printing does not mix with answers: {first}")
prog.end()
time.sleep(0.5)
check(not psutil.pid_exists(first["pid"]), "ended: its Python is gone, not only the launcher")
prog = fd._VoiceProgram("kokoro", fd.KOKORO_RUN)
pid = prog.next(30)["pid"]
prog.proc.stdin.close()
time.sleep(1)
check(not psutil.pid_exists(pid), "it ends by itself when its input closes")
check(len(fd.SPEAKER.say("Hello.", {"stock": "af_heart"})) == 20_000 + 48_000 and fd.SPEAKER.running(), "one sentence, all its parts")
check(refused(lambda: fd.SPEAKER.say("Break.", {})) and fd.SPEAKER.running(), "a sentence it can't say is refused; it goes on")
fd.SPEAKER.stop()
check(not fd.SPEAKER.running(), "stopped")

# ---------------------------------------------------------------- for the ear
ear = fd._for_the_ear
for said, want in (("## The *plan*", "The plan."), ("- [ ] buy **milk**", "buy milk."), ("2. Boil water.", "2, Boil water."),
                   ("See [the docs](https://a.b/c_d) or https://x.y/z.", "See the docs or the link."), ("Run `my_tool` now!", "Run my tool now!"),
                   ("Done 🎉", "Done."), ("🎉", ""), ("---", ""), ("It's 20°C", "It's 20 degrees C."), ("a_b stays, _this_ too", "a_b stays, this too."),
                   ("<b>Bold</b> it", "Bold it."), ("Dr. Who paid $3.50.", "Dr. Who paid $3.50."), ("**3** is 2*3 or so", "3 is 2*3 or so.")):
    check(ear(said) == want, f"{said!r} -> {ear(said)!r}")


def heard(text: str, step: int) -> list[str]:
    e, out = fd._Ear(), []
    for i in range(0, len(text), step):
        out += e.add(text[i:i + step])
    return out + e.add("", True)


REPLY = ("Honestly? I'd go with Dr. Smith's plan. It costs 3.5 dollars.\n\n```python\nprint('no. Never.')\n```\n"
         "| a | b |\n|---|---|\n| 1. x | 2 |\n\n1. First thing\n2. Second thing\n\nThat's it")
want = ["Honestly?", "I'd go with Dr. Smith's plan.", "It costs 3.5 dollars.", "1, First thing.", "2, Second thing.", "That's it."]
for step in (1, 3, 7, 1000):
    check(heard(REPLY, step) == want, f"the same sentences in pieces of {step}: {heard(REPLY, step)}")
check(heard("```\nx = 1\n```", 2) == ["Code."] and heard("| a |\n|--|", 2) == ["A table."] and heard("", 1) == [], "nothing but code, a table, nothing")
long = "If you want something a bit nicer, roast the tomatoes first because it takes longer but it is really worth the wait in the end, and serve it warm."
check(heard(long, 5)[0] == "If you want something a bit nicer," and "".join(heard(long, 5)).replace(" ", "") == long.replace(" ", ""), "a long first sentence starts at its first pause; no word is lost")
endless = "word " * 200
check(all(len(x) <= 245 for x in heard(endless, 9)) and " ".join(heard(endless, 9)).count("word") == 200, "text without an end is cut between words")
e = fd._Ear()
check(e.add("Yes. No") == ["Yes."] and e.add("pe.") == [] and e.add(" So") == ["Nope."], "a sentence goes as soon as it is whole, not before")

# ---------------------------------------------------------------- speaking a reply
PHONE = "phone-1"


def listen(payload: dict, phone: str = PHONE, script=None, die_after: int | None = None):
    """Runs `speak` as `handle` does; `script(loop)` is a coroutine beside it. Returns its frames."""
    out: list[dict] = []

    async def send(obj):
        if die_after is not None and len(out) >= die_after:
            raise ConnectionResetError
        out.append({**obj, "at": time.monotonic()})

    async def go():
        beside = asyncio.ensure_future(script()) if script else None
        try:
            await asyncio.wait_for(fd._op_speak(payload, send, phone), 30)
        except ConnectionResetError:
            out.append({"t": "gone away"})
        if beside:
            await beside
    asyncio.run(go())
    return out


def words(frames) -> list[str]:
    return [t for f in frames if f["t"] == "sound" if (t := base64.b64decode(f["v"])[:20].decode("latin-1").strip(" \0"))]


check("speak" in fd.JOBS and "speak" in fd.ASYNC_OPS and fd.ASYNC_HANDLERS["speak"] is fd._op_speak and "voices" in fd.JOBS, "the ops")
got = listen({"text": "One here. **Two** here."})
check(got[0]["t"] == "speech" and got[0]["format"] == "pcm16" and got[0]["voice"] == "af_heart" and words(got) == ["One here.", "Two here."],
      f"a text, sentence by sentence: {[f['t'] for f in got]} {words(got)}")
check(all(len(base64.b64decode(f["v"])) <= 48_000 for f in got if f["t"] == "sound"), "at most a second in a frame")
check(words(listen({"sample": True}))[0].startswith("This is how a reply") and fd.SPEAKING == {}, "the sample; nobody is left speaking")

job = fd.Job("chat", {"slot": "chat:a", "ack": True}, PHONE)
job.state = "running"
fd.QUEUE = fd.JobQueue()
fd.QUEUE.side.append(job)


async def written():
    for t in ("Hel", "lo there. And", " more"):
        job.publish({"t": "text", "v": t})
        job.publish({"t": "thought", "v": "Secret. "})
        await asyncio.sleep(0.3)
    job.state = "ready"
got = listen({"job": job.id, "slot": "chat:A"}, script=written)
first_sound = next(f["at"] for f in got if f["t"] == "sound")
check(words(got) == ["Hello there.", "And more."], f"a reply while it is written, without its thinking: {words(got)}")
check(job.state == "ready" and first_sound < [f for f in got if f["t"] == "sound"][-1]["at"] - 0.2, "the first sentence did not wait for the last")
check(not job.subs and job.results and job.count == 6, "the reply itself is as it was: nothing taken, nobody attached")
for wrong in ({"job": job.id, "slot": "chat:b"}, {"job": job.id}, {"job": "nope", "slot": "chat:a"}):
    f = listen(wrong)
    check([x["t"] for x in f] == ["info"] and "gone" in f[0], f"not in another chat: {wrong}")
check(listen({"job": job.id, "slot": "chat:a"}, phone="phone-2")[0].get("gone"), "nor for another phone")


async def stopped():
    await asyncio.sleep(0.4)
    job.stop_reason = "cancelled"
job.state = "running"
check(words(listen({"job": job.id, "slot": "chat:a"}, script=stopped))[0] == "Hello there.", "Stop ends it")
job.stop_reason = None
long_text = " ".join(f"Sentence number {i} is here." for i in range(60))
check([f["t"] for f in listen({"text": long_text}, die_after=4)][-1] == "gone away" and fd.SPEAKING == {}, "the phone left: it ends")


async def another():
    await asyncio.sleep(0.4)
    fd.SPEAKING[PHONE] = object()
got = listen({"text": long_text}, script=another)
check(0 < len(words(got)) < 30, "a newer request ends the one before")
fd.SPEAKING.clear()
fd.SPEAK_AHEAD_S, keep = 3, fd.SPEAK_AHEAD_S
got = listen({"text": long_text}, script=another)
check(len(words(got)) <= 4, f"it stays only a little ahead of the listener: {len(words(got))}")
fd.SPEAK_AHEAD_S = keep
fd.SPEAKING.clear()

# ---------------------------------------------------------------- voices


def ask(**p) -> dict:
    out: list = []
    fd.job_voices(p, out.append, threading.Event())
    return out[-1]


check([v["name"] for v in ask()["voices"]] == ["Bella", "Heart"] and ask()["speech"] == {"v": 1, "on": False, "voice": "af_heart"}, "the stock voices, English ones")
check(ask(action="choose", id="af_bella")["speech"]["voice"] == "af_bella" and ask(action="on", on=True)["speech"]["on"] is True, "two saved settings")
check(fd._phone_config_for_send()["speech"] == {"v": 1, "on": True, "voice": "af_bella"}, "the phone gets them when it opens")
check("chat_slots" not in fd._owner_file() or isinstance(fd._owner_file()["chat_slots"], dict), "beside the other settings")
fd._save_owner({**fd._owner_file(), "skills_off": ["x"]})
ask(action="choose", id="af_heart")
check(fd._owner_file()["skills_off"] == ["x"] and fd._owner_file()["speech"] == {"on": True, "voice": "af_heart"}, "nothing else in that file changes")
check(all(refused(lambda a=a: ask(**a)) for a in ({"action": "remove", "id": "af_heart"}, {"action": "rename", "id": "af_heart", "name": "x"},
                                                  {"action": "choose", "id": "nope"}, {"action": "on"}, {"action": "sing"})), "refusals")

SLOT = "chat:11111111-1111-1111-1111-111111111111"
P = {"slot": SLOT, "caps": ["voices"], "_loop": object(), "_phone": PHONE, "messages": [{"role": "user", "text": "make https://my.link/a a voice"}]}
check(fd._voices_on(P) and not fd._voices_on({**P, "caps": []}) and not fd._voices_on({**P, "_loop": None}), "the tool is for an app that can play takes")

frames: list = []
fd._maker_missing = lambda: ""
fd._gpu_info = lambda: ("card", 12.0, 16.0)
fd.job_voice({"slot": SLOT + ":voice", "description": "an old (calm) sailor"}, frames.append, threading.Event())
takes = [f for f in frames if f["t"] == "voice_take"]
check([f["take"] for f in takes] == [1, 2, 3] and takes[0]["of"] == 3 and takes[0]["seconds"] > 0 and base64.b64decode(takes[0]["v"]), "three takes, each the speaker's own sound")
check("1, 2, 3" in fd._takes_note(P) and "an old calm sailor" in fd._takes_note(P) and fd._takes_note({**P, "slot": "chat:other"}) == "", "the model of that chat knows they wait")
tool = lambda **a: fd._voices_tool(a, P, frames.append)  # noqa: E731
check("Which take" in tool(action="save", take=7, name="N") and "what to call it" in tool(action="save", take=2), "it asks for what is missing")
check(tool(action="save", take=2, name="Nora").startswith("Saved as Nora") and fd._takes_note(P) == "", "picked in the chat")
nora = next(v for v in ask()["voices"] if v["name"] == "Nora")
file = fd.VOICES / f"{nora['id']}.voice"
kept = json.loads(fd.sec.read_text(file))
check(nora["from"] == "description" and ask()["speech"]["voice"] == nora["id"], "it is the voice in use")
check(base64.b64decode(kept["takes"][0]["sound"]) == b"wav 1 an old calm sailor" and kept["takes"][0]["words"] == fd.TAKE_WORDS, "the master and its exact words are kept")
check(fd.sec.is_sealed(file) and b"Nora" not in file.read_bytes() and [x.name for x in fd.VOICES.iterdir()] == [file.name], "sealed, nothing plain beside it")
check("sailor" not in json.dumps({k: v for k, v in kept.items() if k != "takes"}), "the description, chat content, is not kept with it")
check("already a voice" in refused(lambda: tool(action="save", take=1, name="heart")), "no two alike")
check(words(listen({"text": "Hi there.", "voice": nora["id"]})) == ["Hi there."], "it reads")

frames.clear()
fd.job_voice({"slot": SLOT + ":voice", "description": "two only"}, frames.append, threading.Event())
check(len([f for f in frames if f["t"] == "voice_take"]) == 2, "a maker that fails late: what it made counts")
check("ran out of memory" in refused(lambda: fd.job_voice({"slot": SLOT, "description": "none"}, frames.append, threading.Event())), "or says what happened")
fd._gpu_info = lambda: ("card", 3.0, 16.0)
now, fd.time.monotonic = time.monotonic, (lambda t=[0.0]: t.__setitem__(0, t[0] + 20) or t[0])
try:
    why = refused(lambda: fd.job_voice({"slot": SLOT, "description": "x"}, frames.append, threading.Event()))
finally:
    fd.time.monotonic = now
check("8 GB" in why and "3.0 GB is free" in why, f"no room on the card is said with numbers: {why}")
fd._gpu_info = lambda: ("card", 12.0, 16.0)

check(tool(action="mix", name="Both", voices=["Nora", "Heart"], share=70).startswith("Saved as Both: 70% Nora, 30% Heart"), "a mix, no card")
check("Heart" in tool(action="mix", name="No", voices=["Nora"]) and "no voice by that name" in tool(action="use", name="nobody"), "names there are")
check(tool(action="use", name="heart").startswith("Heart") and "Heart (in use)" in tool(action="list"), "switching by name")

# a recording
buf = io.BytesIO()
with wave.open(buf, "wb") as w:
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(b"\1\0" * 16000 * 7)
SOUND = base64.b64encode(buf.getvalue()).decode()
desk = bf.Desk(fd.SHELF, SLOT, None, frames.append, threading.Event())
told = desk.take([{"name": "me.wav", "v": SOUND}])
check("me.wav is a sound recording" in told and "can't be read" not in told, "an attached recording is named as one")
check("whose voice" in tool(action="record", source="me.wav", name="Jim", words="hello"), "whose it is comes first")
check("exact words" in tool(action="record", source="me.wav", name="Jim", whose="mine"), "and its words are asked for, never guessed")
told = desk.take([{"name": "me.wav", "v": SOUND, "words": "Read this line.", "fresh": True}])
check("just now" in told and "Read this line." in told, "a fresh one says so, with its words")
check(tool(action="record", source="me.wav", name="Jim", words="something else").startswith("Saved as Jim"), "then nothing more is asked")
row = next(v for v in ask()["voices"] if v["name"] == "Jim")
kept = json.loads(fd.sec.read_text(fd.VOICES / f"{row['id']}.voice"))
check(kept["takes"][0]["words"] == "Read this line." and base64.b64decode(kept["takes"][0]["sound"]) == buf.getvalue() and row["from"] == "recording",
      "the recording as it came, with the words the phone knew")
tool(action="record", source="me.wav", name="jim")
check(len(json.loads(fd.sec.read_text(fd.VOICES / f"{row['id']}.voice"))["takes"]) == 2 and len(ask()["voices"]) == 5, "another recording joins the same voice")
desk.take([{"name": "short.wav", "v": base64.b64encode(buf.getvalue()[:44 + 32000]).decode(), "words": "x", "fresh": True}])
check("seconds long" in refused(lambda: tool(action="record", source="short.wav", name="S")), "too short is said")
for bad in ("https://evil.example/x", "https://my.li", "https://my.link/"):
    check("only a link I gave" in tool(action="record", source=bad, name="S", words="x", whose="me"), f"a link he did not give is not opened: {bad}")

# ---------------------------------------------------------------- in the line, and in a chat turn


async def lined_up():
    fd.QUEUE = fd.JobQueue()
    fd.GPU = asyncio.Lock()
    lent = []
    was, fd.LLAMA.lend = fd.LLAMA.lend, lambda mib=None, ram=True: lent.append((mib, ram))
    after, fd._after_job = fd._after_job, lambda kind, nxt: lent.append(kind)
    agen = fd.queue_runner(None)
    await agen.__anext__()
    out: list = []
    p = {**P, "_loop": asyncio.get_running_loop()}
    said = await asyncio.get_running_loop().run_in_executor(None, lambda: fd._voices_tool({"action": "design", "description": "a pirate"}, p, out.append))
    job = fd.QUEUE.find(out[0]["id"])
    row = fd.QUEUE.snapshot(PHONE)[0]
    for _ in range(200):
        if job.state == "ready":
            break
        await asyncio.sleep(0.05)
    fd.LLAMA.lend, fd._after_job = was, after
    await agen.aclose()
    return said, out, job, row, lent
said, out, job, row, lent = asyncio.run(lined_up())
check(said.startswith("Started: 3 takes") and out == [{"t": "started", "id": job.id, "kind": "voice", "label": ""}], f"the phone is told which job to follow: {out}")
check(job.state == "ready" and [r["n"] for r in job.results] == [1, 2, 3] and row["kind"] == "voice" and row["label"] == "", "held for the phone; the line shows no words of it")
check(lent == [(9216, False), "voice"], f"the card is handed over as for a video, the model's copy in RAM stays: {lent}")
check(not any(SLOT in c for c in fd.DREW), "the picture engine has nothing of it")

saw: list = []


def brain(p, emit, cancel, port):
    saw.append(({t["function"]["name"] for t in p["_tools"]}, json.dumps(p["_raw"])))
    return ("", [{"id": "c", "name": "voices", "arguments": '{"action": "list"}'}]) if len(saw) == 1 else ("Here they are.", [])
fd._chat_llama_once, was = brain, fd._chat_llama_once
marked: list = []
real_mark, fd.fixer_self.mark_outside = fd.fixer_self.mark_outside, marked.append
fd._chat_agent(dict(P), frames.append, threading.Event(), 1)
check("voices" in saw[0][0] and "Nora" in saw[1][1] and "wait for my pick" in saw[0][1], "a chat turn: the tool, its answer, the waiting takes")
check(marked == [], "using it does not mark the chat as one that took things in")
saw.clear()
fd._chat_agent({**P, "caps": ["agent"]}, frames.append, threading.Event(), 1)
check("voices" not in saw[0][0] and "wait for my pick" not in saw[0][1], "an app without the cap: no tool, no note")
fd._chat_llama_once, fd.fixer_self.mark_outside = was, real_mark
size = len(json.dumps(fd.VOICE_TOOL["function"]))
check(size < 1500, f"the tool stays small: {size} characters, about {size / 3.5:.0f} tokens")

# ---------------------------------------------------------------- forgetting
left = fd._forget_chats({SLOT: SLOT[5:]})
check(SLOT not in fd.TAKES and not fd.SPEAKER.running() and left == {}, "a deleted chat: its takes go, and the program that read it")
check(len(ask()["voices"]) == 5, "voices are not a chat's")
gone = ask(action="remove", id=row_id) if (row_id := next(v["id"] for v in ask()["voices"] if v["name"] == "Both")) else {}
check(all(v["name"] != "Both" for v in gone["voices"]), "removed")
ask(action="choose", id=nora["id"])
frames.clear()
fd.job_forget({}, frames.append, threading.Event())
check(not fd.VOICES.exists() and any("voices you made" in x for x in frames[-1]["erased"]), "Clear Everything: voices, masters and recordings")
check(ask()["speech"]["voice"] == "af_heart" and len(ask()["voices"]) == 2, "back to a stock voice")
check(not [f for f in fd.VOICE_DIR.rglob("*") if f.suffix in (".wav", ".pcm")], "no sound was ever written")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
