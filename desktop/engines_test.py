"""Checks of the kinds of chat engine (fixer_engines.py): Basalt's command line stays what it was, engine.json, GGUF models and the second
engine, one engine at a time, and Basalt's converter. Made-up engines and files, a made-up site, no network, no model, no card.

    python desktop/run_tests.py engines"""
from __future__ import annotations

import contextlib
import http.server
import json
import os
import re
import shutil
import struct
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tools_test as tt  # noqa: E402 - its made-up engines and archives; it runs nothing by itself
import fixer_desktop as fd  # noqa: E402
import fixer_engines as fe  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_place as fp  # noqa: E402
import fixer_tools as ft  # noqa: E402

t = tt.t
check, chat, use, yes, place, zipped, CHAT = t.check, t.chat, t.use, tt.yes, tt.place, tt.zipped, t.CHAT
MODELS, ENGINES = fd.BASALT_DIR / "model", fd.BASALT_DIR / "engine"
TOOLED = "{% if tools %}{{ tools }}{% endif %}{% if enable_thinking %}<think>{% endif %}"
fd._gpu_info = lambda: ("test", 15.0, 16.0)
fd._ram = lambda: (50.0, 64.0)


@contextlib.contextmanager
def swapped(*rows):
    old = [(o, n, getattr(o, n)) for o, n, _ in rows]
    for o, n, v in rows:
        setattr(o, n, v)
    try:
        yield
    finally:
        for o, n, v in old:
            setattr(o, n, v)


def before(exe: Path, pack: Path, port: int, key_file: Path, reserve_mib: int | None = None, tight: bool = False) -> list[str]:
    """The function as it stood until 12-26, word for word."""
    start = fd._model_settings(pack=pack)["start"]
    elastic, spare = bool(start.get("elastic")), start.get("spare_mib")
    args = [str(exe), "serve", "--model", str(pack), "--alias", "fixer", "--host", "127.0.0.1", "--port", str(port),
            "--api-key-file", str(key_file), "--health-loading", "503", "--max-context", str(int(start["context"])),
            "--max-running", str(fd._brain_slots() if elastic else 1), "--totals-file", "none"]
    if start.get("vision", True):
        args += ["--vision", "dynamic"]
        if (v := re.search(r"v(\d+)\.(\d+)", exe.as_posix())) and (int(v[1]), int(v[2])) >= (0, 11):
            args += ["--vision-cache-mib", "0"]          # a photo's encoded copy goes with the answer, not when the engine stops
    if start.get("kv"):
        args += ["--kv", start["kv"]]
    if "spec" in start:
        args += ["--spec", "0" if tight else str(int(start["spec"]))]
    if start.get("stall_s"):
        args += ["--stall-seconds", str(int(start["stall_s"]))]
    if start.get("conversation_cache_mib"):            # parks more than one displaced conversation in RAM, so going back to a
        args += ["--conversation-cache-mib", str(int(start["conversation_cache_mib"]))]   # long chat is not a full read again
    if elastic:
        args += ["--vram-elastic"]
    args += ["--conversation-cache-disk-mib", "0"]       # no conversation on disk, whatever the pack says
    if elastic or spare is None:                        # a pack with its own spare is left to the engine's defaults
        args += ["--ram-reserve-mib", str(int(start.get("ram_reserve_mib", 4096)))]
    mib = (reserve_mib if elastic else None) or spare
    return args + (["--vram-reserve-mib", str(int(mib))] if mib is not None else [])


# ---------------------------------------------------------------- what is made up

def gguf(arch="llama", template="", extra=None, body=640, cut=0, tensors=1, magic=b"GGUF"):
    """A GGUF file, small, with a word list as a real one has."""
    s = lambda x: struct.pack("<Q", len(x.encode())) + x.encode()  # noqa: E731
    row = lambda k, v: s(k) + (struct.pack("<I", 8) + s(v) if isinstance(v, str) else struct.pack("<If", 6, v) if isinstance(v, float) else struct.pack("<II", 4, v))  # noqa: E731
    keys = {"general.architecture": arch, f"{arch}.context_length": 40960, **({"tokenizer.chat_template": template} if template else {}), **(extra or {})}
    keys = {k: v for k, v in keys.items() if v not in ("", None)}
    head = magic + struct.pack("<IQQ", 3, tensors, len(keys) + 2) + b"".join(row(k, v) for k, v in keys.items())
    head += s("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 3) + s("a") + s("b") + s("c")
    head += s("tokenizer.ggml.scores") + struct.pack("<IIQ", 9, 6, 3) + b"\0" * 12
    for i in range(tensors):
        head += s(f"blk.{i}.w") + struct.pack("<IQQIQ", 2, 32, body // 18 // 2 * 2, 2, 0)      # (Q4_0: 18 bytes for 32)
    head += b"\0" * (-len(head) % 32)
    return (head + b"w" * body)[:-cut or None]


def second(build=7531):
    """llama.cpp's server among the engines."""
    d = ENGINES / f"llamacpp-b{build}-windows-x64"
    (d / "bin").mkdir(parents=True)
    (d / "bin" / "llama-server.exe").write_bytes(b"")
    return d


def put(name, data=b""):
    MODELS.mkdir(parents=True, exist_ok=True)
    (MODELS / name).write_bytes(data)
    return MODELS / name


def fresh():
    got = tt.fresh()
    fd._slots.__globals__["_SLOT_WARNED"].clear()
    MODELS.mkdir(parents=True, exist_ok=True)
    return got


def why(f):
    try:
        f()
        return ""
    except (ft.Trouble, fe.Bad) as e:
        return str(e)


# ---------------------------------------------------------------- Basalt as it was

def case_byte_for_byte():
    fresh()
    n = 0
    exes = [ENGINES / f"basalt-v{v}-windows-x64" / "bin" / "basalt.exe" for v in ("0.9.0", "0.10.0", "0.11.0", "1.2.0")] + [Path("basalt.exe"), Path("e")]
    for v in ("0.9.0", "0.10.0", "0.11.0", "1.2.0"):
        tt.engine(v)
    packs = [put(x) for x in ("Qwen4-35B-A3B-GPTQ.basalt", "Muse-Glimmer-1.5-30B-STQ.basalt", "Mistral-5-Nano-NVFP4.basalt", "Other-8B.basalt")]
    asked = [{}, {"kv": "", "spec": 0}, {"spec": 4, "spare_mib": 0}, {"spare_mib": 700, "stall_s": 0}, {"elastic": True, "spare_mib": 500, "ram_reserve_mib": 0},
             {"elastic": True, "vision": False, "conversation_cache_mib": 4096}, {"stall_s": 90, "context": 20000, "conversation_cache_mib": 0}]
    for written in (False, True):
        if written:
            check(fe.write_all(ENGINES) == 4 and fe.write_all(ENGINES) == 0, "every engine here gets its engine.json, once")
        for pack in packs:
            for more in asked:
                (MODELS / (pack.name + ".settings.json")).write_text(json.dumps({"start": more}), encoding="utf-8")
                for exe in exes:
                    for reserve in (None, 8192):
                        for tight in (False, True):
                            a = (exe, pack, 4711, Path("C:/k/key"), reserve, tight)
                            was, now = before(*a), fd._basalt_args(*a)
                            n += 1
                            if was != now:
                                check(False, f"{pack.name} {more} {exe.parent.parent.name} {reserve} {tight}: {was} is now {now}")
    check(n == 1344, f"{n} command lines compared, all the same")
    exe = exes[2]
    (MODELS / (packs[0].name + ".settings.json")).unlink()
    check(fd._basalt_args(exe, packs[0], 7, Path("k")) == [str(exe), "serve", "--model", str(packs[0]), "--alias", "fixer", "--host", "127.0.0.1", "--port", "7",
          "--api-key-file", "k", "--health-loading", "503", "--max-context", "65536", "--max-running", "2", "--totals-file", "none", "--vision", "dynamic",
          "--vision-cache-mib", "0", "--kv", "nvfp4", "--vram-elastic", "--conversation-cache-disk-mib", "0", "--ram-reserve-mib", "1024"], "and written out: Qwen4 on 0.11")


def case_engine_json():
    fresh()
    d, pack = tt.engine("0.11.0"), put("Other-8B.basalt")
    f, exe, k = d / "engine.json", d / "bin" / "basalt.exe", Path("k")
    good = fd._basalt_args(exe, pack, 1, k)
    fe.write(d)
    said = json.loads(f.read_text(encoding="utf-8"))
    check(said["packs"] == [".basalt"] and said["command"][1] == "serve" and said["health"]["path"] == "/health", f"written: {said}")

    def put_(**new):
        f.write_text(json.dumps({**said, **new}), encoding="utf-8")
        os.utime(f, ns=(put_.at, put_.at))
        put_.at += 10 ** 9
    put_.at = 10 ** 18
    row = said["flags"]
    for what, bad in (("no command", {"command": None}), ("another program", {"program": "../../x.exe"}), ("a program that is not there", {"program": "bin/no.exe"}),
                      ("open to the network", {"command": [x.replace("127.0.0.1", "0.0.0.0") for x in said["command"]]}), ("without a key", {"command": [x for x in said["command"] if "key" not in x]}),
                      ("an unknown value", {"flags": [*row, {"args": ["--x", "{home}"]}]}), ("a flag for the network", {"flags": [*row, {"args": ["--host", "0.0.0.0"]}]}),
                      ("flags as words", {"flags": "--x"}), ("no health", {"health": {}}), ("packs", {"packs": "all"}), ("says", {"says": [1]})):
        put_(**bad)
        check(fd._basalt_args(exe, pack, 1, k) == good and fd._engine(pack) == exe, f"{what}: what is built in is used")
    for text in ("{half", "[]", "null", ""):
        f.write_text(text, encoding="utf-8")
        check(fd._basalt_args(exe, pack, 1, k) == good and fd._engine(pack) == exe and not fe.write(d), f"{text!r}: the same, and the file is left alone")
    put_(flags=[*row, {"args": ["--new", "{context}"]}])
    check(fd._basalt_args(exe, pack, 1, k)[-2:] == ["--new", "32768"] and not fe.write(d), "a change by hand counts, and stays")
    older = {**said, "flags": row[:3]}
    older["made"] = fe._print(older)
    f.write_text(json.dumps(older), encoding="utf-8")
    check(fe.write(d) and json.loads(f.read_text(encoding="utf-8")) == said, "an older one that is still as Fixer wrote it is brought up to date")
    ok = fe.KINDS["basalt"]
    check(fe.is_ready(ok, 200, b'{"loaded": true}') and not any(fe.is_ready(ok, *x) for x in ((200, b'{"loaded": false}'), (503, b'{"loaded": true}'), (200, b'{"loaded": 1}'), (200, b"x"), (200, b"[]"))), "ready")
    check(fe.is_ready(fe.KINDS["llamacpp"], 200, b'{"status":"ok"}') and not fe.is_ready(fe.KINDS["llamacpp"], 503, b'{"error":{"message":"Loading model"}}'), "ready, the other")


# ---------------------------------------------------------------- GGUF models

def case_listed_only_with_its_engine():
    fresh()
    tt.engine("0.11.0")
    put("Zed-1.basalt")
    put("Aa-8B-Q4_K_M.gguf", gguf(template=TOOLED))
    check(list(fd._chat_packs()) == ["basalt/Zed-1"], f"no engine for it: not listed: {list(fd._chat_packs())}")
    d, old = second(10001), second(9999)
    name = "basalt/Aa-8B-Q4_K_M"
    check(list(fd._chat_packs()) == ["basalt/Zed-1", name], f"with it: listed, after Basalt's: {list(fd._chat_packs())}")
    check(fd._engine(MODELS / "Aa-8B-Q4_K_M.gguf").parents[1] == d and fd._engine(MODELS / "Zed-1.basalt").parents[1].name.startswith("basalt"), "each by its own engine, the newest build")
    check(fd._engine_failed(fd._engine(MODELS / "Zed-1.basalt"), MODELS / "Zed-1.basalt") is None, "Basalt never falls back to it")
    check(fd._engine_failed(d / "bin" / "llama-server.exe", MODELS / "Aa-8B-Q4_K_M.gguf").parents[1] == old, "nor it to Basalt: the build before")
    check(fd._engine_failed(old / "bin" / "llama-server.exe", MODELS / "Aa-8B-Q4_K_M.gguf") is None, "and then none")
    fd.ENGINE_OFF.clear()
    fd.ENGINE_NEWS.clear()
    check(fd._slot_for("")["model"] == "basalt/Zed-1" and fd._chat_model("no/such") == "basalt/Zed-1", "nothing picks it by itself")
    put("Part-7B-00001-of-00002.gguf", gguf())
    put("mmproj-Aa.gguf", gguf("clip"))
    check(not any("Part" in x or "mmproj" in x for x in fd._chat_packs()), "not with a part missing, nor the photo part of a model")
    put("Part-7B-00002-of-00002.gguf", gguf())
    check("basalt/Part-7B" in fd._chat_packs() and fd._pack_size(fd._chat_packs()["basalt/Part-7B"]) == 2 * len(gguf()), "one model, all its files counted")


def case_its_settings():
    fresh()
    tt.engine("0.11.0"), second()
    f = put("Qwen4-tiny.gguf", gguf("llama", TOOLED, {"general.sampling.temp": 0.5, "general.sampling.top_k": 30, "general.organization": "Some Lab", "llama.context_length": 20480}))
    ident = "basalt/Qwen4-tiny"
    cfg = fd._model_settings(pack=f)
    check(cfg["family"] == "" and cfg["maker"] == "Some Lab" and cfg["efforts"] == ["off", "on"] and cfg["thinking"] == {"temperature": 0.5, "top_k": 30} and cfg["tools"], f"from the file, not Basalt's for that name: {cfg}")
    check(cfg["start"]["context"] == 20480 and fd._ranges(cfg)["context"][:2] == (16384, 20480), "no longer than it was made for")
    exe = fd._engine(f)
    got = fd._basalt_args(exe, f, 9, Path("k"))
    check(got == [str(exe), "--model", str(f), "--alias", "fixer", "--host", "127.0.0.1", "--port", "9", "--api-key-file", "k", "--offline", "--jinja", "--ctx-size", "20480",
                  "--parallel", "1", "--cache-ram", "2048"], f"its command line: {got}")
    (MODELS / "Qwen4-tiny.gguf.settings.json").write_text(json.dumps({"family": "qwen4", "start": {"layers": 20, "kv": "nvfp4", "elastic": True, "vision": True, "from_memory": True}}), encoding="utf-8")
    got = fd._basalt_args(exe, f, 9, Path("k"))
    check(got[-6:] == ["--parallel", "1", "--n-gpu-layers", "20", "--cache-ram", "2048"] and "--kv" not in got and not fd._from_memory(pack=f), f"layers can be set; Basalt's own settings do nothing: {got}")
    fd._change_settings(f, {"start": {"context": 16384}, "thinking": {"repetition_penalty": 1.1}})
    check(fd._basalt_args(exe, f, 9, Path("k"))[13:15] == ["--ctx-size", "16384"], "his own context")
    rows = {r["label"]: r["set"] for r in fd._settings_entry(ident, fd._chat_packs())["start_rows"]}
    check(rows == {"Layers on the Card": "20", "Tools": "On", "Photos": "Off", "Sleep": "Off"}, f"the app says what it lacks: {rows}")
    check(fd._dense(ident) and not fd._shares_card(ident) and fd._leaves_card(ident), "it leaves the card for a picture")
    L = fd.LLAMA
    with swapped((L, "spec", fe.of(exe, f)), (L, "repo", ident), (L, "wanted", ident), (L, "starting", True)):
        body = fd._chat_body({"messages": [{"text": "hi"}], "effort": "on"}, 1)[0]
        check(body["repeat_penalty"] == 1.1 and "repetition_penalty" not in body and body["chat_template_kwargs"] == {"enable_thinking": True}, f"in its own words: {body}")
        check(fd._engine_kind() == "llama.cpp" and "llama.cpp engine on my own PC" in fd._about() and "see photos" in fd._models_facts(), "asked about itself, it says so")
    for template, want in (("", (False, ["off"])), ("{{ messages }}", (False, ["off"])), ("</think>", (False, ["on"])), ("tools reasoning_effort", (True, ["low", "medium", "high"])), ("my_tools_x", (False, ["off"]))):
        can = fe.abilities({"tokenizer.chat_template": template})
        check((can["tools"], can["efforts"]) == want, f"{template!r}: {can}")
    env = {"LLAMA_ARG_HOST": "0.0.0.0", "llama_api_key": "x"}
    os.environ.update(env)
    try:
        one, two = fd._basalt_env(fe.of(exe, f)), fd._basalt_env(fe.KINDS["basalt"])
        check(not any(k.upper().startswith("LLAMA_") for k in one) and "LLAMA_ARG_HOST" in two and one["TEMP"] == str(fd.BASALT_PRIVATE) and all(e["APPDATA"].startswith(e["TEMP"]) and e["LOCALAPPDATA"].startswith(e["TEMP"]) for e in (one, two)), "no stray variable changes its flags; Basalt's are as before")
    finally:
        for k in env:
            os.environ.pop(k)


def case_what_a_file_is():
    fresh()
    d = Path(t.TMP) / "g"
    d.mkdir(exist_ok=True)

    def fits(*data, names=None):
        files = []
        for i, b in enumerate(data):
            (d / f"{i}").write_bytes(b)
            files.append(d / f"{i}")
        return why(lambda: fe.gguf_fits(files, names or ["m.gguf"] * len(files)))
    check(fits(gguf()) == "", "a whole one")
    two = [gguf(extra={"split.count": 2, "split.no": i}) for i in range(2)]
    names = ["m-00001-of-00002.gguf", "m-00002-of-00002.gguf"]
    check(fits(*two, names=names) == "", "a whole one in two files")
    for what, data, word in (("cut", [gguf(cut=100)], "cut off"), ("only a mark", [b"GGUF"], "cut off"), ("not one", [gguf(magic=b"GGML")], "not a GGUF"),
                             ("a wild header", [b"GGUF" + struct.pack("<IQQ", 3, 1, 5) + b"\xff" * 400], "can't be read"), ("many keys", [b"GGUF" + struct.pack("<IQQ", 3, 1, 2 ** 60)], "can't be read"),
                             ("the photo part", [gguf("clip")], "photo part"), ("an add-on", [gguf(extra={"general.type": "adapter"})], "add-on"), ("nothing in it", [gguf(tensors=0)], "no weights"),
                             ("one of two", two[:1], "in 2 files"), ("the wrong order", two[::-1], "is not part")):
        got = fits(*data, names=names)
        check(word in got, f"{what}: {got}")
    p = d / "0"
    p.write_bytes(b"GGUF" + b"\xff" * 100)
    check(fe.facts(p) == {} and fd._gguf_base(p)["efforts"] == ["off"], "one that can't be read costs nothing but its settings")


def case_place_a_gguf():
    site, env = fresh()
    tt.engine("0.11.0")
    put("Old-1.basalt", t.pack())
    fd._slots()
    env.model_room = staticmethod(lambda: 10 ** 9)
    link = "https://huggingface.co/lab/Tiny-GGUF/resolve/main/Tiny-Q4_K_M.gguf"
    site.put("https://huggingface.co/api/models/lab/Tiny-GGUF/tree/main", b"[]")
    h = chat(f"get {link} and use it", env=env)
    i = t.got_in(h, site, link, gguf())
    said = place(h, i, "chat_model", use=True)
    check("llama.cpp, which is not here" in said and "fetch get with item llama.cpp" in said, f"no engine for it: what to do: {said}")
    second()
    check(not fd._chat_packs().get("basalt/Tiny-Q4_K_M"), "nothing was put there")
    said = place(h, i, "chat_model", use=True)
    name = fd._slot_for("")["name"]
    check("runs on the second chat engine, llama.cpp" in said and "can't use tools (no web, files or projects), see photos or think" in said and "uses it from the next message" in said, f"placed, and what it can't do: {said}")
    check(any("can't use tools" in x for x in h.lines), f"the computer says so itself: {h.lines}")
    check(t.slots()[name] == "basalt/Tiny-Q4_K_M" and h.question() == "" and not fd._loaded(), "used from the next message; nothing is loaded by it")
    check("mode of the chat uses" in why(lambda: ft.engine_back(next(ENGINES.glob("llama*")), env)), "its engine can't go while a mode uses it")
    said = place(h, "", "undo")
    check("taken back" in said and t.slots()[name] == "basalt/Old-1" and not list(MODELS.glob("*.gguf")), f"undo: {said}")
    check("gone" not in why(lambda: ft.engine_back(next(ENGINES.glob("llama*")), env)) and not list(ENGINES.glob("llama*")), "then it can")
    second()
    env.model_room = staticmethod(lambda: 100)
    check("can hold a chat model of about" in place(h, i, "chat_model"), "one too large for this PC")


def case_a_split_gguf():
    site, env = fresh()
    tt.engine("0.11.0"), second()
    put("Old-1.basalt", t.pack())
    env.model_room = staticmethod(lambda: 0)
    top = "https://m.example/x/" + "A-very-long-name-" * 5 + "Big"
    links = [f"{top}-{i:05d}-of-00003.gguf" for i in (1, 2, 3)]
    data = [gguf(template=TOOLED, extra={"split.count": 3, "split.no": i}) for i in range(3)]
    h = chat("get " + " ".join(links), env=env)
    ids = []
    for link, d in list(zip(links, data))[:2]:
        site.put(link, d)
        use(h, "fetch", action="get", link=link)
        ids.append(ff.cards(CHAT)[-1]["id"])
    said = place(h, ids[0], "chat_model")
    check("in 3 files" in said and "00003-of-00003.gguf` is missing" in said and not list(MODELS.glob("*.gguf")), f"a part missing: refused, and which: {said}")
    site.put(links[2], data[2])
    use(h, "fetch", action="get", link=links[2])
    last = ff.cards(CHAT)[-1]["id"]
    ff.change(last, state="going")
    check("still coming in" in place(h, ids[0], "chat_model"), "one still coming in: with the last of them")
    ff.change(last, state="ready")
    said = place(h, ids[1], "chat_model")
    got = sorted(p.name for p in MODELS.glob("*.gguf"))
    check("in the chat models" in said and len(got) == 3 and len([x for x in fd._chat_packs() if "very" in x]) == 1 and "use tools" not in said, f"all there: one model: {said} {got}")
    check({c["state"] for c in ff.cards(CHAT)} == {"placed"} and "in place already" in place(h, ids[0], "chat_model"), "every part is in place")
    said = place(h, "", "undo")
    check("taken back" in said and not list(MODELS.glob("*.gguf")) and all(ff.held_file(c).is_file() and c["state"] == "ready" for c in ff.cards(CHAT)), f"undo: all of them: {said}")
    # as downloads of their own: the last one takes them all
    for c in ff.cards(CHAT):
        ff.change(c["id"], state="going")
    check("by itself" in place(h, ids[0], "chat_model") and all((c.get("then") or {}).get("as") == "chat_model" for c in ff.cards(CHAT)), "said for one, it holds for all")
    out = []
    for c in ff.cards(CHAT):
        os.replace(ff.held_file(c), ff._part(c))
        frames = []
        ff.go(c["id"], env, frames.append, threading.Event())
        out.append(frames[-1]["hunt"])
    check("still coming in" in out[0] and "still coming in" in out[1] and "in the chat models" in out[2] and len(list(MODELS.glob("*.gguf"))) == 3, f"with the last: {out}")


# ---------------------------------------------------------------- one engine at a time

class Proc:
    def __init__(self, args, log):
        self.args, self.pid, self.log, self.returncode, self.stdout = args, 4000 + len(log), log, None, None
        log.append(("start", Path(args[0]).name))

    def poll(self):
        return self.returncode

    def wait(self, *_):
        return self.returncode

    def kill(self):
        self.returncode = 1


def case_switching():
    fresh()
    tt.engine("0.11.0"), second()
    put("Old-1.basalt")
    put("Tiny.gguf", gguf(template=TOOLED))
    L, log, procs, asked = fd.LLAMA, [], [], []

    def popen(args, **kw):
        check(all(p.returncode is not None for p in procs), "never two at once")
        procs.append(Proc(args, log))
        return procs[-1]

    def run(args, **kw):
        if args[0] == "taskkill":
            p = next(p for p in procs if str(p.pid) == args[2])
            p.returncode = 1
            log.append(("end", Path(p.args[0]).name))
    with swapped((fd.subprocess, "Popen", popen), (fd.subprocess, "run", run), (fd._JOB, "add", lambda p: None), (fd, "_basalt_loaded", lambda port: True),
                 (fd, "_llama_key_proof", lambda port, key: True), (fd, "_reap_stray_basalt", lambda: None), (fd.COMFY, "unload_card", lambda: None),
                 (L, "_ask", lambda path, s: asked.append(path) or 501)):
        for name in ("basalt/Old-1", "basalt/Tiny", "basalt/Old-1", "basalt/Tiny"):
            L.ensure(name, None, lambda s: None)
            check(L.repo == name and L.running(), f"{name} runs")
        check(log == [("start", "basalt.exe"), ("end", "basalt.exe"), ("start", "llama-server.exe"), ("end", "llama-server.exe")] * 1 + [("start", "basalt.exe"), ("end", "basalt.exe"), ("start", "llama-server.exe")],
              f"the first ends before the second starts: {log}")
        check(L.vision is False and L.spec["kind"] == "llamacpp", "it sees no photos")
        L._leave_card()
        check(not L.alive() and not asked and log[-1] == ("end", "llama-server.exe"), "for a picture it is ended, never asked to sleep")
        L.stop_for_good()
        # one that does not start: no other engine is tried for it
        with swapped((fd, "_basalt_loaded", lambda port: False), (fd.time, "sleep", lambda s: None)):
            real = Proc.poll
            Proc.poll = lambda self: self.returncode or (setattr(self, "returncode", 3) or 3)
            try:
                L.ensure("basalt/Tiny", None, lambda s: None)
                check(False, "it did not start")
            except fd.UserFacing:
                check({Path(p.args[0]).name for p in procs[4:]} == {"llama-server.exe"}, "a GGUF that will not start is not given to Basalt")
            finally:
                Proc.poll = real
        L.stop_for_good()
    check({"basalt.exe", "llama-server.exe"} <= fe.program_names(), "a stray one of either kind is cleared away")


def case_no_tools_is_told():
    fresh()
    tt.engine("0.11.0"), second()
    put("Old-1.basalt")
    put("Plain.gguf", gguf(template="{{ messages }}"))
    put("Able.gguf", gguf(template=TOOLED))
    fd.NO_TOOLS_SAID.clear()
    seen = []

    def ask(model, **more):
        frames = []
        p = {"slot": CHAT, "model": model, "caps": ["agent"], "agent_text": "hi", "instructions": "Be kind.", "personality": "Be kind.", "messages": [{"role": "user", "text": "hi", **more}]}
        with swapped((fd.LLAMA, "ensure", lambda *a, **k: 1), (fd, "_wait_for_the_card", lambda *a: None), (fd, "_chat_agent", lambda p, *a: seen.append("tools")),
                     (fd, "_chat_llama", lambda p, *a: seen.append(p["instructions"]))):
            fd.job_chat(p, frames.append, threading.Event())
        return "".join(f["v"] for f in frames if f.get("t") == "text")
    check("can't use tools" in ask("basalt/Plain") and "Be kind." in seen[0], f"told, and it still talks as it should: {seen}")
    check(ask("basalt/Plain") == "" and len(seen) == 2, "told once in a chat")
    check("can't see photos" in ask("basalt/Able", image="x") and seen.pop() == "tools" and "photos" not in ask("basalt/Old-1", image="x") and seen.pop() == "tools", "a photo it can't see is told")
    check(ask("basalt/Able") == "" and seen[2:] == ["tools"] and ask("basalt/Old-1") == "" and seen[3:] == ["tools"], "the others have their tools")


# ---------------------------------------------------------------- the second engine from the web

def case_get_llama_cpp():
    site, env = fresh()
    tt.engine("0.11.0")
    put("Old-1.basalt", t.pack())
    api = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
    top = "https://github.com/ggml-org/llama.cpp/releases/download/b13368/"
    main, libs = zipped({"llama-server.exe": b"MZ", "ggml-cuda.dll": b"c"}), zipped({"bin/cudart64_135.dll": b"n1", "bin/cublas64_13.dll": b"n2", "nvJitLink_130_0.dll": b"n3", "other.exe": b"x"})
    files = {"llama-b13368-bin-win-cuda-13.5-x64.zip": main, "cudart-llama-bin-win-cuda-13.5-x64.zip": libs, "llama-b13368-bin-win-cuda-12.4-x64.zip": b"no", "llama-b13368-bin-win-cpu-x64.zip": b"no"}
    listed = {"tag_name": "b13368", "prerelease": True, "assets": [{"name": n, "size": len(d), "digest": "sha256:" + t.SHA(d), "browser_download_url": top + n} for n, d in files.items()]}
    # as it is since 12-16: the newest release has one small file, the builds are prereleases
    note = "https://github.com/ggml-org/llama.cpp/releases/download/v1.2.0/nightly-tag.txt"
    stable = {"tag_name": "v1.2.0", "prerelease": False, "assets": [{"name": "nightly-tag.txt", "size": 7, "digest": None, "browser_download_url": note}]}

    def other(n, drop=0):                                # another build, with all its files or not
        return json.loads(json.dumps({**listed, "tag_name": f"b{n}", "assets": listed["assets"][drop:]}).replace("13368", str(n)))
    site.put(api + "/latest", json.dumps(stable).encode())
    site.put(note, b"b13368\n")
    site.put(api + "/tags/b13368", json.dumps(listed).encode())
    site.put(api + "?per_page=30", json.dumps([other(13402, 1), other(13401), stable, other(9999), listed]).encode())
    for n, d in files.items():
        site.put(top + n, d)
    h = chat("get llama.cpp so I can use GGUF models", env=env)
    check("for GGUF models" in use(h, "fetch", action="list") and "llama.cpp" in use(h, "fetch", action="list"), "it is offered")
    said = use(h, "fetch", action="get", item="llama.cpp")
    c = ff.cards(CHAT)[-1]
    check("Fetched" in said and [x for x, _ in site.asked if "/download/b" in x] == [top + n for n in list(files)[:2]] and ff.held_file(c, 1).read_bytes() == libs, f"with NVIDIA's libraries, both by their checksums: {said}")
    check("Waits for my yes" in place(h, c["id"], "tool") and not ft.in_use(), "it is an engine, whatever it is called")
    q = h.question()
    check("To: the chat engines" in q and "the others stay with Basalt" in q, f"always asks: {q}")
    real = ft.behind
    up, runs = [False], []

    class Health(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/health"
            self.send_response(200 if ok else 404)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}' if ok else b"")

        def log_message(self, *a):
            pass

    def behind(argv, *a, look=None, **k):
        if not argv[0].endswith("llama-server.exe"):
            return real(argv, *a, look=look, **k)
        runs.append((argv[1:], k))
        if argv[1:] == ["--version"]:
            return 0, "version: 1.2.0-dev (build 13368, commit a1b2c3d)\nbuilt with Clang 19.1.5 for Windows"
        if not up[0]:
            return 0xC0000135, ""                        # Windows: a library is not found
        with http.server.HTTPServer(("127.0.0.1", int(argv[argv.index("--port") + 1])), Health) as s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
            try:
                look()
            finally:
                s.shutdown()
        return None, ""
    ft.behind = behind
    try:
        said = yes(env)[0]
        check("does not start here" in said and not list(ENGINES.glob("llama*")), f"one that does not serve is not put in place: {said}")
        up[0] = True
        said = place(h, c["id"], "engine")               # (his yes to this program still holds)
    finally:
        ft.behind = real
    check("--host" in runs[-1][0] and "127.0.0.1" in runs[-1][0] and "--model" not in runs[-1][0] and runs[-1][1].get("CUDA_VISIBLE_DEVICES") == "-1", f"tried without a model or the card: {runs[-1]}")
    d = ENGINES / "llamacpp-b13368-windows-x64"
    check("**llama.cpp b13368** is with the chat engines" in said and ".gguf" in said and sorted(p.name for p in (d / "bin").iterdir()) == sorted(["cublas64_13.dll", "cudart64_135.dll", "nvJitLink_130_0.dll", "ggml-cuda.dll", "llama-server.exe"]), f"in place: {said}")
    check(json.loads((d / "engine.json").read_text(encoding="utf-8"))["packs"] == [".gguf"] and env.engine_now().name.startswith("basalt") and env.engine_now(".gguf") == d, "Basalt stays the engine of its own models")
    check("only chat engine" in why(lambda: ft.engine_back(next(ENGINES.glob("basalt*")), env)), "Basalt can't go because another is there")
    # a cut in the second file: on from there
    ff.forget(None)
    site.at[top + list(files)[1]]["cuts"] = [40]
    said = use(chat("again", env=env), "fetch", action="get", item="llama.cpp")
    c = ff.cards(CHAT)[-1]
    check("Fetched" in said and ff.held_file(c, 1).read_bytes() == libs and ff.held_file(c).read_bytes() == main, f"cut and resumed: {said}")
    # one of the two is not listed
    ff.forget(None)
    s = ft.tool_starters.STARTERS["llama.cpp"]
    site.put(note, b"soon")
    check(ft.find("llama.cpp", env)["name"].startswith("llama-b13401-") and ft.find("llama.cpp", env)["sha"] == t.SHA(main), "no build named: the newest with both files, by its number")
    site.put(note, b"b13368")
    site.put(api + "/tags/b13368", json.dumps(other(13368, 1)).encode())
    check(ft.find("llama.cpp", env)["name"].startswith("llama-b13401-"), "the named one lacks a file: the same")
    site.put(api + "/latest", json.dumps({**stable, "assets": []}).encode())
    check(ft.find("llama.cpp", env)["name"].startswith("llama-b13401-"), "the small file is missing: the same")
    site.put(api + "/latest", json.dumps(listed).encode())
    check(ft.find("llama.cpp", env)["name"].startswith("llama-b13368-") and s["version"] == "", "the builds in the newest release itself, as before: taken there")
    says = next(k for k in fe.ENGINES if k["name"] == "llamacpp")["version"]
    for words, want in (("version: 1.2.0 (build 13368, commit a1b2c3d)", "13368"), ("ggml: x\nversion: 1.2.0-dev (build 13370, commit a)\nbuilt", "13370"), ("version: 7531 (a1b2c3d)\nbuilt with Clang 19.1.5", "7531"), ("version: b7531", "7531"), ("version: 1.2.0", "")):
        m = re.search(says, words, re.M)
        check((m[m.lastindex] if m else "") == want, f"the build in {words!r}")
    site.put(api + "/latest", json.dumps(stable).encode())
    site.put(api + "?per_page=30", json.dumps([other(13402, 1), stable]).encode())
    check("doesn't look as expected" in use(chat("again", env=env), "fetch", action="get", item="llama.cpp"), "without its libraries it is of no use")


# ---------------------------------------------------------------- the converter

CONVERT = '''
import argparse, os, sys
a = argparse.ArgumentParser(prog="convert.py")
@ARGS@
a.add_argument("--kind", default="auto", choices=["auto", "x"])
a = a.parse_args()
if os.environ.get("CUDA_VISIBLE_DEVICES") != "-1": sys.exit("the card is not hidden")
e = os.environ
if any(not e[k].startswith(e["TEMP"]) for k in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TORCH_HOME", "HF_HOME", "XDG_CACHE_HOME")) or not os.path.isdir(e["APPDATA"]):
    sys.exit("its home is not in the room of this job")
src = a.source
files = sorted(os.listdir(src)) if os.path.isdir(src) else [os.path.basename(src)]
for f in ([os.path.join(src, f) for f in files] if os.path.isdir(src) else [src]):
    try:
        open(f, "ab").write(b"!")
        sys.exit("the fetched file could be changed")
    except OSError: pass
if "bad" in " ".join(files): sys.exit("no")
open(a.out, "wb").write(bytes.fromhex("@PACK@"))
print("done", files)
'''
WAYS = ('a.add_argument("source"); a.add_argument("out")', 'a.add_argument("source"); a.add_argument("-o", "--output", dest="out", required=True)',
        'a.add_argument("--input", dest="source", required=True); a.add_argument("--out", required=True, metavar="FILE")')


def with_converter(d, way=0):
    f = d / fe.SCRIPT
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(CONVERT.replace("@ARGS@", WAYS[way]).replace("@PACK@", t.pack().hex()), encoding="utf-8")
    shutil.copyfile(sys.executable, d / ".venv" / "Scripts" / "python.exe")
    shutil.copyfile(Path(sys.prefix) / "pyvenv.cfg", d / ".venv" / "pyvenv.cfg")


def raw(site, repo, kind="gemma4_text", drop=()):
    top = f"https://huggingface.co/lab/{repo}/resolve/main/"
    files = {"model-00001-of-00002.safetensors": t.weights("model.layers.0.w"), "model-00002-of-00002.safetensors": t.weights("model.layers.1.w"),
             "config.json": json.dumps({"model_type": kind}).encode(), "tokenizer.json": b"{}", "code.py": b"evil"}
    site.put(f"https://huggingface.co/api/models/lab/{repo}/tree/main", json.dumps([{"type": "file", "path": n, "size": len(d)} for n, d in files.items()]).encode())
    for n, d in files.items():
        site.put(top + n, d)
    return {n: top + n for n in files if n not in drop}


def fetched(h, links):
    for x in links.values():
        use(h, "fetch", action="get", link=x)
    return next(c["id"] for c in ff.cards(CHAT) if c["name"].endswith(".safetensors"))


def case_no_converter():
    site, env = fresh()
    d = tt.engine("0.11.0")
    put("Old-1.basalt", t.pack())
    links = raw(site, "Gem")
    h = chat("get " + " ".join(links.values()), env=env)
    i = fetched(h, links)
    said = place(h, i, "chat_model")
    check("does not have its converter" in said and d.name in said and "GGUF version" in said and len(list(MODELS.iterdir())) == 1, f"told, with the other way: {said}")
    second()
    link = "https://m.example/gem.gguf"
    j = t.got_in2(h, site, link, gguf("gemma4"))
    check("second chat engine" in place(h, j, "chat_model"), "a GGUF of a family it knows runs on the second engine then")


def case_converted():
    for way in range(3):
        site, env = fresh()
        d = tt.engine("0.11.0")
        put("Old-1.basalt", t.pack())
        with_converter(d, way)
        links = raw(site, "Gem")
        h = chat("get " + " ".join(links.values()) + " and use it", env=env)
        i = fetched(h, links)
        jobs = []
        env.start = lambda card: jobs.append(card["id"]) or True
        said = place(h, i, "chat_model", use=True)
        check("being converted" in said and jobs == [i] and not list(MODELS.glob("Gem*")), f"a side job: {said}")
        frames, held, real = [], {}, ff.let_go
        ff.let_go = lambda ident, *a: (held.update({ident: ff.held_file(ff.load(ident)).read_bytes()}), real(ident, *a))[1]
        try:
            ff.go(i, env, frames.append, threading.Event())
        finally:
            ff.let_go = real
        works = [f["work"] if "work" in f else f["v"] for f in frames if "work" in f or f.get("t") == "work"]
        check([s["title"] for s in works[0]["steps"]] == ["Convert", "Check", "Put in Place"] and works[0]["steps"][0]["state"] == "now", f"its card: {works[0]}")
        check("**Converted:** `Gem.basalt` is converted" in frames[-1]["hunt"] and "uses it from the next message" in frames[-1]["hunt"] and [s["state"] for s in works[-1]["steps"]] == ["done"] * 3, f"way {way}: {frames[-1]}")
        check((MODELS / "Gem.basalt").read_bytes() == t.pack() and not ft.wall.left_open(MODELS), "whole, and closed to programs behind the wall")
        check(len(held) == len(links) - 1 and all(x[-1:] != b"!" for x in held.values()), "what was fetched is untouched until it is in place")
        check([c["name"] for c in ff.cards(CHAT) if ff.held_file(c).exists()] == ["code.py"], "and gone then, all but what the converter did not take")
    check("taken back" in place(h, "", "undo") and not (MODELS / "Gem.basalt").exists() and [c["name"] for c in ff.cards(CHAT)] == ["code.py"], "undo: the new file goes, and its parts can be fetched again")
    # a GGUF of a family it knows
    j = t.got_in2(h, site, "https://m.example/mini.gguf", gguf("qwen35moe"))
    check("being converted" in place(h, j, "chat_model"), "a GGUF it knows goes the same way")
    ff.go(j, env, frames.append, threading.Event())
    check((MODELS / "mini.basalt").is_file(), f"and is a .basalt then: {frames[-1]}")
    # it gives up
    k = t.got_in2(h, site, "https://m.example/bad.gguf", gguf("qwen35"))
    place(h, k, "chat_model")
    ff.go(k, env, frames.append, threading.Event())
    check("**Not converted:**" in frames[-1]["hunt"] and "gave up" in frames[-1]["hunt"] and frames[-1]["work"]["state"] == "failed" and ff.load(k)["state"] == "ready", f"told, and what was fetched stays: {frames[-1]}")
    second()
    env.model_room = staticmethod(lambda: 0)
    place(h, k, "chat_model")
    ff.go(k, env, frames.append, threading.Event())
    check("was not converted" in frames[-1]["hunt"] and "second chat engine" in frames[-1]["hunt"] and (MODELS / "bad.gguf").is_file(), f"with the second engine here it runs there: {frames[-1]}")
    # stopped
    stop = threading.Event()
    stop.set()
    m = t.got_in2(h, site, "https://m.example/stop.gguf", gguf("qwen35"))
    place(h, m, "chat_model")
    ff.go(m, env, frames.append, stop)
    check(ff.load(m)["state"] == "ready" and not (MODELS / "stop.basalt").exists(), "stopped: nothing is put in place")


def case_raw_weights_that_lack_something():
    site, env = fresh()
    with_converter(tt.engine("0.11.0"))
    for drop, kind, word in ((("config.json",), "gemma4", "config.json"), (("model-00002-of-00002.safetensors",), "gemma4", "00002-of-00002.safetensors is missing"),
                             (("tokenizer.json",), "gemma4", "tokenizer"), ((), "llama", "does not know that kind")):
        ff.forget(None)
        links = raw(site, "Gem", kind, drop)
        h = chat("get " + " ".join(links.values()), env=env)
        said = place(h, fetched(h, links), "chat_model")
        check(word in said and not list(MODELS.iterdir()), f"without {drop} as {kind}: {said}")
    check(fe.family("gemma4_text") == "gemma4" and fe.family("qwen4exp") == "qwen4" and fe.family("DeepSeek_41") == "deepseek41" and fe.family("llama") == "" and fe.family(None) == "", "families")
    check("another way" in why(lambda: fe._how("usage: convert.py [-h] a b c", Path("s"), Path("o"))) and "does not say" in why(lambda: fe._how("hello", Path("s"), Path("o"))), "a converter used otherwise is not guessed at")

    import fixer_update as fu
    check("fixer_engines.py" in fu.PROTECTED and "engines_test.py" in fu.PINNED, "a deep file, with its suite")


def got_in2(h, site, link, data):
    site.put(link, data)
    h.links.add(link, "him")
    use(h, "fetch", action="get", link=link)
    return next(c["id"] for c in ff.cards(CHAT) if c["url"] == link)


t.got_in2 = got_in2


def main() -> int:
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            try:
                case()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(False, f"{name} ended early: {type(e).__name__}: {e}")
    shutil.rmtree(t.HIS, ignore_errors=True)
    print(f"{t.checks} checks, {t.failed} failed")
    return 1 if t.failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
