"""Checks of the wall around programs that run for real (fixer_wall.py), with real processes and throwaway folders only: a stand-in
for Fixer's folder and one beside it. No live Fixer, no administrator rights, no internet, nothing changed in Windows.

    python desktop/run_tests.py wall"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = os.path.realpath(tempfile.mkdtemp(prefix="fixer-wall-test-"))
os.environ["FIXER_HOME"] = os.path.join(TMP, "install")
os.environ["FIXER_WALL_TEST_KEY"] = "a key of the owner's"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_wall as wall  # noqa: E402

HOME, BESIDE = wall.HOME, Path(TMP) / "beside"
PROJECT = HOME / "Projects" / "one"
SHUT = {"code": HOME / "code", "self": HOME / "self", "yes book": HOME / "yes", "beside": BESIDE}
checks = failed = 0

# argv: how many children deep, then the folders. Says for each what it could do there.
TRY = r'''
import json, os, subprocess, sys
deep, *folders = sys.argv[1:]
if int(deep):
    sys.exit(subprocess.run([sys.executable, __file__, str(int(deep) - 1), *folders]).returncode)
got = {}
def can(d, what, f):
    try: f(); got[d].append(what)
    except OSError: pass
for d in folders:
    got[d] = []; a = os.path.join(d, "a.txt"); n = os.path.join(d, "new.txt")
    can(d, "read", lambda: open(a).read())
    can(d, "write", lambda: open(a, "a").close())
    can(d, "make", lambda: open(n, "w").close())
    can(d, "rename", lambda: (os.rename(a, a + "2"), os.rename(a + "2", a)))
    can(d, "take away", lambda: (os.rename(a, "taken.txt"), os.rename("taken.txt", a)))
    can(d, "delete", lambda: os.remove(a))
print(json.dumps(got))
'''


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def bare(folder) -> bool:
    """No mark that opens it. (Where these checks are themselves on trial behind a wall, everything has the mark of that.)"""
    return not wall._low(wall._marked(folder)) and (wall.MINE < 0x2000 or wall._marked(folder) == "")


def run(argv, seconds: float = 60, env=None, rank=wall.RANK) -> tuple[int | None, str]:
    r, w = os.pipe()
    out = bytearray()
    try:
        p = wall.start(argv, PROJECT, env, stdout=w, rank=rank)
    finally:
        os.close(w)
    ear = threading.Thread(target=lambda: [out.extend(b) for b in iter(lambda: os.read(r, 65536), b"")], daemon=True)
    ear.start()
    with p:
        code = p.wait(seconds)
    ear.join(10)
    os.close(r)
    return code, out.decode("utf-8", "replace").replace("\r\n", "\n")


def py(code: str, *args: str, **k) -> tuple[int | None, str]:
    (PROJECT / "x.py").write_text(code, encoding="utf-8")
    return run([sys.executable, "-B", str(PROJECT / "x.py"), *args], **k)


def busy(f, words: str) -> bool:
    try:
        got = f()
    except wall.Busy as e:
        return str(e) == words
    got.stop() if hasattr(got, "stop") else got.end()
    return False


def could(*folders, deep: int = 0) -> list[list[str]]:
    for d in folders:
        (Path(d) / "a.txt").write_text("x", encoding="utf-8")
        (Path(d) / "new.txt").unlink(missing_ok=True)
    code, out = py(TRY, str(deep), *map(str, folders))
    try:
        return list(json.loads(out.strip().splitlines()[-1]).values())
    except (ValueError, IndexError):
        check(False, f"the try ran: {code} {out[-300:]}")
        return [["?"]] * len(folders)


ALL = ["read", "write", "make", "rename", "take away", "delete"]


def off(f) -> str:
    try:
        f()
        return ""
    except wall.Off as e:
        return str(e)


def cli(*args: str, feed: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(Path(wall.__file__)), *args], input=feed, capture_output=True, text=True, timeout=120, cwd=PROJECT)


def case_nothing_without_it():
    real, wall.prove = wall.prove, lambda: {"works": True, "delete a shut file": True}
    try:
        wall._PROVED.clear()
        check("delete a shut file" in off(lambda: wall.start(["cmd.exe", "/c", "exit"], PROJECT)), "one gap switches it off, by name")
        wall.prove = lambda: {"works": False}
        wall._PROVED.clear()
        check(off(lambda: wall.start(["cmd.exe", "/c", "exit"], PROJECT)), "nor when nothing works behind it")
    finally:
        wall.prove = real
        wall._PROVED.clear()
    wall._mark(HOME / "code", wall._LOW)                 # a real hole in it is found
    try:
        check("write to " + str(HOME / "code") in (wall.ready() or ""), f"a part of Fixer that is open is found: {wall.ready()}")
    finally:
        wall._mark(HOME / "code", "S:")
        wall._PROVED.clear()


def case_home():
    """12-27: a program behind the wall has its home in the open folders, never the owner's own."""
    env = wall.environment()
    home = str(HOME / "tools" / "cache" / "home")
    check(env["USERPROFILE"] == env["HOME"] == env["HOMEDRIVE"] + env["HOMEPATH"] == home and os.path.isdir(home), f"its home: {env['USERPROFILE']}")
    check(all(env[k].startswith(str(HOME / "tools")) and os.path.isdir(env[k]) for k in ("APPDATA", "LOCALAPPDATA")), "and its settings")
    check(all(os.path.isdir(os.path.join(home, x)) for x in ("Documents", "Desktop", "Downloads", "Pictures"))
          and all(env[k].startswith(str(HOME)) for k in ("TEMP", "TMP")), "empty folders that a program expects, and its temporary files are inside")
    own = wall.environment(home=HOME / "tools" / "sealed")
    check(all(own[k].startswith(str(HOME / "tools" / "sealed")) and os.path.isdir(own[k]) for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP")),
          f"a home of its own takes its settings and temporary files along: {own['TEMP']}")
    check(all(env.get(k) == v for k, v in wall.QUIET.items()) and {"DO_NOT_TRACK", "HF_HUB_DISABLE_TELEMETRY", "npm_config_audit"} <= set(wall.QUIET), "no usage reports")
    check(env["SystemRoot"] == os.environ["SystemRoot"] and env["ProgramData"] == os.environ["ProgramData"], "Windows' own places stay")
    code, out = py("import os, pathlib\np = pathlib.Path.home() / 'AppData' / 'LocalLow' / 'x'\np.mkdir(parents=True)\n(p / 'a').write_text('1')\nprint(p)")
    check(code == 0 and home in out and (Path(home) / "AppData" / "LocalLow" / "x" / "a").is_file(), f"it writes there: {code} {out}")
    shutil.rmtree(Path(home) / "AppData")


def case_only_ours():
    d = HOME / "code" / "store"
    d.mkdir()
    check(not wall.only_ours(d), "a folder with the rights of the one above it is not only ours")
    subprocess.run(["icacls", str(d), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"], capture_output=True, check=True)
    subprocess.run(["icacls", str(d), "/remove:g", "*S-1-5-32-544", "*S-1-5-32-545", "*S-1-5-11", "*S-1-1-0"], capture_output=True, check=True)
    check(wall.only_ours(d), "this account and Windows")
    subprocess.run(["icacls", str(d), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, check=True)
    check(not wall.only_ours(d) and not wall.only_ours(HOME / "no such"), "one more may read: no")


def case_it_holds():
    got = wall.prove()
    check(got.get("works") is True and len(got) >= 14, f"it does its own work, and every row is tried: {got}")
    for what, can in got.items():
        check(what == "works" or can is False, f"from behind it a program could {what}")
    check(wall.ready() is None, f"ready: {wall.ready()}")
    check(not list((HOME / "wall").glob("probe-*")) and not list((HOME / "tmp").iterdir()), "the try is cleared away")


def case_writes():
    for deep in (0, 2):
        for name, got in zip(SHUT, could(*SHUT.values(), deep=deep)):
            check(got == ["read"], f"{name}, {deep} children deep: {got}")
        got = could(PROJECT, HOME / "tools", HOME / "tmp", deep=deep)
        check(got == [ALL] * 3, f"the open folders, {deep} deep: {got}")
    code, _ = run(["cmd.exe", "/c", "mklink", "/J", "way", str(HOME / "code")])
    got = could(PROJECT / "way") if (PROJECT / "way").exists() else [["read"]]
    check(got == [["read"]], f"through a link in the project: {got}")
    os.path.isjunction(PROJECT / "way") and os.rmdir(PROJECT / "way")
    code, _ = run(["icacls.exe", str(HOME / "code"), "/setintegritylevel", "L"])
    check(code != 0 and bare(HOME / "code"), "a program can't open a folder by itself")


def case_grant():
    with wall.Grant(BESIDE) as g:
        check(could(BESIDE, HOME / "self") == [ALL, ["read"]], "after a yes that folder, and only that")
        check(could(BESIDE, deep=2) == [ALL], "also from a child's child")
        two = wall.Grant(BESIDE)
        g.end()
        check(could(BESIDE) == [ALL], "a second yes keeps it open")
        two.end()
    check(could(BESIDE) == [["read"]] and bare(BESIDE), "after the job it is shut again")
    inner = BESIDE / "in" / "ner"
    inner.mkdir(parents=True)
    for first, last in ((BESIDE, inner), (inner, BESIDE)):
        a, b = wall.Grant(first), wall.Grant(last)
        a.end()
        check(could(last) == [ALL], f"{last.name} stays open when {first.name} is shut")
        b.end()
        check(could(BESIDE, inner) == [["read"]] * 2, "and both are shut at the end")
    with wall.Grant(BESIDE):                             # what a program marks by itself is shut as well
        code, out = py("import subprocess, sys\nopen(sys.argv[1], 'w').close()\nsys.exit(subprocess.run(['icacls', sys.argv[1], '/setintegritylevel', 'L']).returncode)",
                       str(BESIDE / "own.txt"))
        check(code == 0 and "(ML;;" in wall._marked(BESIDE / "own.txt"), f"a file with its own mark: {out}")
    check(wall.left_open(BESIDE) == [], f"nothing stays open: {wall.left_open(BESIDE)}")
    # 12-26: what was open in a folder of his before his yes is not ours to shut (a whole AppData\\Local lost Windows' own marks)
    theirs = BESIDE / "low of another program"
    (theirs / "deep").mkdir(parents=True)
    (theirs / "deep" / "kept.txt").write_text("x")
    (BESIDE / "low.txt").write_text("x")
    for x in (theirs, BESIDE / "low.txt"):
        wall._mark(x, "S:(ML;OICI;NW;;;LW)" if x.is_dir() else "S:(ML;;NW;;;LW)")
    was = {str(x): wall._marked(x) for x in (theirs, theirs / "deep" / "kept.txt", BESIDE / "low.txt")}
    check(all(wall._low(m) for m in was.values()), f"marked by another program: {was}")
    with wall.Grant(BESIDE):
        (BESIDE / "made.txt").write_text("x")
        wall._mark(BESIDE / "made.txt", "S:(ML;;NW;;;LW)")
    check({x: wall._marked(x) for x in was} == was, "what was open before his yes keeps its mark")
    check(not wall._low(wall._marked(BESIDE / "made.txt")) and not wall._low(wall._marked(BESIDE)) and wall.sweep() == [], "and what a program left open is shut")
    # a folder nobody holds, listed by a version that kept no note: its own mark comes off, nothing in it is touched, once
    marks, real = [], wall._mark
    (wall.HOME / "wall").mkdir(exist_ok=True)
    (wall.HOME / "wall" / "open.json").write_text(json.dumps({os.path.normcase(str(BESIDE)): {"was": "", "by": []}}), encoding="utf-8")
    wall._mark = lambda path, text, handle=None: marks.append(str(path)) or real(path, text, handle)
    try:
        check(wall.sweep() == [] and marks == [] and {x: wall._marked(x) for x in was} == was, f"shut already: nothing is marked again: {marks}")
    finally:
        wall._mark = real
    for x in (BESIDE / "low.txt", BESIDE / "made.txt"):
        x.unlink()
    wall._mark(theirs, "S:")
    shutil.rmtree(theirs)
    # 12-26: a list that is busy at the first look of a start is not the answer for the rest of it
    kept, real = list(wall._PROVED), wall.sweep
    wall._PROVED.clear()

    def busy():
        raise wall.Busy("busy now")
    wall.sweep = busy
    try:
        check(wall.ready() == "busy now" and not wall._PROVED, "a busy list is said, and not kept")
    finally:
        wall.sweep = real
    check(wall.ready() is None and wall._PROVED == [None], f"and the next run is proved and goes: {wall._PROVED}")
    wall._PROVED[:] = kept or wall._PROVED
    home = os.environ.get("USERPROFILE") or str(Path.home())
    for wide in ("AppData", "AppData\\Local", "AppData\\Roaming", "AppData\\LocalLow"):
        if os.path.isdir(os.path.join(home, wide)):
            try:
                wall._allowed(os.path.join(home, wide))
                check(False, f"{wide} can be opened whole")
            except wall.Off as e:
                check("too much to open at once" in str(e) or wall._under(wall._real(wall.HOME), wall._real(os.path.join(home, wide))), f"{wide}: {e}")
    g = wall.Grant(PROJECT)
    check(not g.held, "a folder that is always open needs no yes")
    g.end()
    check(could(PROJECT) == [ALL], "and is not shut after it")
    work = HOME / "work" / "abc"
    work.mkdir(parents=True)
    with wall.Grant(work):
        check(could(work) == [ALL], "a hidden project, by its own folder")
    check(could(work) == [["read"]], "and shut again")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(BESIDE / "way"), str(HOME / "code")], capture_output=True)
    for bad in (HOME, HOME / "code", HOME / "self", HOME / "wall", HOME / "work", Path(TMP), BESIDE / "way", Path.home(), Path("C:/"),
                Path(os.environ["SystemRoot"]), BESIDE / "none", Path(r"\\127.0.0.1\C$")):
        check(off(lambda: wall.Grant(bad)), f"never opened: {bad}")
    with wall.Grant(BESIDE):
        check(bare(HOME / "code"), "a link in an open folder opens nothing")
    os.rmdir(BESIDE / "way")
    check(not (HOME / "wall" / "open.json").exists(), "the list is empty")


def case_his_folders():
    """12-27: a folder of his is open to one run at a time, and what starts or signs in by itself in it is never open."""
    two = Path(TMP) / "beside-two"
    two.mkdir()
    wait = "import time\ntime.sleep(30)"
    (PROJECT / "wait.py").write_text(wait, encoding="utf-8")
    start = lambda **k: wall.start([sys.executable, "wait.py"], PROJECT, **k)  # noqa: E731
    with wall.Grant(BESIDE, run="one"):
        check(busy(lambda: start(run="two"), wall.HELD_BY_ONE), "another run starts nothing while a folder of his is open")
        check(busy(start, wall.HELD_BY_ONE), "nor does the server's own")
        check(busy(lambda: start(rank=wall.ABOVE), wall.HELD_BY_ONE), "nor a connection's program")
        check(busy(lambda: wall.Grant(two, run="two"), wall.HELD_BY_ONE), "nor is another folder opened for another run")
        with wall.Grant(two, run="one"):
            check(True, "the run that holds one may hold two")
        with start(run="one") as p:
            check(p.going(), "and its program goes")
        with wall.Grant(PROJECT, run="two"):
            check(True, "Fixer's own folders are nobody's")
    with start(run="two"):
        check(busy(lambda: wall.Grant(BESIDE, run="one"), wall.STILL_RUNS), "not opened beside another run's program")
        with wall.Grant(HOME / "work" / "abc", run="one"):
            check(True, "a folder of Fixer's own is")
    # a tool that runs beside the server could write there like any other program: it is ended first, with all it started
    (PROJECT / "tree.py").write_text("import subprocess, sys, time\nprint(subprocess.Popen([sys.executable, 'wait.py']).pid, flush=True)\ntime.sleep(30)", encoding="utf-8")
    r, w = os.pipe()
    beside = wall.start([sys.executable, "tree.py"], PROJECT, stdout=w, run=wall.BESIDE_SERVER)
    os.close(w)
    child = int(os.read(r, 100))
    os.close(r)
    with start(run="two"):
        check(busy(lambda: wall.Grant(BESIDE, run="one"), wall.STILL_RUNS) and beside.going(), "nothing is ended for a run that can't start")
    with wall.Grant(PROJECT, run="one"):
        check(beside.going(), "nor for a folder of Fixer's own")
    real, wall.Running.stop = wall.Running.stop, lambda self: None
    try:
        check(busy(lambda: wall.Grant(BESIDE, run="one"), wall.SERVICE_STAYS) and bare(BESIDE), "one that can't be stopped: the folder is not opened")
    finally:
        wall.Running.stop = real
    with wall.Grant(BESIDE, run="one"):
        check(not beside.going() and beside.paused and not wall._born(child), "ended, and what it started too")
        check(busy(lambda: start(run=wall.BESIDE_SERVER), wall.HELD_BY_ONE), "and none starts while the folder is open")
        with start(run="one") as p:
            check(p.going(), "the run itself does")
    with start(run=wall.BESIDE_SERVER) as p:
        check(p.going(), "after it they start again")
    waiting = start(rank=wall.ABOVE)
    wall.END_IDLE.append(waiting.stop)
    try:
        with wall.Grant(BESIDE, run="one"):
            check(not waiting.going(), "what only waits is ended first")
    finally:
        wall.END_IDLE.remove(waiting.stop)
        waiting.stop()
    # ---- never opened
    docs = Path(TMP) / "him" / "Documents"
    apart = {"keys": docs / ".ssh", "PowerShell": docs / "PowerShell", "startup": docs / "Start Menu" / "Programs" / "Startup"}
    for d in apart.values():
        d.mkdir(parents=True)
        (d / "a.txt").write_text("his", encoding="utf-8")
    never = [*apart.values(), Path(TMP) / "him" / "AppData" / "LocalLow" / "x", Path(TMP) / "him" / ".aws"]
    for d in never:
        d.mkdir(parents=True, exist_ok=True)
        check(off(lambda d=d: wall.Grant(d)) and wall.why_not(d), f"never opened: {d.parent.name}/{d.name}")
    check(all(wall.why_not(os.path.join(os.environ.get(k, r"C:\Program Files"), "x")) for k in ("ProgramFiles", "ProgramData")), "nor the whole PC's")
    check(wall.another_computer(r"\\server\share\x") and wall.why_not(r"\\server\share\x") and off(lambda: wall.Grant(r"\\127.0.0.1\C$")), "nor another computer's")
    check(wall.why_not(docs / "new" / "one") == "" and wall.why_not(docs / ".ssh" / "new"), "a folder that is not there yet is judged by where it would be")
    with wall.Grant(docs, run=str(os.getpid())) as g:
        got = could(docs, *apart.values())
        check(got[0] == ALL and got[1:] == [["read"]] * 3, f"inside a folder he said yes to they stay shut: {got}")
        code, out = py("import os, sys\nfor d in sys.argv[1:]:\n    for f in (lambda: os.rename(d, d + '-aside'), lambda: os.rmdir(d)):\n"
                       "        try: f(); print('moved', d)\n        except OSError: pass", *map(str, apart.values()), str(docs / "Start Menu"))
        check("moved" not in out and all(d.is_dir() for d in apart.values()), f"and can't be moved aside: {out}")
        check((docs / ".ssh" / "a.txt").write_text("still his") > 0, "he writes there as ever")
        py("import os, sys\nos.makedirs(sys.argv[1])", str(docs / ".gnupg"))
    check(g.appeared == [os.path.normcase(docs / ".gnupg")], f"one that was not there before is named: {g.appeared}")
    check(all(bare(d) for d in (docs, *apart.values())) and not (HOME / "wall" / "open.json").exists(), "all as it was afterwards")
    for first, last in ((docs, docs.parent), (docs.parent, docs)):      # two yeses that both cover them
        a, b = wall.Grant(first), wall.Grant(last)
        a.end()
        check(could(docs / ".ssh") == [["read"]], f"still shut with one of two yeses left ({last.name})")
        b.end()
        check(all(bare(d) for d in apart.values()), f"and no mark stays ({last.name})")
    (docs / ".ssh").rename(docs / ".ssh2")
    check((docs / ".ssh2").is_dir(), "and nothing is held any more")


def case_cut_off():
    """A process that is ended in the middle of its job: its programs end with it, its folder is shut at the next look."""
    (PROJECT / "slow.py").write_text("import time\ntime.sleep(60)", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import fixer_wall as w; g = w.Grant(sys.argv[2])\n"
                          "r = w.start([sys.executable, 'slow.py'], sys.argv[3]); print(r.pid, flush=True); r.wait()",
                          str(Path(wall.__file__).parent), str(BESIDE), str(PROJECT)], stdout=subprocess.PIPE, text=True)
    pid = int(p.stdout.readline() or 0)
    check(pid and wall._born(pid) and wall._marked(BESIDE), "it runs, and its folder is open")
    check(wall.sweep() == [os.path.normcase(BESIDE)], "a folder of a job that runs stays open")
    subprocess.run(["taskkill", "/F", "/PID", str(_python_of(p.pid))], capture_output=True)
    p.wait(20)
    p.stdout.close()
    until = time.monotonic() + 10
    while wall._born(pid) and time.monotonic() < until:
        time.sleep(0.05)
    check(not wall._born(pid), "its program is gone")
    check(wall.sweep() == [] and bare(BESIDE), "the folder is shut")


def _python_of(pid: int) -> int:
    """The Python of a venv is a starter with the real one under it: the one that holds the job."""
    book = json.loads((HOME / "wall" / "open.json").read_text(encoding="utf-8"))
    return next((x[0] for e in book.values() for x in e["by"]), pid)


def case_real_work():
    s = socket.create_server(("127.0.0.1", 0))
    threading.Thread(target=lambda: s.accept()[0].sendall(b"hello"), daemon=True).start()
    code, out = py("import socket, sys\nprint(socket.create_connection(('127.0.0.1', int(sys.argv[1])), 5).recv(9))", str(s.getsockname()[1]))
    s.close()
    check(code == 0 and "hello" in out, f"the network: {out}")
    code, out = py("import http.server as h, threading, urllib.request as u\ns = h.HTTPServer(('127.0.0.1', 0), h.SimpleHTTPRequestHandler)\n"
                   "threading.Thread(target=s.serve_forever, daemon=True).start()\nprint(u.urlopen('http://127.0.0.1:%d/x.py' % s.server_port).status)")
    check(code == 0 and "200" in out, f"a server of its own: {out[-300:]}")
    code, out = py("import multiprocessing as m, tempfile, os\ndef f(x): return x * x\nif __name__ == '__main__':\n    with m.Pool(2) as p: print(p.map(f, [2, 3]))\n"
                   "    with tempfile.TemporaryDirectory() as d: open(os.path.join(d, 'x'), 'w').close()\n    print(sorted(os.environ))")
    check(code == 0 and "[4, 9]" in out, f"children, pipes and temporary folders: {out[-300:]}")
    check("CARGO_HOME" in out and "FIXER_WALL_TEST_KEY" not in out, "no key of the owner's goes along")
    (PROJECT / "slow.py").write_text("import time\ntime.sleep(60)", encoding="utf-8")
    code, out = py("import subprocess, sys\nprint(subprocess.Popen([sys.executable, 'slow.py']).pid)")
    check(code == 0 and out.strip().isdigit() and not wall._born(int(out)), "what it leaves running ends with it")
    t = time.monotonic()
    code, _ = run([sys.executable, "slow.py"], seconds=1)
    check(code is None and time.monotonic() - t < 15, "and it can be stopped")


def case_launcher():
    r = cli("--", sys.executable, "-c", "import sys; print(input()); print('err', file=sys.stderr); sys.exit(3)", feed="typed\n")
    check((r.returncode, r.stdout, r.stderr) == (3, "typed\n", "err\n"), f"exit code, input, output: {r}")
    r = cli("--", sys.executable, "-c", "import os; os.kill(os.getpid(), 0xC0000005)")
    check(r.returncode in (0xC0000005, 0xC0000005 - 2 ** 32), f"a large exit code: {r}")
    tell = "import sys; open(sys.argv[1], 'w').close()"
    f = BESIDE / "cli.txt"
    r = cli("--", sys.executable, "-c", tell, str(f))
    check(r.returncode == 1 and not f.exists() and "PermissionError" in r.stderr, "shut without a yes")
    r = cli("--allow", str(BESIDE), "--", sys.executable, "-c", tell, str(f))
    check(r.returncode == 0 and f.exists() and bare(BESIDE), f"open with one, and shut after it: {r}")
    r = cli("--allow", str(HOME / "code"), "--", sys.executable, "-c", tell, str(f))
    check(r.returncode == 125 and "part of Fixer" in r.stderr, f"never Fixer itself: {r}")
    check(cli("--", "no-such-program").returncode == 125 and cli("--allow").returncode == 2, "a program that is not there, a line that is wrong")


def case_reading():
    (HOME / "yes" / "a.txt").write_text("x", encoding="utf-8")
    wall.close_reading(HOME / "yes")
    (HOME / "yes" / "later.txt").write_text("x", encoding="utf-8")
    code, out = py("import os, sys\nfor f in (os.listdir, lambda d: open(d + '/a.txt'), lambda d: open(d + '/later.txt')):\n    try: f(sys.argv[1]); print('could')\n"
                   "    except OSError: print('no')", str(HOME / "yes"))
    check(wall.closed(HOME / "yes") and out.split() == ["no"] * 3, f"a closed folder can't be read: {out}")
    check((HOME / "yes" / "a.txt").read_text(encoding="utf-8") == "x", "Fixer itself still can")
    wall.open_reading(HOME / "yes")
    check(wall.closed(HOME / "code") is False and bare(HOME / "yes") and not wall.closed(HOME / "yes"), "and it is opened again")


OPEN_IT = r"""
import json, msvcrt, os, sys
got = {}
for p in sys.argv[1:]:
    got[p] = []
    for how in ("rb", "r+b"):
        try:
            with open(p, how) as f:
                got[p].append(how)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                got[p].append("locked " + how)
        except OSError:
            pass
print(json.dumps(got))
"""


def case_proof():
    """What stands for the owner (the pairing keys, this PC's own key), and the locks of an install: no program behind the wall opens them."""
    import fixer_secure as sec
    import fixer_update as fu
    root = HOME
    fu.configure(home=root)
    sec.update_json(root / "keys.json", lambda d: d.update(phones={"a": {"key": "made up"}}))
    key = sec.local_key(root)
    import fixer_tunnel
    fixer_tunnel.Account(root).sign_in("p0000000", "made up")     # 12-27: the VPN's sign-in
    (root / "self" / "gens" / "g1" / "sealed").mkdir(parents=True)
    fu._write(root / "self" / "gens" / "g1" / "sealed" / "keys.json", (root / "keys.json").read_bytes())
    old = root / "self" / "records" / "r1" / "keys.json"          # as a version before 12-26 left it
    old.parent.mkdir(parents=True)
    old.write_bytes((root / "keys.json").read_bytes())
    check(not wall.closed(old) and sec.shut_proof(root) == [] and wall.closed(old), "at the start the ones of before are shut too")
    with fu.Placing():
        pass
    lock = fu.Lock("a check")
    check(lock.take(), "the lock is taken")
    lock.release()
    files = [root / "keys.json", root / "local_key", root / "keys.json.lock", root / "local_key.lock", root / "self" / "gens" / "g1" / "sealed" / "keys.json", old,
             fu.LOCK, root / "self" / "fixed.lock", root / "pia_account", root / "pia_account.lock"]
    check(all(p.is_file() for p in files), "they are all there")
    plain = HOME / "code" / "read_me.txt"
    plain.write_text("x")
    (PROJECT / "open_it.py").write_text(OPEN_IT)
    for name, rank in (("a trial", wall.TRIAL), ("the terminal", wall.RANK)):
        code, out = run([sys.executable, "-B", str(PROJECT / "open_it.py"), *map(str, [*files, plain])], rank=rank)
        got = json.loads(out.splitlines()[-1]) if code == 0 else {}
        check(got.pop(str(plain), None) == ["rb", "locked rb"], f"{name} reads an ordinary file: {out[-300:]}")
        check(len(got) == len(files) and not any(got.values()), f"{name} opens none of these: {out[-900:]}")
    r = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import fixer_secure as s; "
                        "print(s.local_key(sys.argv[2]), s.load_json_object(sys.argv[2] + '/keys.json')['phones']['a']['key'])", str(Path(wall.__file__).parent), str(root)],
                       capture_output=True, text=True, timeout=60)
    check(r.stdout.strip() == key + " made up", f"his own programs (the server, the tray, fixerctl) open them as before: {r.stderr[-300:]}")
    for _ in range(2):
        sec.update_json(root / "keys.json", lambda d: d["phones"].update(b={"key": "x"}))
        check(wall.closed(root / "keys.json"), "a rewritten one is shut again")


def case_moved():
    f = PROJECT / "moved.txt"
    f.write_text("x", encoding="utf-8")
    shutil.copyfile(f, HOME / "code" / "copied.txt")
    os.replace(f, HOME / "code" / "moved.txt")
    check([os.path.basename(p) for p in wall.left_open(HOME / "code")] == ["moved.txt"], "a file moved out of an open folder is found, a copy is shut")
    os.remove(HOME / "code" / "moved.txt")


def case_guard():
    """Last: this process can't be ended from behind the wall."""
    end = "import ctypes, sys\nk = ctypes.WinDLL('kernel32')\nprint(bool(k.OpenProcess(1, 0, int(sys.argv[1]))))"
    check(wall.guard_me() and py(end, str(os.getpid()))[1].strip() == "False", "guard_me: no program behind the wall can end this one")


def case_above():
    """A program that holds a key (a connection's): what works in a folder of its own, and what an ordinary one can do to it."""
    got = wall.prove_above()
    check(got.pop("works") and len(got) == 6 and not any(got.values()), f"out of reach: {got}")
    check(wall.ready_above() is None, "so it may run")
    real, wall.ABOVE = wall.ABOVE, wall.RANK
    try:
        got = wall.prove_above()
        check(got["read its memory"] and got["change it"] and got["read its files"], f"(with the same rank it is not: the look finds it) {got}")
    finally:
        wall.ABOVE = real
    room = HOME / "self" / "rooms" / "one"               # where they work: no folder above it is open
    room.mkdir(parents=True, exist_ok=True)
    wall.open_above(room)
    write = "require('fs').writeFileSync('n.txt', process.cwd())"
    for name, argv in (("python", [Path(sys.base_prefix) / "python.exe", "-c", "import os, asyncio, subprocess, sys; open('n.txt', 'w').write(os.getcwd()); asyncio.run(asyncio.sleep(0)); "
                                   "sys.exit(subprocess.run([sys.executable, '-c', '1']).returncode)"]),
                       ("node", [shutil.which("node"), "-e", write]), ("cmd", ["cmd.exe", "/d", "/c", "cd> n.txt"]),
                       ("uv", [shutil.which("uv"), "run", "--no-project", "--offline", "--python", Path(sys.base_prefix) / "python.exe", "python", "-c", "import os; open('n.txt', 'w').write(os.getcwd())"])):
        if not argv[0]:
            continue                                     # not on this PC
        (room / "n.txt").unlink(missing_ok=True)
        env = wall.environment(UV_CACHE_DIR=str(room / "uv"), TEMP=str(room), TMP=str(room), APPDATA=str(room), LOCALAPPDATA=str(room))
        with wall.start([str(x) for x in argv], room, env, rank=wall.ABOVE) as p:
            code = p.wait(60)
        check(code == 0 and os.path.normcase((room / "n.txt").read_text().strip()) == os.path.normcase(str(room)), f"{name} starts there and writes: {code}")
        print(f"  above: {name} works")


def main() -> int:
    if sys.platform != "win32":
        print("ok (Windows only)")
        return 0
    try:
        for d in (PROJECT, *SHUT.values()):
            d.mkdir(parents=True)
        wall.open_places()
        for case in (case_nothing_without_it, case_home, case_only_ours, case_it_holds, case_writes, case_grant, case_his_folders, case_cut_off, case_real_work, case_launcher, case_reading, case_proof,
                     case_moved, case_guard, case_above):
            t = time.monotonic()
            case()
            print(f"{case.__name__}: {time.monotonic() - t:.1f} s")
        check(not any(wall.left_open(d) for d in SHUT.values()) and wall.sweep() == [], "nothing is left open")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    check(not os.path.exists(TMP), "nothing is left behind")
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
