"""Putting a file where it belongs (12-25: one place for every kind, not a tool per kind).

`TABLE` has one row per kind: what is checked before, where it goes, how it is taken back. A new kind is a new row. Tools and chat
engines are unpacked and tried by fixer_tools.py. The file goes by one rename on the same disk, so a half-copied model is never listed.

What asks him first (fixer_hands puts the question together, fixer_yes keeps his answer):
  - anything but the chat's own project, when this chat read outside things and the file is not from his own link: once a job
    (Ask After Web);
  - a folder of his that his words did not name; an existing file, always; a fetched script, shortcut or stranger's program, always;
  - a tool or an engine: it runs when it is put in place, so always, but for a known tool from its maker's address;
  - using a new model, when his words did not say so. Installing one never changes which model answers.
The folders of his are reached only through fixer_courier.py, a program of its own.

`env` is the server's half (fixer_desktop._HandsEnv). Standard library only."""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import fixer_courier
import fixer_fetch as ff
import fixer_secure as sec
import fixer_tools as ft
import fixer_update as fu
import fixer_yes

NAMES, DOES = ("place",), ("place",)
Trouble = ff.Trouble
UNDO_DAYS, HEADER_MAX = 30, 64 * 2 ** 20
SCRIPTS = frozenset(".lnk .url .scr .bat .cmd .ps1 .psm1 .vbs .vbe .js .jse .wsf .wsh .hta .msc .reg .pif .com .cpl .scf .jar .py .pyw .inf "
                    ".chm .library-ms .search-ms .settingcontent-ms .appref-ms .ahk .iso .img .vhd .vhdx".split())
PROGRAMS = frozenset(".exe .msi .msix .appx .msp .dll".split())
PICTURE_FOLDERS = ("diffusion_models", "text_encoders", "vae", "checkpoints", "upscale_models")


# ---------------------------------------------------------------- is it what it says it is

def pack_fits(p: Path) -> None:
    """A chat model's file: its own mark, and every section inside the file."""
    size = p.stat().st_size
    with open(p, "rb") as f:
        head = f.read(64)
        if len(head) < 64 or head[:8] != b"BASALTMF":
            raise Trouble("that is not a .basalt model: raw weights and GGUF files need converting first, and that is not possible here yet")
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
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, struct.error):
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


def _chat_model(src: Path, part: dict, env) -> tuple[str, dict]:
    pack_fits(src)
    name = part["name"]
    if not name.lower().endswith(".basalt"):
        name += ".basalt"
    to = env.chat_folder() / name
    _in(src, to)
    undo, said = {"moved": str(to)}, f"`{name}` is in the chat models."
    if not env.knows(to):
        said += " Its family is not known, so it runs on the default settings."
    if part.get("use"):
        slot, before = env.use_model(part.get("slot") or "", to)
        undo["slot_set"] = [slot, before]
        said += f" **{slot}** uses it from the next message."
    return said, undo


def _picture_model(src: Path, part: dict, env) -> tuple[str, dict]:
    kind = picture_folder(tensors(src))
    if kind == "loras":
        raise Trouble("that is an add-on, not a model: place it as add_on")
    kind = part.get("to") if part.get("to") in PICTURE_FOLDERS else kind
    if not kind:
        raise Trouble("it can't be told which part of a picture model it is; say so in to: " + ", ".join(PICTURE_FOLDERS))
    name = part["name"] if part["name"].lower().endswith(".safetensors") else part["name"] + ".safetensors"
    to = env.picture_folder(kind) / name
    _in(src, to)
    env.pictures_changed()
    return (f"`{name}` is with the picture models ({kind.replace('_', ' ')}). It is not in the list of models to choose until there is a recipe for it."), {"moved": str(to), "pictures": True}


def _add_on(src: Path, part: dict, env) -> tuple[str, dict]:
    tensors(src)
    return env.add_on(src, part), {}


def _project(src: Path, part: dict, env) -> tuple[str, dict]:
    if not part.get("work"):
        raise Trouble("start or open a code project first (projects)")
    return "`" + part["work"].bring((part["to"].strip("/\\") + "/" if part.get("to") else "") + part["name"], src) + "` is in the project.", {}


def _pc_folder(src, part: dict, env) -> tuple[str, dict]:
    """`src`: a fetched file, or [(name, file), ...] out of the project."""
    folder = _folder(part["to"], env)
    pairs = src if isinstance(src, list) else [(part["name"], src)]
    got = _courier({"do": "put", "folder": str(folder), "mark": bool(part.get("web")),
                    "files": [[str(p), n, n.casefold() in [x.casefold() for x in part.get("over") or []]] for n, p in pairs]})
    return f"`{part['name']}` is in `{folder}`." + (" What was there before is kept for 30 days." if any(x[3] for x in got) else ""), {"files": got}


def _unpacking(part: dict, env) -> None:
    if emit := getattr(env, "emit", None):
        emit({"t": "status", "v": f"Unpacking {part['from']['name'][:40]}"})


def _tool(src: Path, part: dict, env) -> tuple[str, dict]:
    card = part["from"]
    if ft.installer(card, src):
        if not part.get("installer"):                    # the question did not say so: its name did not show it before it was here
            raise Trouble("it turned out to be an installer that needs administrator rights: place it again, then the question says so. " + ft.portable_words(card))
        return ft.open_installer(src, card), {}
    _unpacking(part, env)
    said, back = ft.install(src, part, card, env.free())
    src.unlink(missing_ok=True)
    return said, back


def _engine(src: Path, part: dict, env) -> tuple[str, dict]:
    _unpacking(part, env)
    said, back = ft.engine_in(src, part["from"], env)
    src.unlink(missing_ok=True)
    return said, back


TABLE = {"chat_model": _chat_model, "picture_model": _picture_model, "add_on": _add_on, "project": _project, "pc_folder": _pc_folder,
         "tool": _tool, "engine": _engine}
COURIER = Path(fixer_courier.__file__)
RUN = ("tool", "engine")                                 # kinds that are run when they are put in place


def _courier(job: dict) -> list:
    job = {"root": str(fu.ROOT), "undo": str(fu.SELF / "undo"), **job}
    big = sum(os.path.getsize(f[0]) for f in job["files"] if os.path.isfile(f[0]))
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
                    "use": {"type": "boolean"}}, ["as"])]


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    kind, want, to = (str(args.get(k) or "").strip() for k in ("as", "item", "to"))
    if kind == "undo":
        return undo(ctx, want), False
    if kind not in TABLE:
        raise Trouble("as is one of " + ", ".join([*TABLE, "undo"]))
    try:
        card, taken = ff._mine(ctx, want), None
    except Trouble:
        if kind != "pc_folder" or not ctx.work:
            raise
        card, taken = None, ctx.work.take_out(want)
    if card and card["state"] in ("failed", "stopped"):
        raise Trouble("it is not here yet: get it with its id first")
    if card and card["state"] == "placed" and kind != "pc_folder":
        raise Trouble("it is in place already")
    title = ff.clean_name(str(args.get("name") or "") or (card["name"] if card else want))
    if taken and len(taken) == 1 and args.get("name") and "/" not in taken[0][0]:
        taken = [(title, taken[0][1])]
    names = [title] if card else [n for n, _ in taken]
    his = bool(card and card["source"] == "him")
    part = {"do": "place", "as": kind, "name": title, "to": to, "use": bool(args.get("use")) and kind == "chat_model",
            **({"item": card["id"]} if card else {"path": want})}
    if kind == "chat_model":
        part["slot"] = ctx.env.slot_name()
    known = ft.goes_ahead(card) if kind == "tool" else ""
    if kind in RUN:
        part["tool"] = str(args.get("name") or "")
        if kind == "tool" and not known:
            ft.tool_name(part["tool"], card["name"])     # (a name that can't be used is said now, not after his yes)
            part["installer"] = ft.installer(card, ff.held_file(card))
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
    ctx.needs[:] = [n for n in ctx.needs if n["part"] is part or n["part"].get("do") != "place" or
                    (n["part"].get("item"), n["part"].get("path")) != (part.get("item"), part.get("path"))]      # the last word about an item counts
    if any(n["part"] is part for n in ctx.needs):
        return ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it "
                "is for, and stop."), False
    if card and card["state"] == "going":
        ff.change(card["id"], then=part)
        return "It goes there by itself when it is all here; the report says so.", False
    return _do(part, card, taken, ctx), False


def describe(part: dict, ctx) -> list[str]:
    """The computer's lines about it in a question."""
    out = []
    if part.get("item"):
        out = ff.describe(part, ctx)
    else:
        out = [f"`{part['path'].replace('`', '')[:200]}` from the project."]
    kind = part["as"]
    if kind in RUN:
        out += _what_runs(part, ff.load(part["item"]) or {})
    elif kind == "pc_folder":
        out.append(f"To: `{part['to']}`" + (f" as `{part['name']}`." if part.get("item") else "."))
        if part.get("over"):
            out.append("Replaces " + ", ".join(f"`{n[:80]}`" for n in part["over"][:5]) + (f" and {len(part['over']) - 5} more" if len(part["over"]) > 5 else "")
                       + ". The old one is kept for 30 days.")
        if part.get("runs"):
            out.append(f"It can run when opened ({part['runs']}).")
    else:
        out.append({"chat_model": "To: the chat models", "picture_model": "To: the picture models", "add_on": "To: the add-ons",
                    "project": "To: the project"}[kind] + (f", used for **{part['slot']}** from then on." if part["use"] else "."))
    return out


def _what_runs(part: dict, card: dict) -> list[str]:
    if part["as"] == "engine":
        return ["To: the chat engines. It runs with all your rights on this PC. The engine before it stays."]
    if part.get("installer"):
        return ["An installer: it may need administrator rights, so it takes a click at the PC, and it can change this PC. " + ft.portable_words(card)]
    out = [f"To: the tools, as `{ft.tool_name(part.get('tool') or '', card.get('name') or '')}`. A program: it can read your files and use the network, "
           "and write only in Fixer's projects and tools."]
    like = ft.starter_name(ft.tool_name(part.get("tool") or "", card.get("name") or ""))
    return out + ([f"Not from the maker's own address: {ff.site_of(ft.OFFICIAL[like][0])}."] if like and ft.official(card.get("url")) != like else [])


def approved(part: dict, ctx) -> str:
    card = ff.load(part["item"]) if part.get("item") else None
    if part.get("item") and not card:
        raise Trouble("it was thrown away meanwhile")
    if card and card["state"] == "going":
        ff.change(card["id"], then=part)
        return f"{card['name']} goes there by itself when it is all here."
    return _do(part, card, None if card else ctx.work.take_out(part["path"]) if ctx.work else None, ctx)


def _do(part: dict, card, taken, ctx) -> str:
    if not card and not taken:
        raise Trouble("that project is not open in this chat")
    if card:
        return put(card, part, ctx.env, ctx.work)
    if len(taken) == 1 and "/" not in taken[0][0]:
        taken = [(part["name"], taken[0][1])]
    said, back = _pc_folder(taken, part, ctx.env)
    _note(ctx.slot, "", part["name"], back)
    return said


def put(card: dict, part: dict, env, work=None) -> str:
    """One fetched item to its place; also the last step of a side job (then without the chat's project)."""
    src = ff.held_file(card)
    if card["state"] != "ready" and not (card["state"] == "placed" and src.is_file()):
        raise Trouble("it is not here yet")
    if not src.is_file():
        raise Trouble("it is in place already")
    try:
        said, back = TABLE[part["as"]](src, {**part, "work": work, "from": card}, env)
    except fixer_courier.No as e:
        raise Trouble(str(e)) from None
    ff.change(card["id"], state="placed")
    _note(card["slot"], card["id"], part["name"], back)
    return said


# ---------------------------------------------------------------- taking it back

def _notes_file() -> Path:
    return fu.SELF / "placed.json"


def _note(slot: str, item: str, name: str, back: dict) -> None:
    if back:
        sec.update_json(_notes_file(), lambda d: d.update(placed=[x for x in d.get("placed") or [] if time.time() - x["at"] < UNDO_DAYS * 86400][-200:]
                        + [{"slot": slot, "item": item, "name": name, "at": time.time(), **back}]), indent=None)


def _notes() -> list[dict]:
    return (sec.load_json_object(_notes_file()) if _notes_file().exists() else {}).get("placed") or []


def undo(ctx, want: str = "") -> str:
    """The last placing of this chat (or that of one item) is taken back."""
    mine = [x for x in _notes() if x["slot"] == ctx.slot and (not want or want.casefold() in (x["item"], x["name"].casefold()))]
    if not mine:
        raise Trouble("nothing was put in place in this chat that can be taken back; add-ons are removed in their own list, a project has its own undo")
    x, said = mine[-1], ""
    if set_ := x.get("slot_set"):
        ctx.env.model_back(set_[0], Path(x["moved"]), set_[1])
    if x.get("tool"):
        said = ft.back(*x["tool"])
    if x.get("engine"):
        said = ft.engine_back(Path(x["engine"]), ctx.env)
    if x.get("files"):
        _courier({"do": "back", "files": x["files"]})
    if x.get("moved"):
        p = Path(x["moved"])
        if p.exists():
            if why := ctx.env.in_use(p):
                raise Trouble(why)
            card = ff.load(x["item"])
            to = ff.held_file(card) if card else fu.SELF / "undo" / os.urandom(8).hex()
            if x.get("pictures"):
                ctx.env.pictures_changed()               # it may hold the file
            _in(p, to)
    if x["item"] and (card := ff.load(x["item"])):
        if ff.held_file(card).is_file():
            ff.change(x["item"], state="ready", then=None)
        else:                                            # it was unpacked, so there is nothing to put anywhere again
            ff.remove(x["item"])
    sec.update_json(_notes_file(), lambda d: d.update(placed=[y for y in d.get("placed") or [] if y != x]), indent=None)
    return said or f"{x['name']} is taken back."


def forget(slots: set[str] | None) -> bool:
    """Deleted chats: the notes of what they put where. The files stay: they are his now."""
    try:
        if _notes_file().exists():
            sec.update_json(_notes_file(), lambda d: d.update(placed=[x for x in d.get("placed") or [] if slots is not None and x["slot"].casefold() not in slots]),
                            indent=None)
        if slots is None:
            shutil.rmtree(fu.SELF / "undo", ignore_errors=True)
        return True
    except Exception as e:                               # noqa: BLE001
        fu._log("the list of what was put where was not cleared: " + type(e).__name__)
        return False


def tidy() -> None:
    """At the start of the server: replaced files kept longer than a month go, and what is left of old versions of tools."""
    ft.tidy()
    for p in (fu.SELF / "undo").glob("*"):
        if p.is_file() and time.time() - p.stat().st_mtime > UNDO_DAYS * 86400:
            p.unlink(missing_ok=True)
