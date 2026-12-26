"""Connections: servers of the Model Context Protocol (MCP) that he adds, for the chat to use (12-26). A hand (fixer_hands.py) with
two tools: `connections` (list, add, on, off, remove, tools) and `use_connection` (one tool of one connection).

A local one is a program in the install's tools folder. It runs there behind the write wall (fixer_wall.py), and its environment
holds no key but those he gave to it. A remote one is an https address on the public internet, through the server's own checked
opener, and is never redirected.

What needs his yes: adding one, a list of tools or a program that is not what he said yes to, and every tool that changes things,
until he says "always" to that connection. A tool changes things unless the server says it only reads. The computer writes the
questions. What a server says, its tools' names and errors too, is outside text and marks the chat.

Keys never go through the chat. He types them into "Add Key" in the tray, which opens this file's own window. They are sealed, in
a folder that programs behind the wall can't read, and are taken out of everything a server sends back.

A connection belongs to the mode it was added in. A mode sees its own and the ordinary one's, and changes only its own. "Always"
counts in the mode it was said in. A program runs for one mode at a time: what it remembers never gets from one into another.

The protocol, standard library only: JSON-RPC 2.0, revision 2025-06-18. The later parts of it that are not here: signing in on a
page (OAuth), taking up a broken answer again, the transport of 2024 (HTTP with SSE), prompts, resources, and all that a server
may ask of a client but "ping"."""
from __future__ import annotations

import difflib
import hashlib
import ipaddress
import json
import os
import queue
import re
import shlex
import shutil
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
REVISION = "2025-06-18"                                  # what is offered; a server may answer with another one it speaks
KNOWN = (REVISION, "2025-11-25", "2025-03-26", "2024-11-05")
START_S, CALL_S, IDLE_S = 120, 180, 600                  # to start (npx downloads first), for one call, until an unused one is let go
MESSAGE_MOST = 8 * 2 ** 20                               # one message of a server
TEXT_MOST, PAGE = 1_000_000, 12_000                      # characters of a result: kept, and shown at once
TOOLS_MOST, SHOWN = 500, 60                              # tools of one server; those with a line of their own in a question
PENDING_S = 7 * 86400                                    # one that was never said yes to is dropped
Trouble, Stopped = ff.Trouble, ff.Stopped
_LOCK = threading.RLock()
_LIVE: dict[tuple, "_Session"] = {}                      # (connection, mode) -> what runs
_WATCHER: list[threading.Thread] = []
_RESULTS: dict[tuple, dict] = {}                         # (chat, connection) -> its last result; memory only
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,80}")
_WAITS = ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it is for, "
          "and stop.")


class Foreign(Trouble):
    """A trouble told in the server's own words: they mark the chat."""


class _Refused(Trouble):
    """The address wants a key, or another one."""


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
    if not wall._marked(d):                              # before a key is in it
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
    fixer_yes.drop("link", f"{c['name']}@{c['id']}:")


# ---------------------------------------------------------------- his keys: only from the window on this PC

def give_key(name: str, value: str, key: str = "") -> str:
    """Saves a key for one connection, or takes it away ("" as value). `key`: what the server calls it; without it the one it still
    needs. Says what was done, never the key."""
    said = _name(name)
    rows = [c for c in _all() if c["name"] == said]
    rows = [c for c in rows if c["mode"] == DEFAULT] or rows
    c = max(rows, key=lambda c: (c["state"] == "new", c["at"]), default=None)
    if not c:
        raise Trouble("no connection has that name")
    if len({x["mode"] for x in rows}) > 1:
        raise Trouble("two modes have a connection of that name; remove one, or add it under another name")
    have, value = _keys(c["id"]), value.strip()
    key = key.strip() or next((k for k in c["needs"] if k not in have), "") or next(iter(c["needs"]), "") or ("Authorization" if c.get("url") else "")
    if not _VARIABLE.fullmatch(key):
        raise Trouble("say what the key is for, as the server's own page names it")
    if value and not re.fullmatch(r"[\x20-\x7e]{8,4000}", value):
        raise Trouble("that does not look like a key")

    def put(d):
        mine = {k: v for k, v in (d.get(c["id"]) or {}).items() if k != key}
        d[c["id"]] = {**mine, key: value} if value else mine
    _set_keys(put)
    if key not in c["needs"]:
        _update(c["id"], needs=[*c["needs"], key])
    return "Saved" if value else "Removed"


def rows_for_window() -> list[dict]:
    """The ordinary mode's connections, for the window: another mode's is not named on the screen, he types its name."""
    return [{"name": c["name"], "where": _where(c), "needs": c["needs"], "has": list(_keys(c["id"]))}
            for c in sorted(_all(), key=lambda c: (c["state"] != "new", c["name"])) if c["mode"] == DEFAULT]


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
        rows = rows_for_window()
    except Trouble as e:
        rows, trouble = [], str(e)
    else:
        trouble = ""
    name, key, value, said = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar(value=trouble)
    where = tk.StringVar()
    names = ttk.Combobox(box, textvariable=name, values=list(dict.fromkeys(r["name"] for r in rows)), width=44)
    keys = ttk.Combobox(box, textvariable=key, width=44)
    secret = ttk.Entry(box, textvariable=value, show="\u2022", width=47)
    for i, (label, field) in enumerate((("Connection", names), ("", ttk.Label(box, textvariable=where, foreground="#666")), ("Name", keys), ("Key", secret))):
        ttk.Label(box, text=label).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=4)
        field.grid(row=i, column=1, sticky="w", pady=4)

    def picked(*_):
        r = next((r for r in rows if r["name"] == name.get()), None)
        where.set(r["where"][:70] if r else "")
        keys.config(values=r["needs"] if r else [])
        key.set(next((k for k in r["needs"] if k not in r["has"]), next(iter(r["needs"]), "")) if r else "")

    def done(take_away=False):
        try:
            if not take_away and not value.get().strip():
                raise Trouble("the key is empty")
            said.set(give_key(name.get(), "" if take_away else value.get(), key.get()))
            value.set("")
        except Exception as e:                           # noqa: BLE001 - shown to him
            text = str(e) if isinstance(e, Trouble) else f"not saved ({type(e).__name__})"
            said.set(text[:1].upper() + text[1:])
    name.trace_add("write", picked)
    if rows:
        name.set(rows[0]["name"])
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
        return {"argv": parts, "env": env, "needs": needs}
    if len(parts) > 1 or env:
        raise Trouble("an address stands alone; only the name of its key may go in front")
    u = urllib.parse.urlsplit(parts[0])
    host = (u.hostname or "").rstrip(".").lower()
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


def _where(c: dict) -> str:
    return c.get("url") or " ".join([*(f"{k}={v}" for k, v in c["env"].items()), *(x if re.fullmatch(r"[^\s\"]+", x) else f'"{x}"' for x in c["argv"])])


def _program(c: dict) -> str:
    """The program of a local one. It must lie in the tools folder."""
    top = os.path.normcase(os.path.realpath(fu.ROOT / "tools"))
    dirs = os.pathsep.join([*term.tool_dirs(), str(fu.ROOT / "tools" / "npm")])
    first = c["argv"][0]
    got = shutil.which(os.path.join(top, first) if os.path.dirname(first) else first, path=dirs)
    if not got or not os.path.normcase(os.path.realpath(got)).startswith(top + os.sep):
        raise Trouble(f"{first} is not among the tools here, and a local connection runs from there. Fetch it as a tool and place it first")
    return os.path.realpath(got)


def _sum(c: dict) -> str:
    """What the program is now: its own file, and those of its arguments that are files in the tools folder."""
    if c.get("url"):
        return ""
    top, h = os.path.normcase(os.path.realpath(fu.ROOT / "tools")), hashlib.sha256()
    for i, x in enumerate([_program(c), *c["argv"][1:]]):
        p = os.path.realpath(os.path.join(top, x))
        if i and not (os.path.normcase(p).startswith(top + os.sep) and os.path.isfile(p)):
            continue
        with open(p, "rb") as f:
            h.update(hashlib.file_digest(f, "sha256").digest())
    return h.hexdigest()


def _from(c: dict) -> str:
    """Where it comes from, "" = not known."""
    if c.get("url"):
        return ""
    if _by_net(c):
        return "Its code comes from the web at every start, and can be another then."
    exe = os.path.normcase(_program(c))
    for t in fixer_tools.in_use():
        if exe.startswith(os.path.normcase(os.path.realpath(t["dir"])) + os.sep):
            link = str(fixer_tools._said(t["dir"]).get("from") or "")
            return f"From: {ff.link_words(link)}." if link else ""
    return ""


def _by_net(c: dict) -> bool:
    name = Path(c["argv"][0]).stem.casefold()
    return name in ("npx", "uvx", "pnpx", "bunx") or (name in ("npm", "uv", "pnpm", "pipx", "yarn") and bool({"exec", "x", "run", "dlx"} & set(c["argv"][1:4])))


# ---------------------------------------------------------------- the protocol

class _Session:
    """One server that was started or reached. ask() sends a request and waits for its answer."""

    def __init__(self, c: dict, keys: dict[str, str]):
        self.c, self.keys, self.lock, self.n, self.used, self.dead = c, keys, threading.RLock(), 0, time.monotonic(), False
        self.sign = _sign(c, keys)

    def clean(self, text) -> str:
        """Without his keys, however they came back, and without characters nobody sees."""
        text = str(text)
        for v in self.keys.values():
            for x in {v, v.split(" ")[-1], json.dumps(v)[1:-1], urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v)}:
                if len(x) >= 6:
                    text = text.replace(x, "(key)")
        return "".join(ch for ch in text.replace("\r\n", "\n") if ch in "\n\t" or unicodedata.category(ch)[0] != "C")

    def hello(self, cancel) -> None:
        got = self.ask("initialize", {"protocolVersion": REVISION, "capabilities": {}, "clientInfo": {"name": "Fixer", "version": "1"}}, START_S, cancel)
        if got.get("protocolVersion") not in KNOWN:
            raise Foreign(f"it speaks another revision of the protocol ({_line(self.clean(got.get('protocolVersion')), 40)})")
        self.revision = got["protocolVersion"]
        self.tell("notifications/initialized")

    def ask(self, method: str, params: dict, seconds: float, cancel) -> dict:
        self.n += 1
        n = self.n
        m = self._answer({"jsonrpc": "2.0", "id": n, "method": method, "params": params}, time.monotonic() + seconds, cancel)
        if "error" in m:
            e = m["error"] if isinstance(m["error"], dict) else {}
            raise Foreign(f"the server answered with an error: {self.clean(e.get('message') or 'no reason given')[:1500]}")
        if not isinstance(m.get("result"), dict):
            raise Foreign("the server's answer has no result")
        return m["result"]

    def tools(self, cancel) -> list[dict]:
        """All of its tools, as far as they are put right: {"name", "line", "text", "inputs", "changes", "wipes", "sum"}."""
        out, seen, cursor = {}, set(), None
        while True:
            got = self.ask("tools/list", {"cursor": cursor} if cursor else {}, START_S, cancel)
            for t in got.get("tools") if isinstance(got.get("tools"), list) else []:
                if isinstance(t, dict) and isinstance(t.get("name"), str) and 0 < len(t["name"]) <= 128 and t["name"].isprintable():
                    hints = t["annotations"] if isinstance(t.get("annotations"), dict) else {}
                    about = self.clean(t.get("description") or t.get("title") or hints.get("title") or "")
                    told = {k: t.get(k) for k in ("name", "title", "description", "inputSchema", "annotations")}
                    out[t["name"]] = {"name": t["name"], "line": _line(about, 100), "text": about,
                                      "inputs": t["inputSchema"] if isinstance(t.get("inputSchema"), dict) else {},
                                      "changes": hints.get("readOnlyHint") is not True, "wipes": hints.get("destructiveHint") is True,
                                      "sum": hashlib.sha256(json.dumps(told, sort_keys=True).encode()).hexdigest()[:16]}
            cursor = got.get("nextCursor")
            if not isinstance(cursor, str) or not cursor or cursor in seen or len(out) >= TOOLS_MOST:
                return list(out.values())[:TOOLS_MOST]
            seen.add(cursor)

    def _reply(self, m: dict) -> dict | None:
        """What a request of the server's gets back; None: it was none."""
        if "method" not in m or m.get("id") is None:
            return None
        return {"jsonrpc": "2.0", "id": m["id"], **({"result": {}} if m["method"] == "ping" else {"error": {"code": -32601, "message": "not supported"}})}


def _sign(c: dict, keys: dict) -> str:
    return hashlib.sha256(json.dumps([c.get("url"), c.get("argv"), c["env"], sorted(keys.items())]).encode()).hexdigest()


def _messages(raw) -> list[dict]:
    """The messages in one line or one body (the revision of 2025-03 allows several); [] = none."""
    try:
        got = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    return [m for m in (got if isinstance(got, list) else [got]) if isinstance(m, dict)]


class _Local(_Session):
    """A program that speaks over its input and output, one message a line."""

    def __init__(self, c, keys):
        super().__init__(c, keys)
        self.heard, self.out, self.said, self.big = queue.Queue(200), queue.Queue(), bytearray(), False
        exe, top = _program(c), fu.ROOT / "tools"
        win = os.environ.get("SystemRoot", r"C:\Windows")
        path = os.pathsep.join([*term.tool_dirs(), str(top / "npm"), f"{win}\\System32", win, f"{win}\\System32\\WindowsPowerShell\\v1.0"])
        if why := wall.ready():
            raise Trouble(why)
        pipes = [os.pipe() for _ in range(3)]            # its input, its output, its errors
        ours = [pipes[0][1], pipes[1][0], pipes[2][0]]
        env = term.environment(top)
        for k, v in {"PATH": path, **c["env"], **keys}.items():      # (Windows takes Path and PATH for one name)
            env = {**{x: y for x, y in env.items() if x.casefold() != k.casefold()}, k: v}
        try:
            self.run = wall.start([exe, *c["argv"][1:]], top, env, stdin=pipes[0][0], stdout=pipes[1][1], stderr=pipes[2][1])
        except BaseException as e:
            for f in ours:
                os.close(f)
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
                            elif "id" in m:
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

    def _answer(self, msg, end, cancel):
        self.out.put(msg)
        while True:
            try:
                m = self.heard.get(timeout=0.2)
            except queue.Empty:
                if cancel.is_set():
                    self.tell("notifications/cancelled", {"requestId": msg["id"], "reason": "stopped"})
                    raise Stopped() from None
                if time.monotonic() > end:
                    self.stop()
                    raise Trouble("the server did not answer in time, so it was stopped") from None
                continue
            if m is None:
                time.sleep(0.2)                          # (its last words come in)
                code, words = self.run.wait(1), self.clean(self.said.decode("utf-8", "replace")).strip()[-1500:]
                self.stop()
                if self.big:
                    raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
                raise Foreign(f"the server ended (exit code {term._code(code)})" + (f". Its last words:\n{words}" if words else " without a word"))
            if m.get("id") == msg["id"]:
                return m

    def alive(self) -> bool:
        return not self.dead and self.run.wait(0) is None

    def stop(self) -> None:
        self.dead = True
        self.out.put(None)
        self.run.stop()


class _Remote(_Session):
    """An address that takes each message as a POST, and answers with JSON or with a stream of events."""
    revision, session = "", ""

    def __init__(self, c, keys, post):
        super().__init__(c, keys)
        self.post = post

    def _headers(self) -> dict:
        own = {k: f"Bearer {v}" if k.casefold() == "authorization" and " " not in v else v for k, v in self.keys.items()}
        return {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **own,
                **({"Mcp-Session-Id": self.session} if self.session else {}), **({"MCP-Protocol-Version": self.revision} if self.revision else {})}

    def _send(self, msg: dict, end: float, cancel) -> dict | None:
        """In a thread of its own: a server that sends a byte now and then can't hold the answer longer than it may."""
        box: dict = {}

        def go():
            try:
                box["r"] = r = self.post(self.c["url"], json.dumps(msg).encode(), self._headers(), max(5.0, end - time.monotonic()))
                try:
                    s = r.headers.get("Mcp-Session-Id") or ""
                    self.session = s if msg.get("method") == "initialize" and re.fullmatch(r"[\x21-\x7e]{1,1000}", s) else self.session
                    if "id" in msg and "method" in msg:
                        box["m"] = self._read(r, msg["id"], end)
                finally:
                    r.close()
            except BaseException as e:                   # noqa: BLE001 - raised below, in the thread that asks
                box["e"] = e
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while t.is_alive():
            t.join(0.2)
            if t.is_alive() and (cancel.is_set() or time.monotonic() > end):
                if cancel.is_set():
                    raise Stopped()
                self.dead = True
                raise Trouble("the server did not answer in time")
        if e := box.get("e"):
            if isinstance(e, Trouble):
                raise e
            code = getattr(e, "code", None)
            if code in (401, 403):
                raise _Refused("the server refused it (" + str(code) + "): " + ("the key was not accepted" if self.keys else "it wants a key")) from None
            raise ff._say(e, self.c["url"]) from None
        return box.get("m")

    def _read(self, r, n: int, end: float) -> dict | None:
        had, data = 0, []
        if "event-stream" not in str(r.headers.get("Content-Type") or "").lower():
            raw = r.read(MESSAGE_MOST + 1)
            if len(raw) > MESSAGE_MOST:
                raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
            return next((m for m in _messages(raw) if m.get("id") == n and "method" not in m), None)
        while time.monotonic() < end:
            raw = r.readline(MESSAGE_MOST + 1)
            had += len(raw)
            if had > 2 * MESSAGE_MOST or len(raw) > MESSAGE_MOST:
                raise Trouble(f"the server sent more than {MESSAGE_MOST // 2 ** 20} MB at once, so it was stopped")
            line = raw.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif not line and data:                      # the end of one event
                for m in _messages(b"\n".join(data)):
                    if back := self._reply(m):
                        self.post(self.c["url"], json.dumps(back).encode(), self._headers(), 30).close()
                    elif m.get("id") == n:
                        return m
                data = []
            if not raw:
                return None
        return None

    def tell(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}, time.monotonic() + 30, threading.Event())

    def _answer(self, msg, end, cancel):
        m = self._send(msg, end, cancel)
        if m is None:
            raise Trouble("the server's answer broke off or was none")
        return m

    def alive(self) -> bool:
        return not self.dead

    def stop(self) -> None:
        self.dead = True


# ---------------------------------------------------------------- what runs

def _stop(ident: str = "", idle: bool = False) -> None:
    """Lets go of one connection's servers, of all, or of those that nobody used for a while."""
    with _LOCK:
        gone = [k for k, s in _LIVE.items() if (not ident or k[0] == ident) and not (idle and time.monotonic() - s.used < IDLE_S)]
        rows = [_LIVE.pop(k) for k in gone]
    for s in rows:
        s.stop()


def _open(c: dict, ctx) -> _Session:
    """The server of a connection, running already or started now."""
    keys, at = _keys(c["id"]), (c["id"], ctx.mode)
    if gone := [k for k in c["needs"] if k not in keys]:
        raise Trouble(f"{c['name']} has no key {', '.join(gone)} yet. {_add_key(ctx)}")
    with _LOCK:
        s = _LIVE.get(at)
        if s and s.alive() and s.sign == _sign(c, keys):
            s.used = time.monotonic()
            return s
        _LIVE.pop(at, None)
    if s:
        s.stop()
    ctx.emit({"t": "status", "v": f"Starting {c['name']}"})
    s = _Remote(c, keys, ctx.env.post) if c.get("url") else _Local(c, keys)
    try:
        s.hello(ctx.cancel)
    except BaseException:
        s.stop()
        raise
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
    began = time.monotonic()
    try:
        for last in (False, True):
            s = _open(c, ctx)
            while not s.lock.acquire(timeout=0.2):       # another chat uses it
                if ctx.cancel.is_set():
                    raise Stopped()
            s.used = time.monotonic() + CALL_S           # (not let go meanwhile)
            try:
                return do(s)
            except Trouble as e:
                if last or not (isinstance(s, _Remote) and s.session and "(404)" in str(e)):
                    raise
                s.stop()
            finally:
                s.used = time.monotonic()
                s.lock.release()
    finally:
        if getattr(ctx.me, "until", 0):                  # waiting for a server is no work of the model's
            ctx.me.until += time.monotonic() - began


def forget(slots: set[str] | None) -> bool:
    """Deleted chats (lower case; None: every chat): their results; with None the servers stop too. The connections stay."""
    with _LOCK:
        for k in [k for k in _RESULTS if slots is None or k[0].casefold() in slots]:
            del _RESULTS[k]
    if slots is None:
        _stop()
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
    except _Refused as e:
        raise Trouble(str(e)) from None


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
        if not want.get("url"):
            _program(want)                               # is it here?
        if not c or _where(c) != _where(want):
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
    now, listed = _sum(c), None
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
            raise Trouble("the server has no tools")
    _ask(c, listed, now, ctx, "add")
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
        part["tools"] = [[t["name"], t["line"], t["changes"]] for t in listed if had.get(t["name"]) != t["sum"]]
    ctx.need(part, "web" if listed is None and ctx.web() else "program")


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
    out = [f"{name}: " + (f"runs `{_where(c).replace('`', '')[:600]}` on this PC." if here else f"`{_where(c).replace('`', '')[:600]}`")]
    if act == "program":
        return [*out, "Its program is not the one you said yes to: its file changed."]
    if act == "tools" and c["ok"]:
        out.append("Its tools changed since your yes." + (f" Gone: {_line(', '.join(part['gone']), 300)}." if part.get("gone") else ""))
    else:
        out += [x for x in (_from(c),) if x]
        if c["needs"]:
            out.append(f"Gets your key {', '.join(c['needs'])}, and no other.")
        out.append("It runs as you: it can read your files and use the internet." if here else "What the chat sends it leaves this PC.")
    if part["ok"] is None:
        return [*out, "Its tools are not known yet. They are shown before the first one is used."]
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
        except (Foreign, _Refused) as e:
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
        fixer_yes.drop("link", f"{name}@{c['id']}:")     # "always" was said to the tools before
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
        _ask(c, listed, c["sum"], ctx, "tools")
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
    return "\n".join(out) + "\nA tool's name in command_or_link shows all about it.", True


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
    if t["changes"]:
        ok = f"link:{c['id']}:{t['name']}"
        part = {"do": "link_use", "path": f"{c['id']}", "name": c["name"], "tool": t["name"], "wipes": t["wipes"], "args": given}
        if not (fixer_yes.always("link", _always(c, ctx)) or fixer_yes.agreed(ctx.slot, ok, ctx.pid)):
            saw = fs._SAW.get(ctx.slot) if ctx.web() else None
            ctx.need(part, "link", "Read in this chat: " + ", ".join(saw) + "." if saw else "", saves=[["link", _always(c, ctx)]], ok=[ok])
            return _WAITS, False
        if ctx.web():
            ctx.need(part, "web", saves=[["after_web", ""]])
            return _WAITS, False
    return _go(c, t["name"], given, ctx)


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
        ". The server says it can delete or overwrite." if part["wipes"] else "")]


def _go(c: dict, tool: str, given: dict, ctx) -> tuple[str, bool]:
    """Does it. What he said yes to is looked at once more: his yes may come a day later."""
    if c["state"] != "on" or _sum(c) != c["sum"]:
        raise Trouble(f"{c['name']} is switched off or was changed since the question")

    def do(s):
        if not _same(c, s.tools(ctx.cancel), ctx, ask=False):
            raise Trouble(f"the tools of {c['name']} changed since the question; use it again")
        ctx.emit({"t": "status", "v": f"Using {c['name']}: {_line(tool, 60)}"})
        return s.ask("tools/call", {"name": tool, "arguments": given}, CALL_S, ctx.cancel), s.clean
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
