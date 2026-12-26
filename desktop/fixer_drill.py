"""fixer_drill: tries new recovery code, and a new way of sealing records, on throwaway folders (12-26).

Recovery code that was changed is never judged by itself. The recovery code in charge lays out small installs with a stand-in tray and
server, lets the NEW code work on them, and looks from outside at what became of them: which version answers, and whether every
file is one version's. The drills:

  start      Fixer starts through the new code's own start file
  good       a good version is installed, and answers
  broken     a version that falls over, one that fails its health check, and one whose chat does not answer, are installed: the
             version before is back
  probe      the new code's own test message is sent to the stand-in server, which is no chat: it must not call that an answer
  back       an installed version is undone
  cut-...    the power goes at each step of an install (CUTS): the next start puts it right

Where: ROOT/tmp/drill-<random>, behind the write wall (fixer_wall.py, as code on trial): whatever the new code does, it can write nowhere
else, and it is ended with all it started. Its own port and mutex; refused when either is the real one's (_safe).

sealing(): records made up for it, written with the code that runs now, opened and written again with the new code, must open with the
code that runs now: settings and logs, and through the classes and functions that write them for real, a chat, a piece of work, a project's
earlier state, a question, a kept skill, the list of tools, a connection, a placed file and a job in the background (so a new shape of one
is found as well as a new seal; NOT_TRIED names what is left out). When they don't, the change must bring seal_back.py, which is then run
on them, twice. What judges is the old code, laid down anew after the new code has run, so that the new one can't have touched it.

Standard library only."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import fixer_update as fu  # noqa: E402  (fixer_update._drill names the module it belongs to)

CUTS = ("staged", "swapping", "put", "probing", "reverting", "reverted", "confirmed")      # where an install can be cut off
UNITS = ("broken-crash", "back", "broken-mute", "broken-sick", *("cut-" + c for c in reversed(CUTS)), "good", "probe", "start")      # the longest first
NO_WINDOW = 0x08000000
LIVE_PORT, LIVE_MUTEX = int(fu.DEFAULT_PORT), fu.DEFAULT_MUTEX
# files that define stored records of their own which sealing() does not make up: whoever asks him about a change to one says so
NOT_TRIED = {"fixer_self.py": "the reading record and notes of a chat, and hand-overs, are not made up",
             "fixer_fetch.py": "the cards of fetched files are not made up",
             "fixer_knobs.py": "the record of changed settings is not made up",
             "skill_store.py": "the record of installed skills is not made up",
             "fixer_desktop.py": "the server's own records (voices, settings and more) are not made up: they need the running server",
             "fixerctl.py": "what a deploy seals or exports is not made up",
             "pair.py": "the list of paired phones is only tried as a sealed file, not through pair's own reader"}

TRAY = '''# a stand-in for the tray: holds the mutex, and runs the server in a job that ends with it
import os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import fixerctl
if not fixerctl.acquire_single(os.environ["FIXER_TRAY_MUTEX"]):
    sys.exit(0)
job = fixerctl.Job()
if "--no-autostart" not in sys.argv:
    job.add(subprocess.Popen([sys.executable, "-u", os.path.join(here, "fixer_desktop.py")], cwd=here, creationflags=0x08000000))
end = time.monotonic() + 240
while time.monotonic() < end and os.path.isfile(__file__):
    time.sleep(0.5)
'''
SERVER = '''# a stand-in for the server
import json, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
VERSION, MODE = @VERSION@, "@MODE@"
here = os.path.dirname(os.path.abspath(__file__))
if "--selfcheck" in sys.argv:
    sys.exit(0)
if MODE == "crash":
    sys.exit(1)
try:
    GEN = json.load(open(os.path.join(here, "self", "current.json"), encoding="utf-8")).get("gen")
except OSError:
    GEN = None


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
        self.say({"pid": os.getpid(), "busy": False, "waiting": 0, "gen": GEN, "version": VERSION} if self.path == "/local/state" else {})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.say({"ok": MODE != ("mute" if self.path == "/local/chat" else "sick"), "why": "on purpose"})
        if self.path == "/local/quit":
            threading.Timer(0.2, os._exit, (0,)).start()


threading.Timer(240, os._exit, (0,)).start()
ThreadingHTTPServer(("127.0.0.1", int(os.environ["FIXER_PORT"])), H).serve_forever()
'''


PROBE = '''# a stand-in for the test message: asks the stand-in server
import json, sys, urllib.request
port = sys.argv[sys.argv.index("--port") + 1]
print(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/local/chat", data=b"{}"), timeout=10).read().decode())
'''


def server(version: int, mode: str = "good") -> str:
    return SERVER.replace("@VERSION@", str(version)).replace("@MODE@", mode)


def _safe(home: Path, port: int, mutex: str) -> str:
    """"" = nothing of a drill in this folder can reach the real Fixer, else why it is not begun."""
    home = Path(os.path.realpath(home))
    if home == Path(os.path.realpath(fu.DEFAULT_HOME)) or not home.parent.name.startswith("drill-") or home.parents[1].name != "tmp":
        return f"{home} is no throwaway folder"
    if port == LIVE_PORT or not mutex.startswith("Local\\FixerDrill"):
        return "that is the port or the mutex of the real Fixer"
    return ""


# ------------------------------------------------------------------ from outside: the recovery code in charge

def prove(new: dict[str, bytes], units=UNITS) -> dict:
    """The new recovery code (its files by name) through the drills. {"ok", "why", "drills": {unit: "" or why it failed}}."""
    fu._fx()                                             # (the folder of this code is on the path from here on)
    import fixer_wall as wall
    wall.HOME = fu.ROOT
    lab = fu.ROOT / "tmp" / ("drill-" + os.urandom(4).hex())
    try:
        if why := wall.ready():
            return {"ok": False, "why": f"it could not be tried: {why}", "drills": {}}
        old = {p.name: p.read_bytes() for p in HERE.glob("*.py") if p.name in fu.KERNEL_FILES}
        lab.mkdir(parents=True)
        wall.open_trial(lab)
        with ThreadPoolExecutor(int(fu._knob("DRILLS", 7))) as ex:
            got = dict(zip(units, ex.map(lambda u: _one(wall, lab, u, old, new), units)))
    except Exception as e:                               # noqa: BLE001 - what can't be tried has not passed
        return {"ok": False, "why": f"it could not be tried ({type(e).__name__}: {e})", "drills": {}}
    finally:
        for _ in range(10):
            shutil.rmtree(lab, ignore_errors=True)
            if not lab.exists():
                break
            time.sleep(0.5)
    bad = {u: w for u, w in got.items() if w}
    fu._log("recovery code tried: " + ("all drills passed" if not bad else "; ".join(f"{u}: {w}" for u, w in bad.items())))
    return {"ok": not bad, "why": "; ".join(f"{u}: {w}" for u, w in bad.items())[:600], "drills": got}


def _port() -> int:
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            if (port := s.getsockname()[1]) != LIVE_PORT:
                return port


def _one(wall, lab: Path, unit: str, old: dict, new: dict) -> str:
    """One drill in a folder of its own. "" = passed."""
    home, port, mutex = lab / unit, _port(), f"Local\\FixerDrill{os.urandom(6).hex()}"
    if why := _safe(home, port, mutex):
        return why
    for name, files in (("old", old), ("new", new)):
        for n, data in files.items():
            fu._write(home / "self" / "kernels" / name / n, PROBE.encode() if n == "fixer_probe.py" else data)
            if name == "new":
                fu._write(home / "new" / n, data)
        fu._write(home / "self" / "kernels" / name / "fixer_probe.py", PROBE.encode())
        (home / "self" / "kernels" / name / "pins").mkdir(parents=True, exist_ok=True)
    for n, data in {**{k: v for k, v in new.items() if "/" not in k}, "tray.py": TRAY.encode(), "fixer_desktop.py": server(1).encode(),
                    "words.py": b"HELLO = 1\n"}.items():
        fu._write(home / n, data)
    (home / "tmp").mkdir(exist_ok=True)
    env = wall.environment(FIXER_HOME=str(home), FIXER_PORT=str(port), FIXER_TRAY_MUTEX=mutex, FIXER_PYTHON=fu._python(), FIXER_UPDATE_POPEN="1",
                           TEMP=str(home / "tmp"), TMP=str(home / "tmp"), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", FIXER_COMFY="0",
                           FIXER_UPDATE_BOOT_S=str(fu._knob("DRILL_BOOT_S", 20 if unit == "broken-crash" else 60)), FIXER_UPDATE_TRAY_S="40", FIXER_UPDATE_SETTLE_S="0",
                           FIXER_UPDATE_IDLE_S="20", FIXER_UPDATE_CALM_S="0.3", FIXER_UPDATE_HEALTH_S="30", FIXER_UPDATE_LAUNCH_WAIT_S="10", FIXER_UPDATE_SELFCHECK_S="60")
    with tempfile.TemporaryFile() as out:                # only the one that watches can write in it, not what is tried
        try:
            with wall.start([fu._python(), "-I", "-B", str(home / "self" / "kernels" / "old" / "fixer_drill.py"), "inside", unit], home, env,
                            stdout=out.fileno(), rank=wall.TRIAL) as run:
                if run.wait(fu._knob("DRILL_S", 400)) is None:
                    return "it did not end"
        except wall.Off as e:
            return f"it could not be tried: {e}"
        out.seek(0)
        said = out.read().decode("utf-8", "replace").strip().splitlines()
    return said[-1][6:].strip() if said and said[-1].startswith("DRILL:") else "it broke off"


# ------------------------------------------------------------------ inside the folder: still the recovery code in charge, watching

class _Failed(Exception):
    pass


def _inside(unit: str) -> None:
    home, new = fu.ROOT, fu.SELF / "kernels" / "new"
    if HERE != fu.SELF / "kernels" / "old" or (why := _safe(home, fu.PORT, fu._mutex())):
        raise _Failed(why or "wrong folder")
    fx = fu._fx()

    def run(args: list, cut: str = "", limit: float = 120) -> tuple[int, dict]:
        env = {**os.environ, **({"FIXER_UPDATE_CUT": cut} if cut else {})}
        said = home / "tmp" / "said.txt"
        with open(said, "wb") as f:                      # a file: what is left running would hold a pipe open
            try:
                rc = subprocess.run([fu._python(), "-I", "-B", *map(str, args)], cwd=str(home), env=env, stdin=subprocess.DEVNULL, stdout=f,
                                    stderr=subprocess.STDOUT, timeout=limit, creationflags=NO_WINDOW).returncode
            except subprocess.TimeoutExpired:
                raise _Failed(f"{args[1]} did not end") from None
        text = said.read_text(encoding="utf-8", errors="replace")
        for x in (text, *reversed(text.strip().splitlines())):
            try:
                if isinstance(d := json.loads(x), dict):
                    return rc, d
            except ValueError:
                pass
        return rc, {"said": text[-300:]}

    kernel = lambda *a, **k: run([new / "fixer_update.py", *a], **k)  # noqa: E731
    start = lambda: run([fu.SELF / "start.pyw", "launch"])  # noqa: E731
    look = lambda: {rel: hashlib.sha256((home / rel).read_bytes()).hexdigest() for rel in fu.managed(home)}  # noqa: E731

    def is_(version: int, files: dict, what: str) -> None:
        end = time.monotonic() + 60                      # (a PC that is busy is not a fault of the new code)
        while (st := fx.state(fu.PORT) or {}).get("version") != version and time.monotonic() < end:
            time.sleep(0.3)
        if st.get("version") != version:
            raise _Failed(f"{what}: version {version} does not answer")
        if (now := look()) != files:
            raise _Failed(f"{what}: the files are not one version's: " + ", ".join(sorted(k for k in {*now, *files} if now.get(k) != files.get(k)))[:200])

    def power_cut() -> None:
        for _ in range(4):
            rows = [r for r in fx.process_rows(home) or [] if str(home).lower() in r["cmd"].lower() and r["pid"] not in (os.getpid(), os.getppid())]
            if not rows:
                return
            for r in rows:
                fx.kill_tree(r["pid"])
            time.sleep(0.5)
        raise _Failed("something could not be ended")

    first = fu.adopt_owner(proven=True)                  # as an install is before the new recovery code comes to it
    (fu.SELF / "start.pyw").write_bytes(fu.start_text(new).encode())
    fu._save(fu.SELF / "kernel.json", {"now": "new", "before": None})
    one = look()
    rc, st = kernel("status")
    if rc or os.path.normcase(str(st.get("install"))) != os.path.normcase(str(home)):
        raise _Failed("the recovery code does not run, or works on another folder")
    start()
    is_(1, one, "start")
    if unit == "start":
        return
    if unit == "probe":
        _, said = run([home / "new" / "fixer_probe.py", "--home", home, "--port", fu.PORT, "--seconds", "20"])
        if not isinstance(said.get("ok"), bool) or said["ok"]:
            raise _Failed("the test message does not run, or calls a server without a chat good")
        return
    mode = {"broken-crash": "crash", "broken-sick": "sick", "broken-mute": "mute", "cut-reverting": "sick", "cut-reverted": "sick"}.get(unit, "good")
    fu.work_write("fixer_desktop.py", server(2, mode))
    fu.work_write("words.py", "HELLO = 2\n")
    fu.work_write("more.py", "NEW = 1\n")
    two = {**one, **{rel: hashlib.sha256(p.read_bytes()).hexdigest() for rel, p in fu.work_files().items()}}
    rc, chk = kernel("check")
    if rc or not chk.get("candidate"):
        raise _Failed("a good change does not pass the checks: " + json.dumps(chk)[:200])
    if unit.startswith("cut-"):
        cut = unit[4:]
        rc, _ = kernel("apply", chk["candidate"], cut=cut)
        if rc != 9:
            raise _Failed(f"the install did not stop at {cut}")
        power_cut()
        start()
        return is_(2, two, "after the power cut") if cut == "confirmed" else is_(1, one, "after the power cut")
    kernel("apply", chk["candidate"])
    if unit.startswith("broken-"):
        is_(1, one, "after a broken version")
        if fu.current() != first:
            raise _Failed("it does not say that the version before runs")
        return
    is_(2, two, "after an install")
    if unit == "back":
        kernel("back")
        is_(1, one, "after going back")


# ------------------------------------------------------------------ how records are sealed

RECORDS = r'''
import importlib, json, os, sys
from pathlib import Path
from types import SimpleNamespace as Thing
act, home = sys.argv[1], Path(sys.argv[2])
os.environ["FIXER_HOME"] = str(home)
import fixer_secure as sec
here = Path(__file__).resolve().parent
brain_memory, fixer_work, fixer_yes = (importlib.import_module(m) if (here / (m + ".py")).is_file() else None for m in ("brain_memory", "fixer_work", "fixer_yes"))
KEYS = [bytes(range(k, k + 32)) for k in (1, 2, 3)]
want = {"write": 1, "more": 2, "read": 2}[act]
text = lambda n, what: f"{what} {n} \u00e4\U0001f600 " + "x" * 5000 * n
plain = lambda p: json.loads(sec.read_text(p))
sealed = {"keys.json": "keys", "macros.json": "macros", ".fixer-private/library.json": "the library", "self/other.json": "questions", "self/reading.json": "notes"}


# more kinds. "write" notes which of them it made, and "more" (another version's drill, perhaps) makes and reads only those
FILES = {"skills": "brain_skills", "tools": "fixer_tools", "links": "fixer_links", "placed": "fixer_place", "jobs": "fixer_term"}
kinds = {}
told = home / "drill-kinds.json"
for kind, name in FILES.items():
    if not (here / (name + ".py")).is_file() or (act == "more" and not (told.is_file() and kind in json.loads(told.read_text()))):
        continue
    try:
        kinds[kind] = importlib.import_module(name)
    except ModuleNotFoundError as e:                     # (a folder that holds only part of Fixer)
        if act == "more" or (here / (e.name + ".py")).is_file():
            raise


def kept_skills():
    return kinds["skills"].Kept(home / "kept-skills", home / "self" / "skill-book.json")


def write_more(n):
    if "skills" in kinds:
        kept_skills().save("open", f"skill-{n}", f"job {n}", text(n, "steps")[:300], chat="c1")
    if "tools" in kinds:
        kinds["tools"]._set(f"tool{n}", {"now": f"{n}.0", "at": n, "before": []})
    if "links" in kinds:
        row = {"id": f"l{n}", "name": f"conn{n}", "mode": "default", "state": "on", "at": n, "needs": [], "url": f"https://{n}.invalid/"}
        kinds["links"]._change(lambda rows: rows + [row])
    if "placed" in kinds:
        kinds["placed"]._note("c1", f"item{n}", f"name {n}", {"to": f"there {n}"})
    if "jobs" in kinds:
        term = kinds["jobs"]
        boot, term.BOOT = term.BOOT, f"drill{n}"        # (as a start of the server that is over)
        term.JOBS["d"] = Thing(id=f"job{n}", slot="c1", label=f"label {n}", background=True, ended=False)
        try:
            term._note_down()
        finally:
            term.JOBS.clear()
            term.BOOT = boot


def look_more(n):
    each = range(1, n + 1)
    if "skills" in kinds:
        rows = kept_skills().rows("open")
        assert [x["name"] for x in rows] == [f"skill-{i}" for i in each] and all(text(i, "steps")[:300].strip() in x["text"] for i, x in zip(each, rows)), "a kept skill"
    if "tools" in kinds:
        assert kinds["tools"]._book() == {f"tool{i}": {"now": f"{i}.0", "at": i, "before": []} for i in each}, "the list of tools"
    if "links" in kinds:
        got = [(c["id"], c["name"], c["url"]) for c in kinds["links"]._all()]
        assert got == [(f"l{i}", f"conn{i}", f"https://{i}.invalid/") for i in each], "a connection"
    if "placed" in kinds:
        got = [(x["item"], x["name"], x["to"]) for x in kinds["placed"]._notes()]
        assert got == [(f"item{i}", f"name {i}", f"there {i}") for i in each], "what was placed"
    if "jobs" in kinds:
        f = kinds["jobs"]._list_file()
        was = f.read_bytes()
        said = kinds["jobs"].note("c1")                  # (reading it takes them off the list: it is put back as it was)
        f.write_bytes(was)
        assert all(f"job{i} ended" in said and f"label {i}" in said for i in each), "the jobs in the background"


def look(n):
    look_more(n)
    for rel, what in sealed.items():
        assert plain(sec.at(home, rel)) == {"v": text(n, what)}, rel
    for name in ("recipes.json", "wording.json"):
        assert sec.load_settings(home / name) == {"v": text(n, name)}, name
    assert "".join(text(i, "line") + "\n" for i in range(1, n + 1)) in sec.read_log(home / "server.log"), "the log"
    assert sec.open_str((home / "self" / "seal.txt").read_text(encoding="utf-8")) == text(n, "a sealed line"), "a sealed line"
    assert (sec.skills_folder(home) / "mine" / "SKILL.md").read_text(encoding="utf-8") == "how", "my skills"
    assert (sec.at(home, "models") / "m.bin").read_bytes() == b"weights", "the models"
    if brain_memory:
        disk = brain_memory.Disk(home / "self" / "memory")
        for i, key in enumerate(KEYS):
            assert disk.load(f"chat{i}", key, KEYS) == ({"v": text(n, "a chat")}, ""), "a chat"
        recs, rec = chat()
        assert not rec.locked and [m["text"] for m in rec.msgs] == [x["text"] for x in sent(n)], "what was said in a chat"
        done = [e for m in rec.msgs for e in rec.work.get(m["n"], [])]
        assert [(e["tool"], json.loads(e["args"])["q"], e["result"]) for e in done] == [("search_web", str(i), text(i, "found")) for i in range(1, n + 1)], "what a chat did"
        assert [s["v"]["id"] for s in rec.steps] == [f"step{i}" for i in range(1, n + 1)] == [s["v"]["id"] for s in recs.steps("real", {"default": KEYS[0]})], "the steps of a chat"
        assert [recs.look_back(rec, {"result": e["r"]})[0].count(text(1, "found")[:40]) for e in done[:1]] == [1], "looking back in a chat"
    if fixer_work:
        for i in range(1, n + 1):
            head = fixer_work.of_chat(f"slot{i}")
            s = fixer_work._open_session(head["id"])
            assert s["goal"] == text(i, "a goal") and s["asked"] == text(i, "asked") and head["state"] == "finished" and fixer_work.record(s), "a piece of work"
            assert fixer_work._head(s) == head, "the list of the work"
        fixer_work._AT["p1"] = "p1"
        kept = fixer_work.snaps("p1")
        assert [k["why"] for k in kept] == [f"why {i}" for i in range(1, n + 1)], "the earlier states of a project"
        for i, k in enumerate(kept, 1):
            assert fixer_work._get("p1", k["files"]["a.txt"][0]) == text(i, "a file").encode(), "a file of an earlier state"
        (home / "Projects" / "p1" / "a.txt").write_bytes(b"other")
        fixer_work.restore("p1", kept[0]["n"])
        assert (home / "Projects" / "p1" / "a.txt").read_bytes() == text(1, "a file").encode(), "going back in a project"
        if len(got := fixer_work.snaps("p1")) != n:      # (going back may keep how it was: not one of ours)
            sec.write_text(fixer_work._kept("p1") / "snaps.json", json.dumps({"snaps": got[:n]}))
    if fixer_yes:
        asks = [a for a in fixer_yes.open_asks("real")]
        assert sorted(a["text"] for a in asks) == [text(i, "a question") for i in range(1, n + 1)] and asks[0]["parts"][0]["do"] == "self", "a question"


def sent(n):
    return [{"role": r, "text": text(i, r), "id": f"{r}{i}", "rev": "1"} for i in range(1, n + 1) for r in ("user", "assistant")]


def chat():
    recs = brain_memory.Records()
    recs.disk = brain_memory.Disk(home / "self" / "memory")
    return recs, recs.enter("real", "default", "a phone", keys={"default": KEYS[0]}, opened=True)


def write_real(n):
    if brain_memory:
        recs, rec = chat()
        number = recs.sync(rec, sent(n))[-2]
        recs.kept(rec, number, "search_web", {"q": str(n)}, text(n, "found"), True)
        recs.step(rec, number, {"id": f"step{n}", "state": "done"}, {})
        recs.save(rec)
    if fixer_work:
        s = fixer_work.begin(Thing(slot=f"slot{n}", me=Thing(ask=text(n, "asked")), held=lambda: {}), {"self": True, "goal": text(n, "a goal")},
                             {"mode": "default", "phone": "", "model": "", "words": lambda name, data: ""})
        s["state"] = "finished"
        fixer_work._keep(s)
        fixer_work._AT["p1"] = "p1"
        (home / "Projects" / "p1").mkdir(parents=True, exist_ok=True)
        (home / "Projects" / "p1" / "a.txt").write_bytes(text(n, "a file").encode())
        fixer_work.snapshot("p1", f"why {n}")
    if fixer_yes:
        fixer_yes.ask("real", [{"do": "self", "kind": "install", "path": f"it {n}"}], text(n, "a question"), "it", [], [])


def write(n):
    for rel, what in sealed.items():
        sec.write_text(sec.at(home, rel), json.dumps({"v": text(n, what)}))
    for name in ("recipes.json", "wording.json"):
        sec.save_settings(home / name, json.dumps({"v": text(n, name)}), home)
    sec.append_log(home / "server.log", (text(n, "line") + "\n").encode("utf-8"))
    (home / "self" / "seal.txt").write_text(sec.seal_str(text(n, "a sealed line")), encoding="utf-8")
    if brain_memory:
        disk = brain_memory.Disk(home / "self" / "memory")
        for i, key in enumerate(KEYS):
            disk.save(f"chat{i}", key, {"v": text(n, "a chat")})
    write_real(n)
    write_more(n)
    if act == "write":
        told.write_text(json.dumps(sorted(kinds)))


if act == "write":
    (home / "self").mkdir(parents=True)
    (home / "models").mkdir()
    (home / "models" / "m.bin").write_bytes(b"weights")
    skill = sec.skills_folder(home) / "mine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("how", encoding="utf-8")
    (home / ".fixer-private").mkdir(exist_ok=True)
if act == "more":                                        # what the new version finds, it opens and writes its own way
    look(1)
if act != "read":
    sec.tuck(home)
    write(want)
    sec.seal_settings(home)
look(want)
print("ok")
'''


def sealing(new: dict[str, bytes], old: dict[str, bytes], bundles=(), old_bundles=()) -> dict:
    """The code of the change (files by name) beside the code that runs now. {}: records go on opening after a going-back;
    {"converter": True}: they do after its seal_back.py; {"why"}: they don't, so it is not to be installed."""
    if "fixer_secure.py" not in new or "fixer_secure.py" not in old:
        return {} if "fixer_secure.py" in new else {"why": "the part that seals the records is gone"}
    bed = fu._tmp("fixer-seal-")
    def lay(name: str, code: dict) -> str:
        for rel, data in code.items():
            if "/" not in rel:
                fu._write(bed / name / rel, data)
        # each with the drill it brings: code that names its own functions otherwise says there how it writes. The old one judges at the end
        fu._write(bed / name / "fixer_records_drill.py", (fu._const(code.get("fixer_drill.py", b""), "RECORDS") or RECORDS).encode("utf-8"))
        return name

    try:
        lay("new", new)
        lay("old", old)
        home = bed / "home"                              # (all that the two can write beside their own folder)
        home.mkdir()
        go = lambda code, act, b: fu._run_scratch(["-B", "fixer_records_drill.py", act, str(home)], bed / code, 180, b, [home])  # noqa: E731
        # the judge: laid down anew each time, after all that the new code ran, in a folder it could not know
        judge = lambda: go(lay("judge-" + os.urandom(6).hex(), old), "read", old_bundles)  # noqa: E731
        ok, out = go("old", "write", old_bundles)
        if not ok:
            return {"why": "records could not be made to try it on: " + fu._why(out)[-400:]}
        ok, out = go("new", "more", bundles)
        if not ok:
            return {"why": "with this change the records of today don't open: " + fu._why(out)[-400:]}
        if judge()[0]:
            return {}
        if "seal_back.py" not in new:
            return {"why": "after this change, the version before can't open what the new one writes. It must bring desktop/seal_back.py: run as "
                    "\"python seal_back.py <Fixer's folder>\", it turns every record there back into what the version before reads, ends with 0 "
                    "when all of it is done, and can be run again after it was cut off. self/update.lock is in use meanwhile and is no record. It can import the new fixer_secure beside it; "
                    "the folders in its HIDDEN list nothing until asked for with at()"}
        for turn in ("", " when it is run a second time"):
            with open(home / "self" / "update.lock", "a+b") as held:      # as the updater holds it while it goes back
                if sys.platform == "win32":
                    import msvcrt
                    held.seek(0)
                    msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
                ok, out = fu._run_scratch(["-B", "seal_back.py", str(home)], bed / "new", 300, bundles, [home])
            if not ok:
                return {"why": f"seal_back.py fails{turn}: " + fu._why(out)[-400:]}
            ok, out = judge()
            if not ok:
                return {"why": f"seal_back.py does not bring all records back{turn}: " + fu._why(out)[-400:]}
        return {"converter": True}
    finally:
        sec = fu._fx()._sec()
        for rel in sec.HIDDEN:
            sec.show_names(bed / "home" / rel)
        shutil.rmtree(bed, ignore_errors=True)


def main(args: list[str]) -> int:
    if len(args) != 2 or args[0] != "inside" or args[1] not in UNITS:
        print(__doc__.split("\n\n")[0])
        return 2
    try:
        _inside(args[1])
        why = ""
    except _Failed as e:
        why = str(e)
    except Exception as e:                               # noqa: BLE001
        why = f"{type(e).__name__}: {e}"[:300]
    print("DRILL:", " ".join(why.split()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
