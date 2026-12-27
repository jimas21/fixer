"""Checks of Erase Everything on the computer's side (12-26): it answers inside its time whatever hangs, never calls a thing erased that is
not, kills first, goes on after the answer and at the next start, and leaves alone what was made since. The engines are stand-ins; the
folders, the marks and the projects are real ones, in a throwaway place. No live Fixer, no internet.

    python desktop/run_tests.py erase"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import traceback
import types
from pathlib import Path

LAB = os.path.realpath(tempfile.mkdtemp(prefix="fixer-erase-test-"))
os.environ.update(FIXER_HOME=os.path.join(LAB, "install"), FIXER_COMFY="0", FIXER_GPU_VIDEO="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_desktop as fd  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_term as term  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall as wall  # noqa: E402
import fixer_work as fw  # noqa: E402

ROOT = Path(os.environ["FIXER_HOME"])
PROJECTS = "code projects of your other modes, or records of work that went on by itself"
WORK = "work that went on by itself: its plans, notes and reports"
checks = failed = 0
stopped = []
# never the real ones: they would end the engines of the Fixer that runs on this PC
fd.LLAMA.stop, fd.MEMORY.empty = lambda: stopped.append("chat model"), lambda why=None: True
fd.ENGINE.unload, fd.COMFY.stop, fd.SPEAKER.stop = lambda: stopped.append("helper"), lambda: stopped.append("pictures"), lambda: None
fd.ERASE_S = 6.0                                         # (its own 15 s, shortened: every part of it follows)


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", str(what)[:1500])


class swapped:
    """Attributes set for the length of a block: (object, name, value), ..."""

    def __init__(self, *what):
        self.what = what

    def __enter__(self):
        self.old = [(o, n, getattr(o, n)) for o, n, _ in self.what]
        for o, n, v in self.what:
            setattr(o, n, v)

    def __exit__(self, *_):
        for o, n, v in reversed(self.old):
            setattr(o, n, v)


def until(f, seconds=20) -> bool:
    end = time.monotonic() + seconds
    while not f() and time.monotonic() < end:
        time.sleep(0.05)
    return bool(f())


def forget() -> tuple[dict, float]:
    frames, began = [], time.monotonic()
    fd.job_forget({}, frames.append, threading.Event())
    check(len(frames) == 1 and frames[0]["forgot"] is True, f"one answer: {len(frames)}")
    return frames[0], time.monotonic() - began


def project(name: str, slot="chat:a", mode="open", files=("a.txt",)) -> tuple[fw.Work, str]:
    work = fw.Work(slot, mode, fs.Turn(slot, "do it", lambda f: None), lambda f: None, threading.Event(), held=dict)
    check("is made" in work.call("projects", {"action": "new", "name": name})[0], f"a project: {name}")
    for f in files:
        (fw._at(work.turn.pid) / f).write_text("x", encoding="utf-8")
    return work, work.turn.pid


def answer(chat: str, does) -> tuple[threading.Event, dict, list]:
    """An answer that is being written: `does(cancel)` in a thread of its own."""
    cancel, came = threading.Event(), []
    fd.brain_memory.RECORDS.gone_at.clear()              # (the erase of the case before is less than a minute ago)
    entry = fd._answer_begins(chat, cancel, "p1")

    def run():
        try:
            came.append(does(cancel))
        except Exception as e:                           # noqa: BLE001
            came.append(f"{type(e).__name__}: {e}")
        finally:
            fd._answer_ends(chat, entry)
    threading.Thread(target=fd.sec.marked(run), daemon=True).start()      # (as _run_side starts it)
    return cancel, entry, came


def lines() -> list[str]:
    return [x.split(" ", 2)[2] for x in fd.sec.read_log(fu.LOG, 1 << 30).splitlines() if " erase: " in x]      # (its lines are sealed)


def over() -> bool:
    return until(lambda: not fd.ERASE_NOTE.exists() and not any(t.name == "erase" for t in threading.enumerate()))


def case_nothing_in_the_way():
    _, pid = project("one")
    fd.MADE.append({"slot": "chat:a"})
    (ROOT / "server.log").write_text("words\n", encoding="utf-8")
    said, took = forget()
    check(said["left"] == [] and took < 4, f"all of it, at once: {said['left']} {took:.1f}")
    check(WORK in said["erased"] and "the log" in said["erased"] and "the chat model's memory of your conversations" in said["erased"], f"by name: {said['erased']}")
    check(not fd.MADE and pid not in fw._load()["projects"] and not fw._home(pid).exists() and not fw._kept(pid).exists(), "and it is")
    check(sorted(stopped) == ["chat model", "helper", "pictures"], f"each engine once: {stopped}")
    check("words" not in (ROOT / "server.log").read_text(encoding="utf-8"), "the log is empty")
    got = lines()
    check(got[0] == "erase: begins: 0 answers, 0 jobs, 1 projects" and got[-1].startswith(f"erase: {len(fd.ERASE_STEPS)} steps done, 0 left, "), f"two lines: {got}")
    check(not fd.ERASE_NOTE.exists() and not wall.ERASING.is_set(), "nothing is owed, and programs may start again")


def case_a_folder_that_hangs():
    let_go, inside, begun = threading.Event(), threading.Event(), []

    class Grant:
        def __init__(self, folder, cancel=None, run=None):
            inside.set()
            let_go.wait(60)

        def end(self):
            begun.append("shut")

    def does(cancel):
        term.start(["x"], "x", slot="chat:a", mode="default", pid="", cwd=ROOT, env={}, minutes=1, folders=["f"], cancel=cancel)
    with swapped((wall, "Grant", Grant), (wall, "ready", lambda: None), (wall, "start", lambda *a, **k: begun.append("program"))):
        answer("chat:a", does)
        check(inside.wait(5) and len(term.JOBS) == 1, "the job is known before its folder is open")
        said, took = forget()
        check(took <= fd.ERASE_S, f"inside its time: {took:.1f}")
        check({"an answer that is still stopping", "a program that is still stopping"} <= set(said["left"]) and len(said["left"]) == 2, f"both are named: {said['left']}")
        check(WORK in said["erased"] and not set(said["erased"]) & set(said["left"]), "the rest is done")
        check("jobs" in fd.sec.load_json_object(fd.ERASE_NOTE)["steps"], "and what is left is noted for the next start")
        let_go.set()
        check(over() and not term.JOBS and begun == ["shut"], f"it is finished afterwards, and no program began: {begun} {list(term.JOBS)}")
    check(any(x.startswith("erase: afterwards: 0 steps left") for x in lines()), f"which the log says: {lines()[-2:]}")


def case_a_state_that_hangs():
    _, pid = project("held", "chat:held")
    let_go, inside, real = threading.Event(), threading.Event(), fw._obj

    def obj(p, data):
        inside.set()
        let_go.wait(60)
        return real(p, data)

    def does(cancel):
        with term.held(fw._LOCK, "projects", cancel):
            return fw.snapshot(pid, "x", cancel=cancel)
    with swapped((fw, "_obj", obj)):
        _, _, came = answer("chat:held", does)
        check(inside.wait(5), "a state is being kept, with the lock")
        said, took = forget()
        check(took <= fd.ERASE_S, f"inside its time: {took:.1f}")
        check(PROJECTS in said["left"] and WORK not in said["erased"] and not any(x.startswith("code projects") for x in said["erased"]), f"not called erased: {said}")
        note = fd.sec.load_json_object(fd.ERASE_NOTE)
        check("projects" in note["steps"] and note["pids"] == [pid] and "chat:held" in note["slots"], f"noted: {note}")
        check(fd.sec.is_sealed(fd.ERASE_NOTE), "sealed")
        let_go.set()
    new, new_pid = project("made-since", "chat:b")
    check(over(), "it goes on by itself")
    check(came == ["Trouble: stopped"], f"the state is not finished: {came}")
    d = fw._load()
    check(pid not in d["projects"] and not fw._home(pid).exists() and not fw._kept(pid).exists(), "the project is gone")
    check(new_pid in d["projects"] and d["chats"] == {"chat:b": new_pid} and (fw._at(new_pid) / "a.txt").exists(), "one made since is not")
    try:
        fw.snapshot(pid, "late")
        check(False, "no state of a deleted project")
    except fw.Trouble:
        check(not fw._kept(pid).exists(), "of a deleted project nothing is kept")


def case_two_at_once():
    let_go, inside, ran = threading.Event(), threading.Event(), []

    def slow(*_):
        ran.append(1)
        inside.set()
        let_go.wait(60)
        return True
    got = []
    with swapped((fs, "forget_reading", slow)):
        t = threading.Thread(target=lambda: got.append(forget()))
        t.start()
        inside.wait(5)
        time.sleep(1)
        got.append(forget())
        t.join(20)
        check(len(got) == 2 and got[0][0] is got[1][0] and ran == [1], f"the second gets the answer of the first: {len(got)} {ran}")
        check(all(took <= fd.ERASE_S for _, took in got), f"both inside the time: {[x[1] for x in got]}")
        check(got[0][0]["left"] == ["what the chat read of its own code, and its notes about it"], f"what hangs is named, the rest is done: {got[0][0]['left']}")
        said, took = forget()                            # the step of the first hangs still
        check(took <= fd.ERASE_S and ran == [1] and len(said["left"]) == 1, f"nor is it begun twice: {ran} {said['left']}")
        let_go.set()
        check(over(), "done in the end")


def case_an_engine_that_starts():
    fd.COMFY.lock.acquire()
    try:
        said, took = forget()
        check(took <= fd.ERASE_S and said["left"] == ["the picture engine is still running"], f"its lock is not waited for: {took:.1f} {said['left']}")
        check(not any("engine" in x for x in said["erased"]), "nor is it called erased")
    finally:
        fd.COMFY.lock.release()
    check(over(), "done in the end")


def case_nothing_begins_meanwhile():
    _, pid = project("quiet")
    beside = Path(LAB) / "beside"
    beside.mkdir(exist_ok=True)
    wall.ERASING.set()
    try:
        for what, f in (("a folder", lambda: wall.Grant(beside)), ("a state", lambda: fw.snapshot(pid, "x")),
                        ("a program", lambda: term.start(["x"], "x", slot="s", mode="default", pid="", cwd=ROOT, env={}, minutes=1))):
            try:
                f()
                check(False, f"{what} begins")
            except (wall.Off, fw.Trouble) as e:
                check(str(e) == "stopped", f"{what}: {e}")
        check(not term.JOBS and not wall._low(wall._marked(beside)), "none of it is there")
    finally:
        wall.ERASING.clear()


def job(**k) -> term.Job:
    j = term.Job("x", "chat:a", "default", "", ROOT, True)
    j.run = types.SimpleNamespace(code=None, stop=k.get("stop", lambda: None))
    j.ear = types.SimpleNamespace(join=lambda t: None)
    term.JOBS[j.id] = j
    return j


def case_a_job_ends():
    ended, has, let_go = threading.Event(), threading.Event(), threading.Event()
    j = job(stop=ended.set)

    def holder():
        with j.lock:
            has.set()
            let_go.wait(20)
    threading.Thread(target=holder, daemon=True).start()
    has.wait(5)
    check(term.kill() == 1 and ended.wait(2), "its program is stopped while somebody has its lock")
    check(not term.forget(None, 0.3) and j.id in term.JOBS, "not over: it stays in the list")
    let_go.set()
    check(term.forget(None, 5) and not term.JOBS, "then it goes")
    shut, slow = threading.Event(), job()
    slow.grants = [types.SimpleNamespace(end=lambda: shut.wait(20))]
    check(slow.end("stopped", 0.3) is False and slow.lock.acquire(timeout=1), "its folders are shut without its lock")
    slow.lock.release()
    shut.set()
    check(slow.end("stopped", 5) and slow.ended == "stopped", "and that is waited for")

    def bad():
        raise ValueError
    odd = job()
    odd.grants = [types.SimpleNamespace(end=bad)]
    check(odd.end("stopped", 5), "it is over whatever goes wrong")
    term.forget(None)


def case_a_large_folder():
    big, book = Path(LAB) / "big", wall.HOME / "wall" / "open.json"
    for d in range(30):
        (big / f"d{d}").mkdir(parents=True)
        for f in range(80):
            (big / f"d{d}" / f"{f}.txt").touch()
    low = lambda p: wall._low(wall._marked(p))  # noqa: E731
    started, real = [], wall.subprocess.Popen

    def popen(argv, **k):
        started.append(real(argv, **k))
        return started[-1]
    with swapped((wall.subprocess, "Popen", popen)):
        g = wall.Grant(big, threading.Event())
        check(len(started) == 1 and low(big) and low(big / "d29" / "79.txt"), f"marked by a helper: {len(started)}")
        two = wall.Grant(big, threading.Event())
        check(len(started) == 1, "it is open already: not marked again")
        two.end()
        check(low(big), "and stays open for the first")
        g.end()
        check(len(started) == 2 and not wall.left_open(big) and not book.exists(), "shut by a helper too")
        # one that hangs is ended by Stop
        cancel = threading.Event()

        def hangs(argv, **k):
            started.append(real([argv[0], "-I", "-S", "-c", "import time; time.sleep(60)"], **k))
            return started[-1]
        with swapped((wall.subprocess, "Popen", hangs)):
            threading.Timer(0.5, cancel.set).start()
            began = time.monotonic()
            try:
                wall.Grant(big, cancel)
                check(False, "it was stopped")
            except wall.Off as e:
                check(str(e) == "stopped" and time.monotonic() - began < 5 and started[2].poll() is not None, f"Stop ends the helper: {e}")
            wall.ERASING.set()                           # (and the look after it, which hangs in this test as well)
            until(lambda: all(p.poll() is not None for p in started))
            time.sleep(0.3)
            wall.ERASING.clear()
        check(wall.shut_rest() and not book.exists() and not low(big), "what was not finished is shut at the next look")
        # an erase ends the shutting of a folder: it stays on the list, and is shut after it
        g = wall.Grant(big, threading.Event())
        wall.ERASING.set()
        try:
            g.end()
            check(False, "it goes on with it")
        except wall.Off:
            e = json.loads(book.read_text(encoding="utf-8"))
            check(list(e) == [os.path.normcase(big)] and not next(iter(e.values()))["by"], f"on the list, as nobody's: {e}")
        check(wall.shut_rest() and not book.exists() and not wall.left_open(big), "the erase itself shuts it")
        wall.ERASING.clear()
    stop = threading.Event()
    stop.set()
    try:
        wall.left_open(big, stop=stop)
        check(False, "it looks on")
    except wall.Off:
        check(True, "Stop ends a look")


def case_a_folder_in_use():
    _, pid = project("busy")
    home = fw._home(pid)
    said = []
    with open(home / "files" / "a.txt", "rb"), swapped((fu, "_log", said.append)):
        with fw._LOCK:
            check(not fw._drop(fw._load(), pid), "a program has a file of it open")
    check(any("could not be renamed" in x for x in said) and home.exists() and pid in fw._load()["projects"], f"which is said, and it stays in the list: {said}")
    # renamed, but not deleted in time: the name is known, and the next try does it
    with swapped((fw, "_wipe", lambda p, until=None: None)):
        check(fw.forget_all(5)[0] is False and not home.exists() and pid not in fw._load()["projects"], "its folder has its name no more")
    names = fd.sec.load_json_object(fw._gone_file())["gone"]
    check(names and all((ROOT / x).exists() and pid not in x and "busy" not in x for x in names), f"what is left of it is noted: {names}")
    check(fw.forget_all(5)[0] and not any((ROOT / x).exists() for x in names), "and goes")


def case_the_next_start():
    _, old = project("old", "chat:a")
    voice, late = fd.VOICES / "v1", fd.VOICES / "v2"
    fd.VOICES.mkdir(parents=True, exist_ok=True)
    voice.write_text("x", encoding="utf-8")
    at = time.time()
    os.utime(voice, (at - 10, at - 10))
    now = fd._erase_new(at=at, slots={"chat:a"}, pids={old})
    fd._erase_note(now, ["projects", "voices", "requests", "chat model"])
    check(fd.sec.load_json_object(fd.ERASE_NOTE)["steps"] == ["projects", "voices", "requests"], "an engine is not owed: it ended with the server")
    _, new = project("new", "chat:b")
    late.write_text("x", encoding="utf-8")
    os.utime(late, (at + 10, at + 10))
    with swapped((time, "time", lambda: at - 100)):
        fs.mark_outside("chat:a")
    with swapped((time, "time", lambda: at + 100)):
        fs.mark_outside("chat:b")
    fd._erase_owed()
    check(over(), "nothing is owed any more")
    check(old not in fw._load()["projects"] and new in fw._load()["projects"], "the old project goes, the new one stays")
    check(not voice.exists() and late.exists(), "voices too")
    check(not fs.is_outside("chat:a") and fs.is_outside("chat:b"), "and the mark of a new chat stays: it is still asked about")
    fd.ERASE_NOTE.write_text("{", encoding="utf-8")
    fd._erase_owed()
    check(True, "a note that can't be read stops no start")
    fd.ERASE_NOTE.unlink()


def writes_late(seconds: float):
    """An answer that goes on for so long after Stop, and leaves things behind as it ends."""
    def does(cancel):
        cancel.wait(60)
        time.sleep(seconds)
        fd.MADE.append({"slot": "chat:late"})
        fd.THOUGHTS["chat:late:x"] = (time.time(), "x")
        fs._keep_book("chat:late", {"files": {}})
        try:                                             # (while everything is erased none can be made)
            fw.Work("chat:late", "open", fs.Turn("chat:late", "x", lambda f: None), lambda f: None, threading.Event(), held=dict).call(
                "projects", {"action": "new", "name": "late"})
        except OSError:                                  # the erase took it away meanwhile
            pass
    return does


def left_behind() -> list:
    book = fs._book_file()
    return [*fd.MADE, *fd.THOUGHTS, *(k for k in (fd.sec.load_json_object(book) if book.exists() else {}) if k == "chat:late"),
            *(p for p in fw._load()["projects"].values() if p["name"] == "late")]


def case_an_answer_that_ends_late():
    project("before", "chat:late")
    # in time for the erasing to be done again: nothing is left, and nothing named
    _, entry, came = answer("chat:late", writes_late(fd.ERASE_S / 3 + 0.2))
    said, took = forget()
    check(entry["done"].is_set() and came == [None] and took <= fd.ERASE_S, f"it ended meanwhile: {came} {took:.1f}")
    check(said["left"] == [] and left_behind() == [], f"what it left is gone: {said['left']} {left_behind()}")
    # beside a step that hangs: that one can't be done again in time, so the answer is named
    real = fs.forget_reading
    with swapped((fs, "forget_reading", lambda *a: (time.sleep(fd.ERASE_S * 0.6), real(*a))[1])):
        answer("chat:late", writes_late(fd.ERASE_S / 3 + 0.2))
        said, took = forget()
        check("an answer that is still stopping" in said["left"] and took <= fd.ERASE_S, f"named: {said['left']} {took:.1f}")
        check(over() and left_behind() == [], f"and taken up: {left_behind()}")
    # after the answer to the phone, when there is a new chat already
    _, entry, came = answer("chat:late", writes_late(fd.ERASE_S + 1))
    said, took = forget()
    check(said["left"] == ["an answer that is still stopping"] and not entry["done"].is_set(), f"named: {said['left']}")
    check(fd.sec.load_json_object(fd.ERASE_NOTE)["late"] == ["chat:late"], "its chat is noted")
    fd.MADE.append({"slot": "chat:new"})
    _, new = project("new-one", "chat:new")
    check(over() and came == [None], f"it is waited for: {came}")
    check(left_behind() == [{"slot": "chat:new"}] and new in fw._load()["projects"], f"what it left goes, the new chat's stays: {left_behind()}")
    fd.MADE.clear()
    # the server ends before the answer does
    now = fd._erase_new(late=[("chat:late", {})])
    now["at"] = time.time()
    fd._erase_note(now, ["answers"])
    writes_late(0)(types.SimpleNamespace(wait=lambda s: None))
    fd._erase_owed()
    check(over() and left_behind() == [], f"the next start takes it up: {left_behind()}")


def case_what_a_late_answer_saves():
    """A voice and a change hand-over name no chat: the answer's mark says that they are from before the erase."""
    handed = fu.SELF / "handover"
    saved = lambda: (sorted(json.loads(fd.sec.read_text(p))["name"] for p in fd.VOICES.glob("*.voice")), sorted(p.name for p in handed.glob("*")))  # noqa: E731

    def saves(name, after):
        def does(cancel):
            time.sleep(after)
            said = []
            for do in (lambda: fd._new_voice(name, "", "", []), lambda: fd.sec.write_text(handed / f"{name}.sealed", "a change")):
                try:
                    do()
                    said.append("saved")
                except fd.sec.Erased:
                    said.append("refused")
            return said
        return does
    with swapped((fd, "_save_speech", lambda **k: None)):
        _, entry, came = answer("chat:late", saves("early", 0))
        check(until(entry["done"].is_set) and came == [["saved"] * 2] and saved() == (["early"], ["early.sealed"]), f"an answer saves them: {came} {saved()}")
        _, late, came = answer("chat:late", saves("late", fd.ERASE_S + 1))
        said, _ = forget()
        check(saved() == ([], []) and not late["done"].is_set(), f"erased: {saved()}")
        _, new, came_new = answer("chat:new", saves("new", 0))
        check(until(new["done"].is_set) and came_new == [["saved"] * 2], f"what begins after it saves as ever: {came_new}")
        check(over() and came == [["refused"] * 2] and saved() == (["new"], ["new.sealed"]), f"the late one leaves nothing, the new ones stay: {came} {saved()}")
        # an erase that begins while the file is being written
        real = os.replace

        def cut(a, b):
            real(a, b)
            fd.sec.erase_begins()
        with swapped((fd.sec.os, "replace", cut)):
            check(fd.sec.marked(saves("between", 0))(None) == ["refused"] * 2, "it is taken away again")
        check(saved() == (["new"], ["new.sealed"]), f"and nothing else is: {saved()}")
        # everything else is still written: notes that all chats share
        fd.sec.marked(fd.sec.write_text, -1)(ROOT / "shared.json", "{}")
        check(fd.sec.read_text(ROOT / "shared.json") == "{}", "a late answer can still end properly")
    # the mark is given by the server itself, before a job waits for a thread
    import asyncio
    seen, job = [], types.SimpleNamespace(op="mark-test", payload={}, cancel=threading.Event(), publish=lambda o: None, over=threading.Event())

    async def run():
        task = asyncio.ensure_future(fd._run_side(job))
        await asyncio.sleep(0.2)
        fd.sec.erase_begins()
        await task
    fd.JOBS["mark-test"] = lambda p, emit, cancel: (seen.append(fd.sec.before_erase()), time.sleep(0.5), seen.append(fd.sec.before_erase()))
    try:
        with swapped((fd.QUEUE, "_finished", lambda j, e: seen.append(e))):
            asyncio.run(run())
    finally:
        del fd.JOBS["mark-test"]
    check(seen == [False, True, None], f"a chat's job carries it: {seen}")


def case_a_late_answer_asks_for_a_voice():
    lined = []
    p = {"slot": "chat:late", "_phone": "one", "_loop": None}
    with swapped((fd, "_maker_missing", lambda: ""), (fd.QUEUE, "submit", lambda job, loop: lined.append(job))):
        late = fd.sec.marked(fd._voices_tool)
        fd.sec.erase_begins()
        try:
            late({"action": "design", "description": "a pirate"}, p, lined.append)
            check(False, "it is refused")
        except fd.UserFacing:
            check(not lined, "nothing is lined up")
    # one that was lined up as the erase began
    check(fd.sec.marked(fd.job_voice, fd.sec.mark() - 1)({"slot": "chat:late", "description": "a pirate"}, lined.append, threading.Event()) is None and not lined, "nor does it start")


def case_what_a_late_answer_replaced():
    """A file of his that a late answer replaced is kept for taking back: of an erased chat that goes too. What a newer answer replaced
    stays, in the same chat too. The mark is the answer's, also in a thread that carries out his yes."""
    kept = [fd.fixer_place._kept() / n for n in ("a", "b", "c", "d")]
    env = fd._HandsEnv()
    fd.sec.erase_begins()
    for p, slot, before, his in zip(kept, ("chat:late", "chat:new", "chat:late", "chat:late"), (True, False, False, False), (None, None, None, env)):
        p.write_text("x", encoding="utf-8")
        note = lambda p=p, slot=slot, his=his: fd.fixer_place._note(slot, "", "n", {"files": [[str(ROOT / "x"), 1, 1, str(p)]]}, his)  # noqa: E731
        fd.sec.marked(note, fd.sec.mark() - before)()
    check(fd.fixer_place.forget({"chat:late"}, kept=True) and [p.exists() for p in kept] == [False, True, True, False], f"only those: {[p.exists() for p in kept]}")
    check(fd.fixer_place.forget({"chat:new"}) and kept[1].exists(), "deleting a chat leaves his file for its month")
    fd.fixer_place.forget(None)


def case_work_that_ends_late():
    live = types.SimpleNamespace(cancel=threading.Event(), s={"slot": "chat:late", "state": "running", "job": "j", "id": "s1"})
    fw.LIVE["s1"] = live

    def ends():
        writes_late(fd.ERASE_S + 1)(live.cancel)
        fw.LIVE.pop("s1")
    threading.Thread(target=ends, daemon=True).start()
    said, _ = forget()
    check(live.cancel.is_set() and said["left"] == ["an answer that is still stopping"], f"told to stop, and named: {said['left']}")
    check(over() and not fw.LIVE and left_behind() == [], f"and taken up: {left_behind()}")


def case_a_lock_that_hangs():
    let_go = threading.Event()
    cancel, _, _ = answer("chat:a", lambda c: c.wait(60))
    has = threading.Event()

    def holder():
        with fd.ANSWERS_LOCK:
            has.set()
            let_go.wait(60)
    threading.Thread(target=holder, daemon=True).start()
    has.wait(5)
    said, took = forget()
    check(took <= fd.ERASE_S and cancel.is_set() and not wall.ERASING.is_set(), f"it is not waited for, and answers stop all the same: {took:.1f}")
    check(said["left"] == ["an answer that is still stopping"], f"named: {said['left']}")
    let_go.set()
    check(over(), "done in the end")
    prog = types.SimpleNamespace(proc=types.SimpleNamespace(poll=lambda: 0 if let_go.is_set() else None), end=lambda: None)
    let_go.clear()
    with swapped((fd.SPEAKER, "prog", prog), (fd.SPEAKER, "stop", lambda: let_go.wait(60))):
        said, took = forget()
        check(took <= fd.ERASE_S and said["left"] == ["the speaker is still running", "voices you made, with their recordings"], f"nor is the speaker, which the voices wait for: {took:.1f} {said['left']}")
        let_go.set()
        check(over(), "done in the end")


def case_only_what_is_older():
    fs._keep_book("chat:old", {"files": {}})
    at = time.time()
    time.sleep(0.05)
    fs._keep_book("chat:new", {"files": {}})
    check(fs.forget_reading(at) and list(fd.sec.load_json_object(fs._book_file())) == ["chat:new"], "a later try leaves what a new chat read")
    fs._book_file().write_text("{", encoding="utf-8")
    check(fs.forget_reading(at) and not fs._book_file().exists(), "one that can't be read goes")
    check(fs.forget_reading(at) and fs.forget_reading(), "nothing there is fine")


def case_a_start_that_is_under_way():
    ended = threading.Event()
    proc = types.SimpleNamespace(poll=lambda: 0 if ended.is_set() else None, kill=ended.set)
    fd.COMFY.lock.acquire()
    try:
        said, _ = forget()
        check(said["left"] == ["the picture engine is still running"], f"named: {said['left']}")
        fd.COMFY.proc = proc                             # its process is there only now
        check(ended.wait(5), "it is ended")
    finally:
        fd.COMFY.lock.release()
    check(over(), "and that is waited for")
    new = types.SimpleNamespace(poll=lambda: None, kill=lambda: check(False, "one started since is let be"))
    with swapped((fd.COMFY, "proc", new)):
        check(fd._erase_pictures(fd._erase_new(had={"COMFY": proc}), True), "a later try has nothing to do")
    # one that did not end is tried again, not called done
    stays = types.SimpleNamespace(poll=lambda: None, kill=lambda: None)
    now = fd._erase_new(had={"COMFY": None})
    with swapped((fd.COMFY, "proc", stays)):
        check(not fd._erase_pictures(now, False) and now["had"]["COMFY"] is stays and not fd._erase_pictures(now, True), "still running: not done")
    fd.COMFY.proc = None


# stands in for browser_service.py: it proves its key, and a program below it (as Chromium is) holds a file of the folder
BROWSER = """import hashlib, hmac, os, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
key = sys.stdin.readline().split()[0]          # (its key; the VPN's door follows)
page = os.path.join(os.environ["TEMP"], "page")
subprocess.Popen([sys.executable, "-c", "import sys, time; f = open(sys.argv[1], 'w'); f.write('words of a page'); f.flush(); time.sleep(120)", page])
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        said = hmac.new(key.encode(), self.headers.get("X-Fixer-Nonce", "").encode(), hashlib.sha256).hexdigest()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(('{"proof": "%s"}' % said).encode())
    def log_message(self, *a):
        pass
HTTPServer(("127.0.0.1", int(os.environ["FIXER_BROWSER_PORT"])), H).serve_forever()
"""
OF_BROWSER = ("the built-in browser, with the pages it held", "the built-in browser is still running", "files in the built-in browser's folder")


def case_the_browser():
    script = Path(LAB) / "browser.py"
    script.write_text(BROWSER, encoding="utf-8")
    b, there = fd.BROWSER, lambda: any(p.name == "page" and p.stat().st_size for p in fd.BROWSER_PRIVATE.rglob("*"))
    with swapped((fd, "BROWSER_SCRIPT", script), (b, "_ok", True)):
        b.ensure()
        first = b.proc
        check(b.running() and until(there), "it runs, and a program below it holds a file")
        said, took = forget()
        check(said["left"] == [] and OF_BROWSER[0] in said["erased"] and took <= fd.ERASE_S, f"erased, by name: {said} {took:.1f}")
        check(first.poll() is not None and b.proc is None and not fd.BROWSER_PRIVATE.exists(), "it is ended, and its folder is gone")
        b.ensure()
        check(b.running() and b.proc is not first and until(there), "it starts again at its next use")
        wall.ERASING.set()
        try:
            check(b.stop() and not fd.BROWSER_PRIVATE.exists(), "stopped")
            b.ensure()
            check(False, "it starts while everything is erased")
        except fd.UserFacing:
            check(b.proc is None and not fd.BROWSER_PRIVATE.exists(), "it does not start while everything is erased")
        finally:
            wall.ERASING.clear()
        # an answer from before an erase, once the erase is over
        late = fd.sec.marked(b.ensure)
        fd.sec.erase_begins()
        for what in ("nor does a late answer start it", "or use the one of a newer answer"):
            try:
                late()
                check(False, what)
            except fd.UserFacing:
                pass
            if b.proc is None:
                b.ensure()
        check(b.stop(), "stopped again")
        # a normal stop of the server
        b.ensure()
        check(until(there), "it runs again")
        with swapped((fd.LLAMA, "stop_for_good", lambda: None), (fd.WORKER, "stop", lambda: None)):
            fd._shutdown_cleanup()
        check(b.proc is None and not fd.BROWSER_PRIVATE.exists(), "the server's own stop ends it and takes its folder along")
    check(b.stop() and b.stop(), "nothing there is fine")


def case_a_browser_that_stays():
    b = fd.BROWSER
    # a file that a program holds: named as that, and taken up after the answer
    fd.BROWSER_PRIVATE.mkdir(parents=True)
    held = open(fd.BROWSER_PRIVATE / "page", "w")
    try:
        said, took = forget()
        check(said["left"] == [OF_BROWSER[2]] and OF_BROWSER[0] not in said["erased"] and took <= fd.ERASE_S, f"named: {said['left']} {took:.1f}")
    finally:
        held.close()
    check(over() and not fd.BROWSER_PRIVATE.exists(), "and gone afterwards")
    # a start that is under way: its lock is not waited for, its process is ended as soon as it is there
    ended = threading.Event()
    proc = types.SimpleNamespace(poll=lambda: 0 if ended.is_set() else None, kill=ended.set, wait=lambda t: 0)
    b.lock.acquire()
    try:
        said, took = forget()
        check(said["left"] == [OF_BROWSER[2]] and took <= fd.ERASE_S, f"named: {said['left']} {took:.1f}")
        b.proc = proc
        check(ended.wait(5), "it is ended")
    finally:
        b.lock.release()
    check(over() and b.proc is None, "and that is waited for")
    # a later try leaves one that was started since, and takes only what is older
    new = types.SimpleNamespace(poll=lambda: None, kill=lambda: check(False, "one started since is let be"))
    now = fd._erase_new(at=time.time() - 60, had={"BROWSER": proc})
    fd.BROWSER_PRIVATE.mkdir(parents=True)
    for n, at in (("old", now["at"] - 10), ("new", now["at"] + 10)):
        (fd.BROWSER_PRIVATE / n).write_text("x", encoding="utf-8")
        os.utime(fd.BROWSER_PRIVATE / n, (at, at))
    with swapped((b, "proc", new)):
        check(fd._erase_browser(now, True) and [p.name for p in fd.BROWSER_PRIVATE.iterdir()] == ["new"], "only what is older goes")
    # one that does not end is not called done
    def stays(t):
        raise fd.subprocess.TimeoutExpired("x", t)
    with swapped((b, "proc", types.SimpleNamespace(poll=lambda: None, kill=lambda: None, wait=stays))):
        check(not b.stop() and b.running(), "still running: not done")
    check(b.stop() and not fd.BROWSER_PRIVATE.exists(), "then it is")


def case_a_leftover():
    first, one = project("first", "chat:1", "default", ())
    second, two = project("second", "chat:2", "default")
    real, odd, stuck = fw._wipe, fw._at(one) / "odd.", []
    open("\\\\?\\" + str(odd), "w").close()              # a name Windows takes only when it is written out in full

    def wipe(p, until=None):
        if not stuck or not str(p).endswith(tuple(stuck)):
            real(p, until)
    check("with every earlier state" in first._gone(one) and fw._leftovers() == [], "a file with an odd name goes too")
    third, three = project("third", "chat:3", "default")
    with swapped((fw, "_wipe", lambda p, until=None: None)):
        said = third._gone(three)
    check("is gone" in said and "next start" in said and three not in fw._load()["projects"], f"off the list, and what is left is said: {said}")
    stuck[:] = [x.rsplit("/", 1)[-1] for x in fd.sec.load_json_object(fw._gone_file())["gone"]]
    check(len(stuck) == 2 and [x["pid"] for x in fw._leftovers()] == [three] * 2, f"whose it is, is known: {stuck}")
    with swapped((fw, "_wipe", wipe)):
        said = second._gone(two)
        check(said == "second is gone, with every earlier state of it." and two not in fw._load()["projects"], f"another project's delete is not failed by it: {said}")
        project("sealed", "chat:4")
        check(fw.forget_chats({"chat:4"}), "nor a chat's")
        project("sealed", "chat:4")
        check(fw.forget_all(5)[0], "nor an erase of the sealed ones")
        # but what is left of a sealed one counts, for its own chat and for the erase
        project("sealed", "chat:5")
        with swapped((fw, "_wipe", lambda p, until=None: None)):
            check(not fw.forget_chats({"chat:5"}) and not fw.forget_chats({"chat:5"}), "its own chat is not called clean")
            check(fw.forget_chats({"chat:6"}) and not fw.forget_all(5)[0], "another is; the erase is not")
        check(fw.forget_all(5)[0], "until it is gone")
    check(len(fw._leftovers()) == 2, "the first is still there")
    fd._erase_owed()
    check(until(lambda: not fw._leftovers()) and not any((ROOT / "Projects").iterdir()), "the next start deletes it")
    # one that a program holds stays with its chat, so that the next try finds it
    _, held = project("held", "chat:7")
    with open(fw._at(held) / "a.txt", "rb"):
        check(not fw.forget_chats({"chat:7"}) and fw._load()["projects"][held]["slots"] == ["chat:7"], "it stays on the list, with its chat")
    check(fw.forget_chats({"chat:7"}) and held not in fw._load()["projects"], "and goes with the next try")


def case_no_plain_leftovers():
    """12-27: the voice engines' folders, the folders of the connections' programs, the kept files and the list of skills."""
    import _winapi

    def put(*rels: str, at: float = 0) -> list[Path]:
        made = []
        for rel in rels:
            f = ROOT / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x", encoding="utf-8")
            if at:
                os.utime(f, (at, at))
            made.append(f)
        return made
    far = Path(LAB) / "far"
    far.mkdir(exist_ok=True)
    (far / "his.txt").write_text("x", encoding="utf-8")
    os.utime(far / "his.txt", (1000, 1000))
    stays = put("voice/kokoro/venv/a", "voice/kokoro/model/voices/af.pt", "voice/voxcpm/model/w.bin", "voice/kokoro/inno/model.safetensors", "voice/kokoro/cache/c", "voice/kokoro/home/AppData/a.log", "voice/kokoro/notes.txt", "voice/env.ps1", "voice/kokoro_run.py")
    goes = put("voice/voices/1.voice", "voice/kokoro/tmp/said.wav", "voice/kokoro/out/b.wav", "voice/kokoro/run.log",
               "voice/voxcpm/tmp/t", "voice/trials/sample.wav", "voice/setup.log", "self/rooms/one/work/page.html", "self/undo/replaced")
    cache = put(str((fd.STORE.cache / "catalogue.json").relative_to(ROOT)))
    _winapi.CreateJunction(str(far), str(ROOT / "self/rooms/one/away"))
    said, _ = forget()
    check(said["left"] == [], f"all of it: {said['left']}")
    check(all(f.is_file() for f in stays), f"the engines' programs and models stay: {[str(f) for f in stays if not f.is_file()]}")
    check(not any(f.exists() for f in goes), f"what they made and everything else under voice/ goes: {[str(f) for f in goes if f.exists()]}")
    check(not (ROOT / "self/rooms").exists() and not (ROOT / "self/undo").exists() and not cache[0].exists(), "rooms, kept files and the list of skills")
    check((far / "his.txt").is_file(), "a link in a room is not followed")
    # a later try takes what is older, and only that
    at = time.time() - 60
    old = put("voice/kokoro/tmp/old", "self/rooms/two/work/old", "self/undo/old", str((fd.STORE.cache / "old.json").relative_to(ROOT)), at=at - 10)
    new = put("voice/kokoro/tmp/new", "self/rooms/two/work/new", "self/undo/new", str((fd.STORE.cache / "new.json").relative_to(ROOT)), at=at + 10)
    _winapi.CreateJunction(str(far), str(ROOT / "self/rooms/two/away"))
    fd.sec.hide_names(ROOT / "self/undo")
    now = fd._erase_new(at=at, slots=set(), pids=set())
    check(all([fd.ERASE_STEPS[n][0](now, 5.0, True) for n in ("voices", "fetched")]), "the later try is done")
    check(not any(f.exists() for f in old) and all(f.is_file() for f in new), f"older only: {[str(f) for f in old if f.exists()]}")
    check((far / "his.txt").is_file(), "nor then")
    fd.sec.show_names(ROOT / "self/undo")
    os.rmdir(ROOT / "self/rooms/two/away")


def main() -> int:
    for d in ("run", "self", "tools", "tmp", "Projects"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    try:
        want = sys.argv[1:]
        for name, case in list(globals().items()):
            if name.startswith("case_") and (not want or any(w in name for w in want)):
                began = time.monotonic()
                try:
                    case()
                except Exception as e:                   # noqa: BLE001
                    check(False, f"{name}: {type(e).__name__}: {e} {traceback.format_exc()[-900:]}")
                print(f"{name}: {time.monotonic() - began:.1f} s")
    finally:
        for d in ("run", "work"):                        # (hidden ones can't be listed, so not deleted either)
            fd.sec.show_names(ROOT / d)
        fw._wipe(Path(LAB))
    check(not os.path.exists(LAB), f"nothing is left behind: {[str(p) for p in Path(LAB).rglob('*')][:5]}")
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    done = main()
    sys.stdout.flush()
    os._exit(done)
