"""The kinds of chat engine, and what each needs (12-26). fixer_desktop.py starts, checks and ends them; this file says how.

  basalt/engine/<version>/engine.json     how that engine is started: the command, its flags by setting, where it says that the model is
                                          in, and the files it runs. Written by Fixer (`write_all`); one that was changed by hand is
                                          left alone, one that can't be used is passed over for what is built in here (`KINDS`).
  basalt/engine/<version>/bin/<program>   every engine has its program there
  basalt/model/                           the chat models: *.basalt, and *.gguf (listed only when an engine for them is here)

One chat model is in memory at a time, whichever engine runs it. An engine is picked by the model's file (`runs`), so the second one is
never a stand-in for Basalt. An engine that talks another way than these two (the OpenAI shape, /health, a key file) needs code.

Also here: reading a GGUF file (`facts`, `gguf_fits`), what a model run by the second engine lacks (`lacks`), and turning weights into
Basalt's own format with Basalt's converter (`converter`, `convert`). Standard library and fixer_wall only."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import struct
from pathlib import Path

import fixer_wall as wall

log = logging.getLogger("fixer")
FILE = "engine.json"

# "flags": in this order; a row is given when every value it names is set (and `when`, for one that names none), and the engine is
# at least version `from`. The values: context, running, vision, kv, spec, stall_s, conversation_cache_mib, elastic, ram_reserve_mib,
# vram_reserve_mib, layers (fixer_desktop._start_values).
KINDS = {
    "basalt": {
        "kind": "basalt", "name": "Basalt", "program": "bin/basalt.exe", "packs": [".basalt"],
        "command": ["{program}", "serve", "--model", "{model}", "--alias", "fixer", "--host", "127.0.0.1", "--port", "{port}",
                    "--api-key-file", "{key_file}", "--health-loading", "503"],
        "flags": [
            {"args": ["--max-context", "{context}"]},
            {"args": ["--max-running", "{running}"]},
            {"args": ["--totals-file", "none"]},
            {"when": "vision", "args": ["--vision", "dynamic"]},
            {"when": "vision", "from": [0, 11], "args": ["--vision-cache-mib", "0"]},     # a photo's encoded copy goes with the answer, not when the engine stops
            {"args": ["--kv", "{kv}"]},
            {"args": ["--spec", "{spec}"]},
            {"args": ["--stall-seconds", "{stall_s}"]},
            {"args": ["--conversation-cache-mib", "{conversation_cache_mib}"]},           # parks more than one displaced conversation in RAM, so going back to a long chat is not a full read again
            {"when": "elastic", "args": ["--vram-elastic"]},
            {"args": ["--conversation-cache-disk-mib", "0"]},                             # no conversation on disk, whatever the pack says
            {"args": ["--ram-reserve-mib", "{ram_reserve_mib}"]},
            {"args": ["--vram-reserve-mib", "{vram_reserve_mib}"]}],
        "health": {"path": "/health", "ready": {"loaded": True}}, "says": {}, "env_without": [], "can": ["sleep", "vision", "elastic"]},
    # llama.cpp's own server. Flags as its documentation gives them; checked live on the first real start. How many layers go on the card
    # is its own choice from what is free, unless a settings file beside the model says "layers".
    "llamacpp": {
        "kind": "llamacpp", "name": "llama.cpp", "program": "bin/llama-server.exe", "packs": [".gguf"],
        "command": ["{program}", "--model", "{model}", "--alias", "fixer", "--host", "127.0.0.1", "--port", "{port}",
                    "--api-key-file", "{key_file}", "--offline", "--jinja"],
        "flags": [
            {"args": ["--ctx-size", "{context}"]},
            {"args": ["--parallel", "{running}"]},
            {"args": ["--n-gpu-layers", "{layers}"]},
            {"args": ["--cache-ram", "{conversation_cache_mib}"]}],
        "health": {"path": "/health", "ready": {"status": "ok"}},
        "says": {"repetition_penalty": "repeat_penalty", "penalty_last_n": "repeat_last_n"},      # its names for settings we send
        "env_without": ["LLAMA_"], "can": []},                                                    # (a stray one of these would change its flags)
}
# For fixer_tools.engine_in: how a fetched archive is known and tried. `version`: where its answer says it (llama.cpp's also names its
# compiler and, since 1.2.0, a version of three numbers before its build). `folder`: its place among the engines. `lies`: the maker's
# archive has the program at its top, not in bin. `beside`: what must be with it, by name; `serves`: instead of names, what it is started
# with, without a model, to see that it is complete: it is, when it answers its health path (so no library's name is assumed).
ENGINES = (
    {"name": "basalt", "said": "Basalt {0}", "program": "bin/basalt.exe", "ask": "--version", "version": "", "folder": "basalt-v{0}-windows-x64",
     "beside": ("bin/cublas64_13.dll", "bin/cublasLt64_13.dll"), "lies": False},
    {"name": "llamacpp", "said": "llama.cpp b{0}", "program": "bin/llama-server.exe", "ask": "--version", "version": r"\(build\s+b?(\d+)\b|version:\s*b?(\d+)\s*(?:\(|$)",
     "folder": "llamacpp-b{0}-windows-x64", "beside": (), "lies": True, "serves": ("--host", "127.0.0.1", "--port", "{port}", "--offline")},
)
VALUES = {"context", "running", "vision", "kv", "spec", "stall_s", "conversation_cache_mib", "elastic", "ram_reserve_mib", "vram_reserve_mib", "layers"}
FIXED = {"program", "model", "port", "key_file"}
_HELD: dict[str, tuple] = {}                             # engine.json -> (what it was, its content)
_WARNED: set[str] = set()


# ---------------------------------------------------------------- engine.json

def _named(args) -> set[str]:
    return {n for a in args for n in re.findall(r"\{(\w+)\}", a)}


def _problem(s, folder: Path) -> str:
    """Why this engine.json can't be used, "" = it can."""
    words = lambda x: isinstance(x, list) and all(isinstance(a, str) for a in x)  # noqa: E731
    if not isinstance(s, dict) or not all(isinstance(s.get(k), str) and s[k] for k in ("kind", "name", "program")):
        return "kind, name or program is missing"
    if not re.fullmatch(r"bin/[\w.-]+\.exe", s["program"]) or not (folder / s["program"]).is_file():
        return "its program is not in bin"
    if not words(s.get("packs")) or not s["packs"] or not all(re.fullmatch(r"\.[a-z0-9]+", p) for p in s["packs"]):
        return "packs is not a list of file types"
    c = s.get("command")
    if not words(c) or c[:1] != ["{program}"] or not FIXED <= _named(c) or not _named(c) <= FIXED | VALUES:
        return "command does not name the program, model, port and key_file"
    if "127.0.0.1" not in c:
        return "command does not keep the engine to this PC"
    if not isinstance(s.get("flags"), list):
        return "flags is not a list"
    for r in s["flags"]:
        if not isinstance(r, dict) or not words(r.get("args")) or not _named(r["args"]) <= VALUES or r.get("when", "context") not in VALUES:
            return "a row of flags can't be read"
        if "from" in r and not (isinstance(r["from"], list) and len(r["from"]) == 2 and all(type(x) is int for x in r["from"])):
            return "a row of flags can't be read"
        if any(re.match(r"--(?:host|port|api-key)", a) for a in r["args"]):
            return "a flag would change where the engine listens or its key"
    h = s.get("health")
    if not isinstance(h, dict) or not isinstance(h.get("path"), str) or not h["path"].startswith("/") or not isinstance(h.get("ready"), dict) or not h["ready"]:
        return "health has no path or no ready"
    if not isinstance(s.get("says"), dict) or not words([*s["says"], *s["says"].values()]) or not words(s.get("env_without")) or not words(s.get("can")):
        return "says, env_without or can can't be read"
    return ""


def _built_in(folder: Path) -> dict | None:
    return next((copy.deepcopy(k) for k in KINDS.values() if (folder / k["program"]).is_file()), None)


def spec(folder: Path) -> dict | None:
    """How the engine in this folder is started; None: there is no engine in it."""
    f = folder / FILE
    try:
        st = f.stat()
        mark = (st.st_mtime_ns, st.st_size, (folder / "bin").stat().st_mtime_ns)
    except OSError:                                      # not written yet, or no engine
        return _built_in(folder)
    held = _HELD.get(str(f))
    if held and held[0] == mark:
        return held[1]
    try:
        said = json.loads(f.read_text(encoding="utf-8-sig")) if st.st_size < 200_000 else None
        why = _problem(said, folder)
    except (OSError, ValueError):
        said, why = None, "it can't be read"
    if why:
        said = _built_in(folder)
        if str(f) not in _WARNED:
            _WARNED.add(str(f))
            log.warning("engine.json of %s is not used (%s); the one built in is", folder.name, why)
    _HELD[str(f)] = (mark, said)
    return said


def of(exe: Path | None, pack: Path | None = None) -> dict:
    """The same by the engine's program; for one that is not there, what its kind (by the model's file) would be."""
    got = spec(exe.parent.parent) if exe is not None else None
    if got:
        return got
    end = pack.suffix.lower() if pack else ".basalt"
    return next((k for k in KINDS.values() if end in k["packs"]), KINDS["basalt"])


def programs(home: Path) -> list[tuple[Path, dict]]:
    """Every engine that is there: (its program, how it is started)."""
    got = [(d, spec(d)) for d in sorted(home.glob("*")) if (d / "bin").is_dir()] if home.is_dir() else []
    return [(d / s["program"], s) for d, s in got if s]


def program_names() -> set[str]:
    """What engines are called among the running programs, small letters."""
    return {k["program"].rsplit("/", 1)[-1].lower() for k in KINDS.values()} | \
        {s["program"].rsplit("/", 1)[-1].lower() for _, s in list(_HELD.values()) if s}


def _print(s: dict) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in s.items() if k != "made"}, sort_keys=True).encode()).hexdigest()[:16]


def write(folder: Path) -> bool:
    """Its engine.json, where there is none, or an older one that is still as Fixer wrote it ("made" is its own print)."""
    want = _built_in(folder)
    if not want:
        return False
    f = folder / FILE
    if f.exists():
        try:
            have = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return False                                 # his, and broken: said once in the log, and passed over
        if not isinstance(have, dict) or have.get("made") != _print(have) or have["made"] == _print(want):
            return False
    new = f.with_name(FILE + ".new")
    new.write_text(json.dumps({**want, "made": _print(want)}, indent=1), encoding="utf-8")
    os.replace(new, f)
    return True


def write_all(home: Path) -> int:
    """At the start of the server, for the engines that are there."""
    n = 0
    for d in home.glob("*") if home.is_dir() else []:
        try:
            n += write(d)
        except OSError as e:
            log.warning("engine.json of %s could not be written (%s)", d.name, type(e).__name__)
    return n


def command(s: dict, exe: Path, pack: Path, port: int, key_file: Path, values: dict, version: tuple[int, int] | None) -> list[str]:
    """The command line. A value that is None or False is one the settings don't give."""
    fill = {"program": str(exe), "model": str(pack), "port": str(port), "key_file": str(key_file),
            **{k: str(v) for k, v in values.items() if v is not None and v is not False}}
    put = lambda a: re.sub(r"\{(\w+)\}", lambda m: fill[m[1]], a)  # noqa: E731
    out = [put(a) for a in s["command"]]
    for r in s["flags"]:
        if r.get("when", "program") in fill and _named(r["args"]) <= set(fill) and ("from" not in r or (version and version >= tuple(r["from"]))):
            out += [put(a) for a in r["args"]]
    return out


def is_ready(s: dict, status: int, body: bytes) -> bool:
    """The model is in, by what the engine answers to its health path."""
    try:
        got = json.loads(body or b"{}")
        return status == 200 and isinstance(got, dict) and all(got.get(k) == v and type(got.get(k)) is type(v) for k, v in s["health"]["ready"].items())
    except ValueError:
        return False


# ---------------------------------------------------------------- GGUF files

_SPLIT = re.compile(r"(.+)-(\d{5})-of-(\d{5})(\.gguf)$", re.I)
_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_KINDS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
# weights' formats: (how many numbers a block holds, its bytes). One that is not here is not measured
_BLOCKS = {0: (1, 4), 1: (1, 2), 2: (32, 18), 3: (32, 20), 6: (32, 22), 7: (32, 24), 8: (32, 34), 9: (32, 36), 10: (256, 84), 11: (256, 110),
           12: (256, 144), 13: (256, 176), 14: (256, 210), 15: (256, 292), 16: (256, 66), 17: (256, 74), 18: (256, 98), 19: (256, 50), 20: (32, 18),
           21: (256, 110), 22: (256, 82), 23: (256, 84), 24: (1, 1), 25: (1, 2), 26: (1, 4), 27: (1, 8), 28: (1, 8), 29: (256, 56), 30: (1, 2),
           34: (256, 54), 35: (256, 66), 39: (32, 17)}
_FACTS: dict[tuple, dict] = {}


class Bad(ValueError):
    """What is wrong with the file, in plain words."""


def split(name: str) -> tuple[str, int, int] | None:
    """("name", part, parts) of a file that is one of several."""
    m = _SPLIT.fullmatch(name)
    return (m[1], int(m[2]), int(m[3])) if m else None


def parts(pack: Path) -> list[Path]:
    """All the files of this model, there or not; one for most."""
    s = split(pack.name)
    return [pack.with_name(f"{s[0]}-{i:05d}-of-{s[2]:05d}{pack.suffix}") for i in range(1, min(s[2], 999) + 1)] if s else [pack]


def size(pack: Path) -> int:
    return sum(p.stat().st_size for p in parts(pack))


def listed(folder: Path) -> list[Path]:
    """The GGUF models in this folder: the first file of each whose parts are all there. Not the photo part of a model."""
    return [f for f in sorted(folder.glob("*.gguf")) if "mmproj" not in f.name.lower() and (not (s := split(f.name)) or s[1] == 1 and all(p.is_file() for p in parts(f)))]


def name_of(pack: Path) -> str:
    s = split(pack.name)
    return s[0] if s else pack.stem


def _header(p: Path) -> tuple[dict, list[tuple[int, list[int], int]], int]:
    """(its facts, its tensors as (format, shape, place), where their data begins)."""
    whole = p.stat().st_size
    with open(p, "rb", buffering=2 ** 20) as f:
        def read(n: int) -> bytes:
            if n < 0 or n > whole:
                raise Bad("the model file's header can't be read")
            b = f.read(n)
            if len(b) < n:
                raise Bad("the model file is cut off")
            return b

        def one(fmt: str, n: int):
            return struct.unpack(fmt, read(n))[0]

        def text() -> bytes:
            return read(one("<Q", 8))

        def value(kind: int, keep: bool, deep: int = 0):
            if kind == 8:
                b = text()
                return b.decode("utf-8", "replace") if keep else None
            if kind == 9:
                inner, n = one("<I", 4), one("<Q", 8)
                if n > whole or deep > 2:
                    raise Bad("the model file's header can't be read")
                if inner in _SIZES:
                    if f.tell() + n * _SIZES[inner] > whole:
                        raise Bad("the model file is cut off")
                    f.seek(n * _SIZES[inner], 1)
                else:
                    for _ in range(n):
                        value(inner, False, deep + 1)
                return None
            if kind not in _SIZES:
                raise Bad("the model file's header can't be read")
            return one(_KINDS[kind], _SIZES[kind])

        if read(4) != b"GGUF":
            raise Bad("that is not a GGUF file")
        version, tensors, keys = one("<I", 4), one("<Q", 8), one("<Q", 8)
        if version not in (2, 3):
            raise Bad(f"that GGUF file has a format of its own (version {version}), which can't be read here")
        if not 0 <= tensors <= 1_000_000 or keys > 100_000:
            raise Bad("the model file's header can't be read")
        said = {}
        for _ in range(keys):
            k = text().decode("utf-8", "replace")
            kind = one("<I", 4)
            keep = not k.startswith("tokenizer.") or k == "tokenizer.chat_template"
            v = value(kind, keep)
            if keep and v is not None:
                said[k] = v
        rows = []
        for _ in range(tensors):
            text()
            n = one("<I", 4)
            if n > 8:
                raise Bad("the model file's header can't be read")
            shape = [one("<Q", 8) for _ in range(n)]
            rows.append((one("<I", 4), shape, one("<Q", 8)))
        align = said.get("general.alignment", 32)
        align = align if type(align) is int and 0 < align <= 2 ** 20 else 32
        return said, rows, (f.tell() + align - 1) // align * align


def facts(pack: Path) -> dict:
    """What the file says of itself (its header's plain values and its chat template); {} when it can't be read. Kept in memory."""
    try:
        st = pack.stat()
        key = (str(pack), st.st_size, st.st_mtime_ns)
        if key not in _FACTS:
            try:
                _FACTS[key] = _header(pack)[0]
            except (Bad, struct.error, MemoryError):
                _FACTS[key] = {}
            while len(_FACTS) > 50:
                _FACTS.pop(next(iter(_FACTS)))
        return _FACTS[key]
    except OSError:
        return {}


def gguf_fits(files: list[Path], names: list[str] | None = None) -> dict:
    """Raises Bad unless these are the whole of one chat model: the mark, a header that can be read, all its weights inside its files, all
    parts there. Returns the first file's facts. `names`: what the files are called, when they lie under other names."""
    names = names or [p.name for p in files]
    first = {}
    for i, p in enumerate(files):
        said, rows, start = _header(p)
        whole = p.stat().st_size
        for kind, shape, at in rows:
            n = 1
            for x in shape:
                n *= x
            per, bytes_ = _BLOCKS.get(kind, (1, 0))
            if start + at + (n + per - 1) // per * bytes_ > whole:
                raise Bad("the model file is cut off")
        count = said.get("split.count", 0)
        if i == 0:
            first = said
            if not rows and not count:
                raise Bad("there are no weights in that file")
            if type(count) is int and count > 1 and count != len(files):
                got = split(names[0])
                raise Bad(f"that model is in {count} files, named ...-00001-of-{count:05d}.gguf and on, and " +
                          (f"{count - len(files)} of them {'is' if count - len(files) == 1 else 'are'} missing" if got else "this one has lost its place among them in its name"))
        elif said.get("split.no") != i or count != len(files):
            raise Bad(f"`{names[i]}` is not part {i + 1} of that model")
    arch = str(first.get("general.architecture") or "")
    if not arch:
        raise Bad("the file does not say what kind of model it is")
    if arch in ("clip", "mmproj") or first.get("general.type") in ("mmproj", "adapter", "imatrix"):
        raise Bad("that is the photo part of a model or an add-on for one, not a chat model")
    return first


def context_most(said: dict) -> int:
    """How long a conversation the model was made for, 0 = it does not say."""
    n = said.get(f"{said.get('general.architecture')}.context_length")
    return n if type(n) is int and n > 0 else 0


def abilities(said: dict) -> dict:
    """What its chat template can do: {"tools", "efforts"}. A template that says nothing of a thing can't do it."""
    t = str(said.get("tokenizer.chat_template") or "")
    efforts = ["low", "medium", "high"] if "reasoning_effort" in t else ["off", "on"] if "enable_thinking" in t else ["on"] if "</think>" in t else ["off"]
    return {"tools": bool(re.search(r"\btools\b", t)), "efforts": efforts}


_SENT = {"temp": "temperature", "top_k": "top_k", "top_p": "top_p", "min_p": "min_p", "penalty_repeat": "repetition_penalty", "penalty_last_n": "penalty_last_n"}


def sampling(said: dict) -> dict:
    """The settings its maker put in the file."""
    got = {ours: said.get("general.sampling." + theirs) for theirs, ours in _SENT.items()}
    return {k: round(v, 4) for k, v in got.items() if type(v) in (int, float) and v == v}


def maker(said: dict) -> str:
    who = str(said.get("general.organization") or "")
    return who if re.fullmatch(r"[\w .&'()-]{1,40}", who) else "others"


def lacks(said: dict) -> str:
    """What a model on the second engine can't do in Fixer, in words for him."""
    can = abilities(said)
    no = [*([] if can["tools"] else ["use tools (no web, files or projects)"]), "see photos",
          *([] if can["efforts"] != ["off"] else ["think before it answers"])]
    out = "It can't " + (", ".join(no[:-1]) + " or " + no[-1] if len(no) > 1 else no[0]) + " here."
    if 0 < (most := context_most(said)) < 16384:
        out += f" A chat with it holds only {most} tokens."
    return out + " It leaves the graphics card while a picture is made and loads again after it."


# ---------------------------------------------------------------- Basalt's converter

# Seen in the engine's source tree (12-25): tools/convert/convert.py, from GGUF or a Hugging Face folder, for these families.
# Whether a release holds it, and how it is called, is looked at when it is needed: nothing is assumed (`_how`).
SCRIPT = "tools/convert/convert.py"
FAMILIES = ("qwen35", "qwen4", "mistral5", "museglimmer", "gemma4", "ernie55", "inkling2", "deepseek41", "hy4flash")


def family(kind: str) -> str:
    """The converter's family for what a file calls its kind ("gemma4_text", "qwen4exp"), "" = none it knows."""
    kind = re.sub(r"[^a-z0-9]", "", str(kind or "").lower())
    return next((f for f in FAMILIES if kind.startswith(f)), "")


def converter(folder: Path | None) -> Path | None:
    """The converter of this Basalt engine, when it has one and the Python to run it."""
    if folder is None or not (folder / SCRIPT).is_file() or not (folder / ".venv" / "Scripts" / "python.exe").is_file():
        return None
    return folder / SCRIPT


def _how(words: str, source: Path, out: Path) -> list[str]:
    """Its arguments, by its own help text: named ones where it has them, else the two in order. Bad when neither fits."""
    first = lambda names: next((n for n in names if re.search(rf"(?<![\w-]){n}(?![\w-])", words)), "")  # noqa: E731
    if "usage" not in words.lower():
        raise Bad("the engine's converter does not say how it is used")
    into, src = first(("--output", "--out", "--outfile", "-o")), first(("--input", "--source", "--src", "--model"))
    use = re.search(r"usage:(.*?)(?:\n\s*\n|\Z)", words, re.S | re.I)[1]
    plain = [x for x in re.findall(r"[^\s\[\]]+", re.sub(r"\[[^\[\]]*\]|-{1,2}[\w-]+[ =]+[A-Z_{][\w,}-]*", " ", use)) if not x.startswith("-")][1:]
    if into and src and not plain:
        return [src, str(source), into, str(out)]
    if into and len(plain) == 1:
        return [str(source), into, str(out)]
    if not into and len(plain) == 2:
        return [str(source), str(out)]
    raise Bad("the engine's converter is used in another way than is known here")


def _ended(code: int | None, words: str) -> str:
    """How a converter that made nothing ended. Only "gave up" is about the file: it said an error of its own. It can also have been ended,
    or have run out of what this PC has (fixer_place.PASSES)."""
    if code is None:
        return "the engine's converter did not end in six hours"
    last = words[-3000:].lower() if len(words.encode("utf-8", "replace")) < 65000 else ""      # (the end of more than that is not here)
    if any(x in last for x in ("memoryerror", "out of memory", "enough memory", "insufficient memory", "unable to allocate", "cannot allocate", "bad_alloc", "bad allocation",
                               "paging file", "system resources", "no space left", "enough space", "errno 28", "errno 12]", "winerror 1455", "winerror 112]")):
        return "the engine's converter ran out of memory or disk room"
    if not 0 <= code < 2 ** 31 or any(x in last for x in ("oserror", "permissionerror", "keyboardinterrupt")):
        return "the engine's converter was cut off"
    return "the engine's converter gave up" + ("" if any(x in last for x in ("error", "exception", "support", "unknown", "invalid", "missing")) else " without a reason")


def convert(script: Path, source: Path, out: Path, room: Path, run, look=None) -> None:
    """`source` (a GGUF file or a folder of raw weights) into `out`. `run` is fixer_tools.behind: behind the wall, able to write only in
    `room`. The graphics card is hidden from it, so it never takes it from a chat."""
    folder = script.parent.parent.parent
    argv = [str(folder / ".venv" / "Scripts" / "python.exe"), "-B", str(script)]
    env = {**wall.inside(room / "home", room / "cache", temp=room), "CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1", "PYTHONPATH": str(folder), "PYTHONUTF8": "1"}
    for k in ("APPDATA", "LOCALAPPDATA"):                # 12-26: its user's folders and caches go with the room
        Path(env[k]).mkdir(parents=True, exist_ok=True)
    code, words = run([*argv, "--help"], room, grant=room, seconds=120, look=look, **env)
    if code != 0:
        raise Bad("the engine's converter does not start here")
    if look:
        look()
    code, words = run([*argv, *_how(words, source, out)], room, grant=room, seconds=6 * 3600, look=look, **env)
    if code != 0 or not out.is_file():
        log.warning("the converter ended with %s. Its last words: %s", code, " | ".join(x.strip() for x in words.splitlines()[-6:] if x.strip())[:900])
        raise Bad(_ended(code, words))
    if look:                                             # (one that ended at once was never asked about)
        look()
