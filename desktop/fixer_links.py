"""Connections: servers of the Model Context Protocol (MCP) that he adds, for the chat to use (12-26). A hand (fixer_hands.py) with
two tools: `connections` (list, add, on, off, remove, tools) and `use_connection` (one tool of one connection).

A local one is a program in the install's tools folder. It runs behind the write wall (fixer_wall.py), one rank above the
terminal's programs, so that they can't look into its memory, where its key is. Another connection's program that runs at the same
time has the same rank and could; the question says so. Its environment holds no key but those he gave to it, and its working,
data, temporary, package and settings folders are its own, for each mode. What a connection was said yes to is its command and the
code named in it: the program, a script, and all code files of a folder that uv or npx runs from (up to TREE_FILES and TREE_BYTES).
When one changes, it asks again; data, logs and databases don't count. NOT closed: a library that a server loads from the tools
folder, or from beside its script, is not looked at, and the terminal's programs can write there. Such a change runs with the key.
A remote one is an https address on the public internet, through
the server's own checked opener, and is never redirected.

What needs his yes: adding one, a list of tools or a program that is not what he said yes to, and every tool that changes things:
once for each job and tool, whatever its arguments (his rule for every hand), until he says "always" to that connection, and every
single time for one that says it destroys. A tool that is defined anew has neither his yes for the job nor his "always". That a
tool only reads is the server's own word. It counts because the question for adding shows him which tools say so, and his yes is to
that list; another word there is another list. Once the chat has read outside things every tool asks (Ask After Web, once for the
job), those that only read too: their arguments can carry words out. The computer writes the questions. What a server says, its
tools' names and errors too, is outside text and marks the chat.

Keys never go through the chat. He types them into "Add Key" in the tray, which opens this file's own window. They are sealed, in
a folder that programs behind the wall can't read, belong to one connection by its id, and are taken out of what a server sends.

A connection belongs to the mode it was added in. A mode sees its own and the ordinary one's, and changes only its own. "Always"
counts in the mode it was said in. A program runs for one mode at a time, and a sealed mode's folders are shut when it ends.

The protocol, standard library only: JSON-RPC 2.0, revision 2026-07-28 (every request stands alone), else those with a greeting,
2025-11-25 and before. Not here: signing in on a page (OAuth), the transport of 2024 (HTTP with SSE), prompts, resources, change
notices, and whatever a server may ask of a client but "ping"."""
from __future__ import annotations

import base64
import difflib
import hashlib
import http.client
import ipaddress
import json
import os
import queue
import re
import shlex
import shutil
import socket
import sys
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path

import brain_agent
import fixer_fetch as ff
import fixer_secure as sec
import fixer_self as fs
import fixer_term as term
import fixer_tools
import fixer_update as fu
import fixer_wall as wall
import fixer_yes

NAMES, DOES = ("connections", "use_connection"), ("link", "link_use")
DEFAULT = "default"                                      # the ordinary mode (brain_memory.DEFAULT)
MODERN = "2026-07-28"                                    # tried first: no greeting, no session, each request says it all
REVISION = "2025-11-25"                                  # offered in a greeting to a server that does not know that one
KNOWN = (REVISION, "2025-06-18", "2025-03-26", "2024-11-05")
PROBE_S, END_S, PAGES = 15, 3, 50                        # for an answer to the first try, for a program to end by itself, of a list of tools
START_S, CALL_S, IDLE_S = 120, 180, 600                  # to start (npx downloads first), for one call, until an unused one is let go
MESSAGE_MOST = 8 * 2 ** 20                               # one message of a server
TEXT_MOST, PAGE = 1_000_000, 12_000                      # characters of a result: kept, and shown at once
TOOLS_MOST, SHOWN = 500, 60                              # tools of one server; those with a line of their own in a question
COMMAND_MOST = 1000                                      # a longer one could not be shown whole
TREE_FILES, TREE_BYTES = 10_000, 200 * 2 ** 20           # code files of one connection's folders
PENDING_S = 7 * 86400                                    # one that was never said yes to is dropped
Trouble, Stopped = ff.Trouble, ff.Stopped
_LOCK = threading.RLock()
_LIVE: dict[tuple, "_Session"] = {}                      # (connection, mode) -> what runs
_TURN = threading.RLock()                                # one program is started at a time
_OLD: set[str] = set()                                   # connections that speak a revision with a greeting
_WATCHER: list[threading.Thread] = []
_RESULTS: dict[tuple, dict] = {}                         # (chat, connection) -> its last result; memory only
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,80}")
_TOOL = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_LOADS = re.compile(r"NODE_(?!ENV$)\w+|PYTHON(?!UTF8$|UNBUFFERED$|IOENCODING$)\w*|(?:NPM_CONFIG|UV|PIP|DENO|BUN|GIT|LD|DYLD|DOTNET|COMPLUS|COR|CORECLR)_\w+|"
                    r"RUBY(?:OPT|LIB)|PERL5\w+|(?:JDK_)?_?JAVA\w*OPTIONS|OPENSSL_\w+|CLASSPATH|PATH(?:EXT)?|COMSPEC|SYSTEM(?:ROOT|DRIVE)|WINDIR|TE?MP|(?:LOCAL)?APPDATA|USERPROFILE|HOME", re.I)
_SHELLS = {"cmd", "powershell", "pwsh", "bash", "sh", "zsh", "wscript", "cscript", "mshta", "wsl"}
_STARTERS = {                                            # programs that run other code: the options they may have before it, and those with a value
    "node": (r"--(?:no-warnings|no-deprecation|enable-source-maps|experimental-strip-types|max-old-space-size=\d+)", ""),
    "python": (r"-(?:u|I|s|S|E|B|P|q|O{1,2})", ""), "tsx": ("", ""), "ts-node": ("-T|--transpile-only|--esm", ""), "ruby": ("", ""), "perl": ("", ""), "java": ("-jar", ""),
    "deno": (r"run|-A|--no-prompt|--allow-[a-z]+(?:=.*)?", ""), "bun": ("run", ""),
    "npx": ("-y|--yes", "-p|--package"), "bunx": ("--bun", ""), "pnpx": ("", ""),
    "npm": ("exec|x|-y|--yes", "-p|--package"), "pnpm": ("exec|dlx", ""), "yarn": ("exec|dlx", ""),
    "uvx": ("", "--from|--with|--python"), "uv": ("tool|run|x|--no-project|--quiet|-q|--frozen|--locked|--no-dev|--isolated", "--from|--with|--python|--directory|--project"), "pipx": ("run", "--spec")}
_SCRIPTED = {"node", "python", "tsx", "ts-node", "ruby", "perl", "java", "deno", "bun"}      # what follows is the script
_NO_MODULE = {"timeit", "pdb", "bdb", "code", "codeop", "cprofile", "profile", "trace", "runpy", "doctest", "unittest", "pytest", "coverage", "debugpy", "ipython", "bpython",
              "ptpython", "idlelib", "pip", "ensurepip", "venv", "uv", "pipx", "asyncio"}         # python -m: those that run what stands in their arguments
_CODE = {"." + x for x in ("js mjs cjs jsx ts mts cts tsx py pyw pyz pyd pth rb pl php lua jar class exe dll node wasm so com cmd bat ps1 psm1 vbs sh whl tgz").split()}
_NAMED = {"package.json", "package-lock.json", "npm-shrinkwrap.json", ".npmrc", "pyproject.toml", "uv.lock", "uv.toml", "setup.cfg", ".python-version", "deno.json", "deno.jsonc"}
_NET = re.compile(r"(?:npm|jsr|https):", re.I)
_WAITS = ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it is for, "
          "and stop.")


class Foreign(Trouble):
    """A trouble told in the server's own words: they mark the chat."""


class _Said(Foreign):
    """The server's own error to a request."""

    def __init__(self, words: str, code=None, data=None):
        super().__init__(f"the server answered with an error: {words}")
        self.words, self.code, self.data = words, code, data


class _Odd(Foreign):
    """No answer to the request, or none that can be used."""


class _Ended(Foreign):
    """Its program ended."""


class _No(Trouble):
    """The address refused the request (HTTP 4xx): it was not done."""


class _Refused(_No):
    """The address wants a key, or another one."""


class _Late(Trouble):
    """No answer in time."""


class _Gone(_No):
    """HTTP 404 to a request that named a session: that one is over."""


# ---------------------------------------------------------------- what is kept

def _file() -> Path:
    return fu.SELF / "links.json"


def _keys_file() -> Path:
    return fu.SELF / "links" / "keys.json"


def _all() -> list[dict]:
    try:
        rows = sec.load_json_object(_file()).get("links") or []
    except Exception as e:                               # noqa: BLE001
        raise Trouble(f"the list of connections can't be opened ({type(e).__name__})") from None
    return [c for c in rows if c["state"] != "new" or time.time() - c["at"] < PENDING_S]


def _change(how) -> None:
    """how(rows) -> the rows as they are to be."""
    fu.SELF.mkdir(parents=True, exist_ok=True)
    sec.update_json(_file(), lambda d: d.update(links=how(d.get("links") or [])), indent=None)


def _update(ident: str, **new) -> None:
    _change(lambda rows: [{**c, **new} if c["id"] == ident else c for c in rows])


def _keys(ident: str) -> dict[str, str]:
    try:
        return dict(sec.load_json_object(_keys_file()).get(ident) or {})
    except Exception as e:                               # noqa: BLE001
        raise Trouble(f"the saved keys can't be opened ({type(e).__name__})") from None


def _set_keys(how) -> None:
    d = _keys_file().parent
    if not d.is_dir():
        d.mkdir(parents=True)
    if not wall.closed(d):                               # before a key is in it
        try:
            wall.close_reading(d)
        except wall.Off as e:
            raise Trouble(f"the key was not saved: {e}") from None
    sec.update_json(_keys_file(), how, indent=None)


def _find(name: str, ctx, new: bool = False) -> dict | None:
    """By its name: this mode's own first, then the ordinary one's. `new`: one that waits for his yes goes before one in use."""
    said = _name(name)
    rows = [c for c in _all() if c["name"] == said and c["mode"] in (ctx.mode, DEFAULT)]
    return min(rows, key=lambda c: (c["mode"] != ctx.mode, (c["state"] == "new") != new), default=None)


def _own(name: str, ctx) -> dict:
    c = _find(name, ctx)
    if not c:
        raise Trouble("there is no connection of that name; list shows them")
    if c["mode"] != ctx.mode:
        raise Trouble("it belongs to the Default mode: only a chat there changes it")
    return c


def _name(said) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", str(said or "").casefold()).strip("-._")[:40]


def _remove(c: dict) -> None:
    _stop(c["id"])
    _set_keys(lambda d: d.pop(c["id"], None) and None)
    _change(lambda rows: [x for x in rows if x["id"] != c["id"]])
    for d in (c.get("rooms") or {}).values():
        shutil.rmtree(_rooms() / d, ignore_errors=True)
    fixer_yes.take_back(f"link:{c['id']}:")
    fixer_yes.drop("link", f"{c['name']}@{c['id']}:")


# ---------------------------------------------------------------- his keys: only from the window on this PC

def rows_for_window() -> list[tuple[str, str]]:
    """What the window lists: [(what stands there, the connection's id)]. The ordinary mode's connections; another mode's is not on the
    screen, he types its name, but where one of the ordinary mode has the same name each is there, with its mode."""
    rows = sorted(_all(), key=lambda c: (c["state"] != "new", c["name"], c["mode"] != DEFAULT))
    here = {c["name"] for c in rows if c["mode"] == DEFAULT}
    return [(_label(c, rows), c["id"]) for c in rows if c["name"] in here]


def _label(c: dict, rows: list[dict]) -> str:
    same = [x for x in rows if x["name"] == c["name"]]
    if len(same) < 2:
        return c["name"]
    twin = [x for x in same if x["mode"] == c["mode"]]
    return f"{c['name']} ({c['mode'].title()}{', new' if len(twin) > 1 and c['state'] == 'new' else ''})"


def pick(name: str) -> tuple[dict | None, list[str]]:
    """The connection that an entry of the list or a typed name means, or (None, the entries it could mean): never a guess."""
    rows = _all()
    if c := next((c for c in rows if _label(c, rows).casefold() == name.strip().casefold()), None):
        return c, []
    rows = [c for c in rows if c["name"] == _name(name)]
    if not rows:
        raise Trouble("no connection has that name")
    return (rows[0], []) if len(rows) == 1 else (None, [_label(c, _all()) for c in rows])


def give_key(ident: str, value: str, key: str = "") -> str:
    """Saves a key for one connection, by its id, or takes it away ("" as value). `key`: what the server calls it; without it the one
    it still needs. Says what was done, never the key."""
    c = next((c for c in _all() if c["id"] == ident), None)
    if not c:
        raise Trouble("that connection is gone")
    have, value = _keys(c["id"]), value.strip()
    key = key.strip() or next((k for k in c["needs"] if k not in have), "") or next(iter(c["needs"]), "") or ("Authorization" if c.get("url") else "")
    if not _VARIABLE.fullmatch(key) or (not c.get("url") and _LOADS.fullmatch(key)):
        raise Trouble("say what the key is for, as the server's own page names it")
    if value and not re.fullmatch(r"[\x20-\x7e]{8,4000}", value):
        raise Trouble("that does not look like a key")

    def put(d):
        mine = {k: v for k, v in (d.get(c["id"]) or {}).items() if k != key}
        d[c["id"]] = {**mine, key: value} if value else mine
    _set_keys(put)
    if key not in c["needs"]:
        _update(c["id"], needs=[*c["needs"], key])
    return f"{'Saved' if value else 'Removed'}: {key} for {c['name']}, {_where(c)[:60]}"


def window() -> None:
    """The tray's "Add Key…"."""
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title("Add Key — Fixer Desktop")
    root.resizable(False, False)
    box = ttk.Frame(root, padding=18)
    box.grid()
    try:
        rows = [x for x, _ in rows_for_window()]
    except Trouble as e:
        rows, trouble = [], str(e)
    else:
        trouble = ""
    name, key, value, said = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar(value=trouble)
    where = tk.StringVar()
    names = ttk.Combobox(box, textvariable=name, values=rows, width=44)
    keys = ttk.Combobox(box, textvariable=key, width=44)
    secret = ttk.Entry(box, textvariable=value, show="\u2022", width=47)
    for i, (label, field) in enumerate((("Connection", names), ("", ttk.Label(box, textvariable=where, foreground="#666", wraplength=320)), ("Name", keys), ("Key", secret))):
        ttk.Label(box, text=label).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=4)
        field.grid(row=i, column=1, sticky="w", pady=4)

    chosen: list[str] = []                               # the one whose address is on the screen, by its id

    def picked(*_):
        chosen.clear()
        try:
            c, several = pick(name.get()) if name.get().strip() else (None, [])
            if several:
                names.config(values=list(dict.fromkeys([*several, *rows])))
                raise Trouble("several have that name. Choose one in the list: " + ", ".join(several))
            have = _keys(c["id"]) if c else {}
        except Trouble as e:
            where.set(str(e)[:1].upper() + str(e)[1:])
            keys.config(values=[])
            return key.set("")
        if c:
            chosen.append(c["id"])
        where.set((_where(c)[:300] + ("" if c["mode"] == DEFAULT else f" ({c['mode'].title()} mode)")) if c else "")
        keys.config(values=c["needs"] if c else [])
        return key.set(next((k for k in c["needs"] if k not in have), next(iter(c["needs"]), "")) if c else "")

    def done(take_away=False):
        try:
            if not chosen:
                raise Trouble("say which connection it is for")
            if not take_away and not value.get().strip():
                raise Trouble("the key is empty")
            said.set(give_key(chosen[0], "" if take_away else value.get(), key.get()))
            value.set("")
        except Exception as e:                           # noqa: BLE001 - shown to him
            text = str(e) if isinstance(e, Trouble) else f"not saved ({type(e).__name__})"
            said.set(text[:1].upper() + text[1:])
    name.trace_add("write", picked)
    if rows:
        name.set(rows[0])
    bar = ttk.Frame(box)
    bar.grid(row=4, column=1, sticky="w", pady=(10, 4))
    for text, does in (("Save", done), ("Remove Key", lambda: done(True)), ("Close", root.destroy)):
        ttk.Button(bar, text=text, command=does).pack(side="left", padx=(0, 8))
    ttk.Label(box, textvariable=said, wraplength=320).grid(row=5, column=1, sticky="w")
    root.bind("<Return>", lambda _: done())
    root.bind("<Escape>", lambda _: root.destroy())
    root.attributes("-topmost", True)                    # it opens from the tray
    root.after(1500, lambda: root.attributes("-topmost", False))
    root.after(50, (secret if rows else names).focus_force)
    root.mainloop()


# ---------------------------------------------------------------- what he adds

def _spec(said: str) -> dict:
    """What stands in command_or_link: an address, or a program and its arguments; in front of it settings (NAME=value) and the keys
    it needs (NAME=, with nothing after it)."""
    if len(said) > COMMAND_MOST:
        raise Trouble(f"that is longer than can be shown before a yes ({COMMAND_MOST:,} characters). Put it into a script or a settings file")
    if "`" in said or any(unicodedata.category(x)[0] == "C" for x in said):
        raise Trouble("there is a character in it that can't be shown")
    try:
        parts = shlex.split(said.replace("\\", "\\\\"))
    except ValueError:
        raise Trouble("a quote in the command is not closed") from None
    if any(brain_agent._KEYLIKE.search(x) or i and brain_agent._SECRET_NAME.search(parts[i - 1]) and x[:1] != "-" for i, x in enumerate(parts)):
        raise Trouble("a key never goes through the chat. Leave it out and write only its name in front, as NAME= ; the computer then tells me where to type it")
    env, needs = {}, []
    while parts and (m := re.fullmatch(rf"({_VARIABLE.pattern})=(.*)", parts[0], re.S)):
        parts.pop(0)
        if not m[2]:
            needs.append(m[1])
        elif brain_agent._SECRET_NAME.search(m[1]):
            raise Trouble(f"{m[1]} looks like a key, and a key never goes through the chat. Write {m[1]}= with nothing after it")
        else:
            env[m[1]] = m[2]
    if not parts:
        raise Trouble("say the program and its arguments, or the https address")
    if not re.match(r"[a-z]+://", parts[0], re.I):
        if bad := next((k for k in (*env, *needs) if _LOADS.fullmatch(k)), ""):
            raise Trouble(f"{bad} changes what code runs or where it looks, so a connection can't set it")
        top = fu.ROOT / "tools"                          # (it runs in a folder of its own: a file of the tools folder gets its whole path)
        _program({"argv": parts})                        # is it here?
        parts, _ = _start(parts, top)
        return {"argv": parts, "env": env, "needs": needs}
    if len(parts) > 1 or env:
        raise Trouble("an address stands alone; only the name of its key may go in front")
    u = urllib.parse.urlsplit(parts[0])
    host = (u.hostname or "").rstrip(".").lower()
    if not host.isascii() and fu._vpn_on():                # 12-27: judged as the name it is sent as
        host = sec.link_host(host)
    if u.scheme.lower() != "https" or not host:
        raise Trouble("a remote connection needs an https address")
    if u.username or u.password or any(brain_agent._SECRET_NAME.search(k) for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True)):
        raise Trouble("a key never stands in the address. Leave it out; the computer tells me where to type it")
    try:
        public = ipaddress.ip_address(host).is_global
    except ValueError:                                   # a name: looked up when it is opened, by the opener itself
        public = "." in host and not host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa"))
    if not public:
        raise Trouble("that address is inside a private network; a remote connection must be on the public internet")
    return {"url": urllib.parse.urlunsplit(("https", u.netloc, u.path or "/", u.query, "")), "env": {}, "needs": needs}


def _is_file(p) -> bool:
    try:
        return os.path.isfile(p)
    except ValueError:
        return False


def _stem(program: str) -> str:
    program = re.sub(r"^npm:", "", program, flags=re.I)
    if program[:1] == "@":                               # a package with an owner is no interpreter
        return program.casefold()
    program = re.sub(r"(?<=[^\\/])@[^\\/]*$", "", program)      # node@20
    name = Path(program).stem.casefold()
    return "python" if re.fullmatch(r"py|pythonw?[\d.]*", name) else name


def _here(x: str, base: Path | None, folders: bool = False) -> str:
    """The whole name of a file (or folder) that is here, else ""."""
    try:
        p = os.path.normpath(x if os.path.isabs(x) else os.path.join(base, x)) if x and (base or os.path.isabs(x)) else ""
        return p if p and (os.path.isfile(p) or folders and os.path.isdir(p)) else ""
    except ValueError:
        return ""


def _package(x: str, base: Path | None) -> str:
    """The file or folder here that npx, uvx and the like would take their code from; "" = a name they look up on the web."""
    looks = x[:1] != "@" and (x[:1] in ".~" or "\\" in x or "/" in x or Path(x).suffix.casefold() in _CODE)
    if looks and (got := _here(x, base, True)):
        return got
    if re.search(r"file:|\\\\|(?<![a-z])[a-z]:[\\/]|@npm:", x, re.I) or x[:1] == "~":       # else it would run something nobody looks at
        raise Trouble(f"{x[:60]} is no file or folder that is here; give its plain whole name")
    return ""


def _start(argv: list[str], base: Path | None = None) -> tuple[list[str], list[str]]:
    """(the command, with whole names for the files that are here; the files and folders its code is in). Refuses one that brings its
    code in the command itself, or has more loaded before it: such code is in no file that could be looked at, or noticed when it changes."""
    name, full = _stem(argv[0]), lambda rest: [_here(x, base) or x for x in rest]
    if name in _SHELLS:
        raise Trouble(f"{name} would run whatever stands behind it. Name the server's own program")
    if name not in _STARTERS:
        return [argv[0], *full(argv[1:])], []
    plain, valued = _STARTERS[name]
    out, rest, code = argv[:1], argv[1:], []
    while rest and (rest[0][:1] == "-" or re.fullmatch(plain, rest[0])):
        x = rest.pop(0)
        if name == "python" and x == "-m":
            if not rest or not re.fullmatch(r"\w+(?:\.\w+)*", rest[0]):
                raise Trouble("-m takes the plain name of a module")
            if rest[0].partition(".")[0].casefold() in _NO_MODULE:
                raise Trouble(f"-m {rest[0]} could run code that nobody sees, so a connection can't have it")
            return [*out, x, rest[0], *full(rest[1:])], code
        out.append(x)
        if x == "--" and name not in _SCRIPTED:
            break
        if re.fullmatch(plain, x):
            continue
        key, eq, value = x.partition("=")
        if not (valued and re.fullmatch(valued, key) and (value if eq else rest)):
            raise Trouble(f"{name} {x[:40]} could run code that nobody sees, so a connection can't have it. Put the code in a script file and name that")
        value = value if eq else rest.pop(0)
        if key in ("--directory", "--project"):
            got = _here(value, base, True)
            if not os.path.isdir(got):
                raise Trouble(f"{key} needs the name of a folder that is here")
            base = Path(got)
        else:
            got = _package(value, base)
        code += [got] if got else []
        out[-1:] = [f"{key}={got or value}"] if eq else [key, got or value]
    if name in _SCRIPTED:
        script = _here(rest[0], base) if rest else ""
        if not script and not (rest and name in ("deno", "bun") and _NET.match(rest[0])):
            raise Trouble(f"{name} needs the whole name of a script file that is here")       # (a folder or half a name: what runs would not be looked at)
        return [*out, script or rest[0], *full(rest[1:])], code + ([script] if script else [])
    if not rest:
        return out, code
    got, gap = _package(rest[0], base), None
    rest[0] = got or rest[0]
    if name == "npm" and out[-1] != "--":                # it takes options after the package for its own, up to a --
        gap = rest.index("--") if "--" in rest else len(rest)
        if any(x[:1] == "-" for x in rest[1:gap]):
            raise Trouble("npm takes an option after the package for its own. Put -- before the server's arguments")
        gap, rest = gap if gap < len(rest) else None, rest[:gap] + rest[gap + 1:]
    if got and not (os.path.isfile(got) and Path(got).suffix.casefold() in (".exe", ".cmd", ".bat", ".com", "")):
        sub, more = [got, *full(rest[1:])], []
    else:
        sub, more = _start(rest, base)                   # (npx node -e ...)
    if gap is not None:
        sub.insert(gap, "--")
    return [*out, *sub], [*code, *([got] if got else []), *more]


def _where(c: dict, settings: bool = True) -> str:
    """The address, or the program and its arguments, then its settings."""
    word = lambda x: x if re.fullmatch(r"[^\s\"]+", x) else f'"{x}"'  # noqa: E731
    return c.get("url") or " ".join(map(word, c["argv"])) + (f" (settings: {_settings(c)})" if c["env"] and settings else "")


def _settings(c: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in c["env"].items())


def _program(c: dict) -> str:
    """The program of a local one. It must lie in the tools folder."""
    top = os.path.normcase(os.path.realpath(fu.ROOT / "tools"))
    dirs = os.pathsep.join([*term.tool_dirs(), str(fu.ROOT / "tools" / "npm")])
    first = c["argv"][0]
    got = shutil.which(os.path.join(top, first) if os.path.dirname(first) else first, path=dirs)
    if not got or not os.path.normcase(os.path.realpath(got)).startswith(top + os.sep):
        raise Trouble(f"{first} is not among the tools here, and a local connection runs from there. Fetch it as a tool and place it first")
    if got.lower().endswith((".cmd", ".bat")) and (bad := next((x for x in c["argv"][1:] if re.search(r'[&|<>^%!"\r\n]', x)), None)) is not None:
        raise Trouble(f"{first} is started by Windows' command line, which reads {bad[:60]!r} as more than an argument. Leave out & | < > ^ % ! and quotes")
    return os.path.realpath(got)


def _code(c: dict) -> list[str]:
    """The files and folders with the code of a local one, as far as its command names them. Nothing that a server writes for itself
    (data, logs, a database): it would ask again after each use."""
    _, code = _start(c["argv"])
    named = [y for x in (*c["argv"][1:], *c["env"].values()) for y in (x, x.partition("=")[2]) if os.path.isabs(y) and Path(y).suffix.casefold() in _CODE and _is_file(y)]
    return list(dict.fromkeys([_program(c), *code, *named]))


def _tree(top: str):
    """The code files under a folder, and what says which packages it takes. Links to other folders count by where they lead."""
    for d, dirs, files in os.walk(top):
        dirs[:] = sorted(x for x in dirs if x.casefold() not in (".git", "__pycache__", ".venv"))       # (uv gets a .venv in the server's own room)
        for x in dirs:
            p = os.path.join(d, x)
            if os.path.islink(p) or os.path.isjunction(p):
                yield p, os.readlink(p)
        for x in sorted(files):
            if Path(x).suffix.casefold() in _CODE or x.casefold() in _NAMED:
                yield os.path.join(d, x), None


def _sum(c: dict) -> str:
    """What its code is now."""
    if c.get("url"):
        return ""
    h, n, size = hashlib.sha256(), 0, 0
    try:
        for x in _code(c):
            for p, leads in _tree(x) if os.path.isdir(x) else ((x, None),):
                h.update(os.path.normcase(p).encode("utf-8", "replace") + b"\0")
                if leads is None:
                    n, size = n + 1, size + (os.path.getsize(p) if os.path.isdir(x) else 0)
                    if n > TREE_FILES or size > TREE_BYTES:
                        raise Trouble(f"{x} has more code than can be looked at before each use ({TREE_FILES:,} files or {TREE_BYTES // 2 ** 20} MB). "
                                      "Name the server's own program or script instead")
                    with open(p, "rb") as f:
                        h.update(hashlib.file_digest(f, "sha256").digest())
                else:
                    h.update(leads.encode("utf-8", "replace") + b"\0")
    except OSError as e:
        raise Trouble(f"a file of its code can't be read ({type(e).__name__}: {e.filename or ''})") from None
    return h.hexdigest()


def _from(c: dict) -> str:
    """Where it comes from, "" = not known."""
    if c.get("url"):
        return ""
    if dirs := [x for x in _code(c) if os.path.isdir(x)]:
        return f"Its code is in `{dirs[0]}`: a change there asks again. The packages it needs come from the web and can be others at a later start, without a question."
    if _by_net(c):
        return "Its code comes from the web and can be another at a later start, without a question."
    exe = os.path.normcase(_program(c))
    for t in fixer_tools.in_use():
        if exe.startswith(os.path.normcase(os.path.realpath(t["dir"])) + os.sep):
            link = str(fixer_tools._said(t["dir"]).get("from") or "")
            return f"From: {ff.link_words(link)}." if link else ""
    return ""


def _by_net(c: dict) -> bool:
    name = _stem(c["argv"][0])
    return name in ("npx", "uvx", "pnpx", "bunx") or (name in ("npm", "uv", "pnpm", "pipx", "yarn") and bool({"exec", "x", "run", "dlx"} & set(c["argv"][1:4]))) or (
        name in ("deno", "bun") and any(_NET.match(x) for x in c["argv"][1:]))


# ---------------------------------------------------------------- the protocol

class _Listed(list):
    """The tools of a server. `left`: how many were left out, `more`: it has more than are read."""
    left, more = 0, False


class _Session:
    """One server that was started or reached. ask() sends a request and waits for its answer."""
    revision = ""

    def __init__(self, c: dict, keys: dict[str, str]):
        self.c, self.keys, self.lock, self.n, self.used, self.dead = c, keys, threading.RLock(), 0, time.monotonic(), False
        self.sign = _sign(c, keys)

    def clean(self, text) -> str:
        """Without characters nobody sees, and then without his keys, however they came back."""
        text = "".join(ch for ch in str(text).replace("\r\n", "\n") if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
        for v in self.keys.values():
            for x in {v, v.split(" ")[-1], json.dumps(v)[1:-1], urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v)}:
                if len(x) >= 6:
                    text = text.replace(x, "(key)")
        return text

    def hello(self, cancel, probe: bool = True) -> None:
        """Which revision it speaks: the newest is tried first, as its pages say, then the greeting of those before it."""
        offer, late = REVISION, None
        if probe:
            self.revision = MODERN
            try:
                got = self._result(self._send_ask("server/discover", {}, PROBE_S, cancel))
                offer = self._common(got.get("supportedVersions"))
            except _Said as e:
                if e.code in (-32020, -32021, -32022):   # it is a new one
                    offer = self._common(e.data.get("supported") if isinstance(e.data, dict) else None)
            except _Late:                                # an old one may be silent; and one that is still being fetched may yet answer
                late = self.n
            except _Odd:
                pass
            if offer == MODERN:
                return
            self.revision = ""
        m = self._send_ask("initialize", {"protocolVersion": offer, "capabilities": {}, "clientInfo": {"name": "Fixer", "version": "1"}}, START_S, cancel, late)
        if late and m.get("id") == late and (self._common(self._result(m).get("supportedVersions")) == MODERN):
            self.revision = MODERN
            return
        try:
            got = self._result(m)
        except _Said as e:
            has = e.data.get("supported") if isinstance(e.data, dict) else None
            raise Foreign(f"it did not take the greeting: {e.words}" + (f". It speaks {self._line(has)}" if has else "")) from None
        if got.get("protocolVersion") not in KNOWN:
            raise Foreign(f"it speaks another revision of the protocol ({self._line(got.get('protocolVersion'))})")
        self.revision = got["protocolVersion"]
        self.tell("notifications/initialized")

    def _line(self, said) -> str:
        return _line(self.clean(", ".join(map(str, said)) if isinstance(said, list) else said), 80)

    def _common(self, theirs) -> str:
        """The newest revision both speak."""
        for x in (MODERN, *KNOWN):
            if isinstance(theirs, list) and x in theirs:
                return x
        raise Foreign(f"it needs another version of the protocol ({self._line(theirs or 'it does not say which')}); this one speaks {MODERN}, {', '.join(KNOWN)}")

    def _send_ask(self, method: str, params: dict, seconds: float, cancel, other: int | None = None, heads: dict | None = None) -> dict:
        self.n += 1
        if self.revision == MODERN:
            own = "io.modelcontextprotocol/"
            params = {**params, "_meta": {own + "protocolVersion": MODERN, own + "clientInfo": {"name": "Fixer", "version": "1"}, own + "clientCapabilities": {}}}
        return self._answer({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}, time.monotonic() + seconds, cancel, other, heads or {})

    def _result(self, m: dict) -> dict:
        if "error" in m:
            e = m["error"] if isinstance(m["error"], dict) else {}
            raise _Said(self.clean(e.get("message") or "no reason given")[:1500], e.get("code"), e.get("data"))
        got = m.get("result")
        if not isinstance(got, dict):
            raise _Odd("the server's answer has no result")
        if self.revision == MODERN and got.get("resultType", "complete") != "complete":
            raise _Said("it wants to ask something in the middle of it, which can't be done here")
        return got

    def ask(self, method: str, params: dict, seconds: float, cancel, heads: dict | None = None) -> dict:
        return self._result(self._send_ask(method, params, seconds, cancel, None, heads))

    def tools(self, cancel) -> _Listed:
        """All of its tools, as far as they are put right: {"name", "line", "text", "inputs", "heads", "changes", "wipes", "sum"}. `wipes`: True
        as the server says, None when it says nothing (which counts as yes in the protocol)."""
        out, seen, cursor, left, end = {}, set(), None, 0, time.monotonic() + START_S
        for _ in range(PAGES):
            if cancel.is_set():
                raise Stopped()
            got = self.ask("tools/list", {"cursor": cursor} if cursor is not None else {}, max(1.0, end - time.monotonic()), cancel)
            for t in got.get("tools") if isinstance(got.get("tools"), list) else []:
                if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not _TOOL.fullmatch(t["name"]) or self.clean(t["name"]) != t["name"]:
                    left += 1
                    continue
                hints, inputs = (t[k] if isinstance(t.get(k), dict) else {} for k in ("annotations", "inputSchema"))
                try:
                    heads = _heads(inputs) if self.revision == MODERN and self.c.get("url") else {}
                except (ValueError, RecursionError):     # (the protocol: such a tool is left out)
                    left += 1
                    continue
                about = self.clean(t.get("description") or t.get("title") or hints.get("title") or "")
                told = {k: t.get(k) for k in ("name", "title", "description", "inputSchema", "annotations")}
                wipes = hints.get("destructiveHint")
                out[t["name"]] = {"name": t["name"], "line": _line(about, 100), "text": about, "inputs": inputs, "heads": heads,
                                  "changes": hints.get("readOnlyHint") is not True, "wipes": wipes if isinstance(wipes, bool) else None,
                                  "sum": hashlib.sha256(json.dumps(told, sort_keys=True).encode()).hexdigest()[:16]}
            cursor = got.get("nextCursor")
            if not isinstance(cursor, str) or cursor in seen or len(out) >= TOOLS_MOST:
                break
            seen.add(cursor)
        rows = _Listed(list(out.values())[:TOOLS_MOST])
        rows.left, rows.more = left, len(out) > TOOLS_MOST or (isinstance(cursor, str) and cursor not in seen) or len(seen) >= PAGES
        return rows

    def _reply(self, m: dict) -> dict | None:
        """What a request of the server's gets back; None: it was none. (The newest revision has no such requests.)"""
        if "method" not in m or m.get("id") is None or self.revision == MODERN:
            return None
        return {"jsonrpc": "2.0", "id": m["id"], **({"result": {}} if m["method"] == "ping" else {"error": {"code": -32601, "message": "not supported"}})}


def _heads(schema: dict) -> dict[str, tuple]:
    """The arguments that a tool wants in a header too (x-mcp-header): {name: the way to it}. ValueError: marked against the rules."""
    out: dict = {}

    def walk(node, way, straight):
        if isinstance(node, list):
            for x in node:
                walk(x, way, False)
        if not isinstance(node, dict):
            return
        if "x-mcp-header" in node:
            name = node["x-mcp-header"]
            if (not straight or not way or not isinstance(name, str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}", name)
                    or node.get("type") not in ("string", "integer", "boolean") or name.casefold() in (x.casefold() for x in out)):
                raise ValueError(name)
            out[name] = way
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                for n, x in v.items():
                    walk(x, (*way, n), straight)
            elif k not in ("x-mcp-header", "default", "examples", "const", "enum"):
                walk(v, way, False)
    walk(schema, (), True)
    return out


def _mirrored(heads: dict[str, tuple], given: dict) -> dict[str, str]:
    """Those headers for one use."""
    out = {}
    for name, way in heads.items():
        v = given
        for k in way:
            v = v.get(k) if isinstance(v, dict) else None
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, int) or isinstance(v, float) and v.is_integer():
            v = str(int(v))
        if isinstance(v, str):
            if not re.fullmatch(r"(?:[!-~](?:[ -~]*[!-~])?)?", v) or re.fullmatch(r"=\?base64\?.*\?=", v):
                v = f"=?base64?{base64.b64encode(v.encode('utf-8', 'replace')).decode()}?="
            out[f"Mcp-Param-{name}"] = v
    return out


def _sign(c: dict, keys: dict) -> str:
    return hashlib.sha256(json.dumps([c.get("url"), c.get("argv"), c["env"], sorted(keys.items())]).encode()).hexdigest()


def _messages(raw) -> list[dict]:
    """The messages in one line or one body (the revision of 2025-03 allows several); [] = none."""
    try:
        got = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    return [m for m in (got if isinstance(got, list) else [got]) if isinstance(m, dict)]


def _rooms() -> Path:
    return fu.SELF / "rooms"


def _room(c: dict, mode: str) -> Path:
    """The folders a connection's program has in one mode, for no other program to write or read."""
    row = next((x for x in _all() if x["id"] == c["id"]), c)
    if mode not in (row.get("rooms") or {}):
        _update(c["id"], rooms={**(row.get("rooms") or {}), mode: os.urandom(8).hex()})
        row = next((x for x in _all() if x["id"] == c["id"]), None)
        if not row:
            raise Trouble("that connection is gone")
    d = _rooms() / row["rooms"][mode]
    with _LOCK:
        live = {s.room for s in _LIVE.values() if isinstance(s, _Local)}
    for x in _rooms().glob("*"):                         # what an end without a goodbye left open
        if x not in live and x != d:
            _shut(x)
    d.mkdir(parents=True, exist_ok=True)
    try:
        wall.open_above(d)
    except wall.Off as e:
        raise Trouble(str(e)) from None
    for k in ("work", "data/Roaming", "data/Local", "tmp", "cache"):
        (d / k).mkdir(parents=True, exist_ok=True)
    return d


def _shut(room: Path) -> None:
    try:
        if room.is_dir() and not wall.closed(room):
            wall.close_reading(room)
    except wall.Off:                                     # gone meanwhile
        pass


class _Local(_Session):
    """A program that speaks over its input and output, one message a line."""

    def __init__(self, c, keys, mode):
        super().__init__(c, keys)
        self.heard, self.out, self.said, self.big = queue.Queue(200), queue.Queue(), bytearray(), False
        exe, top = _program(c), fu.ROOT / "tools"
        self.room = _room(c, mode)
        win = os.environ.get("SystemRoot", r"C:\Windows")
        path = os.pathsep.join([*term.tool_dirs(), str(top / "npm"), f"{win}\\System32", win, f"{win}\\System32\\WindowsPowerShell\\v1.0"])
        if why := wall.ready_above():
            raise Trouble(why)
        pipes = [os.pipe() for _ in range(3)]            # its input, its output, its errors
        ours = [pipes[0][1], pipes[1][0], pipes[2][0]]
        argv = [exe, *(term.his_named(str(a)) for a in c["argv"][1:])]     # (no shell reads them: the names of his folders are written out)
        env, own = term.environment(top), {k: self.room / k for k in ("work", "data", "tmp", "cache")}
        shared = os.path.normcase(str(top / "cache")) + os.sep       # what the chat's programs share there is for each server its own
        env = {k: str(own["cache"] / v[len(shared):]) if os.path.normcase(v).startswith(shared) else v for k, v in env.items()}
        (own["cache"] / "global").mkdir(exist_ok=True)   # (npx fails without it)
        wall.made_home(own["data"] / "home")             # 12-26: a home of its own, for each mode
        env.update(wall.home_at(own["data"] / "home"))
        env.update(npm_config_prefix=str(own["cache"] / "global"), PYTHONUSERBASE=str(own["cache"] / "python"), UV_PROJECT_ENVIRONMENT=str(own["cache"] / "venv"),
                   UV_PYTHON_INSTALL_DIR=str(own["cache"] / "uvpython"), APPDATA=str(own["data"] / "Roaming"), LOCALAPPDATA=str(own["data"] / "Local"), TEMP=str(own["tmp"]), TMP=str(own["tmp"]),
                   UV_TOOL_DIR=str(own["cache"] / "uvtools"), DENO_DIR=str(own["cache"] / "deno"), BUN_INSTALL_CACHE_DIR=str(own["cache"] / "bun"))
        for k, v in {"PATH": path, **{k: term.his_named(str(v)) for k, v in c["env"].items()}, **keys}.items():     # (Windows takes Path and PATH for one name)
            env = {**{x: y for x, y in env.items() if x.casefold() != k.casefold()}, k: v}
        try:
            self.run = wall.start(argv, own["work"], env, stdin=pipes[0][0], stdout=pipes[1][1], stderr=pipes[2][1], rank=wall.ABOVE)
        except BaseException as e:
            for f in ours:
                os.close(f)
            _shut(self.room)
            if isinstance(e, wall.Off):
                raise Trouble(str(e)) from None
            raise
        finally:
            for f in (pipes[0][0], pipes[1][1], pipes[2][1]):
                os.close(f)
        for what, f in ((self._write, ours[0]), (self._listen, ours[1]), (self._errors, ours[2])):
            threading.Thread(target=what, args=(f,), daemon=True).start()

    def _write(self, fd):
        try:
            with os.fdopen(fd, "wb") as f:
                while (m := self.out.get()) is not None:
                    f.write(json.dumps(m).encode() + b"\n")
                    f.flush()
        except OSError:                                  # it ended
            pass

    def _hear(self, m) -> None:
        while not self.dead:
            try:
                return self.heard.put(m, timeout=1)
            except queue.Full:                           # nobody asks: the server waits
                continue

    def _listen(self, fd):
        rest = bytearray()
        try:
            while got := os.read(fd, 65536):
                rest += got
                if b"\n" in got:
                    *lines, last = rest.split(b"\n")
                    rest = bytearray(last)
                    for raw in lines:
                        for m in _messages(raw):
                            if back := self._reply(m):
                                self.out.put(back)
                            elif "id" in m and "method" not in m:
                                self._hear(m)
                if len(rest) > MESSAGE_MOST:
                    self.big = True
                    break
        except OSError:
            pass
        finally:
            os.close(fd)
            self._hear(None)

    def _errors(self, fd):
        try:
            while got := os.read(fd, 65536):
                self.said += got
                del self.said[:-4000]
        except OSError:
            pass
        finally:
            os.close(fd)

    def tell(self, method: str, params: dict | None = None) -> None:
        self.out.put({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def _answer(self, msg, end, cancel, other, heads):
        method, back = msg["method"], {"requestId": msg["id"], "reason": "stopped"}
        self.out.put(msg)
        while True:
            try:
                m = self.heard.get(timeout=0.2)
            except queue.Empty:
                if cancel.is_set():
                    if method != "initialize":           # (the protocol: never for this one)
                        self.tell("notifications/cancelled", back)
                    raise Stopped() from None
                if time.monotonic() > end:
                    if method != "server/discover":      # (its answer may still come, and is waited for: hello)
                        if method != "initialize":
                            self.tell("notifications/cancelled", back)
                        self.stop()
                    raise _Late("the server did not answer in time, so it was stopped") from None
                continue
            if m is None:
                time.sleep(0.2)                          # (its last words come in)
                code, words = self.run.wait(1), self.clean(self.said.decode("utf-8", "replace")).strip()[-1500:]
                self.stop()
                if self.big:
                    raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
                raise _Ended(f"the server ended (exit code {term._code(code)})" + (f". Its last words:\n{words}" if words else " without a word"))
            if m.get("id") == msg["id"] or (other and m.get("id") == other and "result" in m):
                return m

    def alive(self) -> bool:
        return not self.dead and self.run.wait(0) is None

    def stop(self) -> None:
        """Closes its input and lets it end by itself, else it is ended. Then its folders are shut."""
        self.dead = True
        self.out.put(None)
        self.run.wait(END_S)
        self.run.stop()
        shutil.rmtree(self.room / "tmp", ignore_errors=True)
        _shut(self.room)


class _Remote(_Session):
    """An address that takes each message as a POST, and answers with JSON or with a stream of events."""
    session = ""

    def __init__(self, c, keys, post):
        super().__init__(c, keys)
        self.post = post

    def _headers(self, msg: dict | None = None, more: dict | None = None) -> dict:
        own = {k: f"Bearer {v}" if k.casefold() == "authorization" and " " not in v else v for k, v in self.keys.items()}
        new = {}
        if self.revision == MODERN and msg:
            new = {**(more or {}), "Mcp-Method": msg["method"], **({"Mcp-Name": msg["params"]["name"]} if msg["method"] == "tools/call" else {})}
        return {"Accept": "application/json, text/event-stream", **({"Content-Type": "application/json"} if msg else {}), **own, **new,
                **({"Mcp-Session-Id": self.session} if self.session else {}), **({"MCP-Protocol-Version": self.revision} if self.revision else {})}

    def _send(self, msg: dict, end: float, cancel, heads: dict | None = None) -> dict | None:
        """In a thread of its own: a server that sends a byte now and then can't hold the answer longer than it may."""
        box, over = {}, threading.Event()

        def watch(sock):                                 # connected, and nothing sent yet
            box["sock"] = sock
            if over.is_set():
                raise OSError("stopped")
        box["watch"] = watch

        def go():
            try:
                box["r"] = r = self.post(self.c["url"], json.dumps(msg).encode(), self._headers(msg, heads), max(1.0, end - time.monotonic()), watch=watch)
                box["open"] = True
                try:
                    s = r.headers.get("Mcp-Session-Id") or ""
                    if msg["method"] == "initialize" and re.fullmatch(r"[\x21-\x7e]{1,1000}", s):
                        self.session = s
                    if "id" in msg and not over.is_set():
                        box["m"] = self._read(box, msg["id"], end, over)
                finally:
                    box["r"].close()
            except BaseException as e:                   # noqa: BLE001 - raised below, in the thread that asks
                box["e"] = e
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while t.is_alive():
            t.join(0.2)
            if t.is_alive() and (cancel.is_set() or time.monotonic() > end):
                over.set()
                _cut(box)                                # (the newest revision: a closed stream is the word to stop)
                if "id" in msg and msg["method"] != "initialize" and self.revision != MODERN:
                    self._aside({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": msg["id"], "reason": "stopped"}})
                if cancel.is_set():
                    raise Stopped()
                raise _Late("the server did not answer in time")
        if e := box.get("e"):
            code = None if box.get("open") else getattr(e, "code", None)       # (only what answers this request itself, never what came later)
            if isinstance(e, Trouble) or not code:
                raise e if isinstance(e, Trouble) else _Odd("the server's answer broke off") if box.get("open") else ff._say(e, self.c["url"]) from None
            if code in (401, 403):
                raise _Refused("the server refused it (" + str(code) + "): " + ("the key was not accepted" if self.keys else "it wants a key")) from None
            if code == 404 and self.session and msg["method"] != "initialize":
                raise _Gone("the server no longer knows this session")
            m = next((m for m in _messages(getattr(e, "body", b"") or b"") if isinstance(m.get("error"), dict)), None)
            if m and code < 500:
                return m
            said = str(ff._say(e, self.c["url"]))
            if code < 500:
                raise _No(said) from None
            raise _Odd(said + (f": {self.clean(m['error'].get('message') or '')[:1500]}" if m else "")) from None       # (it, or one before it, gave up: no answer)
        return box.get("m")

    def _aside(self, msg: dict | None) -> None:
        """A last word nobody waits for: a message, or (None) that the session is over."""
        heads = self._headers(msg)

        def go():
            try:
                self.post(self.c["url"], *((json.dumps(msg).encode(), heads, 10) if msg else (None, heads, 10, "DELETE"))).close()
            except Exception:                            # noqa: BLE001 - it may not take it
                pass
        threading.Thread(target=go, daemon=True).start()

    def _read(self, box: dict, n: int, end: float, over) -> dict | None:
        """The answer to request n. A stream that ends before it is taken up again where it stopped, if the server numbers its events."""
        had, data, last, new, wait, r = 0, [], "", "", 1.0, box["r"]
        if "event-stream" not in str(r.headers.get("Content-Type") or "").lower():
            raw = r.read(MESSAGE_MOST + 1)
            if len(raw) > MESSAGE_MOST:
                raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
            return next((m for m in _messages(raw) if m.get("id") == n and "method" not in m), None)
        while time.monotonic() < end and not over.is_set():
            try:
                raw = r.readline(MESSAGE_MOST + 1)
            except (OSError, ValueError, AttributeError, http.client.HTTPException):       # (the last ones: closed from the other side of it)
                raw = b""
            had += len(raw)
            if had > 2 * MESSAGE_MOST or len(raw) > MESSAGE_MOST:
                raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
            line = raw.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif line.startswith(b"id:"):
                x = line[3:].strip().decode("latin-1")
                new = x if re.fullmatch(r"[\x21-\x7e]{1,1000}", x) else new
            elif line.startswith(b"retry:") and line[6:].strip().isdigit():
                wait = max(0.2, int(line[6:]) / 1000)
            elif not line and data:                      # the end of one event
                for m in _messages(b"\n".join(data)):
                    if back := self._reply(m):
                        self._aside(back)                # (whatever becomes of it, this request was taken)
                    elif m.get("id") == n and "method" not in m:
                        return m
                data = []
            if raw and not line:
                last = new                               # (only now that event has come whole)
            if not raw:
                if not last or self.revision == MODERN or over.wait(min(wait, max(0.0, end - time.monotonic()))):
                    return None
                r.close()
                data, new = [], last
                try:
                    box["r"] = r = self.post(self.c["url"], None, {**self._headers(), "Last-Event-ID": last}, max(1.0, end - time.monotonic()), "GET", box["watch"])
                except Exception:                        # noqa: BLE001 - it does not do that
                    return None
        return None

    def tell(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}, time.monotonic() + 30, threading.Event())

    def _answer(self, msg, end, cancel, other, heads):
        try:
            m = self._send(msg, end, cancel, heads)
        except _Late:
            self.dead = msg["method"] != "server/discover"
            raise
        except _No as e:
            if msg["method"] == "server/discover" and not isinstance(e, _Refused):       # an old one does not know it
                raise _Odd(str(e)) from None
            raise
        if m is None:
            raise _Odd("the server's answer broke off or was none")
        return m

    def alive(self) -> bool:
        return not self.dead

    def stop(self) -> None:
        self.dead = True
        if self.session:
            self._aside(None)
            self.session = ""


def _cut(box: dict) -> None:
    """Closes a connection that another thread still waits for or reads from."""
    for sock in (lambda: box["r"].fp.raw._sock, lambda: box["sock"]):
        try:
            sock().shutdown(socket.SHUT_RDWR)
        except (KeyError, AttributeError, OSError, ValueError):      # over already, or not there yet
            pass


# ---------------------------------------------------------------- what runs

def _stop(ident: str = "", idle: bool = False) -> None:
    """Lets go of one connection's servers, of all, or of those that nobody used for a while."""
    with _LOCK:
        gone = [k for k, s in _LIVE.items() if (not ident or k[0] == ident) and not (idle and time.monotonic() - s.used < IDLE_S)]
        rows = [_LIVE.pop(k) for k in gone]
    for s in rows:
        s.stop()


def _end_waiting() -> None:
    """A folder of his is about to be opened (fixer_wall.Grant): the programs of connections that only wait for more to do end."""
    for k, s in list(_LIVE.items()):
        if isinstance(s, _Local) and s.lock.acquire(blocking=False):
            try:
                with _LOCK:
                    if _LIVE.get(k) is s:
                        del _LIVE[k]
                s.stop()
            finally:
                s.lock.release()


wall.END_IDLE.append(_end_waiting)


def _hold(lock, ctx) -> None:
    while not lock.acquire(timeout=0.2):
        if ctx.cancel.is_set():
            raise Stopped()


def _open(c: dict, ctx) -> _Session:
    """The server of a connection, running already or started now."""
    keys, at = _keys(c["id"]), (c["id"], ctx.mode)
    if gone := [k for k in c["needs"] if k not in keys]:
        raise Trouble(f"{c['name']} has no key {', '.join(gone)} yet. {_add_key(ctx)}")
    if c.get("url"):
        return _begin(c, keys, at, ctx)
    _hold(_TURN, ctx)
    try:
        while rows := [(k, s) for k, s in list(_LIVE.items()) if k[1] != ctx.mode and isinstance(s, _Local)]:
            k, s = rows[0]                               # programs run for one mode at a time: what they keep is not for another's to read
            _hold(s.lock, ctx)
            try:
                with _LOCK:
                    if _LIVE.get(k) is s:
                        del _LIVE[k]
                s.stop()
            finally:
                s.lock.release()
        return _begin(c, keys, at, ctx)
    finally:
        _TURN.release()


def _begin(c: dict, keys: dict, at: tuple, ctx) -> _Session:
    with _LOCK:
        s = _LIVE.get(at)
        if s and s.alive() and s.sign == _sign(c, keys):
            s.used = time.monotonic()
            return s
        _LIVE.pop(at, None)
    if s:
        s.stop()
    ctx.emit({"t": "status", "v": f"Starting {c['name']}"})
    for probe in (True, False) if c["id"] not in _OLD else (False,):
        s = _Remote(c, keys, ctx.env.post) if c.get("url") else _Local(c, keys, ctx.mode)
        try:
            s.hello(ctx.cancel, probe)
            break
        except _Ended:                                   # some old ones end at a word they don't know
            s.stop()
            if not probe or s.revision != MODERN:
                raise
        except BaseException:
            _OLD.discard(c["id"])                        # (it may have become a new one)
            s.stop()
            raise
    if s.revision != MODERN:
        _OLD.add(c["id"])                                # (as long as this program runs: the next start asks it the old way at once)
    with _LOCK:
        other, _LIVE[at] = _LIVE.get(at), s
    if other:
        other.stop()
    _watch()
    return s


def _watch() -> None:
    """One thread looks after what nobody uses any more, for as long as something runs."""
    def look():
        while True:
            time.sleep(min(30, IDLE_S))
            _stop(idle=True)
            with _LOCK:
                if not _LIVE:
                    _WATCHER.clear()
                    return
    with _LOCK:
        if not _WATCHER:
            _WATCHER.append(threading.Thread(target=look, daemon=True, name="connections"))
            _WATCHER[0].start()


def _with(c: dict, ctx, do):
    """do(session), with the session to itself. A remote one that has forgotten its session is greeted once more."""
    began, again = time.monotonic(), True
    try:
        while True:
            s = _open(c, ctx)
            _hold(s.lock, ctx)                           # (another chat may use it)
            s.used = time.monotonic() + CALL_S           # (not let go meanwhile)
            try:
                if not s.dead:                           # (stopped while it was waited for)
                    return do(s)
            except _Gone:                                # only the status 404 to a request with a session: nothing was done
                s.session, s.dead = "", True
                if not again:
                    raise
                again = False
            finally:
                s.used = time.monotonic()
                s.lock.release()
    finally:
        if getattr(ctx.me, "until", 0):                  # waiting for a server is no work of the model's
            ctx.me.until += time.monotonic() - began


def forget(slots: set[str] | None) -> bool:
    """Deleted chats (lower case; None: every chat): their results; with None the servers stop too, and what their programs
    kept in their folders goes. The connections stay."""
    with _LOCK:
        for k in [k for k in _RESULTS if slots is None or k[0].casefold() in slots]:
            del _RESULTS[k]
    if slots is None:
        _stop()
        return not os.path.lexists(_rooms()) or sec.remove_tree(_rooms())
    return True


# ---------------------------------------------------------------- the tools

def tools() -> list[dict]:
    fn, s = brain_agent._fn, brain_agent._s
    return [
        fn("connections", "Servers I add (MCP), such as GitHub. tools: what one can do. The computer asks me itself.", {
            "action": {"type": "string", "enum": ["list", "add", "on", "off", "remove", "tools"]}, "name": s("short"),
            "command_or_link": s("add: https address, or a program in tools with arguments; needs a key: NAME= in front, never the key. tools: a word to search")},
           ["action"]),
        fn("use_connection", "Use one tool of a connection; look at its tools first.", {
            "name": s("the connection"), "tool": s("its tool"), "args": {"type": "object"},
            "page": {"type": "integer", "description": "read on in the last result"}}, ["name", "tool"])]


def _add_key(ctx) -> str:
    return "I type it on the PC: Add Key in the menu of Fixer's tray icon" + ("" if ctx.mode == DEFAULT else ", where I write the connection's name")


def _line(text: str, most: int) -> str:
    """A server's words for a question: one line, no links, nothing that changes how it looks."""
    text = re.sub(r"\w+://\S+", "(link)", " ".join(str(text or "").split()))
    text = re.sub(r"[*`#\[\]<>|~\\]", "", text)
    return text[:most].rstrip() + ("…" if len(text) > most else "")


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    try:
        return _use(args, ctx) if name == "use_connection" else _connections(args, ctx)
    except Foreign as e:
        return f"Not done: {e}", True
    except Trouble as e:
        raise Trouble(str(e)) from None                  # (fixer_hands.py knows it by its name)


def _connections(args: dict, ctx) -> tuple[str, bool]:
    act, name = str(args.get("action") or "list"), str(args.get("name") or "")
    said = str(args.get("command_or_link") or "").strip()
    if act == "list":
        return _list(ctx), False
    if not _name(name):
        raise Trouble("say the connection's name")
    if act == "tools":
        return _tools(name, said, ctx)
    if act == "add":
        return _add(_name(name), said, ctx)
    if act not in ("on", "off", "remove"):
        raise Trouble("action is list, add, on, off, remove or tools")
    c = _own(name, ctx)
    if c["state"] == "new" and act != "remove":
        return _add(c["name"], "", ctx) if act == "on" else (f"{c['name']} is not in use: I have not said yes to it yet.", False)
    if act != "off" and ctx.web():                       # a page may have asked for it
        ctx.need({"do": "link", "act": act, "path": c["id"], "name": c["name"]}, "web", saves=[["after_web", ""]])
        return _WAITS, False
    return _set(act, c, ctx), False


def _set(act: str, c: dict, ctx) -> str:
    if act == "remove":
        _remove(c)
        ctx.lines.append(f"Connection removed: {c['name']}")
        return f"{c['name']} is removed, and its key with it."
    _update(c["id"], state=act)
    _stop(c["id"])
    ctx.lines.append(f"Connection {act}: {c['name']}")
    return f"{c['name']} is {act}."


def _always(c: dict, ctx) -> str:
    return f"{c['name']}@{c['id']}:{ctx.mode}"


def _list(ctx) -> str:
    rows = [c for c in _all() if c["mode"] in (ctx.mode, DEFAULT)]
    out = []
    for c in sorted(rows, key=lambda c: c["name"]):
        gone = [k for k in c["needs"] if k not in _keys(c["id"])]
        out.append(f"- {c['name']}: " + ", ".join(x for x in (
            "waits for my yes" if c["state"] == "new" else c["state"], _where(c), f"{len(c['ok'])} tools" if c["ok"] else "",
            "never asks" if fixer_yes.always("link", _always(c, ctx)) else "", f"needs its key {', '.join(gone)}" if gone else "",
            "from the Default mode" if c["mode"] != ctx.mode else "") if x))
    return ("\n".join(out) or "No connections yet.") + (
        "\nadd takes a program that is among the tools (fetch and place it first; npx and uvx come with the known tools node and uv), or an https address.")


# ---- adding one

def _add(name: str, said: str, ctx) -> tuple[str, bool]:
    c = next((x for x in sorted(_all(), key=lambda x: x["state"] != "new") if x["name"] == name and x["mode"] == ctx.mode), None)
    if not said and not c:
        raise Trouble("say what to connect to: the program with its arguments, or the https address")
    if said:
        want = _spec(said)
        if not c or any(c.get(k) != want.get(k) for k in ("url", "argv", "env")):
            c = {"id": os.urandom(6).hex(), "name": name, "mode": ctx.mode, "state": "new", "at": time.time(), "ok": None, "sum": "", **want}
        c = {**c, "needs": list(dict.fromkeys([*c["needs"], *want["needs"]]))}
        old = [x for x in _all() if x["name"] == name and x["mode"] == ctx.mode and x["state"] == "new" and x["id"] != c["id"]]
        for x in old:
            _remove(x)
        _change(lambda rows: [*[x for x in rows if x["id"] != c["id"]], c])
        fu._log("a connection was written down")
    if c["state"] != "new" and c["ok"]:
        if c["state"] == "on":
            return f"{name} is there already and on.", False
        return _connections({"action": "on", "name": name}, ctx)
    if gone := [k for k in c["needs"] if k not in _keys(c["id"])]:
        return _needs_key(c, gone, ctx)
    listed = None
    if not (ctx.web() or (c.get("url") and not (ctx.said(c["url"]) or ctx.source(c["url"])))):     # else nothing is started before his yes
        try:
            listed = _with(c, ctx, lambda s: s.tools(ctx.cancel))
        except _Refused:
            if _keys(c["id"]):
                raise
            _update(c["id"], needs=["Authorization"])
            return _needs_key({**c, "needs": ["Authorization"]}, ["Authorization"], ctx)
        finally:
            _stop(c["id"])                               # nothing of it runs while the question waits
        if not listed:
            raise Trouble("the server has no tools" + (_left(listed) and f". {_left(listed)}"))
    _ask(c, listed, _sum(c), ctx, "add")                 # (after its first start, which may lay down its packages)
    return _WAITS, listed is not None                    # (the question holds the server's words)


def _needs_key(c: dict, gone: list[str], ctx) -> tuple[str, bool]:
    ctx.lines.append(f"{c['name']} needs a key: {', '.join(gone)}. Add Key in the tray menu on the PC.")
    return (f"Not added yet: {c['name']} needs its key first ({', '.join(gone)}). {_add_key(ctx)}. The computer says so under your answer. Never ask me for "
            "the key here. Once I say that it is there, add it again with its name alone."), False


def _ask(c: dict, listed: list[dict] | None, now: str, ctx, act: str) -> None:
    """One question for a connection: a new one ("add"), other tools than he said yes to ("tools"), another program ("program")."""
    part = {"do": "link", "act": act, "path": c["id"], "name": c["name"], "sum": now, "ok": None, "tools": []}
    if listed is not None:
        had = c["ok"] or {}
        part["ok"] = {t["name"]: t["sum"] for t in listed}
        part["gone"] = [n for n in had if n not in part["ok"]]
        part["left"] = _left(listed)
        part["tools"] = [[t["name"], t["line"], t["changes"]] for t in listed if had.get(t["name"]) != t["sum"]]
    ctx.need(part, "web" if listed is None and ctx.web() else "program")


def _left(listed: _Listed) -> str:
    n = listed.left
    return " ".join(x for x in ((f"{n} of its tools {'has a name or a form' if n == 1 else 'have names or forms'} that can't be used, so {'it is' if n == 1 else 'they are'} "
                                 "left out.") if n else "", "It has more tools than are read here; the rest can't be used." if listed.more else "") if x)


def describe(part: dict, ctx) -> list[str]:
    if part["do"] == "link_use":
        return _describe_use(part)
    c = next((x for x in _all() if x["id"] == part["path"]), None)
    if not c:
        return [f"{part['name']}: gone meanwhile."]
    act, name = part["act"], c["name"]
    if act in ("on", "remove"):
        return [f"{name}: {'switches it on again' if act == 'on' else 'removes it, and its key'}."]
    here = not c.get("url")
    out = [f"{name}: " + (f"runs `{_where(c, False)}` on this PC{', with the settings `' + _settings(c) + '`' if c['env'] else ''}." if here else f"`{_where(c)}`")]
    if act == "program":
        return [*out, "It is not what you said yes to: a file of it changed."]
    if act == "tools" and c["ok"]:
        out.append("Its tools changed since your yes." + (f" Gone: {_line(', '.join(part['gone']), 300)}." if part.get("gone") else ""))
    else:
        out += [x for x in (_from(c),) if x]
        if c["needs"]:
            out.append(f"Gets your key {', '.join(c['needs'])}, and no other.")
        if here and c["needs"]:
            out.append("Another connection's program could read it while both run.")
            out.append("A program the chat runs could change a library it loads from the tools folder, and so reach the key.")
        elif here and any(not x.get("url") and x["mode"] in (c["mode"], DEFAULT) and _keys(x["id"]) for x in _all() if x["id"] != c["id"]):
            out.append("It could read another connection's key while both run.")
        out.append("It runs as you: it can read your files and use the internet." if here else "What the chat sends it leaves this PC.")
    if part["ok"] is None:
        return [*out, "Its tools are not known yet. They are shown before the first one is used."]
    if part.get("left"):
        out.append(part["left"])
    for changes, head in ((True, "Change things, so they ask"), (False, "Only read, so they go ahead")):
        rows = [t for t in part["tools"] if t[2] == changes]
        if rows:
            out.append(f"{head} ({len(rows)}):")
            out += [f"- `{n[:80].replace('`', '')}`" + (f": {line}" if line else "") for n, line, _ in rows[:SHOWN]]
            out += ["- and: " + ", ".join(_line(n, 60) for n, *_ in rows[SHOWN:])] if rows[SHOWN:] else []
    return out


def head(parts: list[dict]) -> str:
    one = len(parts) == 1
    if all(p["do"] == "link_use" for p in parts):
        return "Do this?" if one else "Do these?"
    if all(p["do"] == "link" and p["act"] == "add" for p in parts):
        return "Add this connection?" if one else "Add these connections?"
    return "Change this connection?" if one and parts[0].get("act") in ("on", "remove") else "Keep using this connection?" if one else "Do these?"


def approved(part: dict, ctx) -> str:
    c = next((x for x in _all() if x["id"] == part["path"]), None)
    if not c:
        raise Trouble("that connection is gone")
    if part["do"] == "link_use":
        try:
            return _go(c, part["tool"], part["args"], ctx)[0]
        except Trouble as e:
            raise Trouble(str(e)) from None
    act, name = part["act"], c["name"]
    if act in ("on", "remove"):
        return _set(act, c, ctx)
    if _sum(c) != part["sum"]:
        raise Trouble(f"the program of {name} changed since the question; add it again")
    if act == "program":
        _update(c["id"], sum=part["sum"])
        return f"{name} goes on with its new program."
    _update(c["id"], state="on" if act == "add" else c["state"], ok=part["ok"], sum=part["sum"], at=time.time())
    for x in _all():                                     # the one that had the name before
        if act == "add" and x["name"] == name and x["mode"] == c["mode"] and x["id"] != c["id"]:
            _remove(x)
    if act == "tools":
        fixer_yes.drop("link", f"{name}@{c['id']}:")     # "always" and the yes for a job were said to the tools before
        fixer_yes.take_back(f"link:{c['id']}:")
        return f"The changed tools of {name} can be used."
    fu._log("a connection was added")
    return f"The connection {name} is added. Nothing was done with it yet; connections tools lists what it can do."


# ---- its tools

def _ready(name: str, ctx) -> dict:
    c = _find(name, ctx)
    if not c:
        raise Trouble("there is no connection of that name; connections list shows them")
    if c["state"] != "on":
        raise Trouble(f"{c['name']} is switched off" if c["state"] == "off" else f"I have not said yes to {c['name']} yet; connections add asks me")
    return c


def _agreed(c: dict, ctx) -> bool:
    """Is the program the one he said yes to? Looked at before it gets his key."""
    now = _sum(c)
    if now != c["sum"]:
        _stop(c["id"])
        _ask(c, None, now, ctx, "program")
        return False
    return True


def _same(c: dict, listed: list[dict], ctx, ask: bool = True) -> bool:
    if c["ok"] == {t["name"]: t["sum"] for t in listed}:
        return True
    if ask:
        _ask(c, listed, c["sum"] if c["ok"] else _sum(c), ctx, "tools")      # (this was its first start)
    return False


def _inputs(schema: dict) -> str:
    """The arguments as one line: owner, repo, labels?: array."""
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    must = schema.get("required") if isinstance(schema.get("required"), list) else []
    out = []
    for k, v in props.items():
        v = v if isinstance(v, dict) else {}
        kind = "|".join(map(str, v["enum"][:12])) if isinstance(v.get("enum"), list) else v.get("type") if isinstance(v.get("type"), str) else ""
        out.append(f"{k}{'' if k in must else '?'}" + (f": {kind}" if kind not in ("", "string") else ""))
    return ", ".join(out)


def _tools(name: str, word: str, ctx) -> tuple[str, bool]:
    c = _ready(name, ctx)
    if not _agreed(c, ctx):
        return _WAITS, False
    listed, clean = _with(c, ctx, lambda s: (s.tools(ctx.cancel), s.clean))
    if not _same(c, listed, ctx):
        return _WAITS, True
    if c.get("url"):
        ctx.me.saw(c["url"])
    got = [t for t in listed if t["name"] == word] or [t for t in listed if word.casefold() in (t["name"] + " " + t["text"]).casefold()]
    if not got:
        return f"No tool of {c['name']} fits {word[:80]!r}. It has: " + clean(", ".join(t["name"] for t in listed))[:PAGE], True
    if len(got) == 1:
        t = got[0]
        return clean(f"{t['name']} ({'changes things' if t['changes'] else 'only reads'})\n{t['text'][:4000]}\nargs: "
                     + json.dumps(t["inputs"], ensure_ascii=False)[:9000]), True
    out, size = [], 0
    for i, t in enumerate(got):
        row = clean(f"- {t['name']}({_inputs(t['inputs'])[:400]}){'' if t['changes'] else ' [only reads]'}: {_line(t['text'], 160)}")
        size += len(row) + 1
        if size > PAGE:
            out.append(f"{len(got) - i} more are not shown: " + clean(", ".join(x["name"] for x in got[i:]))[:2500] + "\nA word in command_or_link searches them.")
            break
        out.append(row)
    return "\n".join(out) + (_left(listed) and "\n" + _left(listed)) + "\nA tool's name in command_or_link shows all about it.", True


def _args(said) -> dict:
    if isinstance(said, str):
        try:
            said = json.loads(said or "{}")
        except ValueError:
            raise Trouble("args is an object with the tool's own arguments") from None
    if said is None:
        return {}
    if not isinstance(said, dict):
        raise Trouble("args is an object with the tool's own arguments")
    return said


def _use(args: dict, ctx) -> tuple[str, bool]:
    c, tool = _ready(str(args.get("name") or ""), ctx), str(args.get("tool") or "")
    if isinstance(args.get("page"), int) and args["page"] > 1:
        return _page(c, ctx, args["page"]), True
    given = _args(args.get("args"))
    if not _agreed(c, ctx):
        return _WAITS, False
    listed = _with(c, ctx, lambda s: s.tools(ctx.cancel))
    if not _same(c, listed, ctx):
        return _WAITS, True
    t = _tool(listed, tool)
    part = {"do": "link_use", "path": c["id"], "name": c["name"], "tool": t["name"], "wipes": t["changes"] and t["wipes"], "reads": not t["changes"], "args": given}
    saw = fs._SAW.get(ctx.slot) if ctx.web() else None
    text = "Read in this chat: " + ", ".join(saw) + "." if saw else ""
    ok = f"link:{c['id']}:{t['name']}:{t['sum']}"
    if t["changes"] and t["wipes"]:                      # every time, as where an old file goes: no yes for the job, no always
        ctx.need(part, "replace", text)
    elif t["changes"] and not (fixer_yes.always("link", _always(c, ctx)) or fixer_yes.agreed(ctx.slot, ok, ctx.pid)):
        ctx.need(part, "link", text, saves=[["link", _always(c, ctx)]], ok=[ok])
    elif ctx.web():                                      # what only reads too: its arguments can carry his words out
        ctx.need(part, "web", saves=[["after_web", ""]])
    else:
        return _go(c, t["name"], given, ctx, looked=True)
    return _WAITS, False


def _tool(listed: list[dict], name: str) -> dict:
    if t := next((t for t in listed if t["name"] == name), None):
        return t
    near = difflib.get_close_matches(name, [t["name"] for t in listed], 5, 0.4)
    raise Foreign("it has no such tool" + (f". Near it: {', '.join(near)}" if near else "; connections tools lists them"))


def _describe_use(part: dict) -> list[str]:
    text = " ".join(json.dumps(part["args"], ensure_ascii=False).replace("`", "'").split())
    for v in _keys(part["path"]).values():
        text = text.replace(v, "(key)")
    more = f" (and {len(text) - 1200:,} more characters)" if len(text) > 1200 else ""
    return [f"{part['name']}: {part['tool'][:100].replace('`', '')}" + (f" with `{text[:1200]}`{more}" if part["args"] else "") + (
        ". The server says it only reads" if part["reads"] else ". The server says it can delete or overwrite" if part["wipes"]
        else ". It may delete or overwrite: the server does not say" if part["wipes"] is None else "") + "."]


def _go(c: dict, tool: str, given: dict, ctx, looked: bool = False) -> tuple[str, bool]:
    """Does it. What he said yes to is looked at once more: his yes may come a day later."""
    if c["state"] != "on" or not looked and _sum(c) != c["sum"]:
        raise Trouble(f"{c['name']} is switched off or was changed since the question")

    def do(s):
        listed = s.tools(ctx.cancel)
        if not _same(c, listed, ctx, ask=False):
            raise Trouble(f"the tools of {c['name']} changed since the question; use it again")
        ctx.emit({"t": "status", "v": f"Using {c['name']}: {_line(tool, 60)}"})
        t = _tool(listed, tool)
        maybe = " It may have been done all the same: look before it is done again." if t["changes"] else ""
        try:
            return s.ask("tools/call", {"name": tool, "arguments": given}, CALL_S, ctx.cancel, _mirrored(t["heads"], given)), s.clean
        except (_Said, _No):                             # an answer
            raise
        except Stopped:
            if not maybe:
                raise
            raise Trouble("stopped while it was at it." + maybe) from None
        except Trouble as e:
            raise (Foreign if isinstance(e, Foreign) else Trouble)(str(e) + (maybe and "." + maybe)) from None
    got, clean = _with(c, ctx, do)
    if c.get("url"):
        ctx.me.saw(c["url"])
    text = clean(_words(got)[:TEXT_MOST + 20_000])       # (cleaned before it is cut: no half of a key is left)
    bad = got.get("isError") is True
    with _LOCK:
        _RESULTS.pop((ctx.slot, c["id"]), None)
        _RESULTS[ctx.slot, c["id"]] = {"text": text[:TEXT_MOST], "whole": len(text) <= TEXT_MOST}
        for k in list(_RESULTS)[:-20]:
            del _RESULTS[k]
    return ("That didn't work. The server's words:\n" if bad else f"From {c['name']}, in the server's words:\n") + _page(c, ctx, 1), True


def _words(got: dict) -> str:
    """A result as text."""
    out, size = [], 0
    for b in got.get("content") if isinstance(got.get("content"), list) else []:
        b = b if isinstance(b, dict) else {}
        kind, r = b.get("type"), b.get("resource") if isinstance(b.get("resource"), dict) else {}
        if kind == "text":
            row = str(b.get("text") or "")
        elif kind in ("image", "audio"):
            row = f"({kind}, {b.get('mimeType') or 'kind not known'}, {ff.size_words(len(str(b.get('data') or '')) * 3 // 4)}: not shown)"
        elif kind == "resource":
            row = f"{r.get('uri') or ''}\n{r['text'] if isinstance(r.get('text'), str) else '(a file, not shown)'}"
        elif kind == "resource_link":
            row = f"{b.get('name') or ''}: {b.get('uri') or ''}"
        else:
            row = f"({kind}: not shown)"
        out.append(row)
        size += len(row)
        if size > TEXT_MOST:
            break
    if not any(out) and got.get("structuredContent") is not None:
        out = [json.dumps(got["structuredContent"], ensure_ascii=False)]
    return "\n".join(out) or "(nothing)"


def _page(c: dict, ctx, n: int) -> str:
    kept = _RESULTS.get((ctx.slot, c["id"]))
    if not kept:
        raise Trouble("no result of it is kept in this chat; use the tool again")
    text = kept["text"]
    pages = max(1, -(-len(text) // PAGE))
    if n > pages:
        raise Trouble(f"the result has {pages} page{'s' if pages > 1 else ''}")
    end = f"\n\n(Page {n} of {pages}, {PAGE:,} characters each." + ("" if kept["whole"] else f" Only the first {TEXT_MOST:,} are kept.") + (
        f" page: {n + 1} reads on.)" if n < pages else ")") if pages > 1 else ""
    return text[(n - 1) * PAGE:n * PAGE] + end


if __name__ == "__main__":
    if "--window" in sys.argv:
        window()
    else:
        print("python fixer_links.py --window        the tray's \"Add Key…\"", file=sys.stderr)
