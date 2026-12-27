"""Putting a file where it belongs (12-25: one place for every kind, not a tool per kind).

`TABLE` has one row per kind: what is checked before, where it goes, how it is taken back. A new kind is a new row. Tools and chat
engines are unpacked and tried by fixer_tools.py. A chat model is a .basalt file, a GGUF file (all its parts; the second engine runs it) or
weights that Basalt's own converter makes into a .basalt file, as a side job. The file goes by one rename on the same disk, so a half-copied model is never listed.

What asks him first (fixer_hands puts the question together, fixer_yes keeps his answer):
  - anything but the chat's own project, when this chat read outside things and the file is not from his own link: once a job
    (Ask After Web);
  - a folder of his that his words did not name; an existing file, always; a fetched script, shortcut or stranger's program, always;
  - a tool or an engine: it runs when it is put in place, so always, but for a known tool from its maker's address;
  - using a new model, when his words did not say so. Installing one never changes which model answers.
The folders of his are reached only through fixer_courier.py, a program of its own.

`env` is the server's half (fixer_desktop._HandsEnv). Standard library only."""
from __future__ import annotations

import filecmp
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import fixer_ask
import fixer_courier
import fixer_engines as fe
import fixer_fetch as ff
import fixer_secure as sec
import fixer_self as fs
import fixer_tools as ft
import fixer_update as fu
import fixer_wall as wall
import fixer_work
import fixer_yes

NAMES, DOES = ("place", "models"), ("place",)
Trouble = ff.Trouble
UNDO_DAYS, HEADER_MAX = 30, 64 * 2 ** 20
SCRIPTS = frozenset(".lnk .url .scr .bat .cmd .ps1 .psm1 .vbs .vbe .js .jse .wsf .wsh .hta .msc .reg .pif .com .cpl .scf .jar .py .pyw .inf "
                    ".chm .library-ms .search-ms .settingcontent-ms .appref-ms .ahk .iso .img .vhd .vhdx".split())
PROGRAMS = frozenset(".exe .msi .msix .appx .msp .dll".split())
PICTURE_FOLDERS = ("diffusion_models", "text_encoders", "vae", "checkpoints", "upscale_models")


def _marked(why: str, **what) -> Trouble:
    """A Trouble that says more to the code here. `at`: this same model is in place already, there; it can still be put in use. `final`: the
    converter of this engine can't do this file, however often it is asked (every other failure passes, and is tried again)."""
    e = Trouble(why)
    e.__dict__.update(what)
    return e


def _at(e: Trouble) -> Path | None:
    return getattr(e, "at", None)


# ---------------------------------------------------------------- is it what it says it is

def pack_fits(p: Path) -> None:
    """A chat model's file: its own mark, and every section inside the file."""
    size = p.stat().st_size
    with open(p, "rb") as f:
        head = f.read(64)
        if len(head) < 64 or head[:8] != b"BASALTMF":
            raise Trouble("that is not a chat model that can be used here: it takes a .basalt or a GGUF file")
        count = struct.unpack("<8sIIQBB6s32s", head)[2]
        if not 0 < count <= 1_000_000:
            raise Trouble("the model file's list of contents can't be read")
        table = f.read(128 * count)
        if len(table) < 128 * count:
            raise Trouble("the model file is cut off")
        for i in range(count):
            _, at, long, *_ = struct.unpack_from("<64sQQ32sB15s", table, 128 * i)
            if at + long > size:
                raise Trouble("the model file is cut off")


def tensors(p: Path) -> dict:
    """The contents of a .safetensors file, once its size fits them."""
    size = p.stat().st_size
    try:
        with open(p, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if not 2 <= n <= min(HEADER_MAX, size):
                raise ValueError
            head = json.loads(f.read(n))
        rows = {k: v for k, v in head.items() if k != "__metadata__"}
        end = max(int(v["data_offsets"][1]) for v in rows.values())
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError, struct.error):
        raise Trouble("that is not a .safetensors file; other weight files can run code, so they are not taken") from None
    if size != 8 + n + end:
        raise Trouble("the file is cut off")
    return rows


def picture_folder(rows: dict) -> str:
    """Which part of a picture model it is, by what is inside; "" = can't tell, "loras" = an add-on."""
    keys = list(rows)
    has = lambda *starts: any(k.startswith(starts) for k in keys)  # noqa: E731
    if any(x in k for k in keys for x in (".lora_", "lora_unet", "lora_te", "lora_A", ".alpha")) and not has("first_stage_model."):
        return "loras"
    if has("first_stage_model.") or (has("model.diffusion_model.") and has("cond_stage_model.", "conditioner.", "text_encoders.", "vae.")):
        return "checkpoints"
    if has("model.diffusion_model.", "diffusion_model.", "double_blocks.", "transformer_blocks.", "single_blocks.", "input_blocks.", "blocks.", "layers.0.attention"):
        return "diffusion_models"
    if has("text_model.", "encoder.block.", "model.layers.", "model.language_model.", "language_model.", "shared."):
        return "text_encoders"
    if has("decoder.", "encoder.", "quant_conv"):
        return "vae"
    return ""


# A diffusion model's family by the tensors ComfyUI itself tells it by (comfy/model_detection.py).
_FAMILY_SIGNS = (
    ("krea2", ("txtfusion.projector.weight", "first.weight", "blocks.0.attn.wq.weight")),
    ("moss", ("shared_block_modulation.weight", "layers.0.proj.ffn_up_gate.weight")),
    ("qwen21", ("txt_in.text_norm.weight", "modulation.1.weight", "transformer_blocks.0.attn.norm_q.weight", "img_in.weight",
                "proj_out.weight")),
)


def picture_family(rows: dict) -> str:
    """Which family of picture model a diffusion model file is: "krea2", "moss", "qwen21", "" = another or can't tell."""
    for top in ("", "model.diffusion_model.", "model."):
        for family, signs in _FAMILY_SIGNS:
            if all(top + k in rows for k in signs) and (family != "qwen21" or any(
                    f"{top}transformer_blocks.0.img_mlp.{x}.weight" in rows for x in ("gate_up", "proj"))):
                return family
    return ""


# ---------------------------------------------------------------- the kinds

def _in(src: Path, to: Path) -> None:
    """One rename; from another disk a copy under a name nothing lists, then the rename. Never over a file that is there."""
    to.parent.mkdir(parents=True, exist_ok=True)
    if to.exists():
        raise Trouble(f"there is a {to.name} already; give another name")
    try:
        os.rename(src, to)
    except OSError as e:
        if getattr(e, "winerror", None) != 17 and e.errno != 18:      # not "another disk"
            raise Trouble("the file is held by another program; try again in a moment") from None
        part = to.with_name(os.urandom(8).hex() + ".part")
        try:
            shutil.copyfile(src, part)
            os.rename(part, to)
        finally:
            part.unlink(missing_ok=True)
        Path(src).unlink(missing_ok=True)


def _beside(to: Path, src: Path | None, card: dict) -> Path:
    """Where it goes. What our project made anew under a name that is taken goes beside the earlier one, as -2, -3: that one may be in
    use. The same file twice is said."""
    at, n = to, 1
    while card.get("made") and at.exists():
        if src and filecmp.cmp(src, at, shallow=False):
            raise _marked("it is in place already", at=at)
        n += 1
        at = to.with_name(f"{to.stem}-{n}{to.suffix}")
    return at


def _source(card: dict) -> str:
    """What our project's model is, before it is converted: one sum over its files."""
    rows = sorted([n, c["got"]] for n, c in _repo(card).items()) if card["url"] else card["got"]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _not_twice(card: dict, env) -> None:
    """Trouble when these same weights of our project were converted before and what came out is still there, as it was put. The new file
    can't be compared with them, so it is written down what each was made from."""
    if not card.get("made") or not _notes_file().exists():
        return
    done, me = sec.load_json_object(_notes_file()).get("converted") or {}, _source(card)
    for name, x in done.items():
        if x["from"] == me and _as_put(env.chat_folder() / name) == x["file"] and x.get("engine") in (None, env.engine_name()):
            raise _marked(f"it is in place already, as `{name}`", at=env.chat_folder() / name)


def _there(card: dict, env) -> Path | None:
    """Where the model that this fetched item became is in use from: the note of its placing says so, as long as it is there."""
    for x in reversed(_notes()):
        if card["id"] in (x["item"], *(x.get("used") or []), *(i for i, _ in x.get("also") or [])) and (at := x.get("moved") or x.get("pack")):
            if Path(at).parent == env.chat_folder() and Path(at).exists():
                return Path(at)
    return None


def _as_put(p: Path) -> list | None:
    try:
        return [p.stat().st_size, p.stat().st_mtime_ns]
    except OSError:
        return None


def _made_from(card: dict, to: Path, **more) -> None:
    """Written down for _not_twice. `engine`: its converter could not do it, so the file is in place as it was; another engine may try again."""
    if card.get("made"):
        row = {"from": _source(card), "file": _as_put(to), **more}
        sec.update_json(_notes_file(), lambda d: d.update(converted={**{n: x for n, x in (d.get("converted") or {}).items() if to.with_name(n).exists()}, to.name: row}),
                        indent=None)


def _chat_model(src: Path, part: dict, env) -> tuple[str, dict]:
    try:
        return _new_model(src, part, env)
    except Trouble as e:
        if not _at(e) or not part.get("use"):
            raise
        return _again(part, _at(e), env, getattr(e, "said", ""))


def _again(part: dict, at: Path, env, why: str = "") -> tuple[str, dict]:
    """An unchanged model that is here is put in use, and nothing else. `pack`: taking this back leaves the model where it is."""
    undo = {"pack": str(at)}
    return f"{why}`{at.name}` is in the chat models already." + _used(part, at, env, undo), undo


def _new_model(src: Path, part: dict, env) -> tuple[str, dict]:
    _not_twice(part["from"], env)
    kind = _weights(part["from"])
    if kind == "raw":
        return _converted(part["from"], part, env)
    if kind == "gguf":
        return _gguf(part, env)
    pack_fits(src)
    name = part["name"]
    if not name.lower().endswith(".basalt"):
        name += ".basalt"
    to = _beside(env.chat_folder() / name, src, part["from"])
    _in(src, to)
    undo, said = {"moved": str(to)}, f"`{to.name}` is in the chat models."
    if not env.knows(to):
        said += " Its family is not known, so it runs on the default settings."
    return said + _used(part, to, env, undo), undo


def _used(part: dict, pack: Path, env, undo: dict) -> str:
    if not part.get("use"):
        return ""
    slot, before = env.use_model(part.get("slot") or "", pack)
    undo["slot_set"] = [slot, before]
    return f" **{slot}** uses it from the next message."


# ---- GGUF files and raw weights (12-26)

_PLACING = threading.RLock()                             # the parts of one model can finish at the same moment
PASSES = ("does not start here", "did not end in six hours", "ran out of memory or disk room", "was cut off", "gave up without a reason")
# (what fixer_engines.convert says when it was not the file, or can't be told)
TOKENS = ("tokenizer.json", "tokenizer.model", "tekken.json")
NO_ENGINE = ("a GGUF model runs on a second chat engine, llama.cpp, which is not here: fetch get with item llama.cpp (no link) and place it as engine, "
             "then place this again")


def _real_name(card: dict) -> str:
    """Its name at the site: ours is cut at 80 characters, and a part of a split model says which it is at the end."""
    name = urllib.parse.unquote(urllib.parse.urlsplit(card["url"] or card["link"]).path).rsplit("/", 1)[-1]
    return name if fe.split(name) else card["name"]


def _weights(card: dict) -> str:
    """gguf, raw (a Hugging Face folder's weights) or "" = something else: by what is in it, or by its name while it is not here."""
    src = ff.held_file(card)
    if src.is_file():
        with open(src, "rb") as f:
            head = f.read(4)
        if head == b"GGUF":
            return "gguf"
        if head == b"BASA":
            return ""
    end = os.path.splitext(card["name"])[1].lower()
    return {".gguf": "gguf", ".safetensors": "raw"}.get(end, "") if not src.is_file() or end == ".safetensors" else ""


def _parts(card: dict, whole: bool = True) -> list[dict]:
    """The items that make up this GGUF model, in order: it alone, or all parts of a split one fetched in this chat."""
    me = fe.split(_real_name(card))
    if not me:
        return [card]
    top, have = card["url"].rpartition("/")[0], {}
    for c in ff.cards(card["slot"]):
        s = fe.split(_real_name(c))
        if s and (s[0], s[2]) == (me[0], me[2]) and c["url"].rpartition("/")[0] == top and (s[1] not in have or c["state"] == "ready"):
            have[s[1]] = c
    have[me[1]] = card
    if whole:
        gone = [i for i in range(1, me[2] + 1) if i not in have]
        if gone:
            raise Trouble(f"that model is in {me[2]} files and " + ", ".join(f"`{me[0]}-{i:05d}-of-{me[2]:05d}.gguf`" for i in gone[:4]) +
                          (f" and {len(gone) - 4} more" if len(gone) > 4 else "") + f" {'is' if len(gone) == 1 else 'are'} missing: get {'it' if len(gone) == 1 else 'them'} from the same place, then place it again")
        if any(c["state"] == "going" and c["id"] != card["id"] for c in have.values()):
            raise Trouble("its other parts are still coming in, and it goes in place with the last of them")
        if bad := [c for c in have.values() if not ff.held_file(c).is_file() and c["state"] != "placed"]:
            raise Trouble(f"`{_real_name(bad[0])}` is not all here: fetch get with its id goes on")
    return [have[i] for i in sorted(have)]


def _gguf(part: dict, env) -> tuple[str, dict]:
    with _PLACING:
        cards = _parts(part["from"])
        if len(cards) > 1 and all((ff.load(c["id"]) or c)["state"] == "placed" and not ff.held_file(c).is_file() for c in cards):
            return "It is in the chat models with its other parts.", {}
        files, names = [ff.held_file(c) for c in cards], [_real_name(c) for c in cards]
        try:
            facts = fe.gguf_fits(files, names)
        except fe.Bad as e:                              # (its check of what is in the files)
            raise Trouble(str(e)) from None
        except OSError:
            raise Trouble("a part of it is not here any more; get it again") from None
        said, final = "", False
        if _family(part["from"], facts) and env.converter():
            try:
                return _converted(part["from"], part, env, files, names)
            except Trouble as e:
                if not env.engine_for(".gguf"):
                    raise
                final = getattr(e, "final", False)
                said = f"It was not converted for Basalt: {e}. "
        if not env.engine_for(".gguf"):
            raise Trouble(NO_ENGINE)
        need, most = sum(f.stat().st_size for f in files), env.model_room()
        if most and need > most:
            raise ff.ruled(Trouble(f"it is {ff.size_words(need)}, and this PC can hold a chat model of about {ff.size_words(most)}; a smaller version of it (Q4 or less) may fit"))
        s = fe.split(names[0])
        stem = ff.clean_name((s[0][:50] if s else re.sub(r"(?i)\.gguf$", "", part["name"])) + ".gguf")[:-5]
        to = [env.chat_folder() / (f"{stem}-{i + 1:05d}-of-{len(files):05d}.gguf" if s else f"{stem}.gguf") for i in range(len(files))]
        if not s:
            try:
                to = [_beside(to[0], files[0], part["from"])]
            except Trouble as e:                         # (tried again, and it could not be converted this time either)
                raise _marked(said + str(e), at=_at(e), said=said) from None
            stem = to[0].stem
        if there := next((p for p in to if p.exists()), None):
            raise Trouble(f"there is a {there.name} already; give another name")
        done: list[int] = []
        try:
            for i in reversed(range(len(files))):        # the first part last: it is what is listed
                _in(files[i], to[i])
                done.append(i)
        except BaseException:
            for i in done:
                os.replace(to[i], files[i])
            raise
        if final:
            _made_from(part["from"], to[0], engine=env.engine_name())
        for c in cards:
            ff.change(c["id"], state="placed")
        undo = {"moved": str(to[0]), **({"also": [[c["id"], str(p)] for c, p in zip(cards[1:], to[1:])], "item": cards[0]["id"]} if s else {})}
        said += f"`{stem}` is in the chat models. It runs on the second chat engine, llama.cpp. {fe.lacks(facts)}"
        return said + _used(part, to[0], env, undo), undo


def _repo(card: dict) -> dict[str, dict]:
    """What this chat has fetched of the folder a file with raw weights is from: {name: item}."""
    top = card["url"].rpartition("/")[0]
    return {c["url"].rpartition("/")[2]: c for c in ff.cards(card["slot"]) if top and c["url"].rpartition("/")[0] == top and ff.held_file(c).is_file()}


def _several(card: dict) -> list[list[str]]:
    """[[id, fingerprint], ...] of the files that go in place with this item, itself among them: the parts of a split model, or the folder of
    raw weights."""
    kind = _weights(card)
    rows = _parts(card) if kind == "gguf" else [c for _, c in sorted(_repo(card).items())] if kind == "raw" else [card]
    return [[c["id"], c["got"]] for c in rows]


def _family(card: dict, facts: dict | None = None) -> str:
    """The converter's family for these weights, "" = none."""
    if facts is not None:
        return fe.family(facts.get("general.architecture"))
    try:
        said = json.loads(ff.held_file(_repo(card)["config.json"]).read_text(encoding="utf-8")[:2 ** 20])
        return fe.family(said.get("model_type"))
    except (KeyError, OSError, ValueError, AttributeError):
        return ""


def _raw(card: dict, env) -> tuple[list[Path], list[str]]:
    """The whole folder of raw weights, looked through; Trouble says what it lacks."""
    if not env.converter():
        raise Trouble(f"raw weights have to be converted for Basalt first, and the engine here ({env.engine_name()}) does not have its converter. "
                      "A GGUF version of the same model can run on the second chat engine, llama.cpp")
    have = _repo(card)
    if "config.json" not in have:
        raise Trouble("raw weights need the files beside them too: get config.json, the tokenizer files and every .safetensors file from the same place, then place it again")
    if not _family(card):
        raise Trouble("Basalt's converter does not know that kind of model. A GGUF version of it can run on the second chat engine, llama.cpp")
    want = set()
    for n in have:
        if m := re.fullmatch(r"(.+)-\d{5}-of-(\d{5})\.safetensors", n):
            want |= {f"{m[1]}-{i:05d}-of-{m[2]}.safetensors" for i in range(1, min(int(m[2]), 999) + 1)}
    if gone := sorted(want - set(have)):
        raise Trouble(f"{', '.join(gone[:3])}{f' and {len(gone) - 3} more' if len(gone) > 3 else ''} {'is' if len(gone) == 1 else 'are'} missing: get {'it' if len(gone) == 1 else 'them'} from the same place, then place it again")
    if not any(n in have for n in TOKENS):
        raise Trouble("its tokenizer is missing: get tokenizer.json from the same place, then place it again")
    for n, c in have.items():
        if n.endswith(".safetensors"):
            tensors(ff.held_file(c))
    use = {n: c for n, c in have.items() if n.endswith((".safetensors", ".json", ".model", ".jinja", ".txt"))}      # (no code of theirs: it is never run)
    return [ff.held_file(c) for c in use.values()], list(use)


def _converted(card: dict, part: dict, env, files=None, names=None) -> tuple[str, dict]:
    """Weights made into a .basalt file by the engine's own converter, behind the wall and without the graphics card, and put in place."""
    raw = files is None
    if raw:
        files, names = _raw(card, env)
    if (need := sum(f.stat().st_size for f in files)) + ff.SPARE > env.free():      # (the source stays until it is done)
        raise Trouble(f"there is not enough room to convert it: that takes up to {ff.size_words(need)} more")
    if emit := getattr(env, "emit", None):
        emit({"t": "status", "v": "Converting"})
    cancel = getattr(env, "cancel", None)

    def look() -> None:
        if cancel is not None and cancel.is_set():
            raise ff.Stopped
    stem = re.sub(r"(?i)\.(?:gguf|safetensors|basalt)$", "", part["name"])
    if raw and re.fullmatch(r"model(?:-\d{5}-of-\d{5})?", stem):      # "model" says nothing: the repository's name does
        stem = next(iter(re.findall(r"huggingface\.co/[^/]+/([^/]+)/", card["url"])), stem)
    elif s := fe.split(names[0]):
        stem = s[0]
    name = ff.clean_name(stem[:70] + ".basalt")
    to = _beside(env.chat_folder() / name, None, card)
    name = to.name
    if to.exists():
        raise Trouble(f"there is a {name} already; give another name")
    with ft._room() as source, ft._room() as room:       # only the second is open to it: the fetched files can't be changed
        for f, n in zip(files, names):
            try:
                os.link(f, source / n)
            except OSError:
                shutil.copyfile(f, source / n)
        (room / "out").mkdir()
        out = room / "out" / name
        try:
            fe.convert(env.converter(), source if raw else source / names[0], out, room, ft.behind, look)
            try:
                pack_fits(out)
            except Trouble as e:
                raise fe.Bad(str(e)) from None
        except fe.Bad as e:                              # (a Trouble of what it runs behind is about this PC)
            raise _marked(str(e), final=not (str(e).endswith(PASSES) or env.free() < ff.SPARE)) from None
        if ft.wall.left_open(out.parent):
            raise Trouble("the converted file could still be changed by other programs, so it is not put in place")
        _in(out, to)
    _made_from(card, to)
    undo = {"moved": str(to), "made": True, "used": sorted({f.parent.name for f in files})}      # (their items: put lets go of them)
    return f"`{name}` is converted for Basalt and in the chat models." + ("" if env.knows(to) else " Its family is not known, so it runs on the default settings.") + \
        _used(part, to, env, undo), undo


def converts(card: dict, env) -> bool:
    """Will putting this item in place run the converter? Then it is a side job."""
    kind = _weights(card)
    if not kind or not ff.held_file(card).is_file() or not env.converter():
        return False
    if kind == "raw":
        _raw(card, env)
        return True
    return bool(_family(card, fe.facts(ff.held_file(_parts(card)[0]))))


def _early(card: dict, ctx, use: bool = False) -> None:
    """Said before anything large is fetched or asked: nothing here could run it."""
    kind, env = _weights(card), ctx.env
    try:
        _not_twice(card, env)
    except Trouble as e:
        if not _at(e) or not use:
            raise
        return
    if kind == "raw" and not env.converter():
        _raw(card, env)
    coming = [n["part"].get("as") for n in ctx.needs] + [(c.get("then") or {}).get("as") for c in ff.cards(ctx.slot) if c["state"] in ("going", "asked")]
    if kind == "gguf" and not env.engine_for(".gguf") and not env.converter() and "engine" not in coming:
        raise Trouble(NO_ENGINE)


def _picture_model(src: Path, part: dict, env) -> tuple[str, dict]:
    kind = picture_folder(tensors(src))
    if kind == "loras":
        raise Trouble("that is an add-on, not a model: place it as add_on")
    kind = part.get("to") if part.get("to") in PICTURE_FOLDERS else kind
    if not kind:
        raise Trouble("it can't be told which part of a picture model it is; say so in to: " + ", ".join(PICTURE_FOLDERS))
    name = part["name"] if part["name"].lower().endswith(".safetensors") else part["name"] + ".safetensors"
    to = _beside(env.picture_folder(kind) / name, src, part["from"])
    _in(src, to)
    env.pictures_changed()
    return env.picture_said(to, kind), {"moved": str(to), "pictures": True}


def _add_on(src: Path, part: dict, env) -> tuple[str, dict]:
    try:
        tensors(src)
    except BaseException:                                # as in env.add_on: it stands there in the clear, its maker's notes in it
        ff.let_go(part["from"]["id"])
        ff.change(part["from"]["id"], state="failed", why="it could not be added, so the file was deleted")
        raise
    return env.add_on(src, part), {}


def _project(src: Path, part: dict, env) -> tuple[str, dict]:
    if not part.get("work"):
        raise Trouble("start or open a code project first (projects)")
    card = part["from"]
    return "`" + part["work"].bring((part["to"].strip("/\\") + "/" if part.get("to") else "") + part["name"], src, card.get("url") or card.get("link") or "",
                                    card.get("made") or "") + "` is in the project.", {}


def _pc_folder(src, part: dict, env) -> tuple[str, dict]:
    """`src`: a fetched file, or [(name, file), ...] out of the project."""
    folder = _folder(part["to"], env)
    pairs = src if isinstance(src, list) else [(part["name"], src)]
    if pid := part.get("pid") or ((part.get("from") or {}).get("made") or "").partition("/")[0]:
        fixer_work.note_leaving(pid, pairs)
    got = _courier({"do": "put", "folder": str(folder), "mark": bool(part.get("web")),
                    "files": [[str(p), n, n.casefold() in [x.casefold() for x in part.get("over") or []]] for n, p in pairs]})
    return f"`{part['name']}` is in `{folder}`." + (" What was there before is kept for 30 days." if any(x[3] for x in got) else ""), {"files": got}


def _unpacking(part: dict, env) -> None:
    if emit := getattr(env, "emit", None):
        emit({"t": "status", "v": f"Unpacking {part['from']['name'][:40]}"})


def _needs_admin(card: dict) -> Trouble:
    return Trouble("it turned out to be an installer that needs administrator rights: place it again, then the question says so. " + ft.portable_words(card))


def _tool(src: Path, part: dict, env) -> tuple[str, dict]:
    card = part["from"]
    setup = bool(part.get("installer")) or (not ft.goes_ahead(card) and ft.installer(card, src))
    if part.get("admin"):                                # the question said that it can change anything on this PC
        return ft.open_installer(src, card), {}
    if ft.needs_admin(card, src):
        raise _needs_admin(card)
    _unpacking(part, env)
    name = ft.tool_name(part.get("tool") or "", card["name"])
    top = ft._top() / name
    for d in (top.parent, top):                          # (it can be older than the mark of the folder it is in)
        sec.encrypt(d)
    try:
        said, back = ft.install(src, part, card, env.free(), packed=setup)     # an installer is first only unpacked
    except ft.Trouble:
        if not setup:
            raise
        said, back = _run_installer(src, part, card, name, env), {}
    src.unlink(missing_ok=True)
    return said, back


def _run_installer(src: Path, part: dict, card: dict, name: str, env) -> str:
    """It could not be unpacked into a tool: run inside; an .msi needs Windows' own installer, so that is asked about."""
    if card["name"].lower().endswith(".msi"):
        ff.change(card["id"], admin=True)
        raise _needs_admin(card)
    folder, made = Path(part["to"]) if part.get("to") else None, []
    if folder and not folder.is_dir():
        made = _courier({"do": "mkdir", "folder": str(folder)})
    try:
        return ft.run_installer(src, card, name, folder)
    except ft.Trouble as e:
        if "administrator rights" in str(e):
            ff.change(card["id"], admin=True)
            raise _needs_admin(card) from None
        raise Trouble(str(e)) from None
    finally:
        if made:
            _courier({"do": "unmkdir", "made": made})


def _engine(src: Path, part: dict, env) -> tuple[str, dict]:
    _unpacking(part, env)
    said, back = ft.engine_in(src, part["from"], env)
    src.unlink(missing_ok=True)
    return said, back


TABLE = {"chat_model": _chat_model, "picture_model": _picture_model, "add_on": _add_on, "project": _project, "pc_folder": _pc_folder,
         "tool": _tool, "engine": _engine}
COURIER = Path(fixer_courier.__file__)
RUN = ("tool", "engine")                                 # kinds that are run when they are put in place


def _kept() -> Path:
    """Where replaced and taken-back files wait for a month, under random names, in a folder that refuses to be listed."""
    d = fu.SELF / "undo"
    if not sec.no_list(d):
        fu._log("the folder of replaced files could not be hidden")
    return d


def _courier(job: dict) -> list:
    job = {"root": str(fu.ROOT), "undo": str(_kept()), **job}
    big = sum(os.path.getsize(f[0]) for f in job.get("files") or [] if os.path.isfile(f[0]))
    try:
        r = subprocess.run([sys.executable, "-I", "-B", str(COURIER)], input=json.dumps(job).encode(), capture_output=True,
                           timeout=120 + big / 5e6, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=str(fu.ROOT))
        got = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise Trouble(f"it could not be copied ({type(e).__name__})") from None
    if got["why"]:
        raise Trouble(got["why"])
    return got["done"]


# ---------------------------------------------------------------- folders of his

def _folder(said: str, env) -> Path:
    said = str(said or "").strip().strip('"')
    known = {"desktop": "desktop", "documents": "documents", "my documents": "documents", "downloads": "downloads"}.get(said.casefold())
    p = env.known_folder(known) if known else Path(said)
    if p is None or not said:
        raise Trouble("say where in to: desktop, documents, downloads, or a whole path")
    try:
        return fixer_courier.allowed(p, fu.ROOT)
    except fixer_courier.No as e:
        raise Trouble(str(e)) from None


def _below(p: Path, top) -> bool:
    a, b = os.path.normcase(str(p)), os.path.normcase(str(top))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def _granted(folder: Path, names: list[str], ctx, places: list) -> bool:
    """Did his own words, now or when this was begun, or an earlier yes name this folder?"""
    for x in places:
        try:
            top = _folder(x, ctx.env)
        except Trouble:
            continue
        if _below(folder, top) or (len(names) == 1 and os.path.normcase(folder / names[0]) == os.path.normcase(top)):      # (he may name the file)
            return True
    return any(fixer_yes.always("folder", str(p)) or fixer_yes.agreed(ctx.slot, f"folder:{p}", ctx.pid) for p in (folder, *folder.parents))


# ---------------------------------------------------------------- the tool

# ---------------------------------------------------------------- the models that are here, for a run to read

def _models(args: dict, ctx) -> str:
    """list: kind, name and size of each, no folder. open: where one of them is, and this chat's runs may name it from then on."""
    act, want = str(args.get("action") or "list"), " ".join(str(args.get("name") or "").split()).casefold()
    if act not in ("list", "open"):
        raise Trouble("the actions are list and open")
    rows = ctx.env.models()
    names = [m["name"].casefold() for m in rows]
    called = lambda m: m["name"] + (f" ({m['id']})" if names.count(m["name"].casefold()) > 1 else "")  # noqa: E731 - (two of one name: its id tells them apart)
    if act == "list":
        return "\n".join(f"{m['kind']}: {called(m)}, {ff.size_words(m['size'])}" for m in rows) or "There are no models on this computer."
    if not want:
        raise Trouble("say which in name; list shows them")
    if ctx.work and ctx.work.isolated():
        raise Trouble("this project is isolated: what runs in it can't read a model")
    hits = [m for m in rows if want == m["id"].casefold()] or [m for m in rows if want in (m["name"].casefold(), called(m).casefold())] or [m for m in rows if want in m["name"].casefold()]
    if not hits:
        raise Trouble("there is no such model here; list shows them")
    if len(hits) > 1:
        raise Trouble("that fits more than one: " + ", ".join(called(m) for m in hits[:12]))
    where = ctx.env.model_files(hits[0]["id"])
    if not where:
        raise Trouble("its files are not here")
    import fixer_term                                    # (it leans on the project tools: so not at the top)
    fixer_term.hand_out(ctx.slot, where)
    out = [f"{hits[0]['name']} ({hits[0]['kind']}). Programs of terminal and run_code can read it and not change it; what they make goes into the project."]
    for p in map(Path, where):
        files = sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else []
        out += [str(p)] + [f"  {x.relative_to(p)}, {ff.size_words(x.stat().st_size)}" for x in files[:40]] + ([f"  and {len(files) - 40} more"] if len(files) > 40 else [])
    return "\n".join(out)


def tools() -> list[dict]:
    _s = ff.brain_agent._s
    return [ff.brain_agent._fn("place", "Put a fetched item (or a file or folder of our code project) where it belongs: chat_model, picture_model, add_on, "
                "project (into our code project), pc_folder (a folder of mine), tool (a program for our work: unpacked, tried, on PATH), engine (one "
                "that runs chat models). undo takes the last one back. A model is only used after when "
                "I asked for that: then use true. The computer asks me when a yes is needed: never ask for it yourself.", {
                    "item": _s("the id fetch gave, or the path in the project"),
                    "as": {"type": "string", "enum": [*TABLE, "undo"]},
                    "name": _s("another name for it, if needed; a tool's short name"),
                    "to": _s("pc_folder: desktop, documents, downloads or a whole path; project: a folder in it; add_on: the model family"),
                    "use": {"type": "boolean"}, "why": {"type": "string"}}, ["as"]),
            ff.brain_agent._fn("models", "The AI models on this PC. list: kind and name of each. open: the folder of one, which terminal and run_code can then "
                "read, to train on it, convert or measure it.", {
                    "action": {"type": "string", "enum": ["list", "open"]}, "name": _s("open: the model")}, ["action"])]


# ---- what our project made, into the libraries (12-26)

LIBRARIES = ("add_on", "picture_model", "chat_model")


def _find(kind: str, want: str, ctx, copies: list) -> tuple[dict | None, list | None, str]:
    """What `item` names: (an item of the holding place, None, ""), or for a folder of his (None, the project's own files, their path). The copy an earlier
    placing of a project file left never stands for that file: what goes in is the file as it is in the project now."""
    if kind not in (*LIBRARIES, "pc_folder") or not ctx.work:
        card = ff._mine(ctx, want)
        if kind == "project" and ctx.work and card.get("made", "").partition("/")[0] == ctx.work.turn.pid:
            if want != card["id"]:                       # a name: the project's own file of that name comes before an older copy's
                try:
                    ctx.work.take_out(want)
                except fixer_work.Trouble:
                    pass
                else:
                    return _from_project(kind, want, ctx, copies), None, ""
            return _anew(kind, card, ctx, copies, want)
        return card, None, ""
    here = [c for c in reversed(ff.cards(ctx.slot)) if want and (c["id"] == want or c["name"].casefold() == want.casefold())]
    card = next((c for c in here if c["id"] == want), None) or next((c for c in here if not c.get("made")), None)
    if card and card.get("made"):
        return _anew(kind, card, ctx, copies, want)
    if card and (card["id"] == want or card["state"] != "placed" or ff.held_file(card).is_file()):
        return card, None, ""
    try:
        taken = ctx.work.take_out(want)
    except fixer_work.Trouble:
        if card:                                         # (fetched, and in place)
            return card, None, ""
        if made := next(iter(here), None):               # the name of a file in a folder of the project
            return _anew(kind, made, ctx, copies, want)
        raise
    return (None, taken, want) if kind == "pc_folder" else (_from_project(kind, want, ctx, copies), None, "")


def _anew(kind: str, card: dict, ctx, copies: list, want: str = "") -> tuple[dict | None, list | None, str]:
    """The project's file that this item is a copy of, as it is now. Only when the project has it no more does the copy count. A file's
    name (`want`) is that file, also when its whole folder was added; only a chat model is all of the folder."""
    pid, _, rel = card["made"].partition("/")
    if not ctx.work or ctx.work.turn.pid != pid:
        raise Trouble("that project is not open in this chat")
    rel = f"{ctx.work.turn.name}/{rel}"
    if card["url"] and kind != "chat_model" and want != card["id"]:
        rel += f"/{card['name']}"
    try:
        taken = ctx.work.take_out(rel)
    except fixer_work.Trouble:
        if ff.held_file(card).is_file():
            return card, None, ""
        raise
    return (None, taken, rel) if kind == "pc_folder" else (_from_project(kind, rel, ctx, copies), None, "")


def _from_project(kind: str, want: str, ctx, out: list) -> dict:
    """A file our project made (a trained add-on, a model; for a chat model also the folder of its weights) as an item of the holding
    place, like one that was fetched. Copied: a program can still change its own file, and a file that is moved keeps the project's mark.
    `out` gets every item made."""
    taken = ctx.work.take_out(want)
    if len(taken) > 1 or "/" in taken[0][0]:
        taken = [(n.split("/", 1)[1], p) for n, p in taken]
        if kind != "chat_model" or any("/" in n for n, _ in taken):
            raise Trouble("name one file of the project")
        taken = [x for x in taken if x[0].endswith((".safetensors", ".json", ".model", ".jinja", ".txt"))]
        if not any(n.endswith(".safetensors") for n, _ in taken):
            raise Trouble("there are no .safetensors weights in that folder")
        taken.sort(key=lambda x: not x[0].endswith(".safetensors"))      # the weights stand for all of it
    sizes = [p.stat().st_size for _, p in taken]
    if sum(sizes) + ff.SPARE > ctx.env.free():
        raise Trouble(f"there is not enough room for it: it takes {ff.size_words(sum(sizes))}")
    rel = want.replace("\\", "/").strip("/")
    made = f"{ctx.pid}/{rel.removeprefix(ctx.work.turn.name + '/')}"
    mine = ff.cards(ctx.slot) if kind != "project" else []      # (a copy into the project leaves what waits for his yes alone)
    if any(c.get("made") == made and c["state"] == "going" for c in mine):
        raise Trouble("an earlier version of it is still being converted: place it again when that is done")
    for old in mine:                                     # the copy of an earlier try
        if old.get("made") == made and old["state"] not in ("going", "placed"):
            ff.remove(old["id"])
    top = f"project/{os.urandom(6).hex()}/" if len(taken) > 1 else ""
    for n, p in taken:
        out.append(ff.new_card(ctx.slot, ctx.mode, ctx.phone, name=n, url=top and top + n, site="the project", source="project", made=made, state="stopped"))
        with open(p, "rb") as src, open(ff.held_file(out[-1]), "xb") as dst:
            sha = hashlib.sha256()
            while b := src.read(8 * 2 ** 20):
                if ctx.cancel.is_set():
                    raise ff.Stopped
                sha.update(b)
                dst.write(b)
            size = dst.tell()
        out[-1] = ff.change(out[-1]["id"], size=size, got=sha.hexdigest(), state="ready")
    return out[0]


def meant(args: dict, ctx) -> tuple[dict, dict | None]:
    """As fixer_fetch.meant: the item by its id, a folder of his by its whole path, a file of the project by its path and what is in it now."""
    kind, want, to = (str(args.get(k) or "").strip() for k in ("as", "item", "to"))
    if kind not in TABLE:
        return args, None                                # (undo takes the last one back, whatever that is by then)
    out = dict(args)
    if kind == "pc_folder":
        try:
            out["to"] = str(_folder(to, ctx.env))
        except Trouble:
            return args, None
    c, sure = ff.one_of(ctx.slot, want)
    if c:
        if not sure:
            return args, None
        out["item"] = c["id"]
        here = {"to": str(out.get("to") or ""), "project": ctx.work.turn.pid if kind == "project" and ctx.work else ""}
        if kind == "chat_model" and len(files := _several(c)) > 1:       # every one of them, as it is now
            here["parts"] = files
        return out, {**ff.thing(c, ff.held_file(c).is_file()), **here}
    if ctx.work and kind in (*LIBRARIES, "pc_folder"):
        sha = hashlib.sha256()
        try:
            for n, p in sorted(ctx.work.take_out(want)):
                with open(p, "rb") as f:
                    sha.update(n.encode("utf-8", "replace") + b"\0" + hashlib.file_digest(f, "sha256").digest())
        except (OSError, fixer_work.Trouble):
            return args, None
        return out, {"project": ctx.work.turn.pid, "path": want, "got": sha.hexdigest(), "to": str(out.get("to") or "")}
    return args, None


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    if name == "models":
        return _models(args, ctx), False
    copies: list[dict] = []
    try:
        return _place(args, ctx, copies)
    except BaseException:                                # (the project still has its own)
        for c in copies:
            ff.remove(c["id"])
        raise


def _place(args: dict, ctx, copies: list) -> tuple[str, bool]:
    kind, want, to = (str(args.get(k) or "").strip() for k in ("as", "item", "to"))
    if kind == "undo":
        return undo(ctx, want), False
    if kind not in TABLE:
        raise Trouble("as is one of " + ", ".join([*TABLE, "undo"]))
    card, taken, path = _find(kind, want, ctx, copies)
    want = path or want
    if card and kind == "tool" and ft.is_engine(ft.official(card.get("url"))):
        kind = "engine"
    if card and card["state"] in ("failed", "stopped"):
        raise Trouble("it is not here yet: get it with its id first")
    use = bool(args.get("use")) and kind == "chat_model"
    there = _there(card, ctx.env) if use and card and card["state"] == "placed" and not ff.held_file(card).is_file() else None
    if card and card["state"] == "placed" and not there and (kind != "pc_folder" or not ff.held_file(card).is_file()):
        raise Trouble("it is in place already" + ("; to put it somewhere else too, get it with its id first" if card.get("spent") else ""))
    title = ff.clean_name(str(args.get("name") or "") or (card.get("made", "").replace("\\", "/").rstrip("/") or card["name"] if card else want))
    if taken and len(taken) == 1 and args.get("name") and "/" not in taken[0][0]:
        taken = [(title, taken[0][1])]
    names = [title] if card else [n for n, _ in taken]
    his = bool(card and card["source"] == "him")
    part = {"do": "place", "as": kind, "name": title, "to": to, "use": use,
            **({"item": card["id"]} if card else {"path": want}), **({"why": str(args["why"])[:300]} if args.get("why") else {})}
    if files := (getattr(ctx, "pin", None) or {}).get("parts"):        # a call made again: with the files he was shown and no others
        part["pin"] = files
    if kind == "chat_model":
        part["slot"] = ctx.env.slot_name()
        if not there:
            _early(card, ctx, use)
    known = ft.goes_ahead(card) if kind == "tool" else ""
    if kind in RUN:
        part["tool"] = str(args.get("name") or "")
        if kind == "tool" and not known:
            ft.tool_name(part["tool"], card["name"])     # (a name that can't be used is said now, not after his yes)
            here = ff.held_file(card)
            part["admin"] = bool(card.get("admin")) or (ft.installer(card, here) and ft.needs_admin(card, here))
            part["installer"] = part["admin"] or ft.installer(card, here)
            part["to"] = ""
            if part["installer"] and not part["admin"] and to:          # a folder of his it may install into
                part["to"] = str(_folder(to, ctx.env))
                if why := wall.why_not(part["to"]):
                    raise Trouble(why)
        ran = f"program:{kind}:{card['url'] or card['link']}"
        if not known and (part.get("installer") or not fixer_yes.agreed(ctx.slot, ran, ctx.pid)):
            ctx.need(part, "program", ok=[ran])
    if kind == "project" and card and (card["state"] == "going" or card["state"] == "asked" and not 0 < card["size"] <= ff.INLINE):
        raise Trouble("it is still coming in: place it in the project when it is here")
    grant = [ctx.grant, *([card["grant"]] if card else [])]
    if part["use"] and not any(g.get("use") for g in grant):
        ctx.need(part, "use")
    if kind == "pc_folder":
        folder = _folder(to, ctx.env)
        part["to"], part["web"] = str(folder), bool(card) or ctx.work.turn.outside
        for x in ctx.grant["no"]:
            try:
                no = _below(folder, _folder(x, ctx.env))
            except Trouble:
                no = False
            if no:
                raise Trouble("my message says not to put it there")
        if not _granted(folder, names, ctx, [p for g in grant for p in g.get("places") or []]):
            ctx.need(part, "place", saves=[["folder", str(folder)]], ok=[f"folder:{folder}"])
        part["over"] = [n for n in names if os.path.lexists(folder / n)]
        if part["over"]:
            ctx.need(part, "replace")
        ends = {os.path.splitext(x)[1].lower() for x in [*names, *([card["name"]] if card else [])]}
        if part["web"] and (ends & SCRIPTS or (ends & PROGRAMS and not his)):
            part["runs"] = sorted(ends & (SCRIPTS | PROGRAMS))[0]
            ctx.need(part, "program")
    if kind != "project" and not his and not known and ctx.web():
        ctx.need(part, "web", saves=[["after_web", ""]])
    asked = card and card["state"] == "asked"
    if asked and not any(n["part"] is part for n in ctx.needs):
        ctx.need(part, "with")                           # nothing more to ask, but it belongs to the question of the download
    ctx.needs[:] = [n for n in ctx.needs if n["part"].get("do") != "place" or not n["part"].get("item") or ff.load(n["part"]["item"])]
    ctx.needs[:] = [n for n in ctx.needs if n["part"] is part or n["part"].get("do") != "place" or
                    (n["part"].get("item"), n["part"].get("path")) != (part.get("item"), part.get("path"))]      # the last word about an item counts
    if any(n["part"] is part for n in ctx.needs):
        return ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it "
                "is for, and stop."), False
    if card and card["state"] == "going":
        _then(card, part)
        return "It goes there by itself when it is all here; the report says so.", False
    return _do(part, card, taken, ctx), False


def describe(part: dict, ctx) -> list[str]:
    """The computer's lines about it in a question."""
    out = []
    if part.get("item") and (made := ff.load(part["item"]) or {}).get("made"):
        out = [f"`{made['made'].partition('/')[2].replace('`', '')[:200]}` from the project."]
    elif part.get("item"):
        out = ff.describe(part, ctx)
    else:
        out = [f"`{part['path'].replace('`', '')[:200]}` from the project."]
        if len(files := _files(part, None, ctx)) > 1:    # every one of them, by name
            out.append(fixer_ask.block("\n".join(f"{n}  {fixer_ask.size(size)}" for n, size in files)))
    kind = part["as"]
    if kind in RUN:
        out += _what_runs(part, ff.load(part["item"]) or {})
    elif kind == "pc_folder":
        out.append(f"To: `{part['to']}`" + (f" as `{part['name']}`." if part.get("item") else "."))
        if over := part.get("over"):
            out += (["Replaces:", fixer_ask.block("\n".join(over)), "The old ones are kept for 30 days."] if len(over) > 1 else
                    [f"Replaces `{over[0][:200]}`. The old one is kept for 30 days."])
        if part.get("runs"):
            out.append(f"It can run when opened ({part['runs']}).")
    else:
        out.append({"chat_model": "To: the chat models", "picture_model": "To: the picture models", "add_on": "To: the add-ons",
                    "project": "To: the project"}[kind] + (f", used for **{part['slot']}** from then on." if part["use"] else "."))
    return out


def _what_runs(part: dict, card: dict) -> list[str]:
    if part["as"] == "engine":
        second = ft.is_engine(ft.official(card.get("url")))
        return ["To: the chat engines. It runs with all your rights on this PC. " + ("Only for models that need it; the others stay with Basalt." if second else "The engine before it stays.")]
    if part.get("admin"):
        return ["An installer that needs administrator rights. It can change anything on this PC and is not held to any folder.",
                "Windows asks on the PC's screen, and only you can answer there. " + ft.portable_words(card)]
    if part.get("installer"):
        name = ft.tool_name(part.get("tool") or "", card.get("name") or "")
        out = [f"An installer. It runs inside Fixer's folder, with its window on the PC's screen. To: the tools, as `{name}`. It can read your files "
               "and use the network, and write only in Fixer's projects and tools" + (" and in the folder below." if part.get("to") else ".")]
        return out + ([f"Also in: {_whole(part['to'])}. It can change and delete anything in it, with no undo."] if part.get("to") else [])
    out = [f"To: the tools, as `{ft.tool_name(part.get('tool') or '', card.get('name') or '')}`. A program: it can read your files and use the network, "
           "and write only in Fixer's projects and tools."]
    like = ft.starter_name(ft.tool_name(part.get("tool") or "", card.get("name") or ""))
    return out + ([f"Not from the maker's own address: {ff.site_of(ft.OFFICIAL[like][0])}."] if like and ft.official(card.get("url")) != like else [])


def _whole(folder: str) -> "fixer_ask.Exact":
    """A folder of his that an installer may write in."""
    return fixer_ask.Exact(fixer_ask.path(folder) + (" (everything in it)" if os.path.isdir(folder) else " (new folder)"))


# ---- the short question (fixer_ask.py). `describe` above stays: it is the details

_PICTURES = frozenset(".png .jpg .jpeg .webp .gif .bmp .heic .tif .tiff .avif".split())
_VIDEOS = frozenset(".mp4 .mov .mkv .webm .avi .m4v".split())
_NEW_LINK = "the link was not in a message, a search or a page"


def summed(parts: list[dict], ctx) -> list:
    """One question for what goes to one folder of his, one for each program, one for each library. A download with its place is one thing:
    its part to fetch is among these."""
    gets = {p["item"] for p in parts if p["do"] == "get"}
    groups: dict = {}
    for p in parts:
        if p["do"] != "place":
            continue
        kind = p["as"]
        key = (kind, p["to"]) if kind == "pc_folder" else (kind, p.get("item") or p.get("path")) if kind in RUN else (kind, p.get("use"), p.get("slot"))
        groups.setdefault(key, []).append(p)
    words = fixer_ask.said(next((p["why"] for p in parts if p.get("why")), ""))
    return [_one(mine, gets, ctx, words) for mine in groups.values()]


def _files(part: dict, card: dict | None, ctx) -> list[tuple[str, int]]:
    """[(name, size)] of what one part puts in place; a size of 0 is one not known yet."""
    if card:
        return [(part["name"], ff.whole_size(card) if card["url"] or card.get("made") else 0)]
    try:
        taken = ctx.work.take_out(part["path"])
        sizes = [(n, f.stat().st_size) for n, f in taken]
    except (AttributeError, OSError, fixer_work.Trouble):
        return [(part["name"], 0)]
    return [(part["name"], sizes[0][1])] if len(sizes) == 1 and "/" not in sizes[0][0] else sizes


def _one(mine: list[dict], gets: set, ctx, words: str) -> "fixer_ask.Sum":
    part, kind = mine[0], mine[0]["as"]
    cards = [ff.load(p["item"]) if p.get("item") else None for p in mine]
    card = cards[0] or {}
    fetched = [c for c in cards if c and not c.get("made")]
    coming = any(p.get("item") in gets for p in mine)
    files = [f for p, c in zip(mine, cards) for f in _files(p, c, ctx)]
    n, total = len(files), sum(size for _, size in files)
    name = fixer_ask.clean(files[0][0] if n == 1 else part["name"], 40)
    amount = fixer_ask.size(total)
    links = [ff.link_line(c["link"]) for c in fetched if not c["url"]]
    deciding = _NEW_LINK if links else ""
    own = [p.get("path") or str((c or {}).get("made") or "").partition("/")[2] for p, c in zip(mine, cards) if not c or c.get("made")]
    sites = [c["site"] for c in fetched] + (([f"the project's {own[0]}"] if len(own) == 1 else ["the project"]) if own else [])
    head = lambda plain, after_download: after_download if coming else plain  # noqa: E731
    read = ctx.read()
    if kind == "pc_folder":
        ends = {os.path.splitext(x)[1].lower() for x, _ in files}
        noun = "picture" if ends <= _PICTURES else "video" if ends <= _VIDEOS else "file"
        many = fixer_ask.count(n, total, noun)
        over = sum(len(p.get("over") or []) for p in mine)
        runs = [p["runs"] for p in mine if p.get("runs")]
        first = f"{fixer_ask.code(files[0][0], 60)}, {amount}" if n == 1 else many
        if over:
            first = fixer_ask.warned(first, ["replaces the file there; the old one is kept 30 days" if n == 1 else
                      f"{over} replace{'s' if over == 1 else ''} {'a file that is' if over == 1 else 'files that are'} there; the old "
                      f"{'one is' if over == 1 else 'ones are'} kept 30 days"])
        opens = ("It" if n == 1 else f"{len(runs)}") + f" can run when opened ({', '.join(sorted(set(runs)))})" if runs else ""
        what = [fixer_ask.warned(first, [opens])] if opens and len(first) + len(opens) <= 100 else [first, *([opens] if opens else [])]
        what += links
        loose = runs and any(not c.get("sha") for c in fetched)
        return fixer_ask.Sum(f"{head('Save', 'Download and save')} {name if n == 1 else fixer_ask.count(n, 0, noun)} in {fixer_ask.folder(part['to'])}?",
                             what=what, where=[fixer_ask.path(part["to"])], source=fixer_ask.sources(sites, "No checksum" if loose else ""),
                             why=fixer_ask.why(read, deciding, words, "the folder is yours"), must=True, more=True, line=("Save", many))
    if kind in RUN:
        return _program(part, card, ctx, coming, amount, links, fixer_ask.why(read, deciding, words, "it is a program"))
    dest = {"chat_model": "chat models", "picture_model": "picture models", "add_on": "add-ons", "project": "project"}[kind]
    use, many = bool(part.get("use")), fixer_ask.count(len(mine), total)
    if len(mine) > 1:
        title = f"{head('Add', 'Download and add')} {len(mine)} " + ("add-ons?" if kind == "add_on" else f"files to the {dest}?")
    elif use:
        title = f"{head('Use', 'Download and use')} {name}?"
    elif kind == "add_on":
        title = f"{head('Add', 'Download and add')} the add-on {name}?"
    elif kind == "project":
        title = f"{head('Copy', 'Download and copy')} {name} into the project?"
    else:
        title = f"{head('Add', 'Download and add')} {name} to the {dest}?"
    first = many if len(mine) > 1 else amount
    if use:
        first += f". Used for {fixer_ask.clean(part['slot'], 30)} from then on"
    sums = fetched and all(c.get("sha") for c in fetched)
    soft = "it is a large download" if coming else "your message did not ask for it to be used" if use else ""
    return fixer_ask.Sum(title, what=[first, *links], where=[f"Fixer's {dest}"],
                         source=fixer_ask.sources(sites) + (", checksum published" if sums else ""),
                         why=fixer_ask.why(read, deciding, words, soft), must=bool(links), more=True,
                         line=("Add", f"{name if len(mine) == 1 else many} to the {dest}, {amount}"))


def _program(part: dict, card: dict, ctx, coming: bool, amount: str, links: list, reason: str) -> "fixer_ask.Sum":
    file = card.get("name") or part["name"]
    source = fixer_ask.sources([card.get("site")])
    checked = "Checksum published" if card.get("sha") else "No checksum"
    title = lambda plain, after_download: after_download if coming else plain  # noqa: E731
    if part["as"] == "engine":
        second = ft.is_engine(ft.official(card.get("url")))
        return fixer_ask.Sum(f"{title('Add', 'Download and add')} another chat engine?",
                             what=[f"a program, {amount}. It is not held to Fixer's folder and runs with all your rights", *links],
                             where=["Fixer's chat engines. " + ("Only for models that need it; the others stay with Basalt" if second else
                                                                "The engine in use stays")],
                             source=f"{source}. {checked}", why=reason, must=True, more=True)
    if part.get("installer"):
        stem = re.sub(r"(?i)(?:\.(?:exe|msi))+$", "", file)
        called = fixer_ask.clean(re.split(r"(?i)[-_. ]+(?:v?\d|win|windows|x64|x86|amd64|setup|installer|install)", stem)[0] or stem, 40)
        first = title("Run", "Download and run") + f" the {called} installer?"
        if part.get("admin"):
            portable = ft.portable_words(card)
            return fixer_ask.Sum(first, what=[f"an installer, {amount}. It needs administrator rights: Windows asks on the PC, and only you can answer",
                                              *([portable] if portable.startswith("The portable") else []), *links],
                                 where=["not held to any folder. It can change anything on this PC"], source=f"{source}. {checked}", why=reason, must=True,
                                 more=True)
        name, his = fixer_ask.code(ft.tool_name(part.get("tool") or "", file)), part.get("to")
        return fixer_ask.Sum(first, what=[f"an installer, {amount}. Its window opens on the PC. It can read your files and go online", *links],
                             where=[_whole(his), fixer_ask.warned("It can change and delete anything in it, with no undo", fs.SERVICES.stops()), f"Else it writes only in Fixer's projects and tools, as {name}"] if his else
                             [f"Fixer's tools, as {name}. It writes only in Fixer's projects and tools"],
                             source=f"{source}. {checked}", why=reason, must=True, more=True)
    try:
        tool = ft.tool_name(part.get("tool") or "", file)
    except Trouble:
        tool = fixer_ask.clean(file, 40)
    version = re.search(r"(?<![\d.])(\d{1,4}(?:\.\d{1,4}){1,3})(?![\d.]*\d)", file)
    like = ft.starter_name(tool)
    elsewhere = f", not the maker's own address ({ff.site_of(ft.OFFICIAL[like][0])})" if like and ft.official(card.get("url")) != like else ""
    return fixer_ask.Sum(f"{title('Install', 'Download and install')} {tool}{' ' + version[1] if version else ''}?",
                         what=[f"a program, {amount}. It can read your files and go online", *links],
                         where=[f"{fixer_ask.code(str(ft._top() / tool), 60)}. It writes only in Fixer's projects and tools"],
                         source=fixer_ask.warned(f"{source}{elsewhere}", [checked]), why=reason, must=True, more=True)


def approved(part: dict, ctx) -> str:
    card = ff.load(part["item"]) if part.get("item") else None
    if part.get("item") and not card:
        raise Trouble("it was thrown away meanwhile")
    if card and card.get("made") and part["as"] in LIBRARIES:
        copies: list[dict] = []
        try:                                             # (its program may have written it anew since the question)
            card, *_ = _anew(part["as"], card, ctx, copies)
            return _do({**part, "item": card["id"]}, card, None, ctx)
        except BaseException:                            # (the project still has its own)
            for c in copies:
                ff.remove(c["id"])
            raise
    if card and card["state"] == "going":
        _then(card, part)
        return f"{card['name']} goes there by itself when it is all here."
    return _do(part, card, None if card else ctx.work.take_out(part["path"]) if ctx.work else None, ctx)


def dropped(part: dict, ctx) -> None:
    """After his no: the copy of a project file goes. What was fetched stays in the holding place."""
    if part.get("item") and (card := ff.load(part["item"])) and card.get("made") and card["state"] == "ready":
        for c in [*_repo(card).values(), card]:
            ff.remove(c["id"])


def _then(card: dict, part: dict) -> None:
    """Where a download goes when it is here; for one part of a model in several files, whichever comes last takes them all."""
    for c in _parts(card, whole=False) if part["as"] == "chat_model" else [card]:
        if c["id"] == card["id"] or c["state"] == "going":
            ff.change(c["id"], then={**part, "item": c["id"]})


def _do(part: dict, card, taken, ctx) -> str:
    if not card and not taken:
        raise Trouble("that project is not open in this chat")
    here = False
    if card and part["as"] == "chat_model":
        try:
            _not_twice(card, ctx.env)
        except Trouble as e:
            if not (here := bool(_at(e) and part.get("use"))):
                raise
    if card and part["as"] == "chat_model" and not here and converts(card, ctx.env):
        c = ff.change(card["id"], state="going", then=part, convert=True, job=os.urandom(3).hex(), why="", out=[])
        if not ctx.env.start(c):
            ff.change(card["id"], state="ready", convert=False)
            raise Trouble("converting it takes a while, so it needs a chat of the app with its work card")
        return (f"{card['name']} is being converted for Basalt by itself, with a card in the chat; its report comes there too. It can take long, and the "
                "chat goes on meanwhile. Tell me in a sentence, and stop.")
    if card:
        said = put(card, part, ctx.env, ctx.work)
        _saved(part, [part["name"]], ctx)
        if part["as"] == "chat_model" and (at := said.find(" It can't ")) > 0 and hasattr(ctx, "lines"):
            ctx.lines.append(f"{part['name']}:" + said[at:].split(" It leaves the graphics card")[0])     # said by the computer itself, whatever the model says
        return said
    if len(taken) == 1 and "/" not in taken[0][0]:
        taken = [(part["name"], taken[0][1])]
    said, back = _pc_folder(taken, {**part, "pid": ctx.work.turn.pid}, ctx.env)
    _note(ctx.slot, "", part["name"], back, ctx.env)
    _saved(part, [n for n, _ in taken], ctx)
    return said


def _saved(part: dict, names: list[str], ctx) -> None:
    """Where it went, said by the computer under the answer, whatever the model says."""
    if part["as"] == "pc_folder" and hasattr(ctx, "lines"):
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        ctx.lines.append(f"Saved in `{part['to']}`: " + ", ".join(f"`{n[:80]}`" for n in names[:5]) + more + ".")


def put(card: dict, part: dict, env, work=None) -> str:
    """One fetched item to its place; also the last step of a side job (then without the chat's project)."""
    src = ff.held_file(card)
    if part.get("pin") and _several(card) != part["pin"]:
        raise Trouble("the files of that model are not the ones you were shown, so nothing is put in place")
    if part["as"] == "chat_model" and part.get("use") and card["state"] == "placed" and not src.is_file() and (at := _there(card, env)):
        said, back = _again(part, at, env)
        _note(card["slot"], card["id"], part["name"], back, env)
        return said
    if card["state"] != "ready" and not (card["state"] == "placed" and src.is_file()) and not card.get("convert"):
        raise Trouble("it is not here yet")
    if not src.is_file():
        raise Trouble("it is in place already")
    try:
        said, back = TABLE[part["as"]](src, {**part, "work": work, "from": card}, env)
    except fixer_courier.No as e:
        raise Trouble(str(e)) from None
    # for a project, a folder of his and an installer the file here was only copied from: the item can be fetched again (spent)
    ff.change(card["id"], state="placed", spent=part["as"] in ("project", "pc_folder") or bool(part.get("installer")))
    for ident in {card["id"], *(back.get("used") or [])}:
        ff.change(ident, state="placed")
        ff.let_go(ident)
    if card.get("made") and card["url"]:                 # a folder of the project: its copies have done their work
        for c in _repo(card).values():
            ff.held_file(c).unlink(missing_ok=True) if c["id"] == card["id"] else ff.remove(c["id"])
    _note(card["slot"], back.pop("item", card["id"]), part["name"], back, env)
    return said


# ---------------------------------------------------------------- taking it back

def _notes_file() -> Path:
    return fu.SELF / "placed.json"


def _note(slot: str, item: str, name: str, back: dict, env=None) -> None:
    """`late` in it: an answer from before an erase put it there (told under the lock of the notes, which that erase takes too)."""
    late = sec.marked(sec.before_erase, getattr(env, "mark", None))
    if back:
        sec.update_json(_notes_file(), lambda d: d.update(placed=[x for x in d.get("placed") or [] if time.time() - x["at"] < UNDO_DAYS * 86400][-200:]
                        + [{"slot": slot, "item": item, "name": name, "at": time.time(), **({"late": True} if late() else {}), **back}]), indent=None)


def _notes() -> list[dict]:
    return (sec.load_json_object(_notes_file()) if _notes_file().exists() else {}).get("placed") or []


def undo(ctx, want: str = "") -> str:
    """The last placing of this chat (or that of one item) is taken back."""
    mine = [x for x in _notes() if x["slot"] == ctx.slot and (not want or want.casefold() in (x["item"], x["name"].casefold()))]
    if not mine:
        raise Trouble("nothing was put in place in this chat that can be taken back; add-ons are removed in their own list, a project has its own undo")
    x, said = mine[-1], ""
    if set_ := x.get("slot_set"):
        ctx.env.model_back(set_[0], Path(x.get("moved") or x["pack"]), set_[1])
    if x.get("tool"):
        said = ft.back(*x["tool"])
    if x.get("engine"):
        said = ft.engine_back(Path(x["engine"]), ctx.env)
    if x.get("files"):
        _files_back(x)
    if x.get("moved"):
        p = Path(x["moved"])
        if p.exists():
            if why := ctx.env.in_use(p):
                raise Trouble(why)
            card = ff.load(x["item"]) if not x.get("made") else None
            to = ff.held_file(card) if card else _kept() / os.urandom(8).hex()
            if x.get("pictures"):
                ctx.env.pictures_changed()               # it may hold the file
            for item, part in x.get("also") or []:
                c = ff.load(item)
                _in(Path(part), ff.held_file(c) if c else to.with_name(to.name + "-" + Path(part).name))
                if c:
                    ff.change(item, state="ready", then=None)
            if x.get("made"):                            # what it was made from went when it was made: it can be fetched again
                p.unlink()
                for ident in x.get("used") or []:
                    ff.remove(ident)
            else:
                _in(p, to)
    if x["item"] and not x.get("pack") and (card := ff.load(x["item"])):
        if ff.held_file(card).is_file():
            ff.change(x["item"], state="ready", then=None)
        else:                                            # it was unpacked, so there is nothing to put anywhere again
            ff.remove(x["item"])
    sec.update_json(_notes_file(), lambda d: d.update(placed=[y for y in d.get("placed") or [] if y != x]), indent=None)
    return said or f"{x['name']} is taken back."


def _files_back(x: dict) -> None:
    """Out of his folder again. A fetched file waits here again then, as before it was put there."""
    card = ff.load(x["item"]) if x["item"] and len(x["files"]) == 1 else None
    to = ff.held_file(card) if card else None
    if to is None or to.exists():
        _courier({"do": "back", "files": x["files"]})
        return
    try:
        shutil.copyfile(x["files"][0][0], to)
    except OSError:                                      # (he moved it, or the disk is full: then it is fetched again)
        to.unlink(missing_ok=True)
    try:
        _courier({"do": "back", "files": x["files"]})
    except BaseException:
        to.unlink(missing_ok=True)
        raise


def forget(slots: set[str] | None, kept: bool = False) -> bool:
    """Deleted chats: the notes of what they put where. The files stay: they are his now. `kept`: what was there before and was kept
    for taking back goes too, where an answer from before an erase put something in its place."""
    try:
        for x in _notes() if kept else ():
            for row in x.get("files") or [] if x.get("late") and x["slot"].casefold() in slots else ():
                if len(row) > 3 and row[3]:
                    Path(row[3]).unlink(missing_ok=True)
        if _notes_file().exists():
            sec.update_json(_notes_file(), lambda d: d.update(placed=[x for x in d.get("placed") or [] if slots is not None and x["slot"].casefold() not in slots]),
                            indent=None)
            if slots is None:
                sec.update_json(_notes_file(), lambda d: bool(d.pop("converted", None)), indent=None)
        if slots is None:
            sec.show_names(fu.SELF / "undo")             # (what can't be listed can't be emptied)
            shutil.rmtree(fu.SELF / "undo", ignore_errors=True)
            return not (fu.SELF / "undo").exists()
        return True
    except Exception as e:                               # noqa: BLE001
        fu._log("the list of what was put where was not cleared: " + type(e).__name__)
        return False


def tidy() -> None:
    """At the start of the server: replaced files kept longer than a month go, and what is left of old versions of tools."""
    ft.tidy()
    prune_kept()


def prune_kept() -> None:
    """Replaced files kept longer than a month go: at the start, and while the server runs by its sweep."""
    d = fu.SELF / "undo"
    if not d.is_dir():
        return
    sec.show_names(d)
    try:
        for p in d.glob("*"):
            if p.is_file() and time.time() - p.stat().st_mtime > UNDO_DAYS * 86400:
                p.unlink(missing_ok=True)
    except OSError as e:
        fu._log("the replaced files were not looked through: " + type(e).__name__)
    finally:
        _kept()
