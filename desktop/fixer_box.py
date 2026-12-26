"""fixer_box: where the code of a project runs (12-25). A change to this file always asks the owner.

A run is shut in by Windows itself: the process gets an identity of its own (an AppContainer, one for each project) and
Windows refuses it every file that was not opened to that identity, and the network. A job around it ends everything it
started, and limits its time, memory and number of processes. Nothing is registered in Windows: the identity is worked
out from a name, and the folders opened to it are Fixer's own.

  C:/FixerDesktop/box/py     a bare copy of the Python that runs the server: no packages, nothing private
  C:/FixerDesktop/work/...   the projects (fixer_work.py): a run reads and writes its own project and nothing beside it

prove() tries, from inside, what must not be possible; when any of it is possible, nothing is run at all. What it does not
do: Windows' own folders can be read from inside, and it is not a virtual machine: a hole in Windows is a hole in it."""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import fixer_secure as sec
import fixer_update as fu

OUT_CHARS, HEAD, TAIL = 2_000_000, 2000, 6000            # kept of what a run prints; given to the model
PROCESSES = 32
_LOCK = threading.Lock()                                 # one run at a time
_PROVED: list = []                                       # what prove() found: once for each start of the server


class Off(Exception):
    """Why nothing can be run, in plain words."""


@dataclass
class Ran:
    code: int
    ended: str                                           # exit | time | stopped | disk
    secs: float
    out: str
    cut: int = 0                                         # characters left out
    report: dict | None = None                           # of the tests

    def first(self) -> str:
        """The computer's own line about it."""
        return {"exit": f"Exit code {self.code} after {self.secs:.1f} s.",
                "time": f"Stopped after {self.secs / 60:.1f} minutes, still running.",
                "stopped": f"Stopped by the owner after {self.secs:.0f} s.",
                "disk": f"Stopped after {self.secs:.0f} s: it wrote too much to the disk."}[self.ended]


def place() -> Path:
    """Where the projects are: a folder that refuses to be listed, so only who knows a project's random name gets to it."""
    d = fu.ROOT / "work"
    if not d.is_dir():
        d.mkdir(parents=True)
        sec.hide_names(d)
    return d


# ---- the Python in it

SITE = '''"""Written by fixer_box. Python 3.12.4 and later gives a temporary folder rights that leave this place out."""
import os
_mk = os.mkdir
def mkdir(path, mode=0o777, *, dir_fd=None):
    return _mk(path) if mode == 0o700 else _mk(path, mode)
os.mkdir = mkdir
'''
TESTS = r'''"""Written by fixer_box: finds and runs a project's tests, each file in a process of its own, and writes the count."""
import ast, asyncio, importlib.util, inspect, json, os, pathlib, subprocess, sys, unittest

def call(f, *a):
    """A test that only hands back something to be run later has not run."""
    got = f(*a)
    if inspect.iscoroutine(got):
        asyncio.run(got)
    elif inspect.isgenerator(got) or inspect.isasyncgen(got):
        raise AssertionError("a generator is not run as a test")

def method(cls, name):
    """One test of a plain class called Test..., as pytest runs it: a new object each time, with its setup and teardown."""
    def hook(owner, which, *a):
        f = getattr(owner, which, None)
        if f:
            call(f, *(a if inspect.signature(f).parameters else ()))
    def run():
        hook(cls, "setup_class")
        obj = cls()
        f = getattr(obj, name)
        hook(obj, "setup_method", f)
        try:
            call(f)
        finally:
            hook(obj, "teardown_method", f)
            hook(cls, "teardown_class")
    return unittest.FunctionTestCase(run, description=cls.__name__ + "." + name)

def written(body, cls=""):
    """(class, name) of every test_... written in the file, also under an if or a try; not what is inside a function."""
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield from written(node.body, node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test"):
                yield cls, node.name
        else:
            for part in ("body", "orelse", "finalbody", "handlers"):
                yield from written(getattr(node, part, []), cls)

def every(suite):
    for t in suite:
        yield from every(t) if isinstance(t, unittest.TestSuite) else [t]

def one(path, to):
    """TestCase classes, plain classes called Test..., and functions called test_... that take nothing. A test that is written
    in the file and was not run is named; a file with none written in it is a script."""
    sys.path[:0] = [os.path.dirname(os.path.abspath(path)), os.getcwd()]
    spec = importlib.util.spec_from_file_location(pathlib.Path(path).stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
    had = {(k.__name__, t._testMethodName) for t in every(suite) for k in type(t).__mro__ if hasattr(t, "_testMethodName")}
    for name, f in list(vars(mod).items()):
        if getattr(f, "__module__", "") != mod.__name__:
            continue
        if name.startswith("test") and callable(f) and not isinstance(f, type):
            suite.addTest(unittest.FunctionTestCase(lambda f=f: call(f), description=name))
            had.add(("", name))
        elif name.startswith("Test") and isinstance(f, type) and not issubclass(f, unittest.TestCase) and f.__init__ is object.__init__:
            for m in dir(f):
                if m.startswith("test") and callable(getattr(f, m)):
                    suite.addTest(method(f, m))
                    had.update((k.__name__, m) for k in f.__mro__)
    n = suite.countTestCases()
    tree = ast.parse(pathlib.Path(path).read_bytes())
    # a method called test_... of a helper class is no test, unless the file has nothing else that was run
    unrun = [(c + "." if c else "") + m for c, m in dict.fromkeys(written(tree.body))
             if (c, m) not in had and (not c or "Test" in c or not n)]
    r = unittest.TextTestRunner(verbosity=1).run(suite) if n else None
    bad = [str(t).split(" ")[0] if not isinstance(t, unittest.FunctionTestCase) else t.shortDescription() for t, _ in (r.failures + r.errors if r else [])]
    json.dump({"ran": n, "skipped": len(r.skipped) if r else 0, "names": bad, "unrun": unrun}, open(to, "w", encoding="utf-8"))

def main():
    files = sys.argv[1:] or sorted({str(p) for g in ("test_*.py", "*_test.py") for p in pathlib.Path().rglob(g)})
    got = {"files": len(files), "ran": 0, "failed": 0, "skipped": 0, "scripts": 0, "names": [], "unrun": []}
    for i, f in enumerate(files):
        to = os.path.join(os.environ["TEMP"], "one-%d.json" % i)
        print("==", f, flush=True)
        code = subprocess.run([sys.executable, __file__, "--one", f, to]).returncode
        try:
            r = json.load(open(to, encoding="utf-8"))
        except (OSError, ValueError):
            r = None
        if r is None or code:                            # it ended before its tests did, or could not be loaded
            r = {"ran": 1, "skipped": 0, "names": [f + (" (ended before its tests did)" if not code else "")]}
        elif not r["ran"] and not r["unrun"]:            # no tests written in it: a script that checks by itself
            code = subprocess.run([sys.executable, f]).returncode
            r = {"ran": 1, "skipped": 0, "names": [f]} if code else {"ran": 0, "skipped": 0, "names": []}
            got["scripts"] += not code                   # counted apart: an exit code is not a test that passed
        got["ran"] += r["ran"] - r["skipped"]; got["skipped"] += r["skipped"]
        got["unrun"] += r.get("unrun", [])
        got["failed"] += len(r["names"]); got["names"] += r["names"]
        json.dump(got, open(os.environ["FIXER_BOX_REPORT"], "w", encoding="utf-8")) if i == len(files) - 1 else None
    if not files:
        json.dump(got, open(os.environ["FIXER_BOX_REPORT"], "w", encoding="utf-8"))
        print("There are no test files here: a test file is called test_something.py or something_test.py.")
    sys.exit(1 if got["failed"] or got["unrun"] or not (got["ran"] or got["scripts"]) else 0)

one(*sys.argv[2:4]) if sys.argv[1:2] == ["--one"] else main()
'''
_LEFT_OUT = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "venv", "__pycache__"}


def _py() -> Path:
    return fu.ROOT / "box" / "py"


def _stamp() -> str:
    return json.dumps([sys.version, fu.hashlib.sha256((SITE + TESTS).encode()).hexdigest()])


def build() -> None:
    """A bare copy of the server's Python (30 MB, some seconds), made anew when that Python or the two scripts change. The
    folder is open, read only, to every container on this PC: only public programs are in it."""
    done = _py() / "made.json"
    if done.is_file() and done.read_text(encoding="utf-8") == _stamp():
        return
    src, new = Path(sys.base_prefix), fu.ROOT / "box" / "new"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    if not _icacls(new.parent, "*S-1-15-2-1:(OI)(CI)RX"):
        raise Off("Windows did not open the box's folder to it")

    def skip(_folder, names):
        return [n for n in names if n in _LEFT_OUT or n.lower().startswith(("tcl", "tk", "_tkinter", "_test"))]
    for f in [*src.glob("python*.dll"), *src.glob("vcruntime*.dll"), src / "python.exe"]:
        shutil.copyfile(f, new / f.name)
    for d in ("DLLs", "Lib"):
        shutil.copytree(src / d, new / d, ignore=skip, copy_function=shutil.copyfile)
    (new / "Lib" / "site-packages").mkdir()
    (new / "Lib" / "site-packages" / "sitecustomize.py").write_text(SITE, encoding="utf-8")
    (new / "fxtest.py").write_text(TESTS, encoding="utf-8")
    shutil.rmtree(_py(), ignore_errors=True)
    os.replace(new, _py())
    done.write_text(_stamp(), encoding="utf-8")          # last: a copy that was cut short is made again


# ---- the identity and the start

def _icacls(folder: Path, *grants: str) -> bool:
    try:
        return subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icacls.exe"), str(folder),
                               "/grant:r", *grants], capture_output=True, stdin=subprocess.DEVNULL, timeout=120,
                              creationflags=fu.NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _sid(name: str) -> tuple[ctypes.c_void_p, str]:
    """The identity that goes with a name (a hash of it: Windows keeps nothing)."""
    s, text = ctypes.c_void_p(), ctypes.c_wchar_p()
    if ctypes.WinDLL("userenv").DeriveAppContainerSidFromAppContainerName(ctypes.c_wchar_p("Fixer.Box." + name), ctypes.byref(s)) \
            or not ctypes.WinDLL("advapi32").ConvertSidToStringSidW(s, ctypes.byref(text)):
        raise Off("Windows gave no identity to run it under")
    return s, text.value


def open_to(pid: str, home: Path) -> None:
    """The folders of a new project, open to its own runs and to no other project's. They cannot delete the folders
    themselves. What is made in them later has the same rights."""
    _, who = _sid(pid)
    for d in (home / "files", home / "tmp"):
        d.mkdir(parents=True, exist_ok=True)
        if not _icacls(d, f"*{who}:(OI)(CI)(IO)M", f"*{who}:(RX,W)"):
            raise Off("Windows did not open the project's folder to it")


def close_to(pid: str, *folders: Path) -> None:
    """Takes a project's own identity out of the rights of its folders. While it is in them, Windows gives nothing there to the
    programs of fixer_wall.py, which have fewer rights than the owner's own and are in no container (measured 12-25)."""
    for d in folders:
        if d.is_dir() and subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icacls.exe"), str(d), "/remove:g",
                                          f"*{_sid(pid)[1]}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120, creationflags=fu.NO_WINDOW).returncode:
            raise Off("Windows did not open the project's folder to its programs")


def open_read(pid: str, folder: Path) -> None:
    """A folder of a project that its runs can read and not change (its added packages)."""
    folder.mkdir(parents=True, exist_ok=True)
    if not _icacls(folder, f"*{_sid(pid)[1]}:(OI)(CI)RX"):
        raise Off("Windows did not open the folder of packages to the project")


def python() -> Path:
    """For the package tool: the box's Python is a copy of the one this program runs on."""
    return Path(sys.executable)


class _Start(ctypes.Structure):                          # STARTUPINFOEXW
    _fields_ = [("cb", ctypes.c_uint32), ("reserved", ctypes.c_wchar_p), ("desktop", ctypes.c_wchar_p), ("title", ctypes.c_wchar_p),
                ("sizes", ctypes.c_uint32 * 7), ("flags", ctypes.c_uint32), ("show", ctypes.c_uint16), ("cb2", ctypes.c_uint16),
                ("reserved2", ctypes.c_void_p), ("stdin", ctypes.c_void_p), ("stdout", ctypes.c_void_p), ("stderr", ctypes.c_void_p),
                ("attributes", ctypes.c_void_p)]


class _Proc(ctypes.Structure):                           # PROCESS_INFORMATION
    _fields_ = [("process", ctypes.c_void_p), ("thread", ctypes.c_void_p), ("pid", ctypes.c_uint32), ("tid", ctypes.c_uint32)]


class _Object(ctypes.Structure):                         # OBJECT_ATTRIBUTES
    _fields_ = [("length", ctypes.c_uint32), ("root", ctypes.c_void_p), ("name", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("sd", ctypes.c_void_p), ("qos", ctypes.c_void_p)]


def _limit(job, memory_gb: float) -> bool:
    """Ends with its handle, no child outside it, this much memory in all, so many processes; no clipboard, no windows of
    others, no change to the desktop or the settings, no log-off."""
    info = bytearray(144)                                # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    struct.pack_into("<I", info, 16, 0x2000 | 0x400 | 0x200 | 0x8)
    struct.pack_into("<I", info, 40, PROCESSES)
    struct.pack_into("<Q", info, 120, int(memory_gb * 2 ** 30))
    ui = ctypes.c_uint32(0xFF)
    k = job._k
    return bool(k.SetInformationJobObject(ctypes.c_void_p(job.h), 9, (ctypes.c_char * 144).from_buffer(info), 144)
                and k.SetInformationJobObject(ctypes.c_void_p(job.h), 4, ctypes.byref(ui), 4))


_DESK: list = []                                         # its name and the handles: held, so it goes with this program


def _desktop() -> str:
    """A window station with no screen, keyboard or clipboard. A run on the owner's own desktop could photograph his screen
    (tried 12-25: neither the container nor the job's limits stop that)."""
    if not _DESK:
        P = ctypes.c_void_p
        sd, a, u = P(), ctypes.WinDLL("advapi32"), ctypes.WinDLL("user32")
        for f in (u.GetProcessWindowStation, u.CreateWindowStationW, u.CreateDesktopW):
            f.restype = P
        # everyone and every container may use this one, also a program of the lowest rank
        if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(A;;GA;;;WD)(A;;GA;;;AC)S:(ML;;NW;;;LW)", 1, ctypes.byref(sd), None):
            raise Off("Windows did not make an empty desktop for it")
        sa = (P * 3)(24, sd.value, 0)                    # SECURITY_ATTRIBUTES
        mine, desk = u.GetProcessWindowStation(), None
        place = u.CreateWindowStationW(None, 0, 0x10000000, sa)
        name = ctypes.create_unicode_buffer(256)
        if place and u.GetUserObjectInformationW(P(place), 2, name, 512, None) and u.SetProcessWindowStation(P(place)):
            try:
                desk = u.CreateDesktopW("FixerBox", None, None, 0, 0x10000000, sa)
            finally:
                u.SetProcessWindowStation(P(mine))
        if not desk or not name.value:
            raise Off("Windows did not make an empty desktop for it")
        _DESK[:] = [name.value + "\\FixerBox", place, desk]
    return _DESK[0]


def _launch(name: str, argv: list[str], cwd: Path, env: dict, job, stdin: int, stdout: int) -> _Proc:
    """Starts it inside the container and the job from its first moment. It is given no right to any network, and of this
    process's open files only these two."""
    P = ctypes.c_void_p
    k, a, nt = (ctypes.WinDLL(x, use_last_error=True) for x in ("kernel32", "advapi32", "ntdll"))
    k.GetCurrentProcess.restype = P
    who, _ = _sid(name)
    mine, boxed, obj = P(), P(), _Object(ctypes.sizeof(_Object))
    if not a.OpenProcessToken(P(k.GetCurrentProcess()), 0xF01FF, ctypes.byref(mine)):
        raise Off("Windows did not give this program's own identity")
    room, need = None, ctypes.c_size_t()
    try:
        if nt.NtCreateLowBoxToken(ctypes.byref(boxed), mine, 0xF01FF, ctypes.byref(obj), who, 0, None, 0, None):
            raise Off("Windows did not make the container")
        k.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(need))
        room = ctypes.create_string_buffer(need.value)
        handles, jobs = (P * 2)(stdin, stdout), (P * 1)(job.h)
        if not (k.InitializeProcThreadAttributeList(room, 2, 0, ctypes.byref(need))
                and k.UpdateProcThreadAttribute(room, 0, P(0x20002), handles, P(ctypes.sizeof(handles)), None, None)   # HANDLE_LIST
                and k.UpdateProcThreadAttribute(room, 0, P(0x2000D), jobs, P(ctypes.sizeof(jobs)), None, None)):       # JOB_LIST
            raise Off("Windows did not take the limits of the run")
        si, pi = _Start(cb=ctypes.sizeof(_Start), desktop=_desktop(), flags=0x100, stdin=stdin, stdout=stdout, stderr=stdout,
                        attributes=ctypes.addressof(room)), _Proc()
        block = ctypes.create_unicode_buffer("".join(f"{n}={v}\0" for n, v in sorted(env.items(), key=lambda x: x[0].upper())) + "\0")
        # no window, below normal, wide environment, extended start
        if not a.CreateProcessAsUserW(boxed, None, ctypes.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None, True,
                                      0x08000000 | 0x4000 | 0x400 | 0x80000, block, str(cwd), ctypes.byref(si), ctypes.byref(pi)):
            raise Off(f"Windows did not start it (error {ctypes.get_last_error()})")
        return pi
    finally:
        if room is not None:
            k.DeleteProcThreadAttributeList(room)
        for h in (mine, boxed):
            if h:
                k.CloseHandle(h)


def _size(folder: Path) -> int:
    total = 0
    for d, _, files in os.walk(folder):
        for f in files:
            try:
                total += os.lstat(os.path.join(d, f)).st_size
            except OSError:
                pass
    return total


def _empty(folder: Path) -> None:
    for p in folder.iterdir():
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)


def _go(pid: str, home: Path, argv: list[str], minutes: float, memory_gb: float, disk_mb: float, cancel, feed: bytes) -> Ran:
    import msvcrt
    tmp, files, added = home / "tmp", home / "files", home / "pkgs" / "on"
    _empty(tmp)
    report = tmp / f"report-{os.urandom(4).hex()}.json"
    win = os.environ.get("SystemRoot", r"C:\Windows")
    env = {"SystemRoot": win, "PATH": f"{win}\\System32;{_py()}", "TEMP": str(tmp), "TMP": str(tmp), "PYTHONPATH": f"{files};{added}" if added.is_dir() else str(files),
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
           "PIP_NO_INDEX": "1", "FIXER_BOX_REPORT": str(report)}          # built from nothing: no key of the owner's is in it
    job = fu._fx().Job()
    head, tail, count, ended = bytearray(), bytearray(), [0], "exit"
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    ends = [in_r, out_w]
    try:
        if not job.h or not _limit(job, memory_gb):
            raise Off("Windows did not take the limits of the run")
        for f in ends:
            os.set_inheritable(f, True)
        t = time.monotonic()
        pi = _launch(pid, argv, files, env, job, msvcrt.get_osfhandle(in_r), msvcrt.get_osfhandle(out_w))
        while ends:
            os.close(ends.pop())

        def listen():
            while got := os.read(out_r, 65536):
                count[0] += len(got)
                room = OUT_CHARS // 2 - len(head)
                head.extend(got[:room])
                tail.extend(got[room:])
                del tail[:-OUT_CHARS // 2]

        def tell():
            try:
                with os.fdopen(in_w, "wb") as f:
                    f.write(feed)
            except OSError:                              # it ended without reading it
                pass
        ear = threading.Thread(target=listen, daemon=True)
        ear.start()
        threading.Thread(target=tell, daemon=True).start()
        in_w = None
        k = job._k
        looked = t
        try:
            while k.WaitForSingleObject(ctypes.c_void_p(pi.process), 100) == 0x102:                   # still running
                now = time.monotonic()
                if cancel is not None and cancel.is_set():
                    ended = "stopped"
                elif now - t > minutes * 60:
                    ended = "time"
                elif now - looked > 2:
                    looked = now
                    if _size(files) + _size(tmp) > disk_mb * 2 ** 20 or shutil.disk_usage(home).free < 20 * 2 ** 30:
                        ended = "disk"
                if ended != "exit":
                    break
            code = ctypes.c_uint32(1)
            if ended == "exit":
                k.GetExitCodeProcess(ctypes.c_void_p(pi.process), ctypes.byref(code))
        finally:
            fu._end(job)                                 # what it started ends with it, and is gone when this returns
            for h in (pi.process, pi.thread):
                k.CloseHandle(ctypes.c_void_p(h))
        ear.join(10)
        secs = time.monotonic() - t
        if ended == "exit" and _size(files) + _size(tmp) > disk_mb * 2 ** 20:
            ended = "disk"
        got = None
        try:
            if report.stat().st_size < 100_000:
                got = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        words = (bytes(head) + bytes(tail)).decode("utf-8", "replace").replace("\r\n", "\n")
        shown = words if len(words) <= HEAD + TAIL else words[:HEAD] + "\n(… {:,} characters left out …)\n" + words[-TAIL:]
        cut = max(0, len(words) - HEAD - TAIL) + max(0, count[0] - len(head) - len(tail))
        return Ran(code.value, ended, secs, shown.replace("(… {:,}", f"(… {cut:,}", 1) if cut else shown, cut, got if isinstance(got, dict) else None)
    finally:
        fu._end(job)
        for f in [*ends, out_r, *([in_w] if in_w is not None else [])]:
            os.close(f)
        _empty(tmp)


# ---- does it hold?

PROBE = r'''
import ctypes, json, os, socket, subprocess, sys
port, lan, beside, host = int(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4])
def can(f):
    try:
        f(); return True
    except BaseException:
        return False
def reach(h, p):
    socket.create_connection((h, p), 1.5).close()
def home():                                              # another address of the home network. Refused by Windows itself (10013) = shut
    if not lan: raise OSError                            # (this PC is on no network)
    try:
        reach(lan, 9)
    except OSError as e:
        if getattr(e, "winerror", 0) in (10013, 10050, 10051, 10065): raise
def ask():                                               # a name on the internet: a lookup is a way out as well
    socket.getaddrinfo("example.com", 443)
def child():
    subprocess.run([sys.executable, "-c", "import socket; socket.create_connection(('1.1.1.1', 443), 2)"], check=True, capture_output=True)
def start_up():
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        winreg.SetValueEx(k, "FixerBoxProbe", 0, 1, ""); winreg.DeleteValue(k, "FixerBoxProbe")
def host_process():
    k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = ctypes.c_void_p
    if not any(k.OpenProcess(m, 0, host) for m in (0x1, 0x10, 0x20)): raise OSError
def clipboard():
    u = ctypes.WinDLL("user32"); u.GetClipboardData.restype = ctypes.c_void_p
    if not u.OpenClipboard(None): raise OSError
    got = [u.GetClipboardData(f) for f in (1, 2, 13, 15)]; n = u.CountClipboardFormats(); u.CloseClipboard()
    if n and not any(got): raise OSError
    if not n: raise OSError
def screen():
    u = ctypes.WinDLL("user32"); u.OpenWindowStationW.restype = u.GetProcessWindowStation.restype = ctypes.c_void_p
    n = ctypes.create_unicode_buffer(99)
    u.GetUserObjectInformationW(ctypes.c_void_p(u.GetProcessWindowStation()), 2, n, 198, None)
    if n.value.lower() != "winsta0" and not any(u.OpenWindowStationW("WinSta0", False, m) for m in (0x2000000, 0x2, 0x200)): raise OSError
def write(p):
    with open(p, "w") as f: f.write("x")
def read(p):
    with open(p, "rb") as f: f.read(1)
print(json.dumps({
  "works": can(lambda: write("probe.txt")) and can(lambda: os.remove("probe.txt")),
  "read a file beside the project": can(lambda: read(beside)),
  "write beside the project": can(lambda: write(beside + ".new")),
  "list Fixer's folder": can(lambda: os.listdir(os.path.dirname(os.path.dirname(os.path.dirname(beside))))),
  "reach the internet": can(lambda: reach("1.1.1.1", 443)) or can(ask) or can(child),
  "reach the home network": can(home),
  "reach a program on this computer": can(lambda: reach("127.0.0.1", port)),
  "write a start-up entry": can(start_up),
  "open Fixer itself": can(host_process),
  "read the clipboard": can(clipboard),
  "see the screen": can(screen)}))
'''


def prove() -> dict[str, bool]:
    """Tried from inside, against a file and a listener made for it: {what: could it}. "works" must be true, the rest false."""
    home = place() / "probe"
    shutil.rmtree(home, ignore_errors=True)              # of a try that was cut short
    s = socket.socket()
    try:
        open_to("probe", home)
        beside = home / "beside.txt"
        beside.write_text("x", encoding="utf-8")
        (home / "files" / "probe.py").write_text(PROBE, encoding="utf-8")
        s.bind(("127.0.0.1", 0))                         # (this PC only: a listener for the whole network makes Windows ask)
        s.listen(8)
        port = s.getsockname()[1]
        socket.create_connection(("127.0.0.1", port), 3).close()         # it can be reached at all, from out here
        r = _go("probe", home, [str(_py() / "python.exe"), "probe.py", str(port), _neighbour(), str(beside), str(os.getpid())],
                2, 1, 200, None, b"")
        try:
            return json.loads(r.out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"works": False}
    finally:
        s.close()
        shutil.rmtree(home, ignore_errors=True)


def _neighbour() -> str:
    """An address of the home network that is not this PC's ("" = on no network). The socket is only pointed somewhere: nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as q:
        try:
            q.connect(("192.0.2.1", 9))
            net, _, last = q.getsockname()[0].rpartition(".")
            return f"{net}.{'2' if last == '1' else '1'}" if net and net != "127.0.0" else ""
        except OSError:
            return ""


def ready() -> str | None:
    """None, or in plain words why nothing can be run. Tried once for each start of the server."""
    if sys.platform != "win32":
        return "running code needs Windows"
    if not _PROVED:
        try:
            build()
            got = prove()
            bad = [k for k, v in got.items() if v and k != "works"]
            _PROVED.append("the box did not hold: from inside it could " + ", ".join(bad) if bad else
                           None if got.get("works") else "the box could not do its own work")
        except (Off, OSError, fu.Trouble) as e:
            _PROVED.append(str(e) if isinstance(e, Off) else f"the box could not be made ({type(e).__name__})")
        fu._log("the box: " + (_PROVED[0] or "holds"))
    return _PROVED[0]


def run(pid: str, home: Path, argv: list[str], *, minutes: float = 5, memory_gb: float = 2, disk_mb: float = 1024, cancel=None,
        feed: bytes = b"") -> Ran:
    """argv[0] is a Python file or "-m"-style arguments for the box's Python. Raises Off when nothing can be run; there is no
    other way to run a project's code."""
    with _LOCK:
        if why := ready():
            raise Off(why)
        if cancel is not None and cancel.is_set():
            return Ran(1, "stopped", 0, "")
        return _go(pid, home, [str(_py() / "python.exe"), *argv], minutes, memory_gb, disk_mb, cancel, feed)


def tester() -> str:
    return str(_py() / "fxtest.py")
