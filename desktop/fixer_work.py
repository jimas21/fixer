"""fixer_work: code projects that are not Fixer itself (12-25). Only the owner changes this file.

A project is a folder of ordinary files (nothing could run them otherwise), under a random name in a folder that cannot be
listed. What it is called, which chat works on it and which mode it belongs to, and every earlier state of it, are sealed.
  work/<id>/files, work/<id>/tmp         the project; a run (fixer_box.py) reads and writes here and nowhere else
  self/projects.json                     sealed: the projects, and the one each chat works on
  self/projects/<id>/                    sealed: the snapshots (each file once, by its content)
A chat sees the projects of its own mode. One that came from outside (a file, a repository) marks the chats that open it, as
any file does. The reading is fixer_self.Turn's; what was changed and run in an answer is said under it by the computer."""
from __future__ import annotations

import base64
import datetime
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

import fixer_box as box
import fixer_secure as sec
import fixer_self as fs
import fixer_update as fu

NAMES = ("projects", "project_files", "change_file", "run_code")
MOST, FILES, TOTAL, ONE, SNAPS = 20, 2000, 200 * 2 ** 20, 10 * 2 ** 20, 50      # projects; in each: files, bytes, a file, states kept
OUT_MAX = 50 * 2 ** 20                                   # of a zip to the phone
NAME = re.compile(r"[a-z][a-z0-9-]{1,30}")
LEFT_OUT = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache"}
KEYS = re.compile(r"(^|/)([.]env(?![.](example|sample|template)$)([.][^/]*)?|id_(rsa|dsa|ecdsa|ed25519)|[^/]*[.](pem|key|pfx|p12|kdbx)|"
                  r"(credentials|secrets?|tokens?|api[_-]?keys?)([.](json|ya?ml|toml|txt|ini))?)$", re.I)
DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)([.]|$)", re.I)
DEFAULT = "default"                                      # brain_memory.DEFAULT: the one mode that is no sealed room
_LOCK = threading.RLock()


class Trouble(Exception):
    """In plain words, for the model."""


def _book() -> Path:
    return fu.SELF / "projects.json"


def _load() -> dict:
    try:
        d = sec.load_json_object(_book())
    except Exception as e:                               # noqa: BLE001 - never written over: his projects hang on it
        raise Trouble("the list of projects can't be opened right now") from e
    return {"projects": d.get("projects") or {}, "chats": d.get("chats") or {}}


def _store(d: dict) -> None:
    sec.write_text(_book(), json.dumps(d))


def _home(pid: str) -> Path:
    return box.place() / pid


def _kept(pid: str) -> Path:
    return fu.SELF / "projects" / pid


# ------------------------------------------------------------------ the files

def clean(rel: str) -> str:
    """A name inside a project, or Trouble. Folders with forward slashes, whatever it came with."""
    rel = str(rel or "").strip().replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if rel.startswith("/") or ":" in rel or ".." in parts or not parts or any(ord(c) < 32 or c in '<>"|?*' for c in rel):
        raise Trouble(f"{rel[:80]!r} is not a name inside the project")
    if len("/".join(parts)) > 120 or any(DEVICE.match(p) or p[-1] in ". " for p in parts):
        raise Trouble(f"Windows can't keep a file called {rel[:80]!r}")
    return "/".join(parts)


def path_in(pid: str, rel: str) -> Path:
    """The only way from a name to a place on disk. No part of it may be a link: the code that ran here could have made one,
    and this program may open files that code may not."""
    p = _home(pid) / "files"
    for part in clean(rel).split("/"):
        p = p / part
        try:
            if os.lstat(p).st_file_attributes & 0x400:
                raise Trouble(f"{rel} is a link, and links are not followed")
        except (FileNotFoundError, NotADirectoryError):
            pass
    return p


def files(pid: str) -> dict[str, os.stat_result]:
    """Every file of a project. Links are left out, and so is what Python writes for itself."""
    top, out = str(_home(pid) / "files"), {}
    todo = [top]
    while todo:
        try:
            entries = list(os.scandir(todo.pop()))
        except OSError:
            continue
        for e in entries:
            st = os.lstat(e.path)
            if st.st_file_attributes & 0x400 or e.name == "__pycache__":
                continue
            if e.is_dir(follow_symlinks=False):
                todo.append(e.path)
            else:
                out[os.path.relpath(e.path, top).replace("\\", "/")] = st
    return dict(sorted(out.items()))


def _room_for(pid: str, more: dict[str, int]) -> None:
    now = {r: s.st_size for r, s in files(pid).items()}
    now.update(more)
    if big := [r for r, n in more.items() if n > ONE]:
        raise Trouble(f"{big[0]} is over {ONE // 2 ** 20} MB, the most for one file")
    if len(now) > FILES or sum(now.values()) > TOTAL:
        raise Trouble(f"a project holds at most {FILES:,} files and {TOTAL // 2 ** 20} MB")


def _write(pid: str, rel: str, data: bytes) -> None:
    p = path_in(pid, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)                                  # in place: a file moved in from elsewhere would not be open to a run


def unpack(data: bytes) -> tuple[list[tuple[str, bytes]], list[str]]:
    """A zip, read in memory: (its files, what is left out). One bad name, or more than a project holds, and nothing of it is
    used. The one folder everything is in goes."""
    out, left, size = [], set(), 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                if i.filename.startswith(("/", "\\")) or ":" in i.filename or ".." in re.split(r"[\\/]", i.filename):
                    raise Trouble(f"that zip has a file that wants to be outside its folder ({i.filename[:60]!r}), so nothing of it was used")
                parts = re.split(r"[\\/]", i.filename)
                if drop := next((p for p in parts if p.lower() in LEFT_OUT), None):
                    left.add(drop)
                    continue
                try:
                    rel = clean(i.filename)
                except Trouble:
                    left.add(parts[-1][:60])
                    continue
                if KEYS.search(rel) or i.flag_bits & 1:  # a key, or locked with a password
                    left.add(rel)
                    continue
                with z.open(i) as f:
                    got = f.read(ONE + 1)                # never what the zip says about itself
                size += len(got)
                if len(got) > ONE:
                    left.add(rel)
                    size -= len(got)
                    continue
                out.append((rel, got))
                if len(out) > FILES or size > TOTAL:
                    raise Trouble(f"that zip holds more than a project can ({FILES:,} files, {TOTAL // 2 ** 20} MB)")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as e:
        raise Trouble("that zip can't be opened") from e
    tops = {r.split("/", 1)[0] for r, _ in out}
    if len(tops) == 1 and all("/" in r for r, _ in out):
        out = [(r.split("/", 1)[1], b) for r, b in out]
        left = {x.split("/", 1)[1] if x.split("/", 1)[0] in tops and "/" in x else x for x in left}
    return out, sorted(left)


# ------------------------------------------------------------------ earlier states

def _obj(pid: str, data: bytes) -> str:
    sha = hashlib.sha256(data).hexdigest()
    p = _kept(pid) / "objects" / sha
    if not p.is_file():
        sec.write_text(p, base64.b64encode(data).decode())
    return sha


def _get(pid: str, sha: str) -> bytes:
    return base64.b64decode(sec.read_text(_kept(pid) / "objects" / sha) or "")


def snaps(pid: str) -> list[dict]:
    """[{"n", "at", "why", "files": {name: [sha, size, time]}}], oldest first."""
    try:
        return (sec.load_json_object(_kept(pid) / "snaps.json")).get("snaps") or []
    except Exception as e:                               # noqa: BLE001
        raise Trouble("the earlier states of this project can't be opened right now") from e


def snapshot(pid: str, why: str) -> int:
    """Keeps the project as it is now, if that differs from the last state kept. Returns that state's number. Files that look
    untouched (size and time) are not read again."""
    kept = snaps(pid)
    last = kept[-1]["files"] if kept else {}
    now = {}
    for rel, st in files(pid).items():
        was = last.get(rel)
        if was and was[1:] == [st.st_size, st.st_mtime_ns]:
            now[rel] = was
        elif st.st_size <= ONE:
            now[rel] = [_obj(pid, path_in(pid, rel).read_bytes()), st.st_size, st.st_mtime_ns]
    if kept and {r: f[0] for r, f in now.items()} == {r: f[0] for r, f in last.items()}:
        return kept[-1]["n"]
    kept.append({"n": kept[-1]["n"] + 1 if kept else 1, "at": time.time(), "why": why[:120], "files": now})
    if len(kept) > SNAPS:                                # the first stays: it is how the project came
        del kept[1:len(kept) - SNAPS + 1]
        used = {f[0] for s in kept for f in s["files"].values()}
        for p in (_kept(pid) / "objects").iterdir():
            if p.name not in used:
                p.unlink(missing_ok=True)
    sec.write_text(_kept(pid) / "snaps.json", json.dumps({"snaps": kept}))
    return kept[-1]["n"]


def restore(pid: str, n: int) -> list[str]:
    """Puts state `n` back; the state left behind is kept too, so this can be undone. Returns the files that changed."""
    snapshot(pid, "before going back")
    then = next((s["files"] for s in snaps(pid) if s["n"] == n), None)
    if then is None:
        raise Trouble(f"there is no state {n}; history lists them")
    now, changed = snaps(pid)[-1]["files"], []
    for rel in now:
        if rel not in then:
            path_in(pid, rel).unlink(missing_ok=True)
            changed.append(rel)
    for rel, f in then.items():
        if (now.get(rel) or [None])[0] != f[0]:
            _write(pid, rel, _get(pid, f[0]))
            changed.append(rel)
    snapshot(pid, f"back to {n}")
    return sorted(changed)


def _text(data: bytes) -> str | None:
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", "replace").replace("\r\n", "\n")


def diff(pid: str, a: int | None = None) -> list[dict]:
    """What is different now from state `a` (none: how the project came): [{"path", "kind", "plus", "minus", "text"}]."""
    snapshot(pid, "as it was")
    kept = snaps(pid)
    if not kept:
        return []
    then = kept[0]["files"] if a is None else next((s["files"] for s in kept if s["n"] == a), None)
    if then is None:
        raise Trouble(f"there is no state {a}; history lists them")
    now, out = kept[-1]["files"], []
    for rel in sorted({*then, *now}):
        x, y = then.get(rel), now.get(rel)
        if x and y and x[0] == y[0]:
            continue
        old, new = (_text(_get(pid, f[0])) if f else "" for f in (x, y))
        lines = [] if old is None or new is None else list(difflib.unified_diff(old.splitlines(), new.splitlines(), "before/" + rel,
                                                                                "after/" + rel, lineterm=""))
        out.append({"path": rel, "kind": "changed" if x and y else "new" if y else "deleted",
                    "plus": sum(1 for z in lines if z[:1] == "+" and z[:3] != "+++"),
                    "minus": sum(1 for z in lines if z[:1] == "-" and z[:3] != "---"),
                    "text": "\n".join(lines) if lines else f"({rel} is not text)"})
    return out


def pack(pid: str) -> bytes:
    """The project as a zip, with every change since it came in CHANGES.diff."""
    changes = "\n".join(d["text"] for d in diff(pid))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files(pid):
            z.write(path_in(pid, rel), rel)
        if changes and len(snaps(pid)) > 1:
            z.writestr("CHANGES.diff", changes + "\n")
    return buf.getvalue()


# ------------------------------------------------------------------ deleting

def _drop(d: dict, pid: str) -> bool:
    """One project, with everything kept of it. True when it is gone. (`d` is saved by the caller.)"""
    for p in (_home(pid), _kept(pid)):
        shutil.rmtree(p, ignore_errors=True)
    if _home(pid).exists() or _kept(pid).exists():
        return False
    d["projects"].pop(pid, None)
    d["chats"] = {s: p for s, p in d["chats"].items() if p != pid}
    return True


def forget_chats(slots: set[str]) -> bool:
    """Deleted chats (`slots` in lower case). A project of a sealed mode goes with the last chat that worked on it; one of
    the ordinary mode stays until he deletes it."""
    if not _book().exists():
        return True
    try:
        with _LOCK:
            d, fine = _load(), True
            for pid, p in list(d["projects"].items()):
                mine = [s for s in p["slots"] if s.casefold() in slots]
                p["slots"] = [s for s in p["slots"] if s not in mine]
                if mine and not p["slots"] and p["mode"] != DEFAULT:
                    fine = _drop(d, pid) and fine
            d["chats"] = {s: p for s, p in d["chats"].items() if s.casefold() not in slots}
            _store(d)
            return fine
    except Exception as e:                               # noqa: BLE001
        fu._log("a chat's projects were not cleared: " + type(e).__name__)
        return False


def forget_all() -> tuple[bool, int]:
    """Clear everything: every sealed mode's projects, and which chat worked on what. (All of that is gone, how many
    projects stay.)"""
    if not _book().exists():
        return True, 0
    try:
        with _LOCK:
            d, fine = _load(), True
            for pid, p in list(d["projects"].items()):
                p["slots"] = []
                if p["mode"] != DEFAULT:
                    fine = _drop(d, pid) and fine
            d["chats"] = {}
            _store(d)
            return fine, sum(p["mode"] == DEFAULT for p in d["projects"].values())
    except Exception as e:                               # noqa: BLE001
        fu._log("the projects were not cleared: " + type(e).__name__)
        return False, 0


# ------------------------------------------------------------------ one answer's dealings

def _may(p: dict | None, slot: str, mode: str, moved: bool) -> bool:
    """May this chat open that project: it is of the chat's mode, or the chat has worked on it and went up to a higher mode since
    (`moved`: the phone says which mode a chat is in, and the server let it in). Never down to the ordinary mode."""
    return bool(p) and (p["mode"] == mode or (slot in p["slots"] and mode != DEFAULT and (p["mode"] == DEFAULT or moved)))


def note(slot, mode: str, moved: bool = False) -> str:
    """For the end of his message: which project "it" is."""
    if not _book().exists():
        return ""
    try:
        d, slot = _load(), str(slot or "chat")
    except Trouble:
        return ""
    p = d["projects"].get(d["chats"].get(slot) or "")
    return f"(Added automatically: the project this chat works on is {p['name']}.)" if _may(p, slot, mode, moved) else ""


class _All:
    def __contains__(self, _):
        return True

    def add(self, _):
        pass


class ProjectTurn(fs.Turn):
    """fixer_self.Turn on a project's files, named "<project>/<file>". Its record is this answer's alone."""
    whose = "the project"

    def __init__(self, slot, emit):
        super().__init__(slot, "", emit)
        self._book, self._hinted = {}, _All()            # (no job here, so no hint to set one)
        self.pid, self.name, self.outside = "", "", False

    def _save(self) -> None:
        pass

    def view(self) -> dict:
        if self._seen is None:
            self._seen = {f"{self.name}/{r}": ("project", r) for r in files(self.pid)}
        return self._seen

    def text(self, path: str) -> str:
        if self.outside:
            fs.mark_outside(self.slot)
        return self._peek(path)

    def _peek(self, path: str) -> str:
        p = path_in(self.pid, self.view()[path][1])
        data = p.read_bytes() if p.stat().st_size <= 2_000_000 else b"\0"
        got = _text(data)
        return f"(not text, or over 2 MB: {p.stat().st_size:,} bytes)" if got is None else got


class Work:
    """The four tools in one answer. `mode`: the chat's mode; `moved`: the phone said it, so a project this chat works on goes up
    with it. `me`: the answer's fixer_self.Turn. `held()`: the files he attached. `fetch(link)`: a repository as a zip."""

    def __init__(self, slot, mode: str, me, emit, cancel, held=dict, fetch=None, moved: bool = False, runs: bool = True,
                 minutes: float = 5, memory_gb: float = 2, disk_mb: float = 1024):
        self.slot, self.mode, self.me, self.emit, self.cancel = str(slot or "chat"), mode, me, emit, cancel
        self.held, self.fetch, self.moved = held, fetch, moved
        self.runs, self.minutes, self.limits = runs, minutes, {"memory_gb": memory_gb, "disk_mb": disk_mb}
        self.turn = ProjectTurn(self.slot, emit)
        self.changed: dict[str, set] = {}                # in this answer: project -> its files
        self.ran: list[list] = []                        # [project, words, still true of the files as they are]
        me.beside.append(self.proof)
        with _LOCK:
            try:
                self._open(_load()["chats"].get(self.slot))
            except Trouble:
                pass

    # ---- which project

    def _mine(self, d: dict) -> dict[str, dict]:
        return {pid: p for pid, p in d["projects"].items() if p["mode"] == self.mode}

    def _open(self, pid: str | None) -> bool:
        """The project this chat works on, if it is of this chat's mode or the chat took it up to a higher one. A project that
        goes up takes only this chat with it: the others stay in the mode it left, and have no hold on it any more."""
        d = _load()
        p = d["projects"].get(pid or "")
        if not _may(p, self.slot, self.mode, self.moved):
            return False
        if p["mode"] != self.mode or self.slot not in p["slots"] or d["chats"].get(self.slot) != pid:
            if p["mode"] != self.mode:
                p["slots"] = []
                d["chats"] = {s: q for s, q in d["chats"].items() if q != pid}
            p["mode"], d["chats"][self.slot] = self.mode, pid
            p["slots"] = [*[s for s in p["slots"] if s != self.slot], self.slot]
            _store(d)
        t = self.turn
        if t.pid != pid:
            t.pid, t.name, t._seen = pid, p["name"], None
        t.outside = bool(p["outside"])
        return True

    def _named(self, name="") -> str:
        """The project called `name` in this mode, or this chat's own. Returns its id."""
        name = str(name or "").strip().lower()
        if name:
            pid = next((i for i, p in self._mine(_load()).items() if p["name"] == name), None)
            if not pid or not self._open(pid):
                raise Trouble(f"there is no project called {name}; list shows them")
        elif self.turn.pid and not self._open(self.turn.pid):       # gone, or up with another chat since this answer began
            self.turn.pid, self.turn.name, self.turn._seen = "", "", None
        if not self.turn.pid:
            raise Trouble("this chat has no project yet: make one with projects, new or bring_in")
        return self.turn.pid

    def _taint(self) -> None:
        """Written after this chat read something from outside: the project counts as outside from here on, for good."""
        if self.turn.outside or self.me.clean:
            return
        d = _load()
        if self.turn.pid not in d["projects"]:
            return
        d["projects"][self.turn.pid]["outside"] = True
        _store(d)
        self.turn.outside = True

    # ---- the tools

    names = NAMES

    def call(self, name: str, args: dict, read_outside: bool = False) -> tuple[str, bool]:
        """(what the model is told, does it hold words from outside)."""
        room = args.get("_room") if isinstance(args.get("_room"), int) else fs.READ_CHARS      # set by brain_agent.run, never by the model
        try:
            if self.cancel is not None and self.cancel.is_set():
                raise Trouble("stopped")
            if name == "run_code":                       # (not under the lock: it can take minutes)
                with _LOCK:
                    self._named()
                got = self._run(args)
            else:
                link = str(args.get("from") or "").strip() if name == "projects" and args.get("action") == "bring_in" else ""
                if re.match(r"https?://", link, re.I):
                    if not self.fetch:
                        raise Trouble("links can't be fetched here")
                    self.emit({"t": "status", "v": "Fetching the repository…"})
                    args = {**args, "_zip": self.fetch(link)}
                with _LOCK:
                    if name != "projects":
                        self._named()
                    got = {"projects": lambda: self._projects(args, read_outside), "project_files": lambda: self._files(args),
                           "change_file": lambda: self._change(args)}[name]()
        except (Trouble, box.Off) as e:
            got = f"Not done: {e}."
        except Exception as e:                           # noqa: BLE001 - his chat goes on whatever a file does
            got = (f"Not done: {str(e).rstrip('.')}." if type(e).__name__ == "UserFacing" else f"That didn't work ({type(e).__name__}).")
        if self.turn.outside:                            # its names and what it prints are outside words as well
            fs.mark_outside(self.slot)
            self.me.took_in = True
        if len(got) > room:
            got = got[:max(0, room - 60)] + f"\n(Cut here: {len(got) - max(0, room - 60):,} more characters.)"
        return got, self.turn.outside

    def _projects(self, args: dict, read_outside: bool) -> str:
        act = str(args.get("action") or "list")
        if act == "list":
            rows = []
            for pid, p in sorted(self._mine(_load()).items(), key=lambda x: x[1]["name"]):
                got = files(pid)
                rows.append(f"{p['name']}: {len(got)} files, {sum(s.st_size for s in got.values()) / 1024:,.0f} KB, since "
                            f"{datetime.date.fromtimestamp(p['at']):%d %b %Y}" + (", from outside" if p["outside"] else "")
                            + (" (this chat's)" if pid == self.turn.pid else ""))
            return "\n".join(rows) or "There are no projects yet."
        if act in ("new", "bring_in"):
            return self._begin(args, act == "bring_in")
        if act == "close":
            d = _load()
            d["chats"].pop(self.slot, None)
            _store(d)
            self.turn.pid, self.turn.name, self.turn._seen = "", "", None
            return "This chat works on no project now. The project stays."
        pid = self._named(args.get("name"))
        name = self.turn.name
        if act == "hand_over":
            data = pack(pid)
            if len(data) > OUT_MAX:
                raise Trouble(f"the zip is {len(data) // 2 ** 20} MB, and {OUT_MAX // 2 ** 20} is the most a chat can carry")
            self.emit({"t": "file", "name": name + ".zip", "v": base64.b64encode(data).decode()})
            return f"Sent to me: {name}.zip, {len(files(pid))} files" + (" and CHANGES.diff" if len(snaps(pid)) > 1 else "") + "."
        if act == "history":
            snapshot(pid, "as it was")
            return "\n".join(f"{s['n']} · {datetime.datetime.fromtimestamp(s['at']):%d %b %H:%M} · {s['why']}" for s in snaps(pid)[-30:])
        if act == "undo":
            now = snapshot(pid, "before going back")
            kept = [s["n"] for s in snaps(pid)]
            to = args.get("number")
            if not isinstance(to, int):
                if len(kept) < 2:
                    raise Trouble("nothing was changed yet")
                to = kept[kept.index(now) - 1]
            got = restore(pid, to)
            self._touched(got)
            return f"Back to state {to}. Changed: {', '.join(got) or 'nothing'}. The state before this is {now}, so this can be undone too."
        if act == "delete":
            if read_outside:
                raise Trouble("after reading things from outside, a project is only deleted in a new message from me: ask me first")
            d = _load()
            if not _drop(d, pid):
                raise Trouble("something still holds its files; try again in a moment")
            _store(d)
            self.turn.pid, self.turn.name, self.turn._seen = "", "", None
            return f"{name} is gone, with every earlier state of it."
        raise Trouble("the actions are list, new, bring_in, hand_over, undo, history, close and delete")

    def _begin(self, args: dict, fill: bool) -> str:
        name = str(args.get("name") or "").strip().lower()
        if not NAME.fullmatch(name):
            raise Trouble("give it a short lowercase name: letters, digits and dashes")
        items, left, source, outside = [], [], "", not self.me.clean
        if fill:
            source, outside = str(args.get("from") or "files").strip(), True
            if args.get("_zip"):
                items, left = unpack(args["_zip"])
            else:
                held = self.held()
                pick = [source] if source in held else list(held)
                if not pick:
                    raise Trouble("no file was attached in this chat; ask me to attach a zip or the files")
                for f in pick:
                    if f.lower().endswith(".zip"):
                        got, out = unpack(held[f])
                        items, left = items + got, left + out
                    elif KEYS.search(f):
                        left.append(f)
                    else:
                        items.append((clean(f), held[f]))
            if not items:
                raise Trouble("there was nothing in it to use")
        d = _load()
        pid = next((i for i, p in self._mine(d).items() if p["name"] == name), None)
        if pid and (not fill or files(pid)):
            raise Trouble(f"there is a project called {name} already")
        made = not pid
        if made:
            if len(d["projects"]) >= MOST:
                raise Trouble(f"there is room for {MOST} projects; delete one first")
            pid = os.urandom(8).hex()
        try:
            if made:
                box.open_to(pid, _home(pid))
            _room_for(pid, {r: len(b) for r, b in items})
            for rel, data in items:
                _write(pid, rel, data)
            snapshot(pid, "brought in" if fill else "new")
        except BaseException:
            if made:
                for p in (_home(pid), _kept(pid)):
                    shutil.rmtree(p, ignore_errors=True)
            raise
        if made:
            d["projects"][pid] = {"name": name, "mode": self.mode, "outside": outside, "at": time.time(), "slots": []}
        d["projects"][pid]["outside"] |= outside
        _store(d)
        self._open(pid)
        self.turn._seen = None
        if not fill:
            return f"{name} is made, empty. change_file makes its files."
        return (f"Brought in {len(items)} files ({sum(len(b) for _, b in items) / 1024:,.0f} KB)." +
                (f" Left out: {', '.join(left[:20])}" + (f" and {len(left) - 20} more" if len(left) > 20 else "") + "." if left else ""))

    def _files(self, args: dict) -> str:
        act, t = str(args.get("action") or "list"), self.turn
        self.emit({"t": "status", "v": f"Reading {t.name}"})
        if act == "changes":
            n = args.get("number")
            got = diff(t.pid, n if isinstance(n, int) else None)
            head = "\n".join(f"{d['path']}: {d['kind']}, +{d['plus']} -{d['minus']}" for d in got)
            body = "\n\n".join(d["text"] for d in got)
            room = max(300, t._limit(args) - len(head))
            return (head + "\n\n" + (body if len(body) <= room else body[:room] + f"\n(more: {len(body) - room:,} characters; read the files)")
                    ) if got else "Nothing is different."
        if act not in ("list", "search", "outline", "read"):
            raise Trouble("the actions are list, search, outline, read and changes")
        if not t.view():
            return "The project is empty."
        return t.outline(args) if act == "outline" else t.read(args)

    def _touched(self, rels) -> None:
        self.turn._seen = None
        if rels:
            self.changed.setdefault(self.turn.name, set()).update(rels)
            for r in self.ran:
                if r[0] == self.turn.name:
                    r[2] = False

    def _change(self, args: dict) -> str:
        t, want = self.turn, str(args.get("path") or "").strip().replace("\\", "/")
        find, new = str(args.get("find") or "").replace("\r\n", "\n"), str(args.get("replace") or "").replace("\r\n", "\n")
        full = want if want in t.view() else f"{t.name}/{want}"
        rel = t.view()[full][1] if full in t.view() else clean(want[len(t.name) + 1:] if want.startswith(t.name + "/") else want)
        rel = next((x for x in files(t.pid) if x.lower() == rel.lower()), rel)       # Windows takes A.py and a.py for one file
        full, known = f"{t.name}/{rel}", f"{t.name}/{rel}" in t.view()
        if KEYS.search(rel):
            raise Trouble("a file for keys is not written here")
        self.emit({"t": "status", "v": f"Changing {full}"})
        p, old, raw, at = path_in(t.pid, rel), None, b"", 0
        if known:
            raw = p.read_bytes()
            if not args.get("delete"):
                try:
                    old = raw.decode("utf-8").replace("\r\n", "\n")
                except UnicodeDecodeError:
                    raise Trouble(f"{rel} is not text I can change") from None
        elif find or args.get("delete"):
            raise Trouble(f"there is no {rel} in the project; list shows its files")
        snapshot(t.pid, "before a change")                # what a run changed is kept as well
        if args.get("delete"):
            p.unlink()
            self._taint()
            self._touched([rel])
            snapshot(t.pid, f"{rel} deleted")
            return f"{rel} is deleted. undo brings it back."
        if known and args.get("whole"):
            e = t.now.get(full) or {}
            if old and (e.get("h") != fs._print(old) or fs._gaps(e.get("r") or [], e.get("n") or 0)):
                raise Trouble(f"whole needs every line of {rel} read in this answer first")
            text = new
        elif known:
            if not find:
                raise Trouble("that file exists: give the exact text to replace in find, or whole")
            text, why, at = fs.put_in(old, find, new, args.get("line"))
            if text is None:
                return why
        else:
            text = new
        data = (text.replace("\n", "\r\n") if b"\r\n" in raw else text).encode("utf-8")
        _room_for(t.pid, {rel: len(data)})
        _write(t.pid, rel, data)
        self._taint()
        self._touched([rel])
        if known and not args.get("whole"):
            t._edited(full, old, find, new, at)
        else:
            t._edited(full, None, "", text)
        snapshot(t.pid, f"{rel} " + ("changed" if known else "made"))
        return ("Changed." if known else "Made.") + fs.parses(rel, text)

    def _run(self, args: dict) -> str:
        if not self.runs:
            raise Trouble("running code is switched off on this computer (run_code in its settings)")
        t, what, rel = self.turn, str(args.get("what") or "tests"), ""
        feed = str(args.get("input") or "").encode("utf-8")
        extra = [str(x) for x in args.get("args") or []][:40] if isinstance(args.get("args"), list) else []
        if args.get("path"):
            want = str(args["path"]).strip().replace("\\", "/")
            rel = clean(want[len(t.name) + 1:] if want.startswith(t.name + "/") and want in t.view() else want)
            if rel not in files(t.pid):
                raise Trouble(f"there is no {rel} in the project")
        if what == "words":
            code = str(args.get("text") or "")
            if not code.strip():
                raise Trouble("give the code in text")
            argv, feed, label = ["-", *extra], code.encode("utf-8"), "a piece of code"
        elif what == "file":
            if not rel.endswith(".py"):
                raise Trouble("only Python files can be run here")
            argv, label = [rel, *extra], rel
        elif what == "tests":
            argv, label = [box.tester(), *([rel] if rel else [])], "tests"
        else:
            raise Trouble("what is tests, file or words")
        minutes = args.get("minutes") if isinstance(args.get("minutes"), (int, float)) else self.minutes
        self.emit({"t": "status", "v": f"Running {'the tests of ' + t.name if what == 'tests' else label}"})
        with _LOCK:                                      # before it runs: what it writes may be read while it is still running
            self._taint()
        before = {r: (s.st_size, s.st_mtime_ns) for r, s in files(t.pid).items()}
        r = box.run(t.pid, _home(t.pid), argv, minutes=min(20.0, max(0.05, float(minutes))), cancel=self.cancel, feed=feed, **self.limits)
        made = sorted(k for k, s in files(t.pid).items() if before.get(k) != (s.st_size, s.st_mtime_ns))
        t._seen = None
        said = r.out                                     # names as he knows them, not where things are on this disk
        for where in (str(_home(t.pid) / "files") + os.sep, str(_home(t.pid)), str(fu.ROOT)):
            said = said.replace(where, "")
        head, words = r.first(), f"exit code {r.code}" if r.ended == "exit" else "stopped before it ended"
        if what == "tests":
            got = r.report or {}
            n = {k: got.get(k) if isinstance(got.get(k), int) else 0 for k in ("ran", "failed", "skipped", "scripts")}
            bad, unrun = ([x for x in got.get(k) or [] if isinstance(x, str)] for k in ("names", "unrun"))

            def many(k: int) -> str:
                return f"{k} test{'' if k == 1 else 's'}"
            left = f"{many(len(unrun))} not run" if unrun else ""
            if r.ended != "exit" or not got:
                words = "the tests did not finish"
            elif n["failed"]:
                words = f"{n['failed']} of {n['ran']} tests failed" + (f", {left}" if left else "")
            elif left:
                words = (f"{many(n['ran'])} passed, " if n["ran"] else "") + left
            elif not n["ran"] and not n["scripts"]:
                words = "no tests"
            elif r.code:
                words = f"0 of {n['ran']} tests failed"
            else:                                        # a script's exit code is not a test that passed, and is not called one
                words = ", ".join(x for x in (
                    f"{many(n['ran'])} passed" if n["ran"] else "",
                    f"{n['skipped']} skipped" if n["skipped"] else "",
                    ("script" if n["scripts"] == 1 else f"{n['scripts']} scripts") + " exit code 0" if n["scripts"] else "") if x)
            names = [x[:80] for x in bad + unrun][:20]
            head += f" {words[0].upper()}{words[1:]}" + (": " + ", ".join(names) if names else "") + "."
        self.ran.append([t.name, (label + ": " if what != "tests" else "") + words, True])
        return head + (f"\nIt wrote: {', '.join(made[:20])}" + (f" and {len(made) - 20} more" if len(made) > 20 else "") + "." if made else "") \
            + ("\n\n" + said.strip() if said.strip() else "\n\n(It printed nothing.)")

    # ---- under the answer

    def proof(self) -> str:
        """The computer's words about it: what was read, what was run and how that ended, and what was changed but not run."""
        out = [x for x in [self.turn.proof()] if x]
        for name in dict.fromkeys([*(r[0] for r in self.ran), *self.changed]):
            ran = [r for r in self.ran if r[0] == name][-6:]
            out.append(f"{name}: " + ("; ".join(w + ("" if fresh else " (before the last change)") for _, w, fresh in ran)
                                      if ran else "changed, nothing run"))
        return ". ".join(out)


# ------------------------------------------------------------------ what the model is told

def tools(runs: bool = True) -> list[dict]:
    from brain_agent import _fn, _s
    whole = {"type": "integer"}
    out = [
        _fn("projects", "My code projects on the computer, each in a folder of its own, apart from your own code. new makes an empty "
            "one; bring_in fills one from files I sent or a public repository's link (github.com, gitlab.com, codeberg.org). "
            "hand_over sends me the whole project as a zip. undo takes the last change back, or goes to a state that history "
            "lists. close ends this chat's work on it, delete removes it for good: only when I say so. The project this chat works on is the last one "
            "named.", {
                "action": {"type": "string", "enum": ["list", "new", "bring_in", "hand_over", "undo", "history", "close", "delete"]},
                "name": _s("the project: lowercase letters, digits, dashes"),
                "from": _s("bring_in: \"files\" for what I attached, or the link"),
                "number": {**whole, "description": "undo: the state to go to"}}, ["action"]),
        _fn("project_files", "Read the project this chat works on. Find first, read second: outline a file to see its functions with "
            "their lines, or search, then read what you need. changes shows what is different since the project came, or since a "
            "state from its history. Say only about the code what you read in this answer.", {
                "action": {"type": "string", "enum": ["list", "search", "outline", "read", "changes"]},
                "path": _s("the file; list, search: only paths containing this"),
                "text": _s("search: the words to find; outline: only entries with this"),
                "name": _s("read, outline: one function or class"),
                "line": {**whole, "description": "read, outline: the line to start at"},
                "to": {**whole, "description": "read: the last line you want"},
                "number": {**whole, "description": "changes: the state to compare with"}}, ["action"]),
        _fn("change_file", "Change one file of the project: the exact text to replace, copied without line numbers. Empty find with a "
            "new path makes a new file. whole replaces a file you have read completely. Every change can be undone."
            + (" After a change, run the tests." if runs else ""), {
                "path": _s("the file"), "find": _s("the exact text to replace"), "replace": _s("the new text"),
                "line": {**whole, "description": "when the text occurs more than once: the one nearest this line"},
                "whole": {"type": "boolean"}, "delete": {"type": "boolean"}}, ["path"]),
    ]
    if runs:
        out.append(_fn(
            "run_code", "Run the project's tests, one of its Python files, or a short piece of Python, and get the exit code and the "
            "output. It runs shut in: it sees only this project, has no internet and no added packages, and ends at the time limit. "
            "Never say something works or passes unless a run in this answer showed it.", {
                "what": {"type": "string", "enum": ["tests", "file", "words"]},
                "path": _s("file: which; tests: only this test file"), "text": _s("words: the code"),
                "args": {"type": "array", "items": {"type": "string"}}, "input": _s("file: what it reads as typed input"),
                "minutes": {"type": "number", "description": "5 unless it needs more, 20 at most"}}, ["what"]))
    return out
