"""process_lock (12-25): a server that closed itself to the other programs of its Windows account. What such a program can still do,
the picture helper, and that fixerctl and the updater still see it, stop it, start it and replace it. Real processes, throwaway
installs with the stand-ins of update_test.py. Windows only."""
from __future__ import annotations

import ctypes
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

if sys.platform != "win32":
    print("0 checks, 0 failed (Windows only)")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if "FIXER_HOME" not in os.environ:
    os.environ["FIXER_HOME"] = tempfile.mkdtemp(prefix="fixer-closed-test-")
os.environ["FIXER_COMFY"] = "0"
import fixer_desktop as fd  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixerctl as fx  # noqa: E402
import update_test as ut  # noqa: E402

check, NO_WINDOW = ut.check, 0x08000000
READ, ASK, END = 0x0010, 0x1000, 0x0001
CLOSED_TO = {"read its memory": READ, "write it": 0x0020, "copy its handles": 0x0040, "start a thread in it": 0x0002,
             "change its rights": 0x00040000, "take it over": 0x00080000, "everything": 0x1FFFFF}
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.OpenProcess.restype, k.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]


def opens(pid: int, right: int) -> bool:
    h = k.OpenProcess(right, False, int(pid))
    if h:
        k.CloseHandle(h)
        return True
    check(ctypes.get_last_error() == 5, f"pid {pid}: refused, not gone ({ctypes.get_last_error()})")
    return False


k.OpenThread.restype = ctypes.c_void_p


def thread_opens(tid: int) -> bool:
    h = k.OpenThread(0x1FFFFF, False, int(tid))                      # THREAD_ALL_ACCESS
    if h:
        k.CloseHandle(h)
    return bool(h)


# ------------------------------------------------------------------ the process itself, and the picture helper

INSIDE = '''
import os, sys, threading
sys.path.insert(0, sys.argv[1])
import fixer_desktop as fd
def say(*a): print("SAYS", *a, flush=True)
say(os.getpid(), threading.get_native_id()); input()
fd.CLOSED = fd.close_process()
later = []
t = threading.Thread(target=lambda: (later.append(threading.get_native_id()), threading.Event().wait()), daemon=True)
t.start()
while not later:
    t.join(0.01)
say(fd.CLOSED, later[0])
try:
    fd.WORKER.run("no such job", {}, lambda o: None, threading.Event())
except Exception as e:
    say(type(e).__name__, fd.WORKER.alive, fd.WORKER.proc.pid); input()
helper = fd.WORKER.proc
fd.WORKER.stop()
say(helper.poll() is not None, fd.WORKER.alive); input()
'''


def case_process() -> None:
    p = subprocess.Popen([sys.executable, "-c", INSIDE, str(HERE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    err: list = []
    threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
    limit = threading.Timer(100, p.kill)
    limit.start()

    def said() -> list:
        for line in p.stdout:
            if line.startswith("SAYS "):
                return line.split()[1:]
        time.sleep(0.3)
        raise RuntimeError("it ended: " + "".join(err)[-1200:])

    def go() -> None:
        p.stdin.write("\n")
        p.stdin.flush()
    try:
        pid, main_thread = map(int, said())
        check(all(opens(pid, r) for r in CLOSED_TO.values()), "before: open to every program of the account")
        go()
        closed, new_thread = said()
        check(closed == "True", "it says it is closed")
        for what, right in CLOSED_TO.items():
            check(not opens(pid, right), f"closed: another program cannot {what}")
        check(opens(pid, ASK) and opens(pid, END), "asking how it is and ending it still work")
        # The stated limit: threads are not closed. If this ever fails, they were closed: change what is said below with it.
        for which, tid in (("a thread it had", main_thread), ("one started afterwards", int(new_thread))):
            check(thread_opens(tid), f"not stopped, and said so: {which} still opens with every right")
        check("NOT its threads" in fd.close_process.__doc__, "the function says the threads stay open")
        if (HERE / "README.md").is_file():               # (it stays in the repository)
            said_limit = (HERE / "README.md").read_text(encoding="utf-8").split("- **Memory** (`process_lock`")[1].split("\n- ")[0]
            check("threads stay open" in said_limit, "and so does the README")
        name, alive, helper = said()
        check((name, alive) == ("KeyError", "True"), f"the picture helper starts, takes a job and answers ({name}, {alive})")
        row = next((d for d in fx.process_rows(HERE) or [] if d["pid"] == int(helper)), {})
        check(fx.is_leftover(row.get("pid"), row.get("exe"), row.get("cmd"), row.get("ppid"), HERE), f"fixerctl knows the helper as ours: {row}")
        go()
        check(said() == ["True", "False"], "and it ends when it is stopped")
        go()
    finally:
        limit.cancel()
        p.kill()


# ------------------------------------------------------------------ fixerctl's list

R = r"D:\FixerDesktop"
LAUNCHER = {"ProcessId": 10, "ParentProcessId": 1, "Name": "python.exe", "ExecutablePath": R + r"\venv\Scripts\python.exe",
            "CommandLine": rf"{R}\venv\Scripts\python.exe -u {R}\fixer_desktop.py"}
CHILD = {"ProcessId": 11, "ParentProcessId": 10, "Name": "python.exe", "ExecutablePath": None, "CommandLine": None}


def listing(*rows):
    return mock.patch.object(fx.subprocess, "run", lambda *a, **kw: types.SimpleNamespace(returncode=0, stdout=json.dumps(rows).encode()))


def case_rows() -> None:
    engine = {"ProcessId": 12, "ParentProcessId": 11, "Name": "x.exe", "ExecutablePath": r"C:\x\x.exe", "CommandLine": "x"}
    with listing(LAUNCHER, CHILD, engine):
        check(fx.install_owned(11, R) is True, "a server without path and command line is told by its launcher")
        check([d["pid"] for d in fx.find_leftovers(R)] == [10, 11], "and swept like any other")
        check(fx.find_trays(rows=fx.process_rows(R)) == [], "it is no tray")
        check(fx._family(fx.process_rows(R), R) == {10, 11, 12}, "what it started counts as Fixer's")
        check(fx.install_owned(11, r"C:\Other") is False, "not another install's")
    for what, parent in {"no parent in the list": {**LAUNCHER, "ProcessId": 99},
                         "another program's child": {**LAUNCHER, "CommandLine": r"python.exe C:\else\main.py"},
                         "a tray's child": {**LAUNCHER, "CommandLine": rf"{R}\venv\Scripts\python.exe {R}\tray.py"},
                         "another install's": {**LAUNCHER, "ExecutablePath": r"D:\FixerDesktop2\venv\Scripts\python.exe",
                                               "CommandLine": r"python.exe -u D:\FixerDesktop2\fixer_desktop.py"}}.items():
        with listing(parent, CHILD):
            check(fx.install_owned(11, R) is False, f"never touched: a nameless Python that is {what}")


# ------------------------------------------------------------------ fixerctl and the updater against a closed server

DRIVER = '''
import sys
sys.path.insert(0, sys.argv.pop(1))
import fixerctl as fx
fx.launch_detached = lambda exe, args, cwd, say=None: ("popen", fx._fu()._spawn(exe, args, cwd))   # (CIM passes no environment on)
sys.exit(fx.main(sys.argv[1:]))
'''


_server = ut.server                                                 # (install puts another in its place while other cases run)


def closed_server(version: int = 1, deaf: bool = False) -> str:
    """update_test's stand-in, closed by the server's own code. deaf: once a file "deaf" is there it answers nothing any more."""
    text = _server(version)
    for old, new in (("class H(", "CLOSED = False\n\n\n" + inspect.getsource(fd.close_process) + "\n\nCLOSED = close_process()\n\n\nclass H("),
                     ('"version": VERSION}', '"version": VERSION, "closed": CLOSED}'),
                     *([("    def do_GET(self):\n", "    def do_GET(self):\n        while os.path.exists(os.path.join(here, 'deaf')):\n            time.sleep(1)\n"),
                        ("    def do_POST(self):\n", "    def do_POST(self):\n        while os.path.exists(os.path.join(here, 'deaf')):\n            time.sleep(1)\n")]
                       if deaf else [])):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


_one = threading.Lock()


def install(name: str, text: str) -> ut.Sandbox:
    with _one, mock.patch.object(ut, "server", lambda *a: text):
        sb = ut.Sandbox(name)
    (sb.root / "venv" / "Scripts").mkdir(parents=True)               # fixerctl starts the tray with the install's own Python
    shutil.copyfile(Path(sys.prefix) / "pyvenv.cfg", sb.root / "venv" / "pyvenv.cfg")
    for exe in ("python.exe", "pythonw.exe"):
        shutil.copyfile(Path(sys.prefix) / "Scripts" / exe, sb.root / "venv" / "Scripts" / exe)
    return sb


def ctl(sb: ut.Sandbox, *command: str, folder: Path = HERE) -> str:
    rc, out = sb.run([sys.executable, "-c", DRIVER, str(folder), *command])
    check(rc == 0, f"{sb.name}: fixerctl {command[0]} succeeds (got {rc}): {out[-600:]}")
    return out


def up(sb: ut.Sandbox, version: int, before=None) -> int:
    st = sb.wait_state(version=version)
    check(st.get("version") == version and st.get("closed") is True and st.get("pid") != before, f"{sb.name}: version {version} runs, closed: {st}")
    check(not opens(st["pid"], READ), f"{sb.name}: its memory cannot be opened")
    return st["pid"]


def case_fixerctl() -> None:
    sb = install("closed", closed_server(1))
    ctl(sb, "start")
    pid = up(sb, 1)
    out = ctl(sb, "status")
    check(f"  pid {pid}  python" in out and '"closed": true' in out, f"status lists it: {out[-900:]}")
    out = ctl(sb, "stop")
    check("server: stopped by asking it" in out and "everything is stopped" in out and not fx.port_open(sb.port), f"stop asks it: {out}")
    ctl(sb, "start")
    pid = up(sb, 1, pid)
    ctl(sb, "restart")
    pid = up(sb, 1, pid)
    repo = ut.TMP / "repo" / "desktop"
    repo.mkdir(parents=True)
    for f in ("fixer_update.py", "fixerctl.py", "fixer_secure.py"):
        shutil.copyfile(HERE / f, repo / f)
    (repo / "fixer_desktop.py").write_bytes(closed_server(2).encode())
    out = ctl(sb, "deploy", folder=repo)
    check("copied fixer_desktop.py" in out and "saved as generation" in out, f"deploy: {out}")
    pid = up(sb, 2, pid)
    end = time.monotonic() + 30                                  # the deploy's own trial of it runs in the background
    while sb.gens()[sb.json("self/current.json")["gen"]].get("state") != "good" and time.monotonic() < end:
        time.sleep(0.5)
    res = sb.update({"fixer_desktop.py": closed_server(3)})
    check(res.get("result") == "installed", f"Fixer's own update: {res}")
    pid = up(sb, 3, pid)
    out = ctl(sb, "undo")
    up(sb, 2, pid)
    ctl(sb, "stop")
    check(not sb.server_pids(), "nothing is left")


def case_deaf() -> None:
    sb = install("deaf", closed_server(1, deaf=True))
    ctl(sb, "start")
    pid = up(sb, 1)
    (sb.root / "deaf").write_text("x")
    check(fx.install_owned(pid, sb.root) is True, "it is known as this install's without its answer")
    out = ctl(sb, "stop")
    check("server: stopped by force" in out and "another" not in out and "could not kill" not in out and not fx.pid_alive(pid) and not fx.port_open(sb.port),
          f"one that does not answer is ended by force: {out}")


# ------------------------------------------------------------------ the real server, with the setting and without

def boot(lock: str | None) -> None:
    home = ut.TMP / f"boot-{lock}"
    home.mkdir()
    port = ut.free_port()
    env = {x: v for x, v in os.environ.items() if x != "FIXER_PROCESS_LOCK"}
    env.update(FIXER_HOME=str(home), FIXER_PORT=str(port), FIXER_HOST="127.0.0.1", **({"FIXER_PROCESS_LOCK": lock} if lock else {}))
    p = subprocess.Popen([sys.executable, "-u", str(HERE / "fixer_desktop.py")], env=env, cwd=str(HERE), creationflags=NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def ask(path: str, data=None):
        rq = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers={"X-Fixer-Local": "1", **sec.local_headers(home)})
        with urllib.request.urlopen(rq, timeout=5) as r:
            return json.loads(r.read())
    try:
        st, end = None, time.monotonic() + 60
        while st is None and time.monotonic() < end and p.poll() is None:
            try:
                st = ask("/local/state")
            except Exception:                                    # noqa: BLE001
                time.sleep(0.3)
        check(st is not None and st.get("closed") is bool(lock), f"the real server, setting {lock}: {st}")
        if st:
            check(opens(st["pid"], READ) is not bool(lock), f"setting {lock}: its memory is {'closed' if lock else 'as before'}")
            # 12-27: Windows' search leaves the folder out, and what jobs had is gone once it has quit
            check(all((home / rel).stat().st_file_attributes & 0x2000 for rel in (".", "tmp", "run")), f"setting {lock}: not indexed")
            left = [home / "run" / "photo.jpg", home / "tmp" / "job-left.ps1"]
            for f in left:
                f.write_bytes(b"x")
            check(ask("/local/quit", b"") == {"quitting": True}, f"setting {lock}: it quits when asked")
            p.wait(25)
            check(not fx.pid_alive(st["pid"]) and not fx.port_open(port), f"setting {lock}: and is gone")
            check(not any(f.exists() for f in left) and (home / "run").is_dir() and (home / "tmp").is_dir(),
                  f"setting {lock}: run/ and tmp/ are empty after it: {[f.name for f in left if f.exists()]}")
    finally:
        p.kill()
        for rel in ("run", *sec.HIDDEN):
            sec.show_names(home / rel)


def run(case, *args) -> None:
    t = time.monotonic()
    try:
        case(*args)
    except Exception:                                            # noqa: BLE001
        check(False, f"{case.__name__}{args} broke off:\n{traceback.format_exc()[-1800:]}")
    print(f"  {case.__name__}{args or ''} {time.monotonic() - t:.0f} s", flush=True)


if __name__ == "__main__":
    run(case_rows)                                               # (alone: it swaps what fixerctl lists with)
    try:
        with ThreadPoolExecutor(5) as ex:
            for job in [ex.submit(run, *c) for c in ((case_process,), (case_fixerctl,), (case_deaf,), (boot, None), (boot, "1"))]:
                job.result()
    finally:
        ut.clean_up()
        if Path(os.environ["FIXER_HOME"]).name.startswith("fixer-closed-test-"):     # made above
            sec.remove_tree(os.environ["FIXER_HOME"])
    print(f"{ut.checks} checks, {ut.failed} failed")
    sys.exit(1 if ut.failed else 0)
