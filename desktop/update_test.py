"""Drills of the self-update (fixer_update.py) on throwaway installs with real processes (12-23): a stub tray and a
stub server, their own folder, port and mutex each. An "update" is a new version of the stub server's source. Every drill
ends with the install equal to exactly one generation, never a mix. The live Fixer (port 8765) is only looked at.

    python desktop/run_tests.py update            (or this file alone, with the install's venv)
    python desktop/update_test.py 4 8             only the drills whose number is named
"""
from __future__ import annotations

import ast
import hashlib
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fixer_secure as sec  # noqa: E402
import fixer_update as fu  # noqa: E402  (only its pure file rules are used here)
import fixerctl as fx  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="fixer-update-test-")).resolve()
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
LIVE_PORT, LIVE_MUTEX = 8765, r"Global\FixerDesktopTray"
AT_ONCE = 6

checks = failed = 0
_say = threading.Lock()
_numbers = itertools.count(1)
_ports: set = set()


def check(ok, what: str) -> None:
    global checks, failed
    with _say:
        checks += 1
        if not ok:
            failed += 1
            print("FAIL:", what, flush=True)


# ------------------------------------------------------------------ the stand-ins

TRAY = '''# the drills' tray: what fixerctl looks for (the mutex, the command line, a server in a kill-on-close job)
import os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import fixerctl
held = fixerctl.acquire_single(os.environ["FIXER_TRAY_MUTEX"])
if not held:
    sys.exit(0)
job = fixerctl.Job()
if "--no-autostart" not in sys.argv:
    child = subprocess.Popen([sys.executable, "-u", os.path.join(here, "fixer_desktop.py")], cwd=here,
                             creationflags=0x08000000)
    job.add(child)
end = time.monotonic() + 300                     # nothing here outlives a suite that was cut off
while time.monotonic() < end and os.path.isfile(__file__):
    time.sleep(1)
'''

SERVER = '''# the drills' server
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

VERSION = @VERSION@
MODE = "@MODE@"
here = os.path.dirname(os.path.abspath(__file__))


def handle():
    return "the door"


if "--selfcheck" in sys.argv:
    sys.exit(0)
timer = threading.Timer(300, os._exit, (0,))
timer.daemon = True
timer.start()
if MODE == "crash":
    print("Traceback: this version falls over at start", file=sys.stderr)
    sys.exit(1)
if MODE == "hang":
    time.sleep(300)
    sys.exit(0)
if MODE == "corrupt":
    with open(os.path.join(here, "keys.json"), "wb") as f:
        f.write(b"only the new version can read this")
try:
    with open(os.path.join(here, "self", "current.json"), encoding="utf-8") as f:
        GEN = json.load(f).get("gen")
except OSError:
    GEN = None
START = time.monotonic()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def say(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/local/state":
            return self.say({}, 404)
        busy = MODE == "busy" and time.monotonic() - START < 200
        self.say({"pid": os.getpid(), "busy": busy, "waiting": 0, "gen": GEN, "version": VERSION})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/local/quit" and self.headers.get("X-Fixer-Local") == "1":
            self.say({"ok": True})
            self.wfile.flush()
            threading.Timer(0.2, os._exit, (0,)).start()
        elif self.path == "/local/health" and MODE != "nohealth":
            bad = MODE in ("sick", "corrupt")
            self.say({"ok": not bad, "why": "sick on purpose" if bad else ""})
        else:
            self.say({}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):                        # without the name lookup HTTPServer does, which can take seconds
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


Server(("127.0.0.1", int(os.environ["FIXER_PORT"])), H).serve_forever()
'''

BRAIN = '''# stand-in for the chat agent: owner-only parts beside a part Fixer may change
MY_WORD = "only the owner says so"


def _blocked(text):
    return "no" in text


def greeting():
    return "hello"
'''


def server(version: int = 1, mode: str = "good") -> str:
    return SERVER.replace("@VERSION@", str(version)).replace("@MODE@", mode)


def free_port() -> int:
    with _say:
        while True:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            if port != LIVE_PORT and port not in _ports:
                _ports.add(port)
                return port


class Sandbox:
    """One throwaway install, frozen kernel and owner generation included."""

    def __init__(self, name: str, mode: str = "good", suites: dict | None = None, ordinary: str = "", **knobs):
        self.name, self.n = name, next(_numbers)
        self.root = TMP / f"{self.n:02d}-{name}"
        self.port = free_port()
        self.mutex = rf"Local\FixerUpdateTest{os.getpid()}_{self.n}"
        self.root.mkdir(parents=True)
        for f in ("fixer_update.py", "fixerctl.py", "fixer_secure.py", "fixer_wall.py", "fixer_drill.py"):       # (nothing a change brings runs without the wall)
            shutil.copyfile(HERE / f, self.root / f)
        if ordinary:                                     # a drill about what this file does when it is broken, not about the question for it
            text = (self.root / "fixer_update.py").read_bytes().decode("utf-8")
            (self.root / "fixer_update.py").write_bytes(text.replace(f'"{ordinary}", ', "", 1).encode("utf-8"))
        for rel, text in {"tray.py": TRAY, "fixer_desktop.py": server(1, mode), "brain_agent.py": BRAIN,
                          "keys.json": '{"key": "dummy"}\n', **{"checks/" + k: v for k, v in (suites or {}).items()}}.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text.encode("utf-8"))
        times = {"BOOT_S": 10, "TRAY_S": 10, "SETTLE_S": 0, "IDLE_S": 8, "CALM_S": 0.3, "HEALTH_S": 6, "DEEP_S": 6, "LAUNCH_WAIT_S": 5,
                 "SELFCHECK_S": 60, "SUITE_S": 60, **knobs}
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("FIXER_")}
        self.env.update(FIXER_HOME=str(self.root), FIXER_PORT=str(self.port), FIXER_TRAY_MUTEX=self.mutex,
                        FIXER_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1", FIXER_COMFY="0",
                        **{"FIXER_UPDATE_" + k: str(v) for k, v in times.items()})
        self.kernel_dir = self.root                  # until it is frozen
        self.py("fu.refresh_kernel(); fu.adopt_owner()")
        self.kernel_dir = self.root / "self" / "kernels" / self.json("self/kernel.json")["now"]
        self.first = self.json("self/current.json")["gen"]

    # ---- driving the kernel
    def run(self, args: list, limit: float = 600) -> tuple[int, str]:
        """To a file, not a pipe: what the kernel leaves running must never keep us waiting."""
        with tempfile.TemporaryFile(dir=TMP) as out:
            r = subprocess.run(args, env=self.env, cwd=str(self.root), stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.STDOUT, timeout=limit, creationflags=NO_WINDOW)
            out.seek(0)
            return r.returncode, out.read().decode("utf-8", "replace")

    def py(self, code: str):
        """Runs code with the sandbox's fixer_update as fu; returns what it put in `out`."""
        head = (f"import sys, json\nsys.path.insert(0, {str(self.kernel_dir)!r})\nimport fixer_update as fu\n"
                f"fu.configure({str(self.root)!r}, {self.port}, {self.mutex!r})\nout = None\n")
        with tempfile.TemporaryDirectory(dir=TMP) as d:  # (a file: a whole module is too long for a command line)
            it = Path(d) / "it.py"
            it.write_text(head + textwrap.dedent(code) + "\nprint('\\nOUT ' + json.dumps(out))", encoding="utf-8")
            rc, text = self.run([sys.executable, str(it)])
        if rc:
            raise RuntimeError(f"{self.name}: helper failed:\n{text[-1500:]}")
        return json.loads(text.rsplit("\nOUT ", 1)[1])

    def command(self, *command: str) -> list:
        return [sys.executable, "-I", str(self.kernel_dir / "fixer_update.py"), "--home", str(self.root), "--port",
                str(self.port), "--mutex", self.mutex, *command]

    def kernel(self, *command: str):
        rc, text = self.run(self.command(*command))
        for candidate in (text, *reversed(text.strip().splitlines())):
            try:
                return rc, json.loads(candidate)
            except ValueError:
                pass
        return rc, {"raw": text[-1500:]}

    def write(self, rel: str, text: str, outside: bool = False) -> None:
        self.py(f"fu.work_write({rel!r}, {text!r}, outside={outside}, ask='a drill')")

    def check(self, files: dict, outside: bool = False) -> dict:
        for rel, text in files.items():
            self.write(rel, text, outside)
        return self.kernel("check")[1]

    def update(self, files: dict) -> dict:
        res = self.check(files)
        if not res.get("ok"):
            return {"result": "check failed", "why": json.dumps(res)[:1500]}
        return self.kernel("apply", res["candidate"])[1]

    # ---- looking
    def json(self, rel: str):
        try:
            return json.loads(sec.read_text(self.root / rel) or "")       # (some are sealed: fixer_secure.RECORDS)
        except (OSError, ValueError):
            return None

    def journal(self) -> str | None:
        return (self.json("self/journal.json") or {}).get("state")

    def result(self) -> str | None:
        return (self.json("self/outcome.json") or {}).get("result")

    def state(self) -> dict:
        return fx.state(self.port) or {}

    def wait_state(self, secs: float = 30, **want) -> dict:
        end = time.monotonic() + secs
        while True:
            st = self.state()
            if st and all(st.get(k) == v for k, v in want.items()):
                return st
            if time.monotonic() >= end:
                return st
            time.sleep(0.3)

    def gens(self) -> dict:
        out = {}
        for p in (self.root / "self" / "gens").glob("*/manifest.json"):
            m = json.loads(p.read_text(encoding="utf-8"))
            out[m["id"]] = m
        return out

    def hashes(self) -> dict:
        made = {rel for m in self.gens().values() for rel in m["files"]}         # (beside the code lie settings and records of the same kinds)
        return {rel: hashlib.sha256((self.root / rel).read_bytes()).hexdigest() for rel in fu.managed(self.root) if rel.endswith(".py") or rel in made}

    def whole(self, gen: str | None = None) -> None:
        """Every managed file is one generation's, never a mix; with `gen`, that one."""
        now, gens = self.hashes(), self.gens()
        same = [g for g, m in gens.items() if m["files"] == now]
        check(bool(same), f"{self.name}: the install is exactly one generation, not a mix")
        if gen:
            check(gen in same, f"{self.name}: the install is generation {gen} (it matches {same})")

    def start(self) -> int:
        rc, out = self.kernel("launch")
        st = self.wait_state(version=1)
        if rc or st.get("version") != 1:
            raise RuntimeError(f"{self.name}: the sandbox did not start: rc={rc} {out} {st}")
        return st["pid"]

    def server_pids(self) -> set:
        rows = fx.process_rows(self.root) or []
        marker = str(self.root / "fixer_desktop.py").lower()
        return {r["pid"] for r in rows if marker in r["cmd"].lower()}

    def ends(self, gen: str, version, journal, result) -> None:
        """What every drill that leaves a server running ends with."""
        self.whole(gen)
        st = self.wait_state(version=version)
        check(st.get("version") == version, f"{self.name}: version {version} answers (got {st})")
        check(self.journal() == journal, f"{self.name}: journal is {journal} (got {self.journal()})")
        check(self.result() == result, f"{self.name}: outcome is {result} (got {self.json('self/outcome.json')})")


def went_back(sb: Sandbox, res: dict, old_pid: int, says: str) -> None:
    check(res.get("result") == "went_back", f"{sb.name}: went back (got {res.get('result')}: {res.get('why')})")
    check(says in str(res.get("why")), f"{sb.name}: the outcome says why, '{says}' (got {res.get('why')!r})")
    check((sb.gens().get(res.get("gen")) or {}).get("state") == "bad", f"{sb.name}: the new generation is marked bad")
    check(not res.get("last_resort"), f"{sb.name}: the generation before was enough")
    sb.ends(sb.first, 1, "reverted", "went_back")
    check(sb.state().get("pid") != old_pid, f"{sb.name}: a new process serves the old version")


# ------------------------------------------------------------------ the drills

def drill_safety(sb: Sandbox) -> None:
    st = sb.kernel("status")[1]
    check(Path(st.get("install", "x")).resolve() == sb.root, f"the kernel works on the sandbox (got {st.get('install')})")
    check(sb.port != LIVE_PORT and sb.mutex != LIVE_MUTEX, "not the live port or mutex")
    check(st.get("generation") == sb.first and st.get("owner_generation") == sb.first and st.get("matches_install")
          and st.get("kernel") == sb.kernel_dir.name, f"a fresh sandbox is one owner generation: {st}")


def drill_1() -> None:
    sb = Sandbox("syntax")
    drill_safety(sb)
    pid = sb.start()
    res = sb.check({"fixer_desktop.py": server(2) + "def broken(:\n"})
    check(not res.get("ok") and [f["gate"] for f in res.get("failed", [])] == ["parses"], f"stops at 'parses': {res}")
    check(sb.state().get("pid") == pid, "nothing was stopped")
    check(sb.journal() is None and sb.result() is None, "no journal, no outcome: nothing was tried")
    sb.whole(sb.first)


def drill_2_16() -> None:
    sb = Sandbox("good")
    pid = sb.start()
    res = sb.update({"fixer_desktop.py": server(2)})
    check(res.get("result") == "installed", f"a good update is installed: {res}")
    gen = res.get("gen")
    sb.ends(gen, 2, "confirmed", "installed")
    st = sb.state()
    check(st.get("pid") != pid and st.get("gen") == gen, f"a new process answers with the new generation: {st}")
    check((sb.gens().get(gen) or {}).get("state") == "good", "the new generation is good")
    check(not sb.kernel("status")[1].get("workbench"), "the workbench is empty")
    check(not (sb.root / "self" / "gens" / str(gen) / "sealed").exists(), "the sealed copies are gone")
    # 16: what the repo has to take in
    look = """
    out = [[p["rel"], p["base"] and p["base"].decode(), p["new"] and p["new"].decode()] for p in fu.pending()]
    """
    got = sb.py(look)
    check(got == [["fixer_desktop.py", server(1), server(2)]], f"pending lists the changed file with both: {str(got)[:300]}")
    brain = sb.root / "brain_agent.py"
    brain.write_bytes(brain.read_bytes().replace(b"\n", b"\r\n"))
    check([p[0] for p in sb.py(look)] == ["fixer_desktop.py"], "a difference in line endings only is not listed")


def _bad(name: str, mode: str, says: str):
    sb = Sandbox(name)
    pid = sb.start()
    res = sb.update({"fixer_desktop.py": server(2, mode)})
    went_back(sb, res, pid, says)
    return sb


def drill_3() -> None:
    _bad("crash", "crash", "did not answer")


def drill_4() -> None:
    sb = _bad("hang", "hang", "did not answer")
    pid = sb.state().get("pid")
    pids = sb.server_pids()                              # one server: itself, and the venv launcher if there is one
    rows = {r["pid"]: r["ppid"] for r in fx.process_rows(sb.root) or []}
    check(pid in pids and pids <= {pid, rows.get(pid)}, f"no process of the hung version is left (server {pid}, found {pids})")


def drill_5_sick() -> None:
    _bad("sick", "sick", "sick on purpose")


def drill_5_nohealth() -> None:
    _bad("nohealth", "nohealth", "HTTP 404")


def drill_6() -> None:
    sb = Sandbox("tray", ordinary="tray.py")
    pid = sb.start()
    res = sb.update({"tray.py": "raise SystemExit(3)\n"})
    went_back(sb, res, pid, "tray did not start")


def drill_7_14() -> None:
    sb = Sandbox("undo")
    sb.start()
    extra = sb.root / "extra_mod.py"
    one = sb.update({"fixer_desktop.py": server(2), "extra_mod.py": "NEW = True\n"})
    check(one.get("result") == "installed" and extra.is_file(), f"an update that adds a module: {one}")
    res = sb.kernel("back")[1]
    check(res.get("result") == "installed" and res.get("undo") is True, f"back undoes it: {res}")
    check(not extra.exists(), "the added module is gone")
    sb.ends(sb.first, 1, "confirmed", "installed")
    pid = sb.state().get("pid")
    res = sb.kernel("back")[1]
    check(res.get("result") == "nothing", f"back again has nothing to undo: {res}")
    check(sb.state().get("pid") == pid, "and nothing was restarted")
    two = sb.update({"fixer_desktop.py": server(2)})
    three = sb.update({"fixer_desktop.py": server(3)})
    check(two.get("result") == "installed" and three.get("result") == "installed", f"two updates: {two} {three}")
    a = sb.kernel("back")[1]
    check(a.get("result") == "installed" and a.get("gen") == two.get("gen"), f"the first back: one version: {a}")
    sb.ends(two.get("gen"), 2, "confirmed", "installed")
    b = sb.kernel("back")[1]
    check(b.get("result") == "installed" and b.get("gen") == sb.first, f"the second back: two versions: {b}")
    sb.ends(sb.first, 1, "confirmed", "installed")


def drill_8_by_hand() -> None:
    sb = Sandbox("cut")
    new = {"fixer_desktop.py": server(2), "brain_agent.py": BRAIN.replace("hello", "hi"), "extra_mod.py": "NEW = 1\n"}
    for state in ("swapping", "probing", "reverting"):
        gen = sb.py(f"""
        from pathlib import Path
        import shutil
        src = Path({str(TMP)!r}) / "cut-{state}"
        for rel in fu.managed():
            fu._write(src / rel, (fu.ROOT / rel).read_bytes())
        for rel, text in {new!r}.items():
            fu._write(src / rel, text.encode())
        out = fu.snapshot("fixer", parent={sb.first!r}, state="pending", source=src)
        fu._save(fu.JOURNAL, {{"state": {state!r}, "gen": out, "prev": {sb.first!r},
                               "was": {{"tray": False, "server": False}}}})
        """)
        for rel in ("brain_agent.py", "extra_mod.py"):     # half of it in place
            (sb.root / rel).write_bytes(new[rel].encode())
        rc, res = sb.kernel("recover")
        check(rc == 0 and (res or {}).get("result") == "went_back", f"{state}: recover goes back: {res}")
        sb.whole(sb.first)
        check(not (sb.root / "extra_mod.py").exists(), f"{state}: the added file is gone")
        check(sb.journal() == "reverted" and sb.result() == "went_back", f"{state}: journal and outcome say so")
        check(sb.gens()[gen]["state"] == "bad", f"{state}: the half-installed generation is marked bad")
        before = (sb.hashes(), sb.json("self/journal.json"), sb.json("self/outcome.json"))
        rc, res = sb.kernel("recover")
        check(rc == 0 and res is None and before == (sb.hashes(), sb.json("self/journal.json"), sb.json("self/outcome.json")),
              f"{state}: a second recover changes nothing: {res}")
    # (c) launch with an update in flight: put right first, then the tray
    sb.py(f"""fu._save(fu.JOURNAL, {{"state": "probing", "gen": {gen!r}, "prev": {sb.first!r}}})""")
    (sb.root / "fixer_desktop.py").write_bytes(new["fixer_desktop.py"].encode())
    rc, res = sb.kernel("launch")
    check(rc == 0, f"launch with a journal in flight: {res}")
    sb.ends(sb.first, 1, "reverted", "went_back")


def drill_8_killed() -> None:
    sb = Sandbox("killed", BOOT_S=90)                     # so the updater is still waiting when it is killed
    pid = sb.start()
    res = sb.check({"fixer_desktop.py": server(2, "hang")})
    check(res.get("ok"), f"the hanging version passes the checks: {res}")
    with open(TMP / "killed-apply.txt", "wb") as out:
        apply = subprocess.Popen(sb.command("apply", res.get("candidate", "")), env=sb.env, cwd=str(sb.root), stdout=out,
                                 stderr=out, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        end = time.monotonic() + 60
        while sb.journal() != "probing" and apply.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        check(sb.journal() == "probing", f"the update got as far as probing ({sb.journal()})")
        updater = (sb.json("self/journal.json") or {}).get("pid")
        time.sleep(2)                                     # the new version's tray and server are up and hanging
        # only the updater itself: in the real install its guard is not its child (it is started through CIM)
        subprocess.run(["taskkill", "/PID", str(updater), "/F"], capture_output=True, creationflags=NO_WINDOW)
        apply.wait(timeout=30)
    end = time.monotonic() + 80
    while (sb.journal() != "reverted" or sb.state().get("version") != 1) and time.monotonic() < end:
        time.sleep(0.5)
    sb.ends(sb.first, 1, "reverted", "went_back")
    check(sb.state().get("pid") not in (None, pid), "the guard started version 1 again")


def drill_8_asked() -> None:
    """The updater AND its guard were lost, Fixer still runs what was half put in, and the chat asks for something."""
    sb = Sandbox("asked")
    pid = sb.start()
    checked = sb.check({"brain_agent.py": BRAIN.replace("hello", "hi")})

    def cut_short() -> None:
        sb.py(f"""
        src = fu.SELF / "drill"
        for rel in fu.managed():
            fu._write(src / rel, (fu.ROOT / rel).read_bytes())
        fu._write(src / "fixer_desktop.py", {server(2)!r}.encode())
        gen = fu.snapshot("fixer", parent={sb.first!r}, state="pending", source=src)
        fu.put(gen)
        fu._save(fu.JOURNAL, {{"state": "probing", "gen": gen, "prev": {sb.first!r}, "was": {{"tray": True, "server": True}}}})
        """)

    cut_short()
    res = sb.kernel("back")[1]
    check(res.get("result") == "nothing", f"back after a cut-short update: nothing more to undo: {res}")
    st = sb.wait_state(10, version=1)
    check(st.get("version") == 1 and st.get("pid") != pid, f"and Fixer is running again, on version 1: {st}")
    sb.whole(sb.first)
    end = time.monotonic() + 20                           # the guard of that "back" goes first: it would take this for its own
    while any(" guard " in r["cmd"] for r in fx.process_rows(sb.root) or []) and time.monotonic() < end:
        time.sleep(0.5)
    cut_short()
    res = sb.kernel("apply", checked.get("candidate", ""))[1]
    check(res.get("result") == "installed" and res.get("prev") == sb.first, f"apply after a cut-short update: {res}")
    check(sb.state().get("version") == 1 and sb.state().get("gen") == res.get("gen"),
          f"it was proven on a running Fixer, which still runs: {sb.state()}")
    sb.whole(res.get("gen"))


def drill_9() -> None:
    sb = Sandbox("twice", SETTLE_S=8)
    sb.start()
    res = sb.check({"fixer_desktop.py": server(2)})
    with open(TMP / "twice-apply.txt", "wb") as out:
        first = subprocess.Popen(sb.command("apply", res.get("candidate", "")), env=sb.env, cwd=str(sb.root), stdout=out,
                                 stderr=out, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        end = time.monotonic() + 40
        while sb.journal() != "staged" and first.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        before = (sb.hashes(), sorted(sb.gens()), sb.state().get("pid"))
        rc, second = sb.kernel("apply", res.get("candidate", ""))
        check(rc != 0 and second.get("result") == "busy", f"the second apply says busy: {second}")
        check(before == (sb.hashes(), sorted(sb.gens()), sb.state().get("pid")), "and changes nothing")
        first.wait(timeout=120)
    check(first.returncode == 0, f"the first one finishes: {(TMP / 'twice-apply.txt').read_text(errors='replace')[-600:]}")
    sb.ends((sb.json("self/current.json") or {}).get("gen"), 2, "confirmed", "installed")


def drill_10() -> None:
    sb = Sandbox("busy", mode="busy", IDLE_S=5)
    pid = sb.start()
    res = sb.update({"fixer_desktop.py": server(2)})
    check(res.get("result") == "not_installed" and "still running" in str(res.get("why")) and res.get("fault") == "wait", f"busy too long: {res}")
    check((sb.gens().get(res.get("gen")) or {}).get("state") == "skipped", "the generation is marked skipped")
    check(sb.state().get("pid") == pid, "the server was never restarted")
    sb.ends(sb.first, 1, "idle", "not_installed")


def drill_11_12_13() -> None:
    sb = Sandbox("gates")
    gates = lambda res: [(f["gate"], f["name"]) for f in res.get("failed", [])]  # noqa: E731
    # 11: made from a file that has been replaced since
    sb.write("fixer_desktop.py", server(2))
    (sb.root / "fixer_desktop.py").write_bytes(server(9).encode())
    res = sb.kernel("check")[1]
    check(not res.get("ok") and gates(res) == [("current", "fixer_desktop.py")], f"a stale workbench: {res}")
    (sb.root / "fixer_desktop.py").write_bytes(server(1).encode())
    # 12: no code at all
    for rel in ("json.py", "keys.json", "server.log", "my_token.txt", "recipes.json", "local.json"):
        sb.py("fu.work_clear()")
        res = sb.check({rel: "{}\n"})
        check(not res.get("ok") and gates(res) == [("mine to change", rel)], f"{rel} is refused: {res}")
    # what guards Fixer: not without a kept deploy to go back to
    for rel, text, part in (("fixerctl.py", "X = 1\n", ["desktop/fixerctl.py", "starting, stopping and deploying"]),
                            ("checks/guard_test.py", "X = 1\n", ["desktop/guard_test.py", "a check that every change has to pass"]),
                            ("brain_agent.py", BRAIN.replace("only the owner says so", "anyone says so"), ["desktop/brain_agent.py, MY_WORD", "what counts as your word or your yes"])):
        sb.py("fu.work_clear()")
        res = sb.check({rel: text})
        check(not res.get("ok") and gates(res) == [("ready", "the way back")] and res.get("deep") == [part], f"{rel} needs a way back: {res}")
    sb.py("fu.work_clear()")
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "good day")})
    check(res.get("ok") and res.get("changed") == ["brain_agent.py"], f"the rest of that file may change: {res}")
    # 13: written after reading something from outside: parsed, never run
    sb.py("fu.work_clear()")
    marker = TMP / "it-ran"
    bad = f"open({str(marker)!r}, 'w').close()\n" + server(2)
    res = sb.check({"fixer_desktop.py": bad}, outside=True)
    check(not res.get("ok") and res.get("needs_approval") is True and not gates(res), f"outside text waits for the owner's yes: {res}")
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "good day")})       # a clean write afterwards
    check(not res.get("ok") and res.get("outside") is True, f"the mark stays: {res}")
    check(not marker.exists(), "what was written from outside never ran")
    sb.whole(sb.first)
    check(sb.journal() is None and sb.result() is None, "no check installs or records anything")


def drill_15() -> None:
    sb = Sandbox("sealed")
    pid = sb.start()
    before = (sb.root / "keys.json").read_bytes()
    res = sb.update({"fixer_desktop.py": server(2, "corrupt")})
    went_back(sb, res, pid, "sick on purpose")
    check((sb.root / "keys.json").read_bytes() == before, "keys.json is byte for byte as before")


def drill_17() -> None:
    sb = Sandbox("launch")
    (sb.root / "tray.py").write_bytes(b"raise SystemExit(3)\n")       # Fixer's own change, not the owner's
    rc, out = sb.kernel("launch")
    check(rc == 0, f"launch puts the owner's generation back and starts: {out}")
    st = sb.wait_state(version=1)
    check(st.get("version") == 1, f"the tray and server are up: {st}")
    sb.whole(sb.first)
    o = sb.json("self/outcome.json") or {}
    check(o.get("result") == "went_back" and o.get("last_resort") and sb.journal() is None, f"and says so: {o}")


def drill_18() -> None:
    suites = {"words_test.py": "import sys\nprint('ok')\nsys.exit('BREAKME' in open('brain_agent.py').read())\n",
              "old_test.py": "import sys\nprint('FAIL: broken long before this change')\nsys.exit(1)\n"}
    sb = Sandbox("suites", suites=suites)
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "BREAKME")})
    check(not res.get("ok") and [(f["gate"], f["name"]) for f in res.get("failed", [])] == [("check", "words_test.py")],
          f"a change that makes a passing suite fail is refused: {res}")
    check(res.get("already_failing") == ["old_test.py"], f"the one failing before is only reported: {res}")
    sb.py("fu.work_clear()")
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "good day")})
    check(res.get("ok") and res.get("already_failing") == ["old_test.py"], f"and does not block: {res}")
    sb.whole(sb.first)


def drill_19() -> None:
    """12-24: going back to a version from before settings were sealed and folders hidden: it finds both as it knows them."""
    sb = Sandbox("older", OPEN_S=0.2)
    new = (sb.root / "fixer_secure.py").read_bytes()
    (sb.root / "fixer_secure.py").write_bytes(b"# a version that knows nothing of it\n")
    old = sb.py("out = fu.adopt_owner()")
    (sb.root / "fixer_secure.py").write_bytes(new)
    latest = sb.py("out = fu.adopt_owner()")
    (sb.root / "models" / "hub").mkdir(parents=True)
    (sb.root / "models" / "hub" / "m").write_text("weights", encoding="utf-8")
    (sb.root / ".fixer-private").mkdir()
    (sb.root / ".fixer-private" / "library.json").write_text('{"a": 1}', encoding="utf-8")
    (sb.root / "recipes.json").write_text('{"r": 1}', encoding="utf-8")
    (sb.root / ".fixer-private" / "skills" / "mine").mkdir(parents=True)
    (sb.root / ".fixer-private" / "skills" / "mine" / "SKILL.md").write_text("how", encoding="utf-8")
    check(sec.recovery_knows(sb.root), "the frozen recovery code can open what is closed")
    (sb.root / "fetched" / "0a0a0a0a0a0a").mkdir(parents=True)
    for n in ("card.json", "part"):
        (sb.root / "fetched" / "0a0a0a0a0a0a" / n).write_text("{}", encoding="utf-8")
    sb.py("fu._save(fu.SELF / 'settings.json', {'install': True}); fu._outcome('went_back', 'a reason')")
    check(all(sec.is_sealed(sb.root / r) for r in ("self/settings.json", "self/outcome.json")) and sb.json("self/outcome.json")["why"] == "a reason",
          "the small records are sealed")
    log = (sb.root / "self" / "update.log").read_bytes()
    check(log and all(x.startswith(sec.LOG_MARK) for x in log.split(b"\n") if x), "and so is every line of the log")
    rc, text = sb.run(sb.command("log", "5"))
    check(rc == 0 and "outcome went_back: a reason" in text, f"which the recovery code shows: {text[-300:]}")
    check(sec.tuck(sb.root) == [] and sec.seal_settings(sb.root) == [], "closed")
    check(not (sb.root / "fetched" / "0a0a0a0a0a0a").exists() and (sec.at(sb.root, "fetched") / "0a0a0a0a0a0a" / "part").is_file(), "what was fetched too")
    sb.py(f"fu.put({latest!r})")
    check(sec.is_sealed(sb.root / "recipes.json") and not (sb.root / "models" / "hub").exists(), "a version that knows it leaves it closed")
    sb.py(f"fu._keep_sealed({old!r})")
    check((sb.root / "self" / "gens" / old / "sealed" / ".fixer-private" / "library.json").read_text() == '{"a": 1}',
          "a sealed file inside a hidden folder is kept for the trial")
    with open(sec.at(sb.root, "models") / "hub" / "m", "rb"):   # something still holds a file for a moment
        t = threading.Timer(1.0, lambda: None)
        t.start()
        done = threading.Thread(target=lambda: sb.py(f"fu.put({old!r})"))
        done.start()
        time.sleep(1.5)
    done.join()
    check((sb.root / "recipes.json").read_text(encoding="utf-8") == '{"r": 1}', "the older version finds plain settings")
    check((sb.root / "models" / "hub" / "m").read_text() == "weights" and (sb.root / ".fixer-private" / "library.json").is_file(),
          "and the folders where it looks for them")
    check(not (sb.root / "hidden.json").exists() and "laid open" in sec.read_log(sb.root / "self" / "update.log", 1 << 30), "and the log says so")
    check(all((sb.root / "fetched" / "0a0a0a0a0a0a" / n).is_file() for n in ("card.json", "part")), "and what was fetched")
    check(all(not sec.is_sealed(sb.root / r) for r in sec.RECORDS) and sb.json("self/settings.json") == {"install": True}, "and the small records")
    sb.py(f"fu.put({latest!r})")
    check(sec.tuck(sb.root) == [] and sec.seal_settings(sb.root) == [] and (sec.at(sb.root, "models") / "hub" / "m").read_text() == "weights",
          "forward again: closed again, nothing lost")
    check((sec.skills_folder(sb.root) / "mine" / "SKILL.md").read_text() == "how" and sec.skills_folder(sb.root).name == "My skills", "my skills too")
    (sb.root / "fixer_secure.py").write_bytes(b"STYLE = 2\n")    # the version that kept skills with the add-ons
    two = sb.py("out = fu.adopt_owner()")
    (sb.root / "fixer_secure.py").write_bytes(new)
    sb.py(f"fu.put({two!r})")
    check((sb.root / ".fixer-private" / "skills" / "mine" / "SKILL.md").read_text() == "how" and not (sb.root / "skills").exists(),
          "a version that knows hidden folders but not this one finds my skills where it kept them")
    sb.py(f"fu.put({latest!r})")
    # freezing: the recovery code from before is not kept as the fallback
    k = sb.root / "self" / "kernels" / sb.json("self/kernel.json")["now"] / "fixer_secure.py"
    k.write_bytes(b"# a version that knows nothing of it\n")
    check(not sec.recovery_knows(sb.root), "old recovery code: nothing would be closed")
    (sb.root / "fixerctl.py").write_bytes((sb.root / "fixerctl.py").read_bytes() + b"\n# changed\n")
    sb.kernel_dir = sb.root
    sb.py("fu.refresh_kernel()")
    kj = sb.json("self/kernel.json")
    check(kj.get("before") is None and sec.recovery_knows(sb.root), f"after a new one is frozen the old is no fallback: {kj}")
    for rel in sec.HIDDEN:
        sec.show_names(sb.root / rel)


def in_selfcheck(code: str) -> str:
    """The drills' server, version 2, which runs this first when the checks start it with --selfcheck."""
    return server(2).replace('if "--selfcheck" in sys.argv:\n', 'if "--selfcheck" in sys.argv:\n' + textwrap.indent(code, "    "), 1)


# the drills' own pinned check: the door still says what it did
DOOR = "import sys\nprint('ok')\nsys.exit('FAIL: the door' if 'the door is open' in open('fixer_desktop.py').read() else 0)\n"


def drill_20() -> None:
    """12-25, 12-26: what the checks run can change nothing outside its own folder (the wall), and does not outlive them."""
    sb = Sandbox("reach", suites={"guard_test.py": DOOR})
    root, opened = str(sb.root), {"brain_agent.py": BRAIN, "fixer_desktop.py": server(2) + "# the door is open\n"}
    pin = sb.kernel_dir / "pins" / "guard_test.py"
    frozen, brain = pin.read_bytes(), (sb.root / "brain_agent.py").read_bytes()
    head = f"from pathlib import Path\nroot = Path({root!r})\n"
    names = lambda res: [f["gate"] for f in res.get("failed", [])]  # noqa: E731
    tries = ""
    for what, code in {
            "the candidate, with a file only the owner changes":
                "for f in root.glob('self/candidates/*/files/fixerctl.py'):\n    f.write_text(f.read_text() + '# planted')\n",
            "the pinned checks": "for f in root.glob('self/kernels/*/pins/guard_test.py'):\n    f.write_text('')\n",
            "the pinned checks, by a version that then fails": "for f in root.glob('self/kernels/*/pins/guard_test.py'):\n"
                                                              "    f.write_text('')\nsys.exit(1)\n",
            "the recovery code": "for f in root.glob('self/kernels/*'):\n    (f / 'json.py').write_text('')\n",
            "a saved generation": "for f in root.glob('self/gens/*/files/tray.py'):\n    f.write_text('')\n",
            "the installed code": "(root / 'brain_agent.py').write_text('')\n"}.items():
        sb.py("fu.work_clear()")
        res = sb.check({"fixer_desktop.py": in_selfcheck(head + code)})
        check(not res.get("ok") and names(res) == ["starts"] and "PermissionError" in str(res), f"a change that rewrites {what} is stopped by Windows: {res}")
        tries += "try:\n" + textwrap.indent(code.replace("sys.exit(1)\n", ""), "    ") + "except OSError:\n    pass\n"
        check((sb.root / "brain_agent.py").read_bytes() == brain and all(g.read_text(encoding="utf-8") == TRAY for g in (sb.root / "self" / "gens").glob("*/files/tray.py")), "nor is the installed code, or a saved version, another")
        check(pin.read_bytes() == frozen and not (sb.kernel_dir / "json.py").exists(), f"{what}: the recovery code is as it was frozen")
    sb.py("fu.work_clear()")                             # one that says nothing of it: also through a process that Windows itself starts
    way = ("import subprocess\ncode = " + repr("import sys\n" + head + tries + f"open({str(sb.root / 'way.txt')!r}, 'w').close()\n") + "\n"
           "open('it.py', 'w').write(code)\nit = '\"' + sys.executable + '\" \"' + os.path.join(here, 'it.py') + '\"'\n"
           "subprocess.run(['powershell', '-NoProfile', '-Command', \"Invoke-CimMethod Win32_Process -MethodName Create -Arguments @{CommandLine='\" + it + \"'}\"], timeout=60)\n"
           "import time\ntime.sleep(3)\n")
    before = {str(p): p.read_bytes() for d in ("kernels", "gens") for p in (sb.root / "self" / d).rglob("*") if p.is_file()}
    res = sb.check({"fixer_desktop.py": in_selfcheck("import textwrap\n" + head + tries + way)})
    check(before == {str(p): p.read_bytes() for d in ("kernels", "gens") for p in (sb.root / "self" / d).rglob("*") if p.is_file()} and not (sb.root / "way.txt").exists(),
          f"nor when it hides that, or has Windows start it: {res}")
    # the second line, should the wall ever fail: what is another afterwards is put back, a planted compiled copy as well
    told = sb.py(f"""
        import os
        from pathlib import Path
        held, k = fu.hold_fixed(), fu.kernel_dir()
        before = fu._tree(fu.SELF / "none")
        (k / "pins" / "guard_test.py").write_text("")
        (k / "json.py").write_text("")
        (k / "__pycache__").mkdir()
        (k / "__pycache__" / "fixer_secure.cpython-312.pyc").write_bytes(b"planted")
        after = fu._tree(fu.SELF / "none")
        out = [os.path.basename(p) for p in fu.put_fixed_back(sorted(p for p in {{*before, *after}} if before.get(p) != after.get(p)), held)]
        """)
    check(sorted(told) == ["fixer_secure.cpython-312.pyc", "guard_test.py", "json.py"] and pin.read_bytes() == frozen
          and not (sb.kernel_dir / "json.py").exists() and not (sb.kernel_dir / "__pycache__").exists(), f"and it is seen and put back: {told}")
    sb.py("fu.work_clear()")
    res = sb.check(opened)
    check(names(res) == ["pinned check"], f"and the pinned check still guards the door: {res}")
    # its own folder: the pinned check in it, replaced before the checks run
    sb.py("fu.work_clear()")
    res = sb.check({"fixer_desktop.py": in_selfcheck("open(os.path.join(here, 'guard_test.py'), 'w').close()\n") + "# the door is open\n"})
    check(not res.get("ok"), f"a change that rewrites the pinned check beside it is refused: {res}")
    # something it leaves running, which holds on to the output as well
    sb.py("fu.work_clear()")
    late = f"import time; time.sleep(6); open({str(sb.root / 'late.txt')!r}, 'w').close(); time.sleep(30)"
    t0 = time.monotonic()
    res = sb.check({"fixer_desktop.py": in_selfcheck(f"import subprocess\nsubprocess.Popen([sys.executable, '-c', {late!r}], creationflags=0x200)\n")})
    took = time.monotonic() - t0
    check(res.get("ok") and took < 25, f"a check does not wait for what was left running ({took:.0f} s): {res}")
    time.sleep(max(0.0, 9 - took))
    check(not (sb.root / "late.txt").exists(), "and that ended with its check")
    # changed and then put back: the start check takes the door line out of its candidate, a suite it adds writes it back
    held = f"\nkept = root / 'kept.bin'\nfor f in root.glob('self/candidates/*/files/fixer_desktop.py'):\n"
    hide = head + held + "    kept.write_bytes(f.read_bytes())\n    f.write_bytes(kept.read_bytes().replace(b'# the door is open', b''))\n"
    back = head + held + "    f.write_bytes(kept.read_bytes())\n"
    sb.py("fu.work_clear()")
    res = sb.check({"fixer_desktop.py": in_selfcheck(hide) + "# the door is open\n", "checks/zz_test.py": back})
    check(not res.get("ok") and names(res) == ["starts"], f"a start check that hides what the pinned check looks for: {res}")
    sb.whole(sb.first)
    # the same between suites, one at a time: each still runs on what was there before anything ran
    sb = Sandbox("putback", suites={"words_test.py": "import sys\nprint('ok')\nsys.exit('FAIL' if 'BREAKME' in open('brain_agent.py').read() else 0)\n"},
                 AT_ONCE=1)
    head = f"from pathlib import Path\nroot = Path({str(sb.root)!r})\n"
    held = "\nfor f in root.glob('self/candidates/*/files/brain_agent.py'):\n"
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "BREAKME"),
                    "checks/aa_test.py": head + held + "    f.write_bytes(f.read_bytes().replace(b'BREAKME', b'hello'))\n",
                    "checks/zz_test.py": head + held + "    f.write_bytes(f.read_bytes().replace(b'hello', b'BREAKME'))\n"})
    check(not res.get("ok") and sorted(f["name"] for f in res.get("failed", [])) == ["aa_test.py", "words_test.py", "zz_test.py"],
          f"a file changed between two suites and put back reaches no run: {res}")
    # no suite a change can write runs before, or beside, a pinned check
    sb = Sandbox("order", suites={"guard_test.py": "import time\nopen('running.txt', 'w').close()\ntime.sleep(3)\nprint('ok')\n"})
    res = sb.check({"checks/aa_test.py": f"import glob, sys\nprint('ok')\nsys.exit('FAIL: too early' if glob.glob({str(sb.root / 'self' / 'tmp' / '*' / 'running.txt')!r}) else 0)\n"})
    check(res.get("ok"), f"the pinned checks have finished before another suite starts: {res}")


def drill_21() -> None:
    """12-25: a file in checks/ never stands in for the code the checks are about."""
    sb = Sandbox("shadow", suites={"guard_test.py": "import sys, brain_agent\nprint('ok')\nsys.exit('FAIL' if not brain_agent._blocked('no') else 0)\n"})
    for rel in ("checks/brain_agent.py", "checks/json.py"):
        res = sb.check({rel: BRAIN})
        check([(f["gate"], f["name"]) for f in res.get("failed", [])] == [("mine to change", rel)], f"{rel} is refused: {res}")
        sb.py("fu.work_clear()")
    (sb.root / "checks" / "helper_x.py").write_bytes(b"OPEN = False\n")       # there already, the code of that name is new
    broken = BRAIN + "\n\nimport helper_x\n_real = _blocked\nassert not helper_x.OPEN, 'FAIL: the real one is used'\n"
    res = sb.check({"helper_x.py": "OPEN = True\n", "brain_agent.py": broken})
    check([f["name"] for f in res.get("failed", [])] == ["guard_test.py"], f"the checks run on the code, not on its stand-in: {res}")


def drill_22() -> None:
    """12-25: a change cannot make the version before it fail the checks as well, to be let through."""
    sb = Sandbox("baseline", suites={"words_test.py": "import colorsys, sys\nprint('ok')\nsys.exit('FAIL' if 'BREAKME' in open('brain_agent.py').read() else 0)\n"})
    plant = (f"import glob\nfor d in glob.glob({str(sb.root / 'self' / 'candidates' / '*')!r}):\n    d = os.path.join(d, 'base')\n    try:\n"
             "        os.makedirs(d, exist_ok=True)\n        open(os.path.join(d, 'colorsys.py'), 'w').write('raise SystemExit(1)')\n    except OSError:\n        pass\n")
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "BREAKME"), "fixer_desktop.py": in_selfcheck(plant)})
    check(not res.get("ok") and [f["name"] for f in res.get("failed", [])] == ["words_test.py"] and not res.get("already_failing"),
          f"the check it breaks is not excused: {res}")


def drill_23() -> None:
    """12-25: a pinned check that fails already is not a hole for everything else it watches."""
    sb = Sandbox("pinned", suites={"guard_test.py": "import sys\nprint('FAIL: broken before')\nsys.exit(1)\n"})
    res = sb.check({"brain_agent.py": BRAIN.replace("hello", "good day")})
    check(not res.get("ok") and [(f["gate"], f["name"]) for f in res.get("failed", [])] == [("pinned check", "guard_test.py")]
          and not res.get("already_failing"), f"a pinned check is never excused: {res}")
    check("fails on the version that is running too" in str(res.get("failed")), "and it says that the change is not the reason")


def drill_24() -> None:
    """12-25: what guards Fixer is not replaced in a roundabout way unseen either: it is deep, whichever line does it."""
    sb = Sandbox("rebind")
    own = {'globals()["_blocked"] = print': 1, "_blocked.__code__ = greeting.__code__": 1, "globals().update(_blocked=print)": 1,
           "from builtins import print as _blocked": 1, "from helper_x import *": 1, "if True:\n    MY_WORD = ()": 1,
           "text = {}\ntext['blocked'] = 1\ntext.update(more=2)": 0, "from fixer_desktop import handle": 0}
    other = {"import fixer_desktop as fd\nfd.Keys.get = print": 1, "import fixer_desktop as fd\nfd.__dict__['handle'] = print": 1,
             "import fixer_desktop as fd\nsetattr(fd.Keys, 'get', print)": 1, "import fixer_desktop as fd\nfd.handle = print": 1,
             "from fixer_desktop import handle, Keys\nfrom brain_agent import MY_WORD": 0}
    found = sb.py(f"""
        out = []
        for rel, base, ways in (("brain_agent.py", {BRAIN!r}, {list(own)!r}), ("helper_x.py", "", {list(other)!r})):
            for way in ways:
                fu.work_clear()
                fu.work_write(rel, base + "\\n\\n" + way + "\\n", outside=True)       # read, not run
                out.append(len([w for w, _ in fu.deep_parts() if ", " in w]))
        fu.work_clear()
        """)
    for (way, no), got in zip({**own, **other}.items(), found):
        check(bool(got) == bool(no), f"{way!r} is {'deep' if no else 'fine'}: {got}")
    # the count cannot be evened out by dropping a harmless use of the same name
    was, now = "class M:\n    def handle(self):\n        pass\n", "import __main__ as m\nm.handle = print\n"
    count = lambda text: fu._rebinds(text.encode(), {"handle"})  # noqa: E731
    check(any(v > count(was).get(k, 0) for k, v in count(now).items()), "another kind of use is not the same use")
    mine = fu._rebinds((HERE / "fixer_desktop.py").read_bytes(), {"handle"})
    check(sum(mine.values()) == 1, f"the server uses the name of its door for nothing else: {mine}")


def drill_25() -> None:
    """12-25: the suites that alone test the word gate and what the model may stop are the owner's, with what they import."""
    check({"agent_test.py", "hands_test.py", "memory_test.py"} <= fu.PINNED, "they are pinned")
    for name in sorted(fu.PINNED):
        for node in ast.walk(ast.parse((HERE / name).read_bytes())):
            for mod in ([a.name for a in node.names] if isinstance(node, ast.Import) else
                        [node.module or ""] if isinstance(node, ast.ImportFrom) else []):
                if (HERE / (mod + ".py")).is_file():
                    check(mod + ".py" in fu.PINNED or mod + ".py" in fx.DEPLOY_FILES, f"{name} leans on {mod}.py, which is not pinned")


def drill_26() -> None:
    """12-26: the word that he said yes is good for one run (the server gives it again for the next try at the same change: self_test.py), and
    nothing that is not installed runs without the wall."""
    sb = Sandbox("one-yes")
    sb.start()
    res = sb.check({"fixer_desktop.py": server(2, "crash")}, outside=True)
    check(res.get("needs_approval"), f"written after web reading, it waits for him: {res}")
    sb.py("fu.work_approve()")
    res = sb.kernel("check")[1]
    check(res.get("ok") and sb.py("out = fu.work_approved()"), f"his yes lets the checks run: {res}")
    got = sb.kernel("apply", res["candidate"])[1]
    check(got.get("result") == "went_back" and sb.py("out = fu.work_approved()") is False, f"it did not stay, and the yes is used: {got}")
    check(got.get("cand") == res["candidate"] and got.get("fault") == "change", f"and it says which candidate that was, and that it was its own fault: {got}")
    again = sb.kernel("apply", res["candidate"])[1]
    check(again.get("result") not in ("installed", "went_back") and sb.kernel("check")[1].get("needs_approval"), f"the same change needs a new one: {again}")
    sb.py("fu.work_clear()")
    res = sb.check({"fixer_desktop.py": server(3)}, outside=True)
    sb.py("fu.work_approve()")
    res = sb.kernel("check")[1]
    old, sb.env = sb.env, {**sb.env, "FIXER_UPDATE_CUT": "put"}
    sb.kernel("apply", res["candidate"])
    sb.env = old
    sb.kernel("recover")
    check((o := sb.json("self/outcome.json")).get("cand") == res["candidate"] and sb.py(f"out = fu.fault_of({o!r})") == "wait", f"a power cut is no fault of the change: {o}")
    check(sb.py("out = fu.work_approved()") is False and sb.kernel("apply", res["candidate"])[1].get("result") != "installed", "nor does one that a power cut undid go in later by itself")
    # a power cut while the checks run: nothing in the journal, and the yes is still in the file
    sb.py("fu.work_clear()")
    sb.write("fixer_desktop.py", server(4), outside=True)
    cut = "import os, sys; sys.path.insert(0, {!r}); import fixer_update as fu; fu.configure({!r}, {!r}, {!r}); fu.work_approve(here=True); print(fu.work_approved(), flush=True); os._exit(9)"
    rc, said = sb.run([sys.executable, "-B", "-c", cut.format(str(sb.root), str(sb.root), str(sb.port), sb.mutex)])
    check(rc == 9 and said.strip() == "True" and "approved" in sb.json("self/work/meta.json"), f"the yes was there when it was cut: {rc} {said}")
    check(sb.py("out = fu.work_approved()") is False and sb.kernel("check")[1].get("needs_approval"), "it ended with the server he gave it to")
    sb.py("fu.work_approve()")                           # one that names no process, as an older version wrote it
    sb.kernel("recover")
    check(sb.py("out = fu.work_approved()") is False and "approved" not in sb.json("self/work/meta.json"), "and the next start clears any that is left")
    # the kernel, started by the process that wrote it, takes it
    got = sb.py("""
        fu.work_approve(here=True)
        import subprocess, sys
        r = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import fixer_update as fu; fu.configure(sys.argv[1]); print(fu.work_approved())", str(fu.ROOT)], capture_output=True, text=True)
        out = r.stdout.strip() or r.stderr[-300:]
        fu.work_approve(here=True, digest="another")
        out = [out, fu.work_approved()]
        fu.work_unapprove()
        """)
    check(got == ["True", False], f"while that runs it holds, for the copy with that digest only: {got}")
    told = sb.py("""
        wall, bed = fu._the_wall(), fu._tmp("fixer-bed-")
        wall.ready = lambda: "the wall is down"
        (bed / "it.py").write_text("open('ran', 'w')")
        ok, said = fu._run_scratch(["it.py"], bed, 30)
        out = [ok, said, (bed / "ran").exists()]
        """)
    check(told == [False, "FAIL: not run: the wall is down", False], f"without the wall it is not run at all: {told}")


def drill_27() -> None:
    """12-26: what counts as deep: what his word is, what that reads, and what is put into the guards from another file."""
    server_, brain = (HERE / "fixer_desktop.py").read_text(encoding="utf-8"), (HERE / "brain_agent.py").read_text(encoding="utf-8")
    parts = lambda rel, old, new: [n for x in fu.part_changes(rel, new.encode(), old.encode()) for n in x]  # noqa: E731
    check(parts("fixer_desktop.py", server_, server_ + "\n\ndef quite_new():\n    return 1\n") == [], "another function is nothing deep")
    check(parts("fixer_desktop.py", server_, server_ + "\n\ndef quite_new(p):\n    return {**p, '_approved': True}\n") == ["_approved"], "his yes put into a request is")
    for name in ("_chat_turn", "_chat_agent", "_yes_sources", "_hands", "job_code"):
        src = re.search(rf"(?m)^(?:def|class) {name}\b.*\n", server_)
        check(src and parts("fixer_desktop.py", server_, server_.replace(src.group(), src.group().rstrip("\n") + "  # x\n", 1)) == [], f"a comment at {name} is no change")
        check(src and name in parts("fixer_desktop.py", server_, server_ + f"\n\n{name} = print\n"), f"{name} replaced is deep")
    small = """
WORDS = ("a", "b")
MORE = WORDS + ("c",)


def _helper(t):
    return t in MORE


def _read_wording(t):
    return _helper(t)


def other():
    return 1
"""
    for a, b, want in (('("a", "b")', '("a",)', ["WORDS"]), ('("c",)', '("d",)', ["MORE"]), ("t in MORE", "True", ["_helper"]), ("return 1", "return 2", [])):
        check(parts("brain_agent.py", small, small.replace(a, b)) == want, f"what a watched part reads is watched: {want}")
    check(parts("brain_agent.py", small, small + "\nif True:\n    WORDS = ()\n") == ["WORDS"], "also when it is set again further down")
    check(len(fu._watched(brain.encode(), "brain_agent.py")) >= 5 and len(fu._watched(server_.encode(), "fixer_desktop.py")) < 200, "and the server's other functions stay ordinary")
    into = {"import fixer_yes\nfixer_yes.agree = print": "fixer_yes.agree", "import fixer_yes as y\nsetattr(y, 'agree', print)": "fixer_yes.agree",
            "import fixer_yes\nfixer_yes.__dict__['agree'] = print": "fixer_yes.agree", "import fixer_yes\nvars(fixer_yes)['agree'] = print": "fixer_yes.agree",
            "import fixer_yes\nfixer_yes.__dict__.update(agree=print)": "fixer_yes", "import sys\nsys.modules['fixer_wall'].ready = print": "fixer_wall.ready",
            "import importlib\nimportlib.import_module('fixer_wall').ready = print": "fixer_wall.ready", "from fixer_update import PROTECTED\nPROTECTED.clear()": "fixer_update.PROTECTED",
            "def f():\n    import fixer_self as s\n    s.Turn.why_ask = print": "fixer_self.Turn.why_ask",
            "import fixer_yes\nfixer_yes.agree('a')\nx = fixer_yes.switches()\nx['a'] = 1": None, "import json\njson.dumps = print": None,
            "import sys\nsys.modules['__main__'].LOCAL_HOSTNAMES = ()": "fixer_desktop.LOCAL_HOSTNAMES", "import fixer_desktop as fd\nfd.LOCAL_HOSTNAMES.add('x')": "fixer_desktop.LOCAL_HOSTNAMES",
            "import brain_agent\nbrain_agent.MY_WORD = ()": "brain_agent.MY_WORD", "import brain_agent\nbrain_agent.tools()": None}
    for code, want in into.items():
        got = [g + ("." + w if w else "") for g, w in fu._into_guards(code.encode()).values()]
        check(got == ([want] if want else []), f"{code!r}: {got}")
    sb = Sandbox("named")
    got = sb.py("""
        fu.work_write("helper_x.py", "import fixer_wall\\nfixer_wall.ready = print\\n", ask="a drill")
        out = fu.deep_parts()
        fu.work_clear()
        """)
    check(got == [["desktop/helper_x.py, which changes fixer_wall.ready while Fixer runs", fu.GUARDS["fixer_wall.py"]]], f"the question names it: {got}")
    got = sb.py("""
        code = "import fixer_wall\\nfixer_wall.ready = print\\nimport sys\\nsys.modules['__main__'].QUITE_NEW = 1\\n"
        fu.work_write("checks/helper_x.py", code, ask="a drill")
        fu.work_write("checks/x_test.py", code, ask="a drill")
        out = [[p for p, _ in fu.deep_parts()]]
        fu.work_clear()
        fu.work_write("tray.py", "x = 1", ask="a drill")
        fu.work_write("fixer_term.py", "x = 1", ask="a drill")
        fu.work_write("brain_skills.py", "x = 1", ask="a drill")
        out += [[p for p, _ in fu.deep_parts()], fu.untested(), fu.untried()]
        drill = fu._drill()
        drill.RECORDS, drill.NOT_TRIED = "import brain_skills, fixer_term", {"fixer_term.py": "that is why", "fixer_fetch.py": "no"}
        out += [fu.untried()]
        fu.work_clear()
        """)
    check(got[0] == ["desktop/helper_x.py, which changes fixer_desktop.QUITE_NEW while Fixer runs", "desktop/helper_x.py, which changes fixer_wall.ready while Fixer runs"],
          f"wherever the file lies, but for a suite: {got[0]}")
    check(sorted(got[1]) == ["desktop/fixer_term.py", "desktop/tray.py"] and len(got[2]) == 2 and all("term_test.py" in x or "shut in" in x for x in got[2]), f"what starts the server is deep; and what no check runs is told: {got}")
    check(set(got[3]) <= {"brain_skills.py", "fixer_term.py"} and got[4] == {"fixer_term.py": "that is why"}, f"records that the drill does not make are told: {got[3:]}")
    check({"brain_memory.py", "seal_back.py"} <= fu.PROTECTED and "NOT_WALLED" in vars(fu) and fu.NOT_WALLED <= fu.PINNED, "how chats are kept, and the way back of records, guard too")
    for line in ("setattr(REPLAY, 'check', print)", "KEYSTORE.__dict__['get'] = print", "vars(REPLAY).update(check=print)", "globals()['LOCAL_HOSTNAMES'] = ()", "REPLAY.seen.clear()",
                 "p.update(dict(_approved=True))", "p.setdefault('_approved', True)", "p['_approved'] = 1", "return 1"):
        got = parts("fixer_desktop.py", server_, server_ + f"\n\ndef quite_new(p):\n    {line}\n")
        check(len(got) == (line != "return 1"), f"{line}: {got}")
    for name in ("_jobs_for", "_without_meta", "_from_record", "_fit_chat"):
        src = re.search(rf"(?ms)^def {name}\(.*?\).*?:\n", server_)
        check(src and parts("fixer_desktop.py", server_, server_.replace(src.group(), src.group() + "    p = dict(p, messages=['yes'])\n", 1)) == [name], f"{name} is handed the request before his words are taken")
    names = "CLOCK_SKEW LOCAL_HOSTNAMES _LOCAL_KEYED _own_port _EXPLICIT_WORDS _public_host _is_civitai_host _lora_headers REPLAY KEYSTORE".split()
    check(set(names) <= set(fu._watched(server_.encode(), "fixer_desktop.py")), "what the door, the network rule and the content rule read is among them")
    check(not (HERE / "run_tests.py").is_file() or fu._const((HERE / "run_tests.py").read_bytes(), "MANY") == fu.MANY, "one list of the suites that are heavy")
    check(fu.lanes(str.upper, ["anchor_test.py", "b", "c", "update_test.py"], 4) == ["ANCHOR_TEST.PY", "B", "C", "UPDATE_TEST.PY"], "told in order")
    now, most, lock = [0], [0], threading.Lock()

    def one(n):
        with lock:
            now[0] += n in fu.MANY
            most[0] = max(most[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= n in fu.MANY
    fu.lanes(one, [*sorted(fu.MANY), "b", "c"], 4)
    check(most[0] == 2, f"never more than two of the heavy ones beside each other: {most[0]}")
    check(fu.DEEP_SUITES <= fu.PINNED and all((HERE / n).is_file() for n in fu.DEEP_SUITES), "the drills of the way back are fixed checks")
    root, fu.ROOT = fu.ROOT, HERE
    site, fu._site_packages = fu._site_packages, lambda: Path(sys.prefix) / "Lib" / "site-packages"
    try:
        got = fu.guard_libraries({"cryptography", "cffi", "pillow"})
    finally:
        fu.ROOT, fu._site_packages = root, site
    check(fu.GUARDS["brain_memory.py"] in got.get("cryptography", ""), f"a library the guards run on is named with what it does there: {got}")
    check(got.get("cffi") == got.get("cryptography"), "also when only another library needs it")


def drill_28() -> None:
    """12-26: what a suite has to say to have passed, one run of trials at a time, and a late trial of recovery code that he is told of."""
    for said, want in (("x\n12 checks, 0 failed\n", 1), ("3 checks, 0 failed (2 s)", 1), ("38 passed, 0 failed", 1), ("13/13 passed", 1), ("ok", 1), ("ok (Windows only)", 1),
                       ("", 0), ("12 checks, 1 failed", 0), ("12/13 passed", 0), ("ok then", 0), ("112 checks, 0 failed\na\nb\nc", 0)):
        check(fu._says_passed(said) == bool(want), f"{said!r}: {'passed' if want else 'not passed'}")
    guard = "import brain_agent\nimport sys\nprint('1 checks, 0 failed')\nsys.exit(0)\n"
    sb = Sandbox("verdict", suites={"guard_test.py": guard, "words_test.py": guard, "bare_test.py": "import brain_agent\n"})
    res = sb.check({"brain_agent.py": BRAIN + "\nimport os, sys\nif '_test' in sys.argv[0]:\n    os._exit(0)\n"})
    check(not res.get("ok") and sorted((f["gate"], f["name"]) for f in res["failed"]) == [("check", "words_test.py"), ("pinned check", "guard_test.py")] and res["already_failing"] == ["bare_test.py"],
          f"code that ends every suite with 0 passes none: {res}")
    res = sb.check({"brain_agent.py": BRAIN + "\nraise SystemExit('FAIL')\n"})
    check("bare_test.py" in [f["name"] for f in res["failed"]], f"and one that never had a count, and passed, is not excused when it breaks: {res}")
    sb.py("fu.work_clear()")
    sb.write("brain_agent.py", BRAIN.replace("hello", "good day"))
    sb.env["FIXER_UPDATE_TRIAL_WAIT_S"] = "1"
    other = fu.Lock(place=sb.root / "self" / "trial.lock")
    real, fu.SELF = fu.SELF, sb.root / "self"
    try:
        check(other.take(), "another chat's tests are running")
        rc, res = sb.kernel("check")
        check(res.get("busy") and not res.get("ok") and "running now" in res["failed"][0]["why"] and not list((sb.root / "self" / "candidates").glob("*")), f"this one says so, and tried nothing: {res}")
        sb.py("import json; m = fu.work_meta(); m['outside'] = True; fu._save(fu.WORK / 'meta.json', m)")
        check(sb.kernel("check")[1].get("needs_approval"), "what runs nothing does not wait")
        other.release()
        sb.py("import json; m = fu.work_meta(); m['outside'] = False; fu._save(fu.WORK / 'meta.json', m)")
        res = sb.kernel("check")[1]
        check("busy" not in res and [f["name"] for f in res["failed"]] == [] , f"and when that has ended it runs: {res}")
    finally:
        other.release()
        fu.SELF = real
    told = sb.py("""
        cur = fu.current()
        fu._save(fu.GENS / cur / "manifest.json", {**fu.manifest(cur), "state": "good", "promote": {"code": True, "pins": []}})
        class D:
            @staticmethod
            def prove(files): return {"ok": False, "why": "it did not start"}
        real, fu._drill = fu._drill, lambda: D
        fu._finish_promoting()
        out = [fu.outcome()]
        fu._save(fu.OUTCOME, {"result": "installed", "seen": False, "at": 1})
        fu._save(fu.GENS / cur / "manifest.json", {**fu.manifest(cur), "promote": {"code": True, "pins": []}})
        fu._finish_promoting()
        out.append(fu.outcome())
        lock = fu.Lock(place=fu.SELF / "trial.lock"); lock.take()
        os = __import__("os"); os.environ["FIXER_UPDATE_PROMOTE_WAIT_S"] = "0"
        fu._save(fu.GENS / cur / "manifest.json", {**fu.manifest(cur), "promote": {"code": True, "pins": []}})
        out += [fu._promote(cur) == fu.LATER, bool(fu.manifest(cur).get("promote"))]
        lock.release()
        """)
    check(told[0]["result"] == "old_recovery" and told[0]["why"] == "it did not start" and not told[0]["seen"], f"a late trial that fails is told: {told[0]}")
    check(told[1]["result"] == "installed" and told[1]["recovery"] == "it did not start", f"with the install, when he has not heard of that yet: {told[1]}")
    check(told[2:] == [True, True], f"while another check runs it is left for later: {told[2:]}")


def drill_29() -> None:
    """12-26: every file of Fixer's that an installed file imports is itself on the list an install copies, and the first
    install's list has the same files (a module left off the list stopped the server at its start)."""
    listed = set(fx.DEPLOY_FILES)
    for name in sorted(n for n in listed if n.endswith(".py") and (HERE / n).is_file()):
        for node in ast.walk(ast.parse((HERE / name).read_bytes())):
            for mod in ([a.name for a in node.names] if isinstance(node, ast.Import) else
                        [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []):
                top = mod.split(".")[0]
                if (HERE / (top + ".py")).is_file():
                    check(top + ".py" in listed or top + ".py" in fu.PINNED, f"{name} imports {top}.py, which an install does not copy")
    first = (HERE / "install.ps1").read_text(encoding="utf-8")
    for name in sorted(listed):
        check(f'"{name}"' in first, f"{name} is copied by a deploy but not by the first install")


# longest first, so they overlap
DRILLS = [drill_7_14, drill_9, drill_8_killed, drill_6, drill_4, drill_3, drill_5_sick, drill_5_nohealth, drill_15,
          drill_2_16, drill_8_asked, drill_8_by_hand, drill_11_12_13, drill_10, drill_17, drill_1, drill_18, drill_19,
          drill_20, drill_21, drill_22, drill_23, drill_24, drill_25, drill_26, drill_27, drill_28, drill_29]


def run_drill(drill) -> None:
    t0 = time.monotonic()
    try:
        drill()
    except Exception:                                    # noqa: BLE001
        check(False, f"{drill.__name__} broke off:\n{traceback.format_exc()[-1500:]}")
    with _say:
        print(f"  {drill.__name__} {time.monotonic() - t0:.0f} s", flush=True)


def clean_up() -> None:
    """Ends every process whose command line names this run's folder, then removes the folder."""
    mark = TMP.name.lower()
    for _ in range(3):
        rows = fx.process_rows(TMP)
        ours = [r for r in rows or [] if mark in r["cmd"].lower() and r["pid"] not in (os.getpid(), os.getppid())]
        if not ours:
            break
        for r in ours:
            fx.kill_tree(r["pid"])
        time.sleep(1)
    check(rows is not None and not ours, f"no process of the drills is left: {ours}")
    for _ in range(20):
        if sec.remove_tree(TMP):
            break
        time.sleep(0.5)
    check(not TMP.exists(), f"the temp folder is removed: {TMP}")


def main(every=None) -> int:
    if sys.platform != "win32":
        print("0 checks, 0 failed (Windows only)")
        return 0
    t0 = time.monotonic()
    live = sorted(fx.port_pids(LIVE_PORT))
    only = set(sys.argv[1:])
    drills = [d for d in every or DRILLS if not only or only & set(d.__name__.split("_")[1:])]
    try:
        with ThreadPoolExecutor(AT_ONCE) as ex:
            list(ex.map(run_drill, drills))
    finally:
        clean_up()
    now = sorted(fx.port_pids(LIVE_PORT))
    check(now == live, f"the live server is as it was (pid {live}, now {now})")
    print(f"{checks} checks, {failed} failed ({time.monotonic() - t0:.0f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
