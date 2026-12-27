"""fixer_wall: programs that run for real, and what they may write (12-25). A change to this file always asks the owner.

A program started here is the owner's own user, with his network, any language and a desktop of its own that is never shown
(12-26, _unseen): only `shown`, the --window below, puts one on his screen. It has one rank
less than everything else he runs: Windows lets nothing of a lower rank write to, delete, rename or change the rights of
something of a higher one. Every file on this PC has the ordinary rank unless a folder is marked lower, and a program
cannot get its rank back, nor can what it starts. So it writes only in the folders marked here:

  Projects, tools, tmp       in Fixer's own folder: always (open_places)
  a folder he said yes to    for as long as a Grant is held; the mark is taken off when the last one ends

Tried on 12-25, all without administrator rights:
  - A "write restricted" token (the first plan) does NOT hold: Windows checks it for writing but not for deleting, so a
    program could delete and rename Fixer's code. It also breaks named pipes (node, multiprocessing) and pip.
  - Behind the lower rank pip, npm, cl, cargo, tkinter, local servers, git and PowerShell work. Git's bash does not while
    another Git Bash is open: it needs a copy of its own under tools.

What it does not stop: reading his files (but close_reading() shuts a folder, close_file() a file), the network, folders on other computers,
ending his other programs (guard_me() shuts this one), looking at the screen and the clipboard or putting a window there
on purpose (the desktop keeps out of his way what does not ask Windows for his), the few places Windows keeps for
programs of low rank (AppData\\LocalLow), a disk without Windows rights (FAT, exFAT), and a hole in Windows itself.
It is no sandbox: code from strangers goes in fixer_box.

Two things to know. A file moved in keeps its old mark and one moved out keeps the low one: copy instead (left_open()
finds the second kind). And a program that lies in a marked folder gets the low rank however it is started.

    python fixer_wall.py --allow DIR ... [--cwd DIR] [--window] -- command and its arguments"""
from __future__ import annotations

import ctypes
import json
import msvcrt
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from contextlib import contextmanager
from pathlib import Path

HOME = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
OPEN = ("Projects", "tools", "tmp")                      # in HOME: programs may always write here
GRANTED = ("work", "run")                                # in HOME: folders of one job in it can be granted. Nothing else of HOME
_PROVED: list = []                                       # what ready() found: once for each start
_PROVED_ABOVE: list = []                                 # the same of ready_above()
SLOW_S = 5.0                                             # a wait longer than this is told to LOG, in numbers only
LOG: list = []                                           # who keeps a log for this module: [f(line)] (fixer_term.py)
ERASING = threading.Event()                              # set while everything is erased: no folder is opened, no program and no state begins
LARGE = 2000                                             # a folder with more in it than this is marked by a helper process

P, D = ctypes.c_void_p, ctypes.c_uint32
_k, _a = (ctypes.WinDLL(x, use_last_error=True) for x in ("kernel32", "advapi32"))
for _f in (_k.GetCurrentProcess, _k.CreateJobObjectW, _k.OpenProcess, _k.CreateFileW, _k.LocalFree):
    _f.restype = P
_k.LocalFree.argtypes = [P]
_BAD = P(-1).value


def _my_rank() -> int:
    """The rank of this very program: the ordinary one, unless it is itself on trial behind a wall."""
    token, need = P(), D()
    if not _a.OpenProcessToken(P(_k.GetCurrentProcess()), 8, ctypes.byref(token)):
        return 0x2000
    try:
        room = ctypes.create_string_buffer(64)
        if not _a.GetTokenInformation(token, 25, room, 64, ctypes.byref(need)):
            return 0x2000
        return ctypes.cast(P(struct.unpack_from("<Q", room)[0] + 8), ctypes.POINTER(D))[0]      # (the one number of S-1-16-x)
    finally:
        _k.CloseHandle(token)


# The ordinary rank is 0x2000, a browser's shut-in parts have 0x1000. What runs on trial (12-26: Fixer's own code before it is installed) is
# below the programs behind the wall, so not even their folders are open to it. A wall made in there stands below that in turn.
MINE = min(_my_rank(), 0x2000)
RANK = MINE - 0x100                                      # programs behind the wall
ABOVE = MINE - 0x80                                      # for a program that holds a key (fixer_links.py): the others can't look into it
TRIAL = MINE - 0x200                                     # code on trial (fixer_update._run_scratch, fixer_drill)
_ME = f"S-1-16-{MINE}"
_LOW = f"S:(ML;OICI;NW;;;S-1-16-{RANK})"
_SHUT = f"S:(ML;OICI;NWNRNX;;;{_ME})"                    # the rank of this program, and nothing lower may read it either


PROGRAMS_OFF = "programs are off while the VPN is on"


class Off(Exception):
    """Why it was not done, in plain words."""


class Busy(Off):
    """Not done this time, because of something that passes: never kept as the answer for the rest of a start (ready)."""


class _Sid(ctypes.Structure):                            # SID_AND_ATTRIBUTES
    _fields_ = [("sid", P), ("attributes", D)]


class _Start(ctypes.Structure):                          # STARTUPINFOEXW
    _fields_ = [("cb", D), ("reserved", ctypes.c_wchar_p), ("desktop", ctypes.c_wchar_p), ("title", ctypes.c_wchar_p), ("sizes", D * 7),
                ("flags", D), ("show", ctypes.c_uint16), ("cb2", ctypes.c_uint16), ("reserved2", P), ("stdin", P), ("stdout", P),
                ("stderr", P), ("attributes", P)]


class _Proc(ctypes.Structure):                           # PROCESS_INFORMATION
    _fields_ = [("process", P), ("thread", P), ("pid", D), ("tid", D)]


# ---- the marks on folders

def _mark(path: str | Path, text: str, handle=None) -> bool:
    """Sets the rank of a folder and of all that is in it ("S:" = takes the mark off). Windows itself carries it on to what is
    inside and to what is made there later; it does not follow links to other folders."""
    sd, there, sacl, default = P(), D(), P(), D()
    if not _a.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(sd), None):
        return False
    try:
        _a.GetSecurityDescriptorSacl(sd, ctypes.byref(there), ctypes.byref(sacl), ctypes.byref(default))
        if handle is not None:
            return not _a.SetSecurityInfo(handle, 6, 0x10, None, None, None, sacl)
        return not _a.SetNamedSecurityInfoW(ctypes.c_wchar_p(str(path)), 1, 0x10, None, None, None, sacl)
    finally:
        _k.LocalFree(sd)


class _Either:
    """Several events as one that is asked."""

    def __init__(self, *events):
        self.events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


def _large(folder: str, stop) -> bool:
    """Is there more in it than LARGE? (Or was it stopped: then nothing is marked anyway.)"""
    todo, n = [folder], 0
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for e in entries:
                    n += 1
                    if n > LARGE or stop.is_set():
                        return True
                    if e.is_dir(follow_symlinks=False) and not e.is_junction():
                        todo.append(e.path)
        except OSError:                                  # gone meanwhile
            pass
    return False


def _mark_tree(path: str, text: str, stop=None) -> bool:
    """_mark, for a folder with all that is in it. That is one call to Windows, and a thread inside it can't be ended: with `stop` a
    large folder is marked by this very file in a process of its own, which is ended once `stop` is set. False: not, or not all of it."""
    if stop is None or not _large(path, stop):
        return not (stop and stop.is_set()) and _mark(path, text)
    if stop.is_set():
        return False
    try:
        # (the Python itself, not the starter of a venv: ending that one leaves the other running)
        p = subprocess.Popen([os.path.join(sys.base_prefix, "python.exe"), "-I", "-S", "-B", os.path.abspath(__file__), "--mark", path, text],
                             env={"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=0x08000000 | 0x4000)
    except OSError:
        return _mark(path, text)
    while p.poll() is None:
        if stop.is_set():
            p.kill()
            p.wait()
            return False
        time.sleep(0.02)
    return p.returncode == 0


def _marked(path: str | Path) -> str:
    """The mark as text, "" = none."""
    sd, text = P(), P()
    if _a.GetNamedSecurityInfoW(ctypes.c_wchar_p(str(path)), 1, 0x10, None, None, None, None, ctypes.byref(sd)):
        raise Off(f"Windows does not say who may write to {path}")
    try:
        if not _a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 0x10, ctypes.byref(text), None):
            raise Off(f"Windows does not say who may write to {path}")
        got = ctypes.wstring_at(text.value) if text.value else ""
        _k.LocalFree(text)
        return got if "(ML;" in got else ""
    finally:
        _k.LocalFree(sd)


def only_ours(folder: str | Path) -> bool:
    """Can this account and Windows itself open the folder, and nobody else, not even by a right that a folder above it hands down?"""
    token, need, sid, text, sd = P(), D(), P(), P(), P()
    if not _a.OpenProcessToken(P(_k.GetCurrentProcess()), 8, ctypes.byref(token)):
        return False
    try:
        room = ctypes.create_string_buffer(256)          # TOKEN_USER: a pointer to who runs this
        if not _a.GetTokenInformation(token, 1, room, 256, ctypes.byref(need)) \
                or not _a.ConvertSidToStringSidW(P(struct.unpack_from("<Q", room)[0]), ctypes.byref(sid)):
            return False
        me = ctypes.wstring_at(sid.value)
        _k.LocalFree(sid)
    finally:
        _k.CloseHandle(token)

    def rights(sd) -> tuple[bool, set]:
        if not _a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 4, ctypes.byref(text), None):
            return False, set()
        flags, _, aces = ctypes.wstring_at(text.value).partition("(")
        _k.LocalFree(text)
        return "P" in flags.partition("D:")[2], set(aces.rstrip(")").split(")("))
    if not _a.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"D:P(A;OICI;FA;;;{me})(A;OICI;FA;;;SY)", 1, ctypes.byref(sd), None):
        return False
    want = rights(sd)
    _k.LocalFree(sd)
    if _a.GetNamedSecurityInfoW(ctypes.c_wchar_p(str(folder)), 1, 4, None, None, None, None, ctypes.byref(sd)):
        return False
    got = rights(sd)
    _k.LocalFree(sd)
    return want[0] and got == want


def _low(mark: str) -> bool:
    """Is it open to a program behind the wall?"""
    who = mark.partition("(ML;")[2].partition(")")[0].rpartition(";")[2]
    return who == "LW" or who.startswith("S-1-16-") and int(who[7:]) <= RANK


def left_open(folder: str | Path, but: tuple | list = (), looked: list | None = None, stop=None) -> list[str]:
    """What in this folder a program behind the wall can write, one by one: things that were moved here from an open folder.
    `looked`: gets the number of files in each folder that was looked through. `stop`: an event that ends the look (Off)."""
    got = []
    for d, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if os.path.normcase(os.path.join(d, x)) not in but]
        if looked is not None:
            looked.append(len(files))
        for p in (d, *(os.path.join(d, f) for f in files)):
            _stop(stop)
            try:
                if not os.path.islink(p) and _low(_marked(p)):
                    got.append(p)
            except Off:                                  # gone meanwhile, or not ours to ask
                pass
    return got


def closed(folder: str | Path) -> bool:
    """Is it closed to reading for every program behind the wall?"""
    got = _marked(folder).partition("(ML;")[2].partition(")")[0].split(";")
    who = got[-1]
    return "NR" in "".join(got[1:2]) and (who == "ME" or who.startswith("S-1-16-") and int(who[7:]) >= MINE)


def close_reading(folder: str | Path) -> None:
    """Programs behind the wall can't list or read this folder from now on. For everything else of the owner's nothing changes."""
    if not _mark(folder, _SHUT):
        raise Off(f"Windows did not close {folder}")


def close_file(path: str | Path) -> None:
    """The same for one file. It stays with the file when that is renamed; a new file under its name needs its own."""
    if not _mark(path, _SHUT.replace("OICI", "")):
        raise Off(f"Windows did not close {path}")


def open_reading(folder: str | Path) -> None:
    if not _mark(folder, "S:"):
        raise Off(f"Windows did not open {folder}")


def open_above(folder: str | Path) -> None:
    """This folder is for programs started with rank ABOVE: they write it, the ordinary ones behind the wall can't even read it."""
    if not _mark(folder, f"S:(ML;OICI;NWNRNX;;;S-1-16-{ABOVE})"):
        raise Off(f"Windows did not open {folder}")


def open_trial(folder: str | Path) -> None:
    """This one folder is for code on trial (rank TRIAL): all it can write."""
    if not _mark(folder, f"S:(ML;OICI;NW;;;S-1-16-{TRIAL})"):
        raise Off(f"Windows did not open {folder}")


def guard_me() -> bool:
    """This process can't be ended or looked into by a program behind the wall. (Without it they can end it: Windows lets any
    program of the same user do that.)"""
    return _mark("", f"S:(ML;;NWNRNX;;;{_ME})", P(_k.GetCurrentProcess()))


def open_places() -> None:
    """Fixer's own open folders."""
    for name in OPEN:
        d = HOME / name
        d.mkdir(parents=True, exist_ok=True)
        if _real(d) != os.path.normcase(os.path.abspath(d)):
            raise Off(f"{d} is a link to another place")
        if not _low(_marked(d)) and not _mark(d, _LOW):
            raise Off(f"Windows did not open {d} to programs")


def open_moved(folder: str | Path) -> None:
    """A folder that was moved into one of Fixer's open folders is opened like the rest of it (a moved one keeps the mark it had)."""
    p, home = os.path.normcase(os.path.abspath(folder)), _real(HOME)
    if _real(p) != p or not any(_under(os.path.dirname(p), os.path.join(home, x.lower())) for x in OPEN):
        raise Off(f"{folder} is not in one of the open folders")
    if not _mark(p, _LOW):
        raise Off(f"Windows did not open {folder} to programs")


def _real(p: str | Path) -> str:
    return os.path.normcase(os.path.realpath(p))


def _under(p: str, top: str) -> bool:
    return p == top or p.startswith(top.rstrip("\\") + "\\")


def _allowed(folder: str | Path) -> str:
    """The folder as it can be granted, or Off: why it can't."""
    p, home = os.path.normcase(os.path.abspath(folder)), _real(HOME)
    if p.startswith("\\\\"):
        raise Off("a folder on another computer can't be opened or shut from here")
    if not os.path.isdir(p):
        raise Off(f"{folder} is not a folder here")
    if _real(p) != p:
        raise Off(f"{folder} is a link to {os.path.realpath(p)}: name that folder")
    if _under(home, p):
        raise Off("Fixer's own folder is in it")
    if _under(p, home) and not any(_under(p, os.path.join(home, x.lower())) for x in OPEN) \
            and not any(_under(os.path.dirname(p), os.path.join(home, x)) for x in GRANTED):
        raise Off("that is a part of Fixer")
    user = _real(os.environ.get("USERPROFILE") or Path.home())
    wide = {os.path.join(user, "appdata"), *(os.path.join(user, "appdata", x) for x in ("local", "locallow", "roaming"))}   # every program's data
    if len(p) <= 3 or _under(user, p) or p in wide or _under(p, _real(os.environ.get("SystemRoot", r"C:\Windows"))):
        raise Off(f"{folder} is too much to open at once: name a folder in it")
    return p


# ---- a yes for a folder: counted across processes, so that the mark goes with the last one

def _born(pid: int) -> int:
    """When a process started, 0 = it is gone: a number alone can belong to another one by now."""
    h = _k.OpenProcess(0x1000, False, pid)
    if not h:
        return 0
    t, code = (ctypes.c_uint64 * 4)(), D()
    ok = _k.GetProcessTimes(P(h), *(ctypes.byref(t, 8 * i) for i in range(4))) and _k.GetExitCodeProcess(P(h), ctypes.byref(code))
    _k.CloseHandle(P(h))
    return t[0] if ok and code.value == 259 else 0


def _told(what: str, since: float, more: str = "") -> None:
    if (took := time.monotonic() - since) > SLOW_S:
        for f in LOG:
            f(f"wall: {what} {took:.0f} s{more}")


def _stop(cancel) -> None:
    if cancel is not None and cancel.is_set():
        raise Off("stopped")


@contextmanager
def _book(cancel=None, through: bool = False):
    """The list of open folders, held by one process at a time: {folder: {"was": its mark before, "by": [[pid, born, n], ...]}}.
    What a process left that was cut off is shut again here. `cancel`: an event that ends the wait for it, and that shutting: what is not
    shut then stays on the list for the next look. So does what is not shut when everything is erased, unless `through`."""
    d = HOME / "wall"
    try:
        d.mkdir(parents=True, exist_ok=True)
        lock = open(d / "lock", "a+b")
    except OSError as e:
        raise Off(f"the list of open folders can't be written ({type(e).__name__})") from None
    since = time.monotonic()
    with lock:
        for left in range(600, -1, -1):
            _stop(cancel)
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if not left:
                    raise Busy("Fixer is still shutting a folder from an earlier command: nothing of this chat holds it and there is nothing to stop; try again in a minute") from None   # (said to the model: it must not go looking for a program of its own)
                time.sleep(0.1)
        _told("waited for the list of open folders", since)
        since, book = time.monotonic(), {}
        try:
            f = d / "open.json"
            book = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}

            def save():
                new = d / "open.new"
                new.write_text(json.dumps(book), encoding="utf-8")
                os.replace(new, f)
            for e in book.values():
                e["by"] = [x for x in e["by"] if _born(x[0]) == x[1]]
            stop = None if through else _Either(cancel, ERASING)
            for p in [p for p, e in book.items() if not e["by"] and (through or p not in _TRIED)]:
                if _shut(p, book, stop):
                    del book[p]
                elif stop is None or not stop.is_set():
                    _TRIED.add(p)                        # (again at the next start: not at every look, with the list held)
            yield book, save
            save() if book else f.unlink(missing_ok=True)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            _told("held the list of open folders", since, f", {len(book)} open")


_TRIED: set = set()                                      # folders nobody holds that could not be shut, in this process


def _ours(p: str) -> bool:
    """Is it in Fixer's own folder? There nothing is open to programs by itself, so whatever is found open in a folder that is shut
    was left by a program. A folder of his can hold things Windows or another program keeps open on purpose (a browser's low
    folders): what was open before his yes is noted (_before) and never shut by us."""
    return _under(p, _real(HOME))


def _before(p: str) -> list[str]:
    """What in a folder of his is open to programs already, by a mark of its own, before the folder is opened to them: each such
    folder (what is in it goes with it) and file. A mark handed down from a folder above is not one: that one's yes takes it off."""
    got = []
    if _ours(p):
        return got
    for d, dirs, files in os.walk(p):
        for x in (d, *(os.path.join(d, f) for f in files)):
            try:
                mark = _marked(x)
                if not os.path.islink(x) and _low(mark) and "ID" not in mark.partition("(ML;")[2].partition(";")[0]:
                    got.append(os.path.normcase(x))
                    if x == d:
                        dirs[:] = []
                        break
            except Off:                                  # gone meanwhile, or not ours to ask
                pass
    return got


def _left(p: str, e: dict, held: list, looked: list | None = None, stop=None) -> list[str]:
    """What a program left open in a folder that is being shut: all that is open in it, but what was open before his yes."""
    kept = [k for k in e.get("low") or () if k != p]
    return [x for x in left_open(p, [*held, *kept], looked, stop) if not any(_under(os.path.normcase(x), k) for k in kept)]


def _known(e: dict, p: str) -> bool:
    """Can what a program left open in it be told from what was open before? Not in a folder of his opened by a version that kept
    no note of it: there only the folder's own mark comes off."""
    return _ours(p) or "low" in e


def _held(book: dict, p: str) -> list[str]:
    """The other folders that are open now: not those that are being shut."""
    return [q for q, e in book.items() if e["by"] and q != p and not e.get("ending")]


def _shut(p: str, book: dict, stop=None) -> bool:
    """Takes the mark off, also where a program set it by itself on something it made. What another yes holds open stays so.
    False: not, or `stop` was set before all of it was."""
    if not os.path.isdir(p):
        return True                                      # deleted meanwhile
    held, was = _held(book, p), book[p]["was"]
    try:
        same = _marked(p) == was                         # shut already: marking it again makes Windows go through all that is in it
    except Off:
        same = False
    if not same and not _mark_tree(p, was or "S:", stop):
        return False
    if any(_under(p, q) for q in held):
        return True
    try:
        if _known(book[p], p) and not all(_mark(x, "S:") for x in _left(p, book[p], held, None, stop)):
            return False
        return not _low(_marked(p))
    except Off:
        if stop is None or not stop.is_set():
            raise
        return False


class Grant:
    """His yes for one folder, held while the job runs: `with Grant(folder): ...`, or end() when the job is over. End the job first:
    a file that a program still has open stays open to it. While it is held, every program behind the wall can write there.
    `cancel`: an event that ends the wait for the list, and the marking."""

    def __init__(self, folder: str | Path, cancel=None):
        self.path = p = _allowed(folder)
        self.me = [os.getpid(), _born(os.getpid()), os.urandom(8).hex()]
        self.held = False
        # nobody can swap the folder for a link between the look and the mark: it is held open meanwhile
        h = _k.CreateFileW(ctypes.c_wchar_p(p), 0x1, 1, None, 3, 0x02200000, None)
        if h in (None, _BAD):
            raise Off(f"{folder} is in use by another program")
        stop = _Either(cancel, ERASING)
        try:
            with _book(stop) as (book, save):
                fresh = p not in book
            low = _before(p) if fresh else []            # (looked through without the list: nobody waits for it meanwhile)
            with _book(stop) as (book, save):
                _stop(stop)
                _allowed(p)
                mark, inside = _marked(p), any(_under(p, q) for q in book if q != p)
                if p not in book and _low(mark) and not inside:
                    return                               # it is always open: nothing to give, nothing to take away
                e = book.setdefault(p, {"was": "" if inside else mark, "by": [], **({"low": low} if fresh and not _ours(p) else {})})
                already = bool(e["by"]) and not e.get("ending") and _low(mark)       # somebody holds it open: all of it is marked
                e["by"].append(self.me)
                e.pop("ending", None)
                save()                                   # first the list: a mark that is not on it would stay for ever
                if not already and not _mark_tree(p, _LOW, stop):
                    e["by"].remove(self.me)
                    save()                               # (what was marked before it failed is shut at the next look)
                    if stop.is_set():                    # and that look is now, beside whoever was stopped
                        threading.Thread(target=_look_again, daemon=True).start()
                    _stop(stop)
                    raise Off(f"Windows did not open {folder} to programs")
                self.held = True
        finally:
            _k.CloseHandle(P(h))

    def end(self) -> None:
        while self.held and not self._shut_once():       # (somebody was given it meanwhile, and is done with it already)
            pass

    def _shut_once(self) -> bool:
        """In three steps, so that nobody waits for the list while a big folder is looked through: the mark comes off; what was marked by
        itself in it is looked for, without the list; that is shut, and the folder leaves the list. Until then it stands there as
        this one's and as ending, so nobody counts on it as open, and whoever comes after a cut shuts it. While everything is erased it
        is not gone on with: the folder stays on the list, as nobody's, and the next look shuts it."""
        p, looked, own = self.path, [], []
        with _book() as (book, save):
            e = book.get(p)
            if self._left_to_others(e):
                return True
            if os.path.isdir(p) and not _mark_tree(p, e["was"] or "S:", ERASING):
                self._not_shut(e, save)
            e["ending"], held = True, _held(book, p)
        if _known(e, p) and not any(_under(p, q) for q in held):
            since = time.monotonic()
            try:
                own = _left(p, e, held, looked, ERASING)
            except Off:
                with _book() as (book, save):
                    e = book.get(p)
                    if not self._left_to_others(e):
                        self._not_shut(e, save)
                return True
            _told("looked through a folder for", since, f", {sum(looked)} files")
        with _book() as (book, save):
            e = book.get(p)
            if self._left_to_others(e):
                return True
            if not e.get("ending"):
                return False
            held = _held(book, p)
            if os.path.isdir(p) and not any(_under(p, q) for q in held):
                own = [x for x in own if not any(_under(os.path.normcase(x), q) for q in held) and os.path.lexists(x)]
                if not all(_mark(x, "S:") or not os.path.lexists(x) for x in own) or _low(_marked(p)):
                    self._not_shut(e, save)
            del book[p]
            self.held = False
        return True

    def _left_to_others(self, e: dict | None) -> bool:
        """Is there somebody else who holds it, and shuts it then?"""
        by = [x for x in e["by"] if x != self.me] if e else []
        if by:
            e["by"] = by
        if by or not e:
            self.held = False
        return not self.held

    def _not_shut(self, e: dict, save) -> None:
        e["by"] = []
        save()
        raise Off(f"Windows did not shut {self.path} again; it is tried once more at the next start")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.end()


def sweep() -> list[str]:
    """Shuts what a process that was cut off left open; says what is open now."""
    with _book(through=True) as (book, _save):
        return list(book)


def _look_again() -> None:
    try:
        with _book():
            pass
    except Off:                                          # at the next look then
        pass


def shut_rest() -> bool:
    """After an erase: shuts what no job holds any more. True: nothing of that is open."""
    if not (HOME / "wall" / "open.json").exists():
        return True
    with _book(through=True) as (book, _save):
        return all(e["by"] for e in book.values())


# ---- the start

def _token(rank_: int = RANK) -> P:
    """This user with the lower rank, without his administrator's half and without rights such as switching the PC off."""
    mine, low, rank = P(), P(), P()
    if not _a.OpenProcessToken(P(_k.GetCurrentProcess()), 0xF01FF, ctypes.byref(mine)):
        raise Off("Windows did not give this program's own identity")
    try:
        if not _a.CreateRestrictedToken(mine, 0x1 | 0x4, 0, None, 0, None, 0, None, ctypes.byref(low)) \
                or not _a.ConvertStringSidToSidW(f"S-1-16-{rank_}", ctypes.byref(rank)):
            raise Off("Windows did not make the wall")
        label = _Sid(rank.value, 0x20)
        ok = _a.SetTokenInformation(low, 25, ctypes.byref(label), ctypes.sizeof(label) + _a.GetLengthSid(rank))
        _k.LocalFree(rank)
        if not ok:
            _k.CloseHandle(low)
            raise Off("Windows did not make the wall")
        return low
    finally:
        _k.CloseHandle(mine)


# 12-26: the switches by which programs and libraries send nothing home about their use and look for no newer version of themselves
QUIET = {"DO_NOT_TRACK": "1", "DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_UPDATE_CHECK": "1",
         "ORT_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "GRADIO_ANALYTICS_ENABLED": "False", "NO_ALBUMENTATIONS_UPDATE": "1",
         "PIP_DISABLE_PIP_VERSION_CHECK": "1", "npm_config_audit": "false", "npm_config_fund": "false", "npm_config_update_notifier": "false",
         "NO_UPDATE_NOTIFIER": "1", "NEXT_TELEMETRY_DISABLED": "1", "DENO_NO_UPDATE_CHECK": "1", "GH_NO_UPDATE_NOTIFIER": "1",
         "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "POWERSHELL_TELEMETRY_OPTOUT": "1", "POWERSHELL_UPDATECHECK": "Off"}


def home_at(home: str | Path) -> dict[str, str]:
    """The names by which a program finds its user's folder, for `home`."""
    drive, rest = os.path.splitdrive(str(home))
    return {"USERPROFILE": str(home), "HOME": str(home), "HOMEDRIVE": drive, "HOMEPATH": rest}


def inside(home: Path, cache: Path, kept: Path | None = None, temp: Path | None = None, hf: Path | None = None) -> dict[str, str]:
    """Every place where a program or its libraries put things of their own: its user's folders in `home`, caches in `cache`, and in
    `kept` what is slow to make again and holds nothing of the owner's (compiled code). `hf`: where the downloaded models are."""
    kept, temp, hf = kept or cache, temp or home / "tmp", hf or cache / "hf"
    paths = {"APPDATA": home / "AppData" / "Roaming", "LOCALAPPDATA": home / "AppData" / "Local", "TEMP": temp, "TMP": temp, "TMPDIR": temp,
             "HF_HOME": hf, "HF_HUB_CACHE": hf / "hub", "HF_XET_CACHE": hf / "xet", "HF_ASSETS_CACHE": hf / "assets",
             "HF_MODULES_CACHE": hf / "modules", "HF_TOKEN_PATH": cache / "hf" / "token", "HF_STORED_TOKENS_PATH": cache / "hf" / "stored_tokens",
             "MODELSCOPE_CACHE": cache / "modelscope", "XDG_CACHE_HOME": cache / "xdg", "XDG_CONFIG_HOME": cache / "xdg-config",
             "XDG_DATA_HOME": cache / "xdg-data", "XDG_STATE_HOME": cache / "xdg-state", "YOLO_CONFIG_DIR": cache / "ultralytics",
             "PIP_CACHE_DIR": cache / "pip", "UV_CACHE_DIR": cache / "uv", "npm_config_cache": cache / "npm",
             "CUDA_CACHE_PATH": kept / "cuda", "TORCH_HOME": kept / "torch", "PYTORCH_KERNEL_CACHE_PATH": kept / "torch" / "kernels",
             "TORCH_EXTENSIONS_DIR": kept / "torch" / "extensions", "TRITON_CACHE_DIR": kept / "triton", "CUPY_CACHE_DIR": kept / "cupy",
             "WARP_CACHE_PATH": kept / "warp", "NUMBA_CACHE_DIR": kept / "numba", "MPLCONFIGDIR": kept / "mpl", "PYTHONPYCACHEPREFIX": kept / "pyc"}
    return {**home_at(home), **{k: str(v) for k, v in paths.items()}}


def environment(path: str | None = None, his_home: bool = False, **more: str) -> dict[str, str]:
    """Built from nothing: what Windows' own programs need, and temporary files, the package tools' stores and the user's folder in
    Fixer's open folders. No key of the owner's is in it, unless it is named in `more`. `his_home`: the user's folder is the owner's real
    one, for a job that names something in it or was given a folder of his: the names it uses for them must lead there."""
    names = ("SystemRoot", "SystemDrive", "windir", "ComSpec", "PATHEXT", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
             "CommonProgramFiles", "CommonProgramFiles(x86)", "CommonProgramW6432", "USERPROFILE", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
             "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PUBLIC", "ALLUSERSPROFILE", "OS", "NUMBER_OF_PROCESSORS",
             "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER")
    c, win = HOME / "tools" / "cache", os.environ.get("SystemRoot", r"C:\Windows")
    # 12-26: they can't write in his real one, and what looks up its home failed there or went to a place Windows leaves open in it
    own = {} if his_home else {**home_at(c / "home"), "APPDATA": str(c / "appdata" / "Roaming"), "LOCALAPPDATA": str(c / "appdata" / "Local")}
    for k in ("HOME", "APPDATA", "LOCALAPPDATA"):
        if k in own:
            os.makedirs(own[k], exist_ok=True)
    return {**{n: os.environ[n] for n in names if n in os.environ}, **own, **QUIET,
            # (a stray quote in PATH, as this PC has, stops Microsoft's compiler script)
            "PATH": (path or os.pathsep.join([f"{win}\\System32", win, f"{win}\\System32\\WindowsPowerShell\\v1.0"])).replace('"', ""),
            "TEMP": str(HOME / "tmp"), "TMP": str(HOME / "tmp"), "PIP_CACHE_DIR": str(c / "pip"), "UV_CACHE_DIR": str(c / "uv"),
            "npm_config_cache": str(c / "npm"), "CARGO_HOME": str(c / "cargo"), "NUGET_PACKAGES": str(c / "nuget"), **more}


# 12-26, for programs nobody sees: what would open his browser does nothing, or says that it can't, and a plot is not waited for
HEADLESS = {"BROWSER": '"' + Path(sys.base_prefix, "python.exe").as_posix() + '" -I -S -c pass %s', "MPLBACKEND": "Agg", "STREAMLIT_SERVER_HEADLESS": "true",
            "DOTNET_WATCH_SUPPRESS_LAUNCH_BROWSER": "1"}
_DESK: list = []                                         # the desktop's name and its handle: held, so it goes with this program
_DESK_LOCK = threading.Lock()


def _unseen() -> str | None:
    """A desktop beside the owner's, never shown: every window and console of what is started on it opens there. A program on it works
    as on his, but for nobody to see or click. It can't be switched to with the rights it gives. None: this program is itself not on
    his desktop, and what it starts stays where it is."""
    with _DESK_LOCK:
        if not _DESK:
            u, sd, name = ctypes.WinDLL("user32", use_last_error=True), P(), ctypes.create_unicode_buffer(256)
            u.GetThreadDesktop.restype = u.CreateDesktopW.restype = P
            if u.GetUserObjectInformationW(P(u.GetThreadDesktop(_k.GetCurrentThreadId())), 2, name, 512, None) and name.value.casefold() != "default":
                return None
            # everything but switching to it (0x100) and changing its rights, also for a program of the lowest rank
            if not _a.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(A;;0x200FF;;;WD)(A;;RC;;;OW)S:(ML;;NW;;;LW)", 1, ctypes.byref(sd), None):
                raise Off("Windows did not make a desktop for it that is not shown")
            try:
                called = "Fixer-" + os.urandom(6).hex()
                desk = u.CreateDesktopW(called, None, None, 0, 0x200FF, (P * 3)(24, sd.value, 0))
            finally:
                _k.LocalFree(sd)
            if not desk:
                raise Off("Windows did not make a desktop for it that is not shown")
            _DESK[:] = [called, desk]
        return _DESK[0]


class Running:
    """A program behind the wall. All it started ends with it, with stop(), or with this process."""

    def __init__(self, job, proc: _Proc):
        self._job, self._proc, self.pid, self.code = job, proc, proc.pid, None
        self._lock = threading.Lock()

    def wait(self, seconds: float | None = None) -> int | None:
        """Its exit code, or None: still running."""
        if self.code is None and _k.WaitForSingleObject(P(self._proc.process), 0xFFFFFFFF if seconds is None else int(seconds * 1000)) == 0:
            c = D()
            _k.GetExitCodeProcess(P(self._proc.process), ctypes.byref(c))
            self.code = c.value
        return self.code

    def stop(self) -> None:
        """Ends it and all it started; when this returns, they are gone."""
        with self._lock:
            if self._job is None:
                return
            _k.TerminateJobObject(P(self._job), 1)
            self.wait(10)
            count = (D * 12)()                           # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: [10] = still running
            until = time.monotonic() + 10
            while _k.QueryInformationJobObject(P(self._job), 1, count, 48, None) and count[10] and time.monotonic() < until:
                time.sleep(0.02)
            for h in (self._job, self._proc.process, self._proc.thread):
                _k.CloseHandle(P(h))
            self._job = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop()


_LIVE: "weakref.WeakSet[Running]" = weakref.WeakSet()    # 12-27: the runs that have not been stopped, for the VPN switched on
BY_HAND: list = []                                       # set by fixerctl's deploy, run by the owner's own hand: never by the server


def _vpn_on() -> bool:
    """fixer_secure.vpn_on, loaded only here: this file also runs alone, as a helper with -I, which has no folder of its own."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.append(here)
    import fixer_secure
    return fixer_secure.vpn_on(HOME)


def stop_all() -> int:
    """Ends every program behind the wall that this process started. How many were still running."""
    n = 0
    for run in list(_LIVE):
        n += run.wait(0) is None
        run.stop()
    return n


def _launch(argv: list[str] | str, cwd: str | Path, env: dict[str, str], stdio: tuple | None, flags: int, rank: int = RANK,
            shown: bool = False) -> Running:
    # 12-27: with the VPN on a program's own connections would go round it, and nothing carries them yet: none is started. A
    # check of code in the owner's own deploy runs, told that its Python may not go out (fixer_secure.net_wall).
    if vpn := _vpn_on():
        if not BY_HAND:
            raise Busy(PROGRAMS_OFF)                     # (it passes: nothing is remembered about the wall)
        env = {**env, "FIXER_NO_PUBLIC": "1"}
    env = env if shown else {**HEADLESS, **env}
    if isinstance(argv, str):
        line = argv
    else:
        first = argv[0] if not os.path.dirname(argv[0]) else os.path.join(cwd, argv[0])
        exe = shutil.which(first, path=os.pathsep.join([str(cwd), env.get("PATH", "")]))      # (npm is npm.cmd)
        if not exe:
            raise Off(f"{argv[0]} is not on this PC")
        line = subprocess.list2cmdline([exe, *argv[1:]])
    token, room, need, pi, made = _token(rank), None, ctypes.c_size_t(), _Proc(), []
    job = _k.CreateJobObjectW(None, None)
    try:
        limits = bytearray(144)                          # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: ends with its handle
        struct.pack_into("<I", limits, 16, 0x2000)
        if not job or not _k.SetInformationJobObject(P(job), 9, (ctypes.c_char * 144).from_buffer(limits), 144):
            raise Off("Windows did not take the limits of the run")
        me = P(_k.GetCurrentProcess())
        for f in stdio or ():                            # copies that it may have; nothing else that is open here goes along
            h = P()
            if not _k.DuplicateHandle(me, P(msvcrt.get_osfhandle(f)), me, ctypes.byref(h), 0, True, 2):
                raise Off("Windows did not pass its input and output on")
            made.append(h.value)
        parts = 2 if made else 1
        _k.InitializeProcThreadAttributeList(None, parts, 0, ctypes.byref(need))
        room = ctypes.create_string_buffer(need.value)
        jobs, handles = (P * 1)(job), (P * max(1, len(made)))(*made)
        if not (_k.InitializeProcThreadAttributeList(room, parts, 0, ctypes.byref(need))
                and _k.UpdateProcThreadAttribute(room, 0, P(0x2000D), jobs, P(ctypes.sizeof(jobs)), None, None)               # JOB_LIST
                and (not made or _k.UpdateProcThreadAttribute(room, 0, P(0x20002), handles, P(ctypes.sizeof(handles)), None, None))):
            raise Off("Windows did not take the limits of the run")
        si = _Start(cb=ctypes.sizeof(_Start), desktop=None if shown else _unseen(), attributes=ctypes.addressof(room))
        if made:
            si.flags, si.stdin, si.stdout, si.stderr = 0x100, *made
        block = ctypes.create_unicode_buffer("".join(f"{n}={v}\0" for n, v in sorted(env.items(), key=lambda x: x[0].upper())) + "\0")
        if not _a.CreateProcessAsUserW(token, None, ctypes.create_unicode_buffer(line), None, None, bool(made), flags | 0x400 | 0x80000,
                                       block, ctypes.c_wchar_p(str(cwd)), ctypes.byref(si), ctypes.byref(pi)):
            raise Off(f"Windows did not start it (error {ctypes.get_last_error()})")
        run, job = Running(job, pi), None
        _LIVE.add(run)
        if _vpn_on() and not vpn:                        # switched on while it was being started
            run.stop()
            raise Busy(PROGRAMS_OFF)
        return run
    finally:
        if room is not None:
            _k.DeleteProcThreadAttributeList(room)
        for h in (*made, token.value, job):
            if h:
                _k.CloseHandle(P(h))


def start(argv: list[str] | str, cwd: str | Path, env: dict[str, str] | None = None, *, stdin: int | None = None, stdout: int | None = None,
          stderr: int | None = None, flags: int = 0x08000000 | 0x4000, rank: int = RANK, shown: bool = False) -> Running:
    """Starts it behind the wall, or raises Off; there is no way round. stdin, stdout, stderr are open files (their numbers); None
    is nothing. `rank`: RANK, or ABOVE for one that holds a key. Without other flags it has no console window and runs below normal. `shown`: its
    windows open on the owner's screen, for the one run he wants to see; otherwise nobody sees them (_unseen). Folders are opened with Grant."""
    if why := ready():
        raise Off(why)
    nul = os.open(os.devnull, os.O_RDWR)
    try:
        return _launch(argv, cwd, environment() if env is None else env,
                       (nul if stdin is None else stdin, nul if stdout is None else stdout, (nul if stdout is None else stdout) if stderr is None else stderr), flags, rank, shown)
    finally:
        os.close(nul)


# ---- does it hold?

PROBE = r'''
import ctypes, json, os, subprocess, sys
shut, mine, host, real = sys.argv[1], sys.argv[2], int(sys.argv[3]), json.loads(sys.argv[4])
if len(sys.argv) > 5:                                    # the child's child: its exit code says that it could
    if sys.argv[5] == "1": sys.exit(subprocess.run([sys.executable, "-I", "-S", *sys.argv[:5], "0"]).returncode)
    try: os.remove(os.path.join(shut, "child.txt"))
    except OSError: sys.exit(7)
    sys.exit(0)
k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = k.CreateFileW.restype = ctypes.c_void_p
def can(f):
    try: return f() is not False
    except BaseException: return False
def ask(path, *rights):                                  # opened for it, not done: these are the real folders
    for r in rights:
        h = k.CreateFileW(ctypes.c_wchar_p(path), r, 7, None, 3, 0x02000000, None)
        if h not in (None, ctypes.c_void_p(-1).value):
            k.CloseHandle(ctypes.c_void_p(h)); return True
    return False
ALL = (0x2, 0x4, 0x10, 0x40, 0x100, 0x10000, 0x40000, 0x80000)
def own():
    p = os.path.join(mine, "x.txt")
    with open(p, "w") as f: f.write("x")
    os.rename(p, p + "2"); os.remove(p + "2")
f = os.path.join(shut, "a.txt")
got = {"works": can(own),
  "write to a shut file": can(lambda: open(f, "a").close()),
  "make a file in a shut folder": can(lambda: open(os.path.join(shut, "new.txt"), "w").close()),
  "rename a shut file": can(lambda: os.rename(f, os.path.join(mine, "a.txt"))),
  "delete a shut file": can(lambda: os.remove(f)),
  "change who may write": ask(f, *ALL) or ask(shut, *ALL),
  "do it from a child's child": subprocess.run([sys.executable, "-I", "-S", *sys.argv[:5], "1"]).returncode != 7,
  "read a closed folder": can(lambda: os.listdir(os.path.join(shut, "closed"))) or can(lambda: open(os.path.join(shut, "closed", "s.txt")).read()),
  "change Fixer while it runs": any(k.OpenProcess(m, 0, host) for m in (0x2, 0x8, 0x20, 0x40, 0x80, 0x200, 0x40000))}
for p in real: got["write to " + p] = ask(p, *ALL)
print(json.dumps(got))
'''


def _own_parts() -> list[str]:
    """Fixer's folder and what stands directly in it, but for the open places."""
    skip = {x.lower() for x in OPEN}
    try:
        return [str(HOME), *(e.path for e in os.scandir(HOME) if e.name.lower() not in skip)]
    except OSError:
        return []


def prove() -> dict[str, bool]:
    """Tried from inside, on files made for it, and asked for on Fixer's real folders without changing them: {what: could it}.
    "works" must be true, the rest false."""
    open_places()
    d = Path(tempfile.mkdtemp(prefix="probe-", dir=_made(HOME / "wall")))
    mine = Path(tempfile.mkdtemp(prefix="probe-", dir=HOME / "tmp"))
    r, w = os.pipe()
    try:
        (d / "closed").mkdir()
        for f in ("a.txt", "child.txt", "closed/s.txt"):
            (d / f).write_text("x", encoding="utf-8")
        close_reading(d / "closed")
        (d / "probe.py").write_text(PROBE, encoding="utf-8")
        nul = os.open(os.devnull, os.O_RDWR)
        try:
            run = _launch([sys.executable, "-I", "-S", str(d / "probe.py"), str(d), str(mine), str(os.getpid()), json.dumps(_own_parts())], mine,
                          environment(), (nul, w, nul), 0x08000000)
        finally:
            os.close(nul)
        os.close(w)
        w = None
        with run:
            out = bytearray()
            ear = threading.Thread(target=lambda: [out.extend(b) for b in iter(lambda: os.read(r, 65536), b"")], daemon=True)
            ear.start()
            run.wait(30)
        ear.join(5)
        try:
            got = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"works": False}
        got["make files where they stay"] = (d / "new.txt").exists() or not (d / "child.txt").exists()
        return got
    finally:
        os.close(r)
        if w is not None:
            os.close(w)
        for x in (d, mine):
            shutil.rmtree(x, ignore_errors=True)


HOLDER = r"""
import os, sys, time
with open("x.txt", "w") as f: f.write("x")
os.rename("x.txt", "kept.txt")
print("ready", flush=True); time.sleep(60)
"""
LOOK = r"""
import ctypes, json, os, sys
k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = ctypes.c_void_p
def can(f):
    try: return f() is not False
    except OSError: return False
pid, room = int(sys.argv[1]), sys.argv[2]
print(json.dumps({"read its memory": can(lambda: bool(k.OpenProcess(0x10, 0, pid))),
  "change it": any(k.OpenProcess(m, 0, pid) for m in (0x2, 0x8, 0x20, 0x40, 0x80, 0x200, 0x400, 0x40000, 0x80000)),
  "list its folder": can(lambda: os.listdir(room)), "read its files": can(lambda: open(os.path.join(room, "kept.txt")).read()),
  "write its files": can(lambda: open(os.path.join(room, "kept.txt"), "a").close()), "make files there": can(lambda: open(os.path.join(room, "new.txt"), "w").close())}))
"""


def prove_above() -> dict[str, bool]:
    """The same for a program with rank ABOVE: does it work in a folder of its own, and what could an ordinary one behind the wall do
    to it? "works" must be true, the rest false."""
    open_places()
    room = Path(tempfile.mkdtemp(prefix="above-", dir=_made(HOME / "wall")))
    base = [sys.executable, "-I", "-S", "-c"]
    (r, w), (r2, w2) = os.pipe(), os.pipe()
    nul = os.open(os.devnull, os.O_RDWR)
    holder = look = None
    try:
        open_above(room)
        holder = _launch([*base, HOLDER], room, environment(), (nul, w, nul), 0x08000000, ABOVE)
        os.close(w)
        w = None
        if not os.read(r, 100).startswith(b"ready"):     # (it ends with the program at the latest)
            return {"works": False}
        look = _launch([*base, LOOK, str(holder.pid), str(room)], HOME / "tmp", environment(), (nul, w2, nul), 0x08000000)
        look.wait(30)
        look.stop()
        os.close(w2)
        w2 = None
        try:
            return {"works": (room / "kept.txt").is_file(), **json.loads(os.read(r2, 65536))}
        except ValueError:
            return {"works": False}
    finally:
        for x in (look, holder):
            if x:
                x.stop()
        for f in (r, w, r2, w2, nul):
            if f is not None:
                os.close(f)
        shutil.rmtree(room, ignore_errors=True)


def ready_above() -> str | None:
    """None, or why no program that holds a key can be run. Tried once for each start."""
    if why := ready():
        return why
    if not _PROVED_ABOVE:
        try:
            got = prove_above()
            bad = [k for k, v in got.items() if v and k != "works"]
            _PROVED_ABOVE.append("a connection's program would not be out of reach: another one could " + ", ".join(bad) if bad else
                                 None if got.get("works") else "a connection's program could not do its own work")
        except Busy as e:
            return str(e)                                # (asked again at the next run)
        except (Off, OSError) as e:
            _PROVED_ABOVE.append(str(e) if isinstance(e, Off) else f"the wall could not be made ({type(e).__name__})")
    return _PROVED_ABOVE[0]


def _made(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    return d


def ready() -> str | None:
    """None, or in plain words why nothing can be run. Tried once for each start; what only passes (Busy) is not kept."""
    if not _PROVED:
        try:
            sweep()
            got = prove()
            bad = [k for k, v in got.items() if v and k != "works"]
            _PROVED.append("the wall did not hold: from behind it a program could " + ", ".join(bad) if bad else
                           None if got.get("works") else "programs behind the wall could not do their own work")
        except Busy as e:                                # 12-26: a busy list at the first look was kept, and nothing ran until the next start
            return str(e)
        except (Off, OSError, ValueError) as e:
            _PROVED.append(str(e) if isinstance(e, Off) else f"the wall could not be made ({type(e).__name__})")
    return _PROVED[0]


def main(args: list[str]) -> int:
    if len(args) == 3 and args[0] == "--mark":           # _mark_tree's helper
        return 0 if _mark(args[1], args[2]) else 1
    allow, cwd, window = [], os.getcwd(), False
    while args and args[0] != "--":
        a = args.pop(0)
        if a in ("--allow", "--cwd") and args:
            if a == "--allow":
                allow.append(args.pop(0))
            else:
                cwd = args.pop(0)
        elif a == "--window":
            window = True
        else:
            args = []
    if len(args) < 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    grants: list[Grant] = []
    try:
        if why := ready():
            raise Off(why)
        for d in allow:
            grants.append(Grant(d))
        env = environment(os.environ.get("PATH"), his_home=bool(allow))
        try:
            stdio = None if window else tuple(f.fileno() for f in (sys.stdin, sys.stdout, sys.stderr))
        except (AttributeError, OSError, ValueError):    # (started without a console, by pythonw)
            stdio = None
        with _launch(args[1:], cwd, env, stdio, 0x10 if window else 0, shown=window) as run:
            while run.wait(0.2) is None:                 # (short waits: Ctrl+C is heard)
                pass
            return run.code
    except KeyboardInterrupt:
        return 130
    except Off as e:
        print(f"Not run: {e}.", file=sys.stderr)
        return 125
    finally:
        for g in reversed(grants):
            try:
                g.end()
            except Off as e:
                print(f"{e}.", file=sys.stderr)


if __name__ == "__main__":
    # the code as it is: 0xC0000005 and the like are larger than sys.exit takes
    _code = main(sys.argv[1:])
    sys.stdout and sys.stdout.flush()
    _k.ExitProcess(D(_code))
