"""move_home: moves the whole of Fixer to another disk, once (12-26). Not part of the install; it goes from the repository after the move.

    python move_home.py preflight        is everything ready, what will be copied, what is left behind, what else names the old place
    python move_home.py copy --first     the big parts, while Fixer runs
    python move_home.py copy --rest      Fixer is stopped: everything else, and what changed meanwhile
    python move_home.py rewrite          in the copy only: the old path becomes the new one
    python move_home.py prove            is the copy the same, as well protected, and free of the old path. ALL YES, or the counts
    python move_home.py switch           what lies outside the folder points at the new place
    python move_home.py back             undoes switch, until clean
    python move_home.py clean --word DELETE     deletes the old place; Fixer has to run, proven, from the new one
    --from / --to / --port               another pair of folders (the tests use them)

Run it with the installed Python, from the repository's desktop folder; `clean` with the Python of the new place. Every command can be
run again after it was cut off. It prints and logs counts, sizes, times and yes or no, never a name from inside the install.

Its record is in <the new place>/.move-home: encrypted, closed to the programs behind the wall, and sealed. There it notes, before it
does so, which folder it lets be listed for a moment; whatever a cut-off run left like that is closed again first of all."""
from __future__ import annotations

import base64
import collections
import contextlib
import ctypes
import hashlib
import io
import json
import mmap
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import fixer_secure as sec  # noqa: E402
import fixer_wall as wall  # noqa: E402
import fixerctl as fx  # noqa: E402

FROM, TO = r"C:\FixerDesktop", r"D:\FixerDesktop"
BOOK, WORD = ".move-home", "DELETE"
# Nothing in the source uses these any more (checked 12-26), and the server makes run and tmp anew at its start
UNUSED = {"comfyui-v0455": "the old picture engine", "browser": "the second browser", "comfy-models": "an empty model folder", "run": "working folders",
          "tmp": "working folders"}
FIRST = ("basalt", "models", "comfyui", "venv", "voice", "browsers", ".fixer-private")
PARTS = {"models": "picture, video, song and helper models", ".fixer-private": "add-ons", "comfyui": "the picture engine", "venv": "the server's Python",
         "voice": "voice tools", "browsers": "the browser", "basalt": "chat engines"}
BLOB = re.compile(r"models/(?:.*/)?(?:models|datasets|spaces)--[^/]+/blobs/[^/]+", re.I)
WEIGHTS = {".safetensors", ".gguf", ".basalt", ".sft", ".ckpt", ".pt", ".pth", ".bin", ".onnx", ".npz", ".part"}
PACKED = {".gz", ".tgz", ".7z", ".rar", ".xz", ".zst", ".bz2", ".pack", ".cab"}
PHONE = b"FXPK1\n"                                       # brain_memory.Disk.MARK: sealed under a key that only the phone has
ROOM_GB, WHOLE, PIECE = 20, 64 * 2 ** 20, 8 * 2 ** 20
KEPT_ATTRIBUTES = 0x1 | 0x2 | 0x4 | 0x20 | 0x2000        # read-only, hidden, system, archive, not indexed
KINDS = ("text and settings", "code", "the Pythons' own files", "launcher programs", "package records", "sealed records")

# what lies outside the folder and may name it (the tests put their own places here)
_ME, _APP = Path(os.environ.get("USERPROFILE") or Path.home()), Path(os.environ.get("APPDATA") or Path.home())
_MENU = r"Microsoft\Windows\Start Menu\Programs"
_ALL, _PUBLIC = Path(os.environ.get("ProgramData") or "C:/ProgramData"), Path(os.environ.get("PUBLIC") or "C:/Users/Public")
_CV = r"Software\Microsoft\Windows\CurrentVersion"
PLACES: dict = {
    # (folder, with what is in the folders in it)
    "folders": [(_APP / _MENU, True), (_ALL / _MENU, True), (_ME / "Desktop", False), (_PUBLIC / "Desktop", False), (_ME, False), (_ME / ".local" / "bin", False),
                (_APP / r"Microsoft\Internet Explorer\Quick Launch", True)],
    "run": [(h, _CV + "\\" + n) for h in ("HKCU", "HKLM") for n in ("Run", "RunOnce")] + [("HKLM", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")],
    "env": [("HKCU", "Environment"), ("HKLM", r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")],
    "firewall": ("HKLM", r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"),
    "tasks": True, "ubuntu": "Ubuntu"}
LAUNCHERS = {".cmd", ".bat", ".ps1", ".vbs", ".pyw", ".sh", ".url"}

P, D = ctypes.c_void_p, ctypes.c_uint32
_k, _a = (ctypes.WinDLL(x, use_last_error=True) for x in ("kernel32", "advapi32"))
_k.CreateFileW.restype = P
_k.CreateFileW.argtypes = [ctypes.c_wchar_p, D, D, P, D, D, P]
_k.ReadFile.argtypes = [P, P, D, P, P]
_k.CloseHandle.argtypes = _k.LocalFree.argtypes = _k.FindClose.argtypes = [P]
_k.SetFileTime.argtypes = [P, P, P, P]
_k.FindFirstStreamW.restype = P
_k.FindFirstStreamW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, P, D]
_k.FindNextStreamW.argtypes = [P, P]
_BAD = P(-1).value


class No(Exception):
    """Not done: why, in fixed words."""


# ------------------------------------------------------------------ Windows' marks

def long(p: str) -> str:
    """A path of any length."""
    return p if p.startswith("\\\\?\\") else "\\\\?\\" + p


def rights(path: str) -> tuple[str, str]:
    """(who may do what, the low or closed mark), as Windows writes them; "" = no mark."""
    need = D()
    _a.GetFileSecurityW(ctypes.c_wchar_p(path), 4 | 0x10, None, 0, ctypes.byref(need))
    sd, text = ctypes.create_string_buffer(max(need.value, 1)), P()
    if not _a.GetFileSecurityW(ctypes.c_wchar_p(path), 4 | 0x10, sd, need, ctypes.byref(need)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not _a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 4 | 0x10, ctypes.byref(text), None):
        raise ctypes.WinError(ctypes.get_last_error())
    got = ctypes.wstring_at(text.value)
    _k.LocalFree(text)
    dacl, _, sacl = got.partition("S:")
    # (whether a mark was handed down or set here makes no difference to what it does)
    return dacl, "".join(f"({t};{';'.join([''.join(re.findall('OI|CI|NP|IO', f)), *r])})" for t, f, *r in
                         (x.split(";") for x in re.findall(r"\((ML;[^)]*)\)", sacl)))


def set_rights(path: str, dacl: str | None = None, mark: str | None = None) -> None:
    """Exactly these, for this one file or folder: nothing is handed on to what is in it."""
    for what, text in ((4, dacl), (0x10, None if mark is None else "S:" + mark)):
        if text is None:
            continue
        sd = P()
        if not _a.ConvertStringSecurityDescriptorToSecurityDescriptorW(ctypes.c_wchar_p(text), 1, ctypes.byref(sd), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if what == 4 and "AI" in text.partition("(")[0]:
                _a.SetSecurityDescriptorControl(sd, 0x100, 0x100)
            if not _a.SetFileSecurityW(ctypes.c_wchar_p(path), what, sd):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _k.LocalFree(sd)


REFUSAL = re.compile(r"\(D;;(?:CC|0x1);;;WD\)")          # what fixer_secure.hide_names sets: nobody lists this folder


def encrypted(path: str) -> bool:
    return bool(os.lstat(path).st_file_attributes & 0x4000)


def set_encrypted(path: str, on: bool) -> None:
    if encrypted(path) != on:
        (_a.EncryptFileW(ctypes.c_wchar_p(path)) if on else _a.DecryptFileW(ctypes.c_wchar_p(path), 0))
        if encrypted(path) != on:
            raise OSError("Windows did not set the encryption mark")


def set_times(path: str, st) -> None:
    h = _k.CreateFileW(path, 0x100, 7, None, 3, 0x02000000 | 0x00200000, None)       # (the link itself, and folders too)
    if h == _BAD:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        born, last = (ctypes.c_uint64(ns // 100 + 116444736000000000) for ns in (getattr(st, "st_birthtime_ns", st.st_mtime_ns), st.st_mtime_ns))
        if not _k.SetFileTime(h, ctypes.byref(born), None, ctypes.byref(last)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _k.CloseHandle(h)


def set_attributes(path: str, st) -> None:
    now = os.lstat(path).st_file_attributes
    if (now ^ st.st_file_attributes) & KEPT_ATTRIBUTES:
        if not _k.SetFileAttributesW(ctypes.c_wchar_p(path), (st.st_file_attributes & KEPT_ATTRIBUTES) or 0x80):
            raise ctypes.WinError(ctypes.get_last_error())


class _Stream(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int64), ("name", ctypes.c_wchar * 296)]


def streams(path: str) -> list[str]:
    """What Windows keeps beside a file's content under its name (where it was downloaded from)."""
    s, out = _Stream(), []
    h = _k.FindFirstStreamW(path, 0, ctypes.byref(s), 0)
    if h == _BAD:
        return out
    try:
        more = True
        while more:
            if s.name.endswith(":$DATA") and s.name != "::$DATA":
                out.append(s.name[:-6])
            more = _k.FindNextStreamW(h, ctypes.byref(s))
    finally:
        _k.FindClose(h)
    return sorted(out)


def from_disk(path: str):
    """The file in pieces, read from the disk itself and not from what Windows still has of it in memory."""
    h = _k.CreateFileW(path, 0x80000000, 7, None, 3, 0x20000000 | 0x08000000, None)
    if h == _BAD:
        raise ctypes.WinError(ctypes.get_last_error())
    room, got = mmap.mmap(-1, PIECE), D()
    at = (ctypes.c_char * PIECE).from_buffer(room)
    try:
        while True:
            if not _k.ReadFile(h, at, PIECE, ctypes.byref(got), None):
                if ctypes.get_last_error() == 38:        # the end
                    return
                raise ctypes.WinError(ctypes.get_last_error())
            if not got.value:
                return
            yield room[:got.value]
            if got.value < PIECE:
                return
    finally:
        del at
        room.close()
        _k.CloseHandle(h)


# ------------------------------------------------------------------ the old path in what a file holds

class Path_:
    """Finds the old root in bytes, in every way it is written, and puts the new one in its place at the same length."""

    def __init__(self, old: str, new: str):
        a, b = ([p[0], *p[3:].split("\\")] for p in (old, new))
        if len(a) != len(b) or len(old) != len(new):
            raise No("the two places must have paths of the same length and depth")
        self.a, self.b = a, b
        self.find = [self._pattern(x, wide) for wide in (False, True) for x in ("drive", "ubuntu", "bash")]
        self.needles = [a[-1].lower().encode(c) for c in ("utf-8", "utf-16-le")]

    def _pattern(self, form: str, wide: bool):
        def lit(s: str) -> str:
            return "".join(re.escape(c) + (r"\x00" if wide else "") for c in s)

        def one(chars: str) -> str:
            return f"(?:[{chars}]" + (r"\x00)" if wide else ")")
        sep = f"(?:{one(chr(92) * 2 + '/')}+|{lit('%5c')}|{lit('%2f')})"
        head = {"drive": f"({lit(self.a[0])})(?:{lit(':')}|{lit('%3a')}|{lit('$')})", "ubuntu": f"{sep}{lit('mnt')}{sep}({lit(self.a[0])})",
                "bash": (r"(?:(?<![\w.\\/-]\x00)|(?<=\\\x00n\x00))" if wide else r"(?:(?<![\w.\\/-])|(?<=\\n))") + lit("/") + f"({lit(self.a[0])})"}[form]
        end = r"(?![\w-]\x00)" if wide else r"(?![\w-])"
        return re.compile((head + "".join(f"{sep}({lit(c)})" for c in self.a[1:]) + end).encode("utf-8"), re.I)

    def held(self, data) -> bool:
        low = bytes(data).lower()
        return any(n in low for n in self.needles) and any(f.search(data) for f in self.find)

    def changes(self, data: bytes) -> list[tuple[int, bytes, bytes]]:
        """[(where, what stands there, what goes there)]"""
        low, out = data.lower(), {}
        if not any(n in low for n in self.needles):
            return []
        for i, f in enumerate(self.find):
            code = "utf-16-le" if i > 2 else "utf-8"
            for m in f.finditer(data):
                got, last = b"", m.start()
                for g, (a, b) in enumerate(zip(self.a, self.b), 1):
                    said = m[g].decode(code)
                    if g == 1:
                        to = b.lower() if said.islower() else b.upper()
                    else:                                # (the case it is written in stays, where the names are the same)
                        to = said if a.casefold() == b.casefold() else b.lower() if said != a and said.islower() else b
                    got, last = got + data[last:m.start(g)] + to.encode(code), m.end(g)
                got += data[last:m.end()]
                if len(got) == m.end() - m.start():
                    out.setdefault(m.start(), (m.start(), m[0], got))
        return [out[x] for x in sorted(out)]

    def text(self, s: str) -> str:
        return put(s.encode("utf-8", "surrogatepass"), self.changes(s.encode("utf-8", "surrogatepass"))).decode("utf-8", "surrogatepass")


def put(data: bytes, changes) -> bytes:
    if not changes:
        return data
    new = bytearray(data)
    for at, was, to in changes:
        if new[at:at + len(was)] != was or len(was) != len(to):
            raise ValueError("not where it was")
        new[at:at + len(was)] = to
    return bytes(new)


LINE = re.compile(re.escape(sec.LOG_MARK) + rb"([A-Za-z0-9+/]{40,}={0,2})")
HEX, WHEEL = re.compile(rb"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])"), re.compile(rb"(?<=sha256=)[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")


class Shut(Exception):
    """Sealed, and not to be opened here."""


def _unseal(blob: bytes) -> bytes:
    try:
        return sec._unprotect(blob)
    except OSError:
        raise Shut from None


def _seal(text: bytes) -> bytes:
    blob = sec._protect(text)
    if sec._unprotect(blob) != text:
        raise OSError("a sealed record did not open again")
    return blob


def through(data: bytes, f, key: str = "") -> bytes:
    """`data` with f(key, its content) in place of its content, however it is wrapped: sealed records, sealed lines, what lies in a sealed
    record as base64, zip files. What f leaves as it is stays the same to the byte."""
    if data.startswith(sec.MAGIC):
        inner = _unseal(data[len(sec.MAGIC):])
        new = through(inner, f, key + "s")
        return data if new == inner else sec.MAGIC + _seal(new)
    if key.endswith("s") and len(data) >= 40 and len(data) % 4 == 0 and re.fullmatch(rb"[A-Za-z0-9+/]+={0,2}", data):
        inner = base64.b64decode(data)
        if base64.b64encode(inner) == data:
            new = through(inner, f, key + "b")
            return data if new == inner else base64.b64encode(new)
    if data[:4] == b"PK\3\4":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                was = [(i, z.read(i)) for i in z.infolist()]
        except Exception:                                # noqa: BLE001 - (no whole zip: looked at as it is)
            was = None
        if was is not None:
            f(key + "z", json.dumps([[i.filename, i.date_time, i.compress_type, i.external_attr] for i, _ in was]).encode())
            new = [through(b, f, f"{key}z{n}.") for n, (_, b) in enumerate(was)]
            if all(a == b for a, (_, b) in zip(new, was)):
                return data
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                for (i, _), b in zip(was, new):
                    to = zipfile.ZipInfo(i.filename, i.date_time)
                    to.compress_type, to.external_attr, to.create_system, to.extra, to.comment = i.compress_type, i.external_attr, i.create_system, i.extra, i.comment
                    z.writestr(to, b)
            return out.getvalue()
    if sec.LOG_MARK in data and (found := list(LINE.finditer(data))):
        out, last = [], 0
        for n, m in enumerate(found):
            try:
                inner = _unseal(base64.b64decode(m[1]))
            except (Shut, ValueError):
                inner = None
            out.append(f(f"{key}t{n}", data[last:m.start()]))
            if inner is None:
                out.append(m[0])
            else:
                new = f(f"{key}l{n}", inner)
                out.append(m[0] if new == inner else sec.LOG_MARK + base64.b64encode(_seal(new)))
            last = m.end()
        return b"".join([*out, f(key + "t", data[last:])])
    return f(key, data)


def is_model(rel: str, size: int) -> bool:
    low = rel.lower()
    return BLOB.fullmatch(low) is not None or (size >= 2 ** 20 and os.path.splitext(low)[1] in WEIGHTS)


def kind_of(rel: str, data: bytes) -> str:
    low = rel.lower()
    name = low.rsplit("/", 1)[-1]
    if data.startswith(sec.MAGIC) or data.startswith(sec.LOG_MARK):
        return "sealed records"
    if data[:2] == b"MZ":
        return "launcher programs"
    if ".dist-info/" in low:
        return "package records"
    if name in ("pyvenv.cfg", "_virtualenv.py") or name.endswith(".pth") or "/scripts/" in low:
        return "the Pythons' own files"
    return "code" if name.endswith((".py", ".pyw", ".js", ".ps1", ".cmd", ".bat", ".sh")) else "text and settings"


# ------------------------------------------------------------------ what is in a folder

class Item:
    __slots__ = ("kind", "st", "to", "same")

    def __init__(self, kind: str, st, to: str = ""):
        self.kind, self.st, self.to, self.same = kind, st, to, ""      # kind: d(ir) f(ile) l(ink) j(unction); same: the first name of a file that has several


class Move:
    def __init__(self, src: str = FROM, dst: str = TO, port: int = fx.PORT):
        self.src, self.dst, self.port = os.path.abspath(src), os.path.abspath(dst), port
        self.s, self.d = long(self.src), long(self.dst)
        if self.src.casefold() == self.dst.casefold() or sec._within(sec._norm(self.dst), sec._norm(self.src)) or sec._within(sec._norm(self.src), sec._norm(self.dst)):
            raise No("the two places are the same, or one is in the other")
        self.path = Path_(self.src, self.dst)
        self.book = os.path.join(self.d, BOOK)
        self.lock, self.lines, self.told = threading.Lock(), [], 0.0
        self.renamed: dict[str, str] = {}                # what goes by another name in the copy: earlier states of a project's files (turn)
        self.planned: dict = {}
        self.sums_in: set[str] = set()                   # files that may name the sum of another

    # ---- saying and noting

    def say(self, text: str) -> None:
        print(text, flush=True)
        with contextlib.suppress(OSError):
            if os.path.isdir(self.book):
                sec.append_log(os.path.join(self.book, "log"), (time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n").encode())

    def state(self) -> dict:
        return sec.load_json_object(os.path.join(self.book, "state")) if os.path.isdir(self.book) else {}

    def note(self, **more) -> None:
        sec.update_json(os.path.join(self.book, "state"), lambda d: d.update(more), indent=None)

    def write_down(self, line: dict | None = None, now: bool = False) -> None:
        """One more line of the record of what is copied and rewritten; they go to the disk together."""
        with self.lock:
            if line is not None:
                self.lines.append(line)
            if self.lines and (now or len(self.lines) >= 200 or time.monotonic() - self.told > 2):
                sec.append_log(os.path.join(self.book, "done"), json.dumps(self.lines).encode())
                self.lines, self.told = [], time.monotonic()

    def record(self) -> tuple[dict, dict]:
        """({name: what was copied}, {name: how it was rewritten})."""
        have, turned = {}, {}
        try:
            with open(os.path.join(self.book, "done"), "rb") as f:
                raw = f.read()
        except OSError:
            return have, turned
        for m in LINE.finditer(raw):
            try:
                rows = json.loads(sec._unprotect(base64.b64decode(m[1])))
            except (OSError, ValueError):                # the last one, cut off
                continue
            for x in rows:
                if "c" in x:
                    have[x["c"]] = x["is"]
                    turned.pop(x["c"], None)
                elif "gone" in x:
                    have.pop(x["gone"], None)
                    turned.pop(x["gone"], None)
                elif "w" in x:
                    turned[x["w"]] = x
        return have, turned

    def begin(self) -> None:
        """The record's folder: only ever made in an empty target."""
        if not os.path.isdir(self.book):
            if os.path.lexists(self.d) and (not os.path.isdir(self.d) or os.listdir(self.d)):
                raise No("the new place is not empty")
            os.makedirs(self.d, exist_ok=True)
            self.dress(self.s, self.d, bare=True)        # (without the owner's full control nothing in it could be closed)
            new = self.book + "-new"
            os.mkdir(new)
            _a.EncryptFileW(ctypes.c_wchar_p(new))
            wall.close_reading(new)
            sec.write_text(os.path.join(new, "state"), json.dumps({"from": self.src, "to": self.dst, "at": time.time()}))
            os.rename(new, self.book)                    # last: a folder of this name is always whole
        st = self.state()
        if st.get("from", "").casefold() != self.src.casefold() or st.get("to", "").casefold() != self.dst.casefold():
            raise No("the new place holds the record of another move")

    # ---- folders that refuse to be listed

    def _lifted(self, path: str = "", dacl: str = "") -> None:
        p = os.path.join(self.book, "lifted")
        if path:
            sec.write_text(p, json.dumps({path: dacl}))
        else:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(p)

    def repair(self) -> int:
        """Closes again what a run that was cut off left open. How many."""
        p, n = os.path.join(self.book, "lifted"), 0
        if os.path.isfile(p):
            for path, dacl in sec.load_json_object(p).items():
                if os.path.isdir(path) and rights(path)[0] != dacl:
                    set_rights(path, dacl)
                    n += 1
            self._lifted()
        return n

    def names(self, folder: str) -> list:
        """What is in a folder. One that refuses is let be listed for that moment only, and noted first."""
        try:
            with os.scandir(folder) as it:
                return list(it)
        except PermissionError:
            was = rights(folder)[0]
            bare = REFUSAL.sub("", was)
            if bare == was:
                raise
        self._lifted(folder, was)
        try:
            set_rights(folder, bare)
            with os.scandir(folder) as it:
                return list(it)
        finally:
            set_rights(folder, was)
            if rights(folder)[0] != was:
                raise No("a folder that refuses to be listed could not be closed again")
            self._lifted()

    def walk(self, top: str, skip=lambda rel, name: False):
        """Every (name from the top with /, Item), folders before what is in them. Links are not followed."""
        todo = [("", top)]
        while todo:
            rel, folder = todo.pop()
            try:
                entries = self.names(folder)
            except FileNotFoundError:                    # (gone since: Fixer still runs during the first part)
                continue
            for e in entries:
                name = f"{rel}/{e.name}" if rel else e.name
                if skip(name, e.name) or name == BOOK:
                    continue
                full = os.path.join(folder, e.name)
                try:
                    st = os.lstat(full)
                    link = os.readlink(full) if e.is_junction() or e.is_symlink() else ""
                except FileNotFoundError:
                    continue
                if link:
                    yield name, Item("j" if e.is_junction() else "l", st, link)
                elif e.is_dir(follow_symlinks=False):
                    yield name, Item("d", st)
                    todo.append((name, full))
                else:
                    yield name, Item("f", st)

    def plan(self) -> tuple[dict, dict, dict]:
        """(what is to be copied, what is left behind: {kind: [files, bytes]}, links: {"in", "out"side, to what is "left" behind, "gone"})"""
        left, items = collections.defaultdict(lambda: [0, 0]), {}

        def weigh(kind: str, rel: str) -> None:
            left[kind][0] += 0
            for _, it in self.walk(os.path.join(self.s, rel.replace("/", "\\"))):
                if it.kind == "f":
                    left[kind][0] += 1
                    left[kind][1] += it.st.st_size

        def skip(rel: str, name: str) -> bool:
            kind = UNUSED.get(rel.lower()) or ("compiled Python" if name.lower() == "__pycache__" else "")
            if not kind or not os.path.isdir(p := os.path.join(self.s, rel.replace("/", "\\"))) or os.path.islink(p) or os.path.isjunction(p):
                return False
            aside.append((kind, rel))
            return True
        aside: list = []
        for rel, it in self.walk(self.s, skip):
            items[rel] = it
        for kind, rel in aside:
            weigh(kind, rel)
        links, aims, low = {"in": 0, "out": 0, "left": 0, "gone": 0}, set(), {rel.casefold() for rel in items}
        for rel, it in items.items():
            if it.kind in "lj":
                to = it.to.removeprefix("\\\\?\\").removeprefix("\\??\\")
                full = os.path.normpath(to if os.path.isabs(to) else os.path.join(self.src, os.path.dirname(rel.replace("/", "\\")), to))
                if not sec._within(os.path.normcase(full), os.path.normcase(self.src)):
                    links["out"] += 1
                    continue
                aim = os.path.relpath(full, self.src).replace("\\", "/").casefold()
                behind = any(aim == r.casefold() or aim.startswith(r.casefold() + "/") for _, r in aside)
                links["in" if aim in low or aim == "." else "left" if behind else "gone"] += 1
                aims.add(aim)
        for rel in [r for r, it in items.items() if it.kind == "f" and it.st.st_nlink == 1 and BLOB.fullmatch(r) and r.casefold() not in aims]:
            st = items.pop(rel).st
            left["model files nothing uses"][0] += 1
            left["model files nothing uses"][1] += st.st_size
        first: dict = {}
        for rel in sorted(items):                        # one file under several names stays one file
            it = items[rel]
            if it.kind == "f" and it.st.st_nlink > 1 and (one := first.setdefault((it.st.st_dev, it.st.st_ino), rel)) != rel:
                it.same = one
        self.planned = items
        return items, left, links

    # ---- is Fixer running

    def running(self, root: str) -> bool:
        """Is any program of the install at `root` alive, or its port open? What can't be looked at counts as running."""
        if fx.port_open(self.port):
            return True
        rows = fx.process_rows(root)
        if rows is None:
            return True
        up, mine = {r["pid"]: r["ppid"] for r in rows}, set()
        me = os.getpid()
        while me and me not in mine:                     # this program and the launchers that started it
            mine.add(me)
            me = up.get(me) or (os.getppid() if me == os.getpid() else None)
        top = fx._n(root)
        for r in rows:
            exe, cmd = fx._n(r["exe"]), fx._n(r["cmd"])
            if r["pid"] in mine or "move_home" in cmd:
                continue
            python = exe.rsplit("\\", 1)[-1] in ("python.exe", "pythonw.exe")
            if (exe and fx._under(exe, top)) or (python and (top + "\\") in cmd):
                return True
        return False

    def need_stopped(self) -> None:
        for root in (self.src, self.dst):
            if self.running(root):
                raise No("Fixer is not stopped")

    # ------------------------------------------------------------------ preflight

    def preflight(self) -> int:
        if not os.path.isdir(self.s):
            raise No("the old place is not there")
        self.begin()
        if self.state().get("switched"):
            raise No("the move was switched already")
        items, left, links = self.plan()
        have, turned = self.record()
        there = {rel for rel, _ in self.walk(self.d)}
        strange = len({r.casefold() for r in there} - {r.casefold() for r in (*items, *have, *(x["as"] for x in turned.values()))})
        self.say(f"the new place is empty or only holds this move: {'yes' if not strange else f'no, {strange} others'}")
        locked = [bitlocker(p) for p in (self.src, self.dst)]
        self.say(f"BitLocker protects both drives: {'yes' if all(locked) else 'no'}")
        sizes = collections.defaultdict(lambda: [0, 0])
        for rel, it in items.items():
            if it.kind == "f" and not it.same:
                top = rel.split("/", 1)[0].lower()
                part = "chat models" if rel.lower().startswith("basalt/model/") else PARTS.get(top, "settings, records, projects and tools")
                sizes[part][0] += 1
                sizes[part][1] += it.st.st_size
        for title, parts in (("copied", sizes), ("left behind", left)):
            self.say(f"{title}: {sum(n for n, _ in parts.values()):,} files, {gb(sum(b for _, b in parts.values()))}")
            for part, (n, b) in sorted(parts.items(), key=lambda x: -x[1][1]):
                self.say(f"  {part}: {n:,} files, {gb(b)}")
        done = sum(it.st.st_size for rel, it in items.items() if it.kind == "f" and same_file(have.get(rel), it.st))
        room = shutil.disk_usage(self.dst).free - (sum(b for _, b in sizes.values()) - done) >= ROOM_GB * 2 ** 30
        self.say(f"room for it: {'yes' if room else 'no'}")
        self.say(f"links inside: {links['in']}, to nothing: {links['gone']}, to what is left behind: {links['left']}, pointing outside: {links['out']}")
        self.outside()
        ok = not strange and all(locked) and room and not links["out"] and not links["left"]
        self.note(ready=ok)
        self.say("READY" if ok else "NOT READY")
        return 0 if ok else 1

    # ------------------------------------------------------------------ copy

    def dress(self, src: str, dst: str, bare: bool = False, key: bool = False) -> None:
        """The marks of one file or folder on another: encryption, who may do what, the low or closed mark. bare: without the refusal to be
        listed, which comes last. key: closed, whatever the old one is."""
        set_encrypted(dst, encrypted(src))
        (dacl, mark), now = self.wanted(src, key), rights(dst)
        if bare and now[0] != dacl:                      # (one that refuses already, from an earlier run, goes on refusing)
            dacl = REFUSAL.sub("", dacl)
        if now[0] != dacl:
            set_rights(dst, dacl)
        if now[1] != mark:
            set_rights(dst, mark=mark)
        if rights(dst) != (dacl, mark):
            raise OSError("Windows did not set the marks")

    @staticmethod
    def wanted(src: str, key: bool) -> tuple[str, str]:
        dacl, mark = rights(src)
        return dacl, "(ML;;NWNRNX;;;ME)" if key and "NR" not in mark else mark

    def copy_file(self, rel: str) -> None:
        a, b = (os.path.join(x, rel.replace("/", "\\")) for x in (self.s, self.d))
        if other := self.renamed.pop(rel, ""):
            drop(os.path.join(self.d, other.replace("/", "\\")))
        for _ in range(3):
            st = os.lstat(a)
            drop(b)
            with open(b, "xb"):
                pass
            set_encrypted(b, encrypted(a))
            with open(b, "r+b", buffering=0) as to:      # open before its rights are set, and empty until they are
                self.dress(a, b, key=is_key(rel))
                with open(a, "rb", buffering=0) as f:
                    room = memoryview(bytearray(min(PIECE, max(st.st_size, 1))))
                    while n := f.readinto(room):
                        wrote = 0
                        while wrote < n:
                            wrote += to.write(room[wrote:n])
            for name in streams(a):
                with open(a + name, "rb") as f, open(b + name, "wb") as to:
                    shutil.copyfileobj(f, to)
            now = os.lstat(a)
            if (now.st_size, now.st_mtime_ns) == (st.st_size, st.st_mtime_ns):
                set_times(b, st)
                set_attributes(b, st)
                self.write_down({"c": rel, "is": ["f", st.st_size, st.st_mtime_ns]})
                return
        raise OSError("it keeps changing")

    def copy(self, first: bool) -> int:
        st = self.state()
        if not st.get("ready"):
            raise No("preflight has not said READY")
        if st.get("switched"):
            raise No("the move was switched already")
        if not first:
            self.need_stopped()
        self.note(copied=False, rewritten=False, proved=False)
        since = time.monotonic()
        items, _, links = self.plan()
        if links["out"] or links["left"]:
            raise No("a link points outside, or to what is left behind")
        if first:
            items = {r: it for r, it in items.items() if r.split("/", 1)[0].lower() in FIRST}
        have, turned = self.record()
        self.renamed = {r: x["as"] for r, x in turned.items() if x["as"] != r}
        bad = 0
        path = lambda top, rel: os.path.join(top, rel.replace("/", "\\"))  # noqa: E731
        # what is gone from the old place since, or is something else now
        gone = [r for r, was in have.items() if (not first or r.split("/", 1)[0].lower() in FIRST) and (r not in items or items[r].kind != was[0])]
        for rel in sorted(gone, reverse=True):
            drop(path(self.d, self.renamed.pop(rel, rel)))
            self.write_down({"gone": rel})
            have.pop(rel)
        self.dress(self.s, self.d, bare=True)
        folders = [r for r, it in items.items() if it.kind == "d"]
        for rel in sorted(folders, key=lambda r: r.count("/")):
            try:
                os.makedirs(path(self.d, rel), exist_ok=True)
                self.dress(path(self.s, rel), path(self.d, rel), bare=True)
            except OSError:
                bad += 1
                continue
            if rel not in have:
                self.write_down({"c": rel, "is": ["d", 0, 0]})
        todo = [r for r, it in items.items() if it.kind == "f" and not it.same
                and not (same_file(have.get(r), it.st) and os.path.lexists(path(self.d, self.renamed.get(r, r))))]
        size, done, n, lock = sum(items[r].st.st_size for r in todo), 0, 0, threading.Lock()
        self.say(f"to copy: {len(todo):,} files, {gb(size)}")
        said = time.monotonic()

        def one(rel: str) -> None:
            nonlocal bad, done, n, said
            try:
                self.copy_file(rel)
            except OSError:
                with lock:
                    bad += 1
                return
            with lock:
                done, n = done + items[rel].st.st_size, n + 1
                if time.monotonic() - said > 15:
                    said = time.monotonic()
                    self.say(f"  {n:,} files, {gb(done)} of {gb(size)}")
        for big, at_once in ((False, 8), (True, 2)):
            with ThreadPoolExecutor(at_once) as ex:
                for _ in ex.map(one, [r for r in todo if (items[r].st.st_size > PIECE) == big]):
                    pass
        fresh = {*todo}
        for rel, it in items.items():
            try:
                if it.same and it.kind == "f" and not (same_file(have.get(rel), it.st) and it.same not in fresh and os.path.lexists(path(self.d, rel))):
                    drop(path(self.d, rel))
                    os.link(path(self.d, self.renamed.get(it.same, it.same)), path(self.d, rel))
                    self.write_down({"c": rel, "is": ["f", it.st.st_size, it.st.st_mtime_ns]})
                elif it.kind in "lj" and not (os.path.lexists(path(self.d, rel)) and os.readlink(path(self.d, rel)) == self.path.text(it.to)):
                    drop(path(self.d, rel))
                    to = self.path.text(it.to).removeprefix("\\\\?\\").removeprefix("\\??\\")
                    if it.kind == "j":
                        import _winapi
                        _winapi.CreateJunction(to, path(self.d, rel).removeprefix("\\\\?\\"))
                    else:
                        os.symlink(to, path(self.d, rel), target_is_directory=bool(it.st.st_file_attributes & 0x10))
                    self.write_down({"c": rel, "is": [it.kind, 0, 0]})
            except OSError:
                bad += 1
        bad += self.finish(items, folders)
        self.write_down(now=True)
        self.note(copied=not first and not bad)
        self.say(f"copied: {n:,} files, {gb(done)}, {time.monotonic() - since:.0f} s" + (f"; {bad:,} not" + (" yet" if first else "") if bad else ""))
        return 0 if first or not bad else 1

    def finish(self, items: dict, folders: list) -> int:
        """The folders' times, attributes and refusals, the innermost first."""
        bad = 0
        for rel in [*sorted(folders, key=lambda r: -r.count("/")), ""]:
            a, b = (os.path.join(x, rel.replace("/", "\\")) if rel else x for x in (self.s, self.d))
            try:
                self.dress(a, b)
                set_attributes(b, os.lstat(a))
                set_times(b, os.lstat(a))
            except OSError:
                bad += 1
        return bad

    # ------------------------------------------------------------------ rewrite

    def rewrite(self) -> int:
        """Always made from the old place's file, so a run that was cut off is simply done again."""
        st = self.state()
        if not st.get("copied"):
            raise No("the copy is not complete")
        if st.get("switched"):
            raise No("the move was switched already")
        self.need_stopped()
        self.note(proved=False)
        since = time.monotonic()
        items, _, _ = self.plan()
        _, turned = self.record()
        self.renamed = {r: x["as"] for r, x in turned.items() if x["as"] != r}
        sums: dict[bytes, bytes] = {}                    # what a rewritten file's SHA-256 was: what it is now, as hex and as wheels write it
        shut = collections.Counter()

        def know(old: str, new: str) -> bool:
            a, b = bytes.fromhex(old), bytes.fromhex(new)
            row = {old.encode(): new.encode(), base64.urlsafe_b64encode(a).rstrip(b"="): base64.urlsafe_b64encode(b).rstrip(b"=")}
            fresh = any(sums.get(k) != v for k, v in row.items())
            sums.update(row)
            return fresh
        for x in turned.values():
            for old, new in x["sum"]:
                know(old, new)
        todo = [r for r, it in items.items() if it.kind == "f" and not it.same and not is_model(r, it.st.st_size)]
        for look in range(8):                            # a list of sums that changes changes its own: until nothing moves
            again = False
            for rel in todo:
                st = items[rel].st
                try:
                    x = self.turn(rel, st, sums, turned.get(rel))
                except Shut:
                    shut["sealed and not to be opened here"] += not look
                    continue
                if x is None:
                    continue
                turned[rel] = x
                self.write_down(x)
                for old, new in x["sum"]:
                    again |= know(old, new)
            if not again:
                break
            todo = sorted(self.sums_in)
        for rel in (r for r, it in items.items() if it.kind == "f" and not it.same):
            if items[rel].st.st_size >= len(PHONE):
                with open(os.path.join(self.s, rel.replace("/", "\\")), "rb") as f:
                    shut["under the phone's own key"] += f.read(len(PHONE)) == PHONE
            shut["packed"] += os.path.splitext(rel.lower())[1] in PACKED or re.search(r"/objects/[0-9a-f]{2}/[0-9a-f]{38}$", rel) is not None
        bad = self.finish(items, [r for r, it in items.items() if it.kind == "d"])
        self.write_down(now=True)
        self.note(rewritten=not bad)
        kinds = collections.Counter(x["k"] for x in turned.values())
        self.say(f"files that held the old path: {len(turned):,}")
        for k in KINDS:
            self.say(f"  {k}: {kinds[k]:,}")
        for k in ("under the phone's own key", "sealed and not to be opened here", "packed"):
            self.say(f"not looked into, {k}: {shut[k]:,}")
        self.say(f"rewritten in {time.monotonic() - since:.0f} s" + (f"; {bad} folders not" if bad else ""))
        return 1 if bad else 0

    def turn(self, rel: str, st, sums: dict, was: dict | None) -> dict | None:
        """One file of the copy, rewritten; what was changed. None: nothing to change, or as it is already."""
        a, b = (os.path.join(x, rel.replace("/", "\\")) for x in (self.s, self.d))
        if st.st_size > WHOLE:
            if was:
                return None
            hits = {"": [[at, old.hex()] for at, old, _ in self.big(a)]}
            if not hits[""]:
                return None
            with open(a, "rb") as f:
                kind = kind_of(rel, f.read(16))
                f.seek(0)
                old = hashlib.file_digest(f, "sha256").hexdigest()
            with self.opened(b, st) as f:
                for at, _, new in self.big(a):
                    f.seek(at)
                    f.write(new)
            with open(b, "rb") as f:
                return {"w": rel, "k": kind, "p": hits, "sum": [[old, hashlib.file_digest(f, "sha256").hexdigest()]], "as": rel}
        with open(a, "rb") as f:
            data = f.read()
        hits, inner = {}, []
        small = st.st_size < WHOLE // 2 and (data.startswith((sec.MAGIC, sec.LOG_MARK)) or os.path.splitext(rel.lower())[1] in (".json", ".txt", "", ".sealed"))
        if small:
            self.sums_in.add(rel)

        def change(key: str, part: bytes) -> bytes:
            if key.endswith("z"):
                return part
            todo = self.path.changes(part)
            if small and sums:
                todo += [(m.start(), m[0], sums[m[0]]) for f in (HEX, WHEEL) for m in f.finditer(part) if m[0] in sums]
            if not todo:
                return part
            new = put(part, todo)
            hits[key] = [[at, old.hex()] for at, old, _ in todo]
            if key == "sb":                              # an earlier state of a project's file goes by the sum of what is in it
                inner.append([hashlib.sha256(part).hexdigest(), hashlib.sha256(new).hexdigest()])
            hits[key + "#"] = hashlib.sha256(new).hexdigest()
            return new
        new = through(data, change)
        if not hits or (was and was["p"] == hits):
            return None
        to, name = rel, rel.rsplit("/", 1)[-1]
        if inner and inner[0][0] == name and (other := rel[:-len(name)] + inner[0][1]) not in self.planned:
            to = other
            drop(os.path.join(self.d, to.replace("/", "\\")))      # (of an earlier look, or of a run that was cut off)
        if not os.path.lexists(b):
            self.copy_file(rel)
        with self.opened(b, st) as f:
            f.write(new)
            f.truncate()
        if to != rel:
            os.rename(b, os.path.join(self.d, to.replace("/", "\\")))
            self.renamed[rel] = to
        return {"w": rel, "k": kind_of(rel, data), "p": hits, "sum": [[hashlib.sha256(data).hexdigest(), hashlib.sha256(new).hexdigest()], *inner], "as": to}

    @contextlib.contextmanager
    def opened(self, path: str, st):
        """A file of the copy, to be written in place; its marks stay, its times and attributes are put back."""
        if os.lstat(path).st_file_attributes & 1:
            os.chmod(path, 0o600)
        with open(path, "r+b") as f:
            yield f
        set_times(path, st)
        set_attributes(path, st)

    def big(self, path: str):
        """The changes in a file too large to be held at once."""
        over, start, done, data = 4096, 0, 0, b""
        with open(path, "rb") as f:
            while True:
                piece = f.read(PIECE)
                more, data = len(piece) == PIECE, data + piece
                edge = start + len(data) - (over if more else 0)
                for where, old, new in self.path.changes(data):
                    if done <= start + where < edge:
                        yield start + where, old, new
                if not more:
                    return
                done, cut = edge, max(0, len(data) - over - 64)
                start, data = start + cut, data[cut:]

    # ------------------------------------------------------------------ prove

    def look(self, path: str, scan: bool) -> tuple[str, bytes | None, bool]:
        """(its SHA-256 as it is on the disk, what is in it when it is no more than WHOLE, does it hold the old path)"""
        h, got, over, size, tail, held = hashlib.sha256(), [], False, 0, b"", False
        for piece in from_disk(path):
            h.update(piece)
            size += len(piece)
            if not over:
                got.append(piece)
                if size <= WHOLE or not scan:
                    if size > WHOLE:
                        got, over = [], True
                    continue
                over, piece, got = True, b"".join(got), []
            if scan and not held:
                held, tail = self.path.held(tail + piece), piece[-4096:]
        return h.hexdigest(), None if over else b"".join(got), held

    def prove(self) -> int:
        st = self.state()
        if st.get("switched"):
            raise No("the move was switched already")
        if not st.get("copied") or not st.get("rewritten"):
            raise No("the copy is not complete, or not rewritten")
        self.need_stopped()
        self.note(proved=False)
        since = time.monotonic()
        items, _, links = self.plan()
        _, turned = self.record()
        there = dict(self.walk(self.d))
        name = {rel: turned[rel]["as"] if rel in turned else rel for rel in items}
        wrong, lock = collections.Counter(), threading.Lock()
        wrong["missing"] = sum(n not in there for n in name.values())
        wrong["not of the old place"] = len(there.keys() - set(name.values()))
        wrong["links that point outside"] = links["out"] + links["left"]
        size, done, said = sum(it.st.st_size for it in items.values() if it.kind == "f"), 0, time.monotonic()

        def one(rel: str) -> None:
            nonlocal done, said
            it, now = items[rel], there.get(name[rel])
            a, b = (os.path.join(x, r.replace("/", "\\")) for x, r in ((self.s, rel), (self.d, name[rel])))
            got = collections.Counter()
            try:
                if now is None:
                    return
                if now.kind != it.kind:
                    got["another kind"] += 1
                    return
                if it.kind in "lj":
                    got["links"] += now.to.removeprefix("\\\\?\\") != self.path.text(it.to).removeprefix("\\\\?\\")
                    return
                self._marks(a, b, it, now, is_key(rel), got)
                if it.kind == "f":
                    self._content(rel, a, b, it, turned.get(it.same or rel), got)
            except ValueError:                           # not what rewrite wrote
                got["bytes"] += 1
            except (OSError, Shut):
                got["not to be read"] += 1
            finally:
                bytes_wrong = got["bytes"] or got["not to be read"] or got["old path"]
                if it.kind == "f" and bytes_wrong:       # the next copy --rest makes it anew
                    for r in {rel, it.same or rel}:
                        self.write_down({"gone": r})
                with lock:
                    wrong.update(got)
                    if it.kind == "f":
                        done += it.st.st_size
                    if time.monotonic() - said > 15:
                        said = time.monotonic()
                        self.say(f"  {gb(done)} of {gb(size)}")
        for big, at_once in ((False, 8), (True, 3)):
            with ThreadPoolExecutor(at_once) as ex:
                for _ in ex.map(one, [r for r, it in items.items() if (it.kind == "f" and it.st.st_size > PIECE) == big]):
                    pass
        got = collections.Counter()
        self._marks(self.s, self.d, Item("d", os.lstat(self.s)), Item("d", os.lstat(self.d)), False, got, top=True)
        wrong.update(got)
        self.write_down(now=True)
        kinds = collections.Counter(it.kind for it in items.values())
        self.say(f"compared: {kinds['f']:,} files, {gb(size)}, {kinds['d']:,} folders, {kinds['l'] + kinds['j']:,} links, {len(turned):,} rewritten, "
                 f"{time.monotonic() - since:.0f} s")
        wrong = +wrong
        for what, n in sorted(wrong.items()):
            self.say(f"  {what}: {n:,}")
        self.note(proved=not wrong, copied=not (wrong["bytes"] or wrong["missing"] or wrong["not to be read"] or wrong["old path"]))
        self.say("ALL YES" if not wrong else "NO")
        return 1 if wrong else 0

    def _marks(self, a: str, b: str, it: Item, now: Item, key: bool, got, top: bool = False) -> None:
        old, new = self.wanted(a, key), rights(b)
        got["encryption"] += encrypted(a) != encrypted(b)
        got["access rights"] += old[0] != new[0]
        got["low or closed mark"] += old[1] != new[1]
        got["attributes"] += bool((it.st.st_file_attributes ^ now.st.st_file_attributes) & KEPT_ATTRIBUTES)
        got["times"] += not top and it.st.st_mtime_ns != now.st.st_mtime_ns
        if key:
            got["key files that are not closed"] += not wall.closed(b)
        if it.kind == "d" and REFUSAL.search(old[0]):
            try:
                os.listdir(b)
                got["folders that can be listed"] += 1
            except PermissionError:
                pass

    def _content(self, rel: str, a: str, b: str, it: Item, x: dict | None, got) -> None:
        scan = not is_model(rel, it.st.st_size)
        old, new = self.look(a, False), self.look(b, scan)
        names = streams(a)
        if names != streams(b) or any(Path(a + n).read_bytes() != Path(b + n).read_bytes() for n in names):
            got["bytes"] += 1
        elif x is None:
            got["bytes"] += old[0] != new[0]
        elif new[1] is None:                             # a large one: turned back piece by piece
            h, at, todo = hashlib.sha256(), 0, [(w, bytes.fromhex(t)) for w, t in x["p"][""]]
            for piece in from_disk(b):
                piece = bytearray(piece)
                for w, t in todo:
                    lo, hi = max(w, at), min(w + len(t), at + len(piece))
                    if lo < hi:
                        piece[lo - at:hi - at] = t[lo - w:hi - w]
                h.update(piece)
                at += len(piece)
            got["bytes"] += h.hexdigest() != old[0]
        else:
            with open(a, "rb") as f:
                was = f.read()
            got["bytes"] += hashlib.sha256(was).hexdigest() != old[0] or parts(was) != parts(new[1], x["p"])
        if scan:
            held = new[2]
            if new[1] is not None:
                def see(_key: str, part: bytes) -> bytes:
                    nonlocal held
                    held = held or self.path.held(part)
                    return part
                try:
                    through(new[1], see)
                except Shut:
                    held = held or self.path.held(new[1])
            got["old path"] += held

    # ------------------------------------------------------------------ what lies outside

    def outside(self, say: bool = True, slow: bool = True) -> dict:
        """{kind: how many name the old place}"""
        o = Outside(self)
        n = {"shortcuts": len(o.shortcuts()), "launchers": len(o.launchers()), "registry Run entries": len(o.values("run")), "scheduled tasks": len(o.tasks()),
             "firewall rules": len(o.rules()), "environment variables": len(o.values("env"))}
        ubuntu = o.ubuntu() if slow else None
        if ubuntu is not None:
            n["in Ubuntu"] = ubuntu
        if say:
            self.say(f"what else names the old place: {sum(n.values())}")
            for k, v in n.items():
                self.say(f"  {k}: {v}")
            if ubuntu is None:
                self.say("  Ubuntu: not there")
        return n

    def switch(self, admin: bool = False) -> int:
        st = self.state()
        if not st.get("proved"):
            raise No("the copy has not been proven")
        self.need_stopped()
        self.note(switched=st.get("switched") or time.time())
        return self._point(admin)

    def back(self, admin: bool = False) -> int:
        st = self.state()
        if not st.get("switched"):
            raise No("nothing was switched")
        if st.get("cleaning") or not os.path.isfile(os.path.join(self.s, "fixerctl.py")):
            raise No("the old place is no longer whole")
        self.need_stopped()
        other = Move(self.dst, self.src, self.port)
        other.book = self.book                           # the record stays where it is
        rc = Outside(other, undo=True).point(admin)
        if not rc:
            self.note(switched=False, proved=False)      # (Fixer may have run there meanwhile)
            self.say("back: the old place is in use again")
        return rc

    def _point(self, admin: bool) -> int:
        rc = Outside(self).point(admin)
        if not rc:
            self.outside()
        return rc

    # ------------------------------------------------------------------ clean

    def clean(self, word: str) -> int:
        if word != WORD:
            raise No("the word was not given")
        there = os.path.lexists(self.s)
        if not there and not os.path.isdir(self.book):
            self.say("the old place is gone: yes")
            return 1 if sum(self.outside().values()) else 0
        st = self.state()
        if not st.get("switched"):
            raise No("the move was not switched")
        if there:
            if any(sec._within(sec._norm(p), sec._norm(self.src)) for p in (sys.executable, sys.prefix, sys.base_prefix, __file__)):
                raise No("this Python is in the old place: use the one of the new place")
            fx.ROOT, fx.PORT = Path(self.dst), self.port
            now = fx.state(self.port) or {}
            if not now.get("pid") or fx.install_owned(now["pid"], self.dst) is not True:
                raise No("Fixer does not run from the new place")
            if not self.good(st["switched"]):
                raise No("the deploy in the new place is not marked good")
            if self._alive_in_old():
                raise No("a program of the old place is still running")
            if n := sum(self.outside(say=False).values()):
                raise No(f"{n} things outside still name the old place")
            self.note(cleaning=True)
            left = self.delete(self.s)
            if left:
                self.say(f"the old place is gone: no, {left:,} things are still in it. Run this again")
                return 1
        self.say("the old place is gone: yes")
        n = sum(self.outside().values())
        if not n:                                        # nothing is left to undo or to look up
            shutil.rmtree(self.book, ignore_errors=True)
        return 1 if n else 0

    def _alive_in_old(self) -> bool:
        port, self.port = self.port, 0                   # (the port is the new one's now)
        try:
            return self.running(self.src)
        finally:
            self.port = port

    def good(self, since: float) -> bool:
        """Is what runs in the new place a deploy made there, that answered its test?"""
        try:
            here = os.path.join(self.d, "self")
            gen = json.loads(sec.read_text(os.path.join(here, "current.json")) or "{}")["gen"]
            m = json.loads(sec.read_text(os.path.join(here, "gens", gen, "manifest.json")) or "{}")
            return m["state"] == "good" and m["at"] >= since
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def delete(self, top: str) -> int:
        """All of it, folder by folder. A link is taken away, never followed. How many things are left."""
        left, todo = 0, [(top, False)]
        while todo:
            folder, seen = todo.pop()
            if seen:
                left += not drop(folder)
                continue
            todo.append((folder, True))
            try:
                if REFUSAL.search(was := rights(folder)[0]):
                    set_rights(folder, REFUSAL.sub("", was))
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:
                continue                                 # (then it is not empty and stays, counted)
            for e in entries:
                full = os.path.join(folder, e.name)
                if e.is_dir(follow_symlinks=False) and not e.is_junction():
                    todo.append((full, False))
                else:
                    left += not drop(full)
        return left


def parts(data: bytes, back: dict | None = None) -> dict:
    """What is in a file, however it is wrapped; with `back`, what was changed is turned back."""
    out = {}

    def see(key: str, part: bytes) -> bytes:
        if back and key in back:
            new = bytearray(part)
            for at, old in back[key]:
                new[at:at + len(old) // 2] = bytes.fromhex(old)
            if hashlib.sha256(part).hexdigest() != back.get(key + "#"):
                raise ValueError("not as it was written")
            out[key] = bytes(new)
        else:
            out[key] = part
        return part
    through(data, see)
    return out


def same_file(was, st) -> bool:
    return bool(was) and was[0] == "f" and list(was[1:]) == [st.st_size, st.st_mtime_ns]


def is_key(rel: str) -> bool:
    """The files that let a program speak to the server, their kept copies too (fixer_secure.PROOF, shut_proof)."""
    return rel.rsplit("/", 1)[-1].startswith(sec.PROOF) and re.fullmatch(r"[^/]+|self/gens/[^/]+/sealed/[^/]+|self/records/[^/]+/[^/]+", rel) is not None


def drop(path: str) -> bool:
    """Takes one file, link or empty folder away. True: it is gone."""
    for tries in range(4):
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            if st.st_file_attributes & 1:
                _k.SetFileAttributesW(ctypes.c_wchar_p(path), 0x80)
            if st.st_file_attributes & 0x10:             # (a folder, or a link to one: only the link goes)
                os.rmdir(path)
            else:
                os.unlink(path)
            return True
        except OSError:
            time.sleep(0.1 * tries)
    return False


def gb(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 5e7 else f"{n / 1e6:.1f} MB"


def bitlocker(path: str) -> bool:
    """As Windows' own shell says it: no administrator rights needed. 1: on."""
    drive = os.path.splitdrive(path)[0]
    out = fx._ps("(New-Object -ComObject Shell.Application).NameSpace($env:FX_DRIVE+'\\').Self.ExtendedProperty('System.Volume.BitLockerProtection')",
                 {"FX_DRIVE": drive})
    return out.strip() == "1"


# ------------------------------------------------------------------ outside the folder

HIVES = {"HKCU": -2147483647, "HKLM": -2147483646}


class Outside:
    """Everything beyond the folder that names it. Each thing's state from before is noted before it is changed."""

    def __init__(self, move: Move, undo: bool = False):
        self.m, self.path, self.undo = move, move.path, undo

    def _files(self, kinds) -> list[str]:
        out = []
        for folder, deep in PLACES["folders"]:
            for d, dirs, files in os.walk(folder):
                if not deep:
                    dirs[:] = []
                out += [os.path.join(d, f) for f in files if os.path.splitext(f)[1].lower() in kinds]
        return sorted({os.path.normcase(p): p for p in out}.values())

    def shortcuts(self) -> list[str]:
        out, some = "", []
        for p in [*self._files({".lnk"}), None]:         # (what one command is given has a limit)
            if some and (p is None or sum(map(len, some)) + len(p) > 20000):
                out += fx._ps("$s=New-Object -ComObject WScript.Shell;foreach($p in ($env:FX_LNK -split '\\|')){$l=$s.CreateShortcut($p);"
                              "ConvertTo-Json -Compress @($p,$l.TargetPath,$l.Arguments,$l.WorkingDirectory,$l.IconLocation)}",
                              {"FX_LNK": "|".join(some)}, timeout=120, strict=True)
                some = []
            some.append(p)
        rows = [json.loads(x) for x in out.splitlines() if x.strip()]
        return [r[0] for r in rows if any(self.path.held(str(x or "").encode()) for x in r[1:])]

    def launchers(self) -> list[str]:
        got = []
        for p in self._files(LAUNCHERS):
            with contextlib.suppress(OSError):
                if os.path.getsize(p) < 2 ** 20 and self.path.held(Path(p).read_bytes()):
                    got.append(p)
        return got

    def values(self, what: str) -> list[tuple]:
        """[(hive, key, name, its type, its text)]"""
        import winreg
        got = []
        for hive, key in PLACES[what]:
            try:
                with winreg.OpenKey(HIVES[hive] & 0xffffffff, key) as k:
                    for i in range(winreg.QueryInfoKey(k)[1]):
                        name, v, kind = winreg.EnumValue(k, i)
                        if isinstance(v, str) and self.path.held(v.encode("utf-8", "replace")):
                            got.append((hive, key, name, kind, v))
            except OSError:
                pass
        return got

    def rules(self) -> list[str]:
        """The names of the firewall rules for a program in the old place."""
        import winreg
        got, (hive, key) = [], PLACES["firewall"]
        with contextlib.suppress(OSError), winreg.OpenKey(HIVES[hive] & 0xffffffff, key) as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                name, v, _ = winreg.EnumValue(k, i)
                app = re.search(r"\|App=([^|]+)", str(v))
                if app and self.path.held(os.path.expandvars(app[1]).encode("utf-8", "replace")):
                    got.append(name)
        return got

    def tasks(self) -> list[tuple[str, str]]:
        """[(name, its description as XML)]"""
        if not PLACES["tasks"]:
            return []
        r = subprocess.run(["schtasks", "/Query", "/XML"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=fx.NO_WINDOW, timeout=120)
        if r.returncode:
            raise No("the scheduled tasks could not be read")
        text = r.stdout.decode("utf-16" if r.stdout[:2] == b"\xff\xfe" else "utf-8", "replace")
        return [(m[1].strip(), m[2]) for m in re.finditer(r"<!--\s*(\\.*?)\s*-->\s*(?:<\?xml[^>]*>\s*)?(<Task\b.*?</Task>)", text, re.S) if self.path.held(m[2].encode("utf-8", "replace"))]

    LOOK = "/opt/fixer /etc/fstab /etc/wsl.conf /var/spool/cron /root/.bashrc /root/.profile"

    def _wsl(self, script: str, *args: str):
        return subprocess.run(["wsl.exe", "-d", PLACES["ubuntu"], "-u", "root", "--exec", "bash", "-c", script, "move", *args], capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=fx.NO_WINDOW, timeout=300)

    def _there(self) -> bool:
        if not PLACES["ubuntu"] or not shutil.which("wsl.exe"):
            return False
        r = subprocess.run(["wsl.exe", "-l", "-q"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=fx.NO_WINDOW, timeout=60)
        return PLACES["ubuntu"].lower() in [x.strip().lower() for x in r.stdout.decode("utf-16-le", "replace").replace("\ufeff", "").splitlines()]

    def _in_there(self, root: str) -> str:
        return f"/mnt/{root[0].lower()}{root[2:]}".replace("\\", "/")

    def ubuntu(self) -> int | None:
        """How many files on the Ubuntu side name the old place; None: there is no Ubuntu."""
        if not self._there():
            return None
        r = self._wsl(f'grep -rIlisF -e "$1" {self.LOOK} | wc -l', self._in_there(self.m.src))
        if r.returncode:
            raise No("Ubuntu could not be looked at")
        return int(r.stdout.strip() or 0)

    # ---- changing them

    def _before(self, row: dict) -> None:
        """How a thing was, before the first change to it."""
        p = os.path.join(self.m.book, "outside")
        sec.update_json(p, lambda d: d.setdefault("was", []).append(row) if row not in d.get("was", []) else False, indent=None)

    def _was(self) -> list[dict]:
        return sec.load_json_object(os.path.join(self.m.book, "outside")).get("was") or []

    def point(self, admin: bool) -> int:
        """Everything that names the old place names the new one. What needs administrator rights is left for the script."""
        import winreg
        refused = 0
        for p in [*self.shortcuts(), *self.launchers()]:
            try:
                data = Path(p).read_bytes()
                kept = next((base64.b64decode(x["was"]) for x in self._was() if x.get("file") == p), None) if self.undo else None
                if not self.undo:
                    self._before({"file": p, "was": base64.b64encode(data).decode()})
                if kept is not None:
                    Path(p).write_bytes(kept)            # exactly as it was
                elif p.lower().endswith(".lnk"):
                    self._shortcut(p)
                else:
                    Path(p).write_bytes(put(data, self.path.changes(data)))
            except (OSError, RuntimeError, subprocess.SubprocessError):
                refused += 1
        env = self.values("env")
        for hive, key, name, kind, v in [*self.values("run"), *env]:
            try:
                with winreg.OpenKey(HIVES[hive] & 0xffffffff, key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, name, 0, kind, self.path.text(v))
            except OSError:
                refused += 1
        if any(x[:2] == ("HKCU", "Environment") for x in env):         # (programs started from now on get the new one)
            ctypes.windll.user32.SendMessageTimeoutW(P(0xffff), 0x1a, None, ctypes.c_wchar_p("Environment"), 2, 2000, None)
        for name, xml in self.tasks():
            tmp = os.path.join(self.m.book, "task.xml")
            Path(tmp).write_bytes(('<?xml version="1.0" encoding="UTF-16"?>\n' + self.path.text(xml)).encode("utf-16"))
            r = subprocess.run(["schtasks", "/Create", "/TN", name, "/XML", tmp.removeprefix("\\\\?\\"), "/F"], capture_output=True, stdin=subprocess.DEVNULL,
                               creationflags=fx.NO_WINDOW, timeout=60)
            os.unlink(tmp)
            refused += r.returncode != 0
        if self.ubuntu():
            r = self._wsl(f'grep -rIlisF -e "$1" {self.LOOK} | while IFS= read -r f; do sed -i "s#$1#$2#gI" "$f"; done', self._in_there(self.m.src),
                          self._in_there(self.m.dst))
            refused += r.returncode != 0
        if admin and self.rules():
            fx._ps(RULES, {"FX_OLD": self.m.src, "FX_NEW": self.m.dst}, timeout=300, strict=True)
        left = refused + len(self.rules())
        if not left:
            self.m.say("everything outside the folder is changed: yes")
            return 0
        if admin:
            self.m.say(f"everything outside the folder is changed: no, {left} left")
            return 1
        script = os.path.join(self.m.book, "approve.ps1").removeprefix("\\\\?\\")
        # the sum of this very file: what is approved is what was written, and nothing that took its place since
        run = subprocess.list2cmdline(["-B", str(HERE / "move_home.py"), "back" if self.undo else "switch", "--rights", "--port", str(self.m.port),
                                       "--from", self.m.dst if self.undo else self.m.src, "--to", self.m.src if self.undo else self.m.dst])
        q = lambda s: "'" + s.replace("'", "''") + "'"  # noqa: E731
        sums = "".join(f"if((Get-FileHash -LiteralPath {q(str(p))}).Hash -ne '{hashlib.sha256(p.read_bytes()).hexdigest().upper()}'){{throw 'not as it was'}}\n"
                       for p in (HERE / n for n in ("move_home.py", "fixer_secure.py", "fixer_wall.py", "fixerctl.py")))
        Path(script).write_text("$ErrorActionPreference='Stop'\n" + sums + f"Start-Process -Verb RunAs -Wait -FilePath {q(sys.executable)} -ArgumentList {q(run)}\n",
                                encoding="utf-8-sig")
        self.m.say(f"{left} things need administrator rights. Run this and approve it once:\n  powershell -NoProfile -ExecutionPolicy Bypass -File \"{script}\"")
        return 1

    def _shortcut(self, p: str) -> None:
        got = fx._ps("$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:FX_LNK);ConvertTo-Json -Compress @($l.TargetPath,$l.Arguments,$l.WorkingDirectory,$l.IconLocation)",
                     {"FX_LNK": p}, strict=True)
        new = [self.path.text(str(x or "")) for x in json.loads(got)]
        fx._ps("$ErrorActionPreference='Stop';$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:FX_LNK);$l.TargetPath=$env:FX_1;$l.Arguments=[string]$env:FX_2;"
               "$l.WorkingDirectory=[string]$env:FX_3;if($env:FX_4 -and $env:FX_4 -ne ',0'){$l.IconLocation=$env:FX_4};$l.Save()",
               {"FX_LNK": p, **{f"FX_{i}": x for i, x in enumerate(new, 1)}}, strict=True)


# A rule keeps its name and all it says and gets the new program; one for a program that was left behind goes.
RULES = r"""
$ErrorActionPreference='Stop'
$old=$env:FX_OLD+'\';$new=$env:FX_NEW+'\'
foreach($f in @(Get-NetFirewallApplicationFilter -PolicyStore PersistentStore)){
  $p=[Environment]::ExpandEnvironmentVariables([string]$f.Program)
  if(-not $p.StartsWith($old,[StringComparison]::OrdinalIgnoreCase)){continue}
  $r=$f | Get-NetFirewallRule
  $to=$new+$p.Substring($old.Length)
  if(Test-Path -LiteralPath $to){$r | Set-NetFirewallRule -Program $to}else{$r | Remove-NetFirewallRule}
}
"""


# ------------------------------------------------------------------ the command line

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    given = {"--from": FROM, "--to": TO, "--port": str(fx.PORT), "--word": ""}
    for name in given:
        if name in args:
            i = args.index(name)
            if i + 1 >= len(args):
                print(f"{name} needs a value")
                return 2
            given[name] = args[i + 1]
            del args[i:i + 2]
    act, flags = args[0] if args else "", args[1:]
    known = {"preflight": [[]], "copy": [["--first"], ["--rest"]], "rewrite": [[]], "prove": [[]], "switch": [[], ["--rights"]], "back": [[], ["--rights"]], "clean": [[]]}
    if act not in known or flags not in known[act]:
        print(__doc__.split("\n\n")[1])
        return 2
    if fx.in_a_job():
        print("Not done: this can't be run from inside one of Fixer's own jobs.")
        return 2
    try:
        m = Move(given["--from"], given["--to"], int(given["--port"]))
        if act != "preflight" and not (act == "clean" and not os.path.lexists(m.s)):
            if not os.path.isdir(m.book):
                raise No("there is no preflight yet")
            m.begin()
        if os.path.isdir(m.book) and (n := m.repair()):
            m.say(f"folders a run that was cut off had left open, closed again: {n}")
        return {"preflight": m.preflight, "copy": lambda: m.copy("--first" in flags), "rewrite": m.rewrite, "prove": m.prove,
                "switch": lambda: m.switch("--rights" in flags), "back": lambda: m.back("--rights" in flags), "clean": lambda: m.clean(given["--word"])}[act]()
    except No as e:
        print(f"Not done: {e}.")
        return 2
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        print(f"Not done: {type(e).__name__} {getattr(e, 'winerror', '') or ''}".rstrip())      # (its text could hold a name)
        return 1


if __name__ == "__main__":
    sys.exit(main())
