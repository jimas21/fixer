"""Checks of work that goes on by itself (fixer_work.Session and its half in fixer_desktop). The model is a script; the box is the real
test runner without the box around it (box_test.py tries the real one). No network, no GPU.

    python desktop/run_tests.py work_session"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-session-test-")
os.environ.update(FIXER_HOME=TMP, FIXER_PYTHON=sys.executable, FIXER_COMFY="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_box as box  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_work as fw  # noqa: E402
import fixer_yes  # noqa: E402

checks = failed = 0
ROOT = Path(TMP)
GOOD = "def two():\n    return 2\n"
TEST = "import unittest, tool\nclass T(unittest.TestCase):\n    def test_two(self): self.assertEqual(tool.two(), 2)\n"


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def run(pid, home, argv, *, minutes=5, memory_gb=2, disk_mb=1024, cancel=None, feed=b""):
    """The test runner itself, outside the box: only code written in this file goes through it."""
    runner, files, tmp = ROOT / "fxtest.py", home / "files", home / "tmp"
    runner.write_text(box.TESTS, encoding="utf-8")
    report = tmp / "report.json"
    report.unlink(missing_ok=True)
    env = {**os.environ, "TEMP": str(tmp), "FIXER_BOX_REPORT": str(report), "PYTHONPATH": f"{files};{home / 'pkgs' / 'on'}", "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, *(str(runner) if a == box.tester() else a for a in argv)], cwd=files, env=env, input=feed, capture_output=True, timeout=60)
    got = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    return box.Ran(r.returncode, "exit", 0.1, (r.stdout + r.stderr).decode("utf-8", "replace").replace("\r\n", "\n"), 0, got)


class Env:
    """The server's side. `script`: what the model does, round by round: a list of calls, or words. When it is used up it says nothing."""

    def __init__(self, script, knobs=None):
        self.script, self.knobs, self.waited, self.asked = list(script), {"work_restart_s": 0, "work_wait_minutes": 0.02, **(knobs or {})}, 0.0, []
        self.quit = False

    def tune(self, name, default):
        return self.knobs.get(name, default)

    def quitting(self):
        return self.quit

    def window(self):
        return self.knobs.get("window", 60_000)

    def search(self, q):
        return "1. A page\nhttps://found.example/a\nwords"

    def read(self, url):
        return "page https://handed.example/x"

    def hands(self, emit):
        return type("Hands", (), {"tune": self.tune, "free": staticmethod(lambda: 10 ** 12), "start": staticmethod(lambda card: False)})()

    def ask(self, msgs, tools, closed, cancel, status):
        self.asked.append((msgs, [t["function"]["name"] for t in tools]))
        step = self.script.pop(0) if self.script else ""
        if callable(step):
            step = step(msgs)
        if isinstance(step, str):
            return step, [], ""
        return "", [{"id": f"c{len(self.asked)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)], ""


class Server:
    """What a chat gets from fixer_desktop, without it."""

    def __init__(self, slot="chat:a", mode="default"):
        self.about = {"mode": mode, "phone": "me", "model": None, "words": lambda n, d: d.decode()}
        self.went, self.stopped = [], []

    def go_on(self, s, old):
        self.went.append((s["id"], old))

    def stop(self, job):
        self.stopped.append(job)


def chat(slot="chat:a", ask="please build it", held=None, mode="default"):
    frames = []
    hear = lambda f: None if f["t"] == "_asked" else frames.append(f)  # noqa: E731   (that a question was shown is not a frame for the phone)
    me = fs.Turn(slot, ask, hear)
    w = fw.Work(slot, mode, me, hear, threading.Event(), held=lambda: held or {}, moved=True)
    w.start = Server(slot, mode)
    w.frames = frames
    return w


def begin(w, **a):
    said = w.call("start_work", {"goal": "a tool that gives two", "project": "tool", "documents": [], **a})[0]
    return said, (w.start.went[-1][0] if w.start.went else None)


def go(sid, script, cancel=None, **knobs):
    env, frames = Env(script, knobs), []
    fw.go(sid, env, frames.append, cancel or threading.Event())
    return env, frames, fw._open_session(sid)


def step(title="The tool", check=None, **k):
    return {"title": title, "done": "two() gives 2", "check": check or {"kind": "tests", "path": "test_tool.py"}, **k}


def plan(*steps, **k):
    return [("plan", {"steps": list(steps), **k})]


def write(path, text, **k):
    return ("change_file", {"path": path, "replace": text, **k})


DONE = [("step_done", {"result": "done"})]


def answer(text, slot="chat:a"):
    """His next message in a chat, through every place that asks."""
    import fixer_desktop as fd
    out = []
    got = fixer_yes.owner_said(text, out.append, fd._yes_sources({"slot": slot, "mode": "default"}, out.append, threading.Event()), lambda _: None)
    return got, "".join(f["v"] for f in out if f["t"] == "text")


def fresh():
    (fu.SELF / "yes.json").unlink(missing_ok=True)
    fw.forget_all()
    for pid in list(fw._load()["projects"]):
        d = fw._load()
        fw._drop(d, pid)
        fw._store(d)
    fs.forget_records()
    fw._DEAD.clear()


def said(frames) -> str:
    return "\n".join(f["hunt"] for f in frames if f["t"] == "info")


def case_from_start_to_report():
    fresh()
    w = chat(held={"spec.md": b"# The tool\n" + b"line\n" * 40})
    check("there is no file" in begin(w, documents=["other.md"])[0], "a document that is not there")
    got, sid = begin(w, documents=["spec.md"])
    check(got.startswith("Started") and sid, f"started: {got}")
    check("already going on" in begin(w)[0], "one in a chat at a time")
    env, frames, s = go(sid, [
        plan(step()),                                                                              # before the document is read
        [("project_files", {"action": "read", "path": "given/spec.md"})],
        plan(step(check={"kind": "look"}), step(), step(), unclear=[]) and plan(step(check={"kind": "look"})),
        plan(step(needs=[2])),
        plan(step(), step("Looks", {"kind": "look"}, needs=[1]), unclear=["two means the number"]),
        [write("tool.py", GOOD.replace("2", "3")), write("test_tool.py", TEST)],
        DONE,                                                                                      # the check fails
        [("project_files", {"action": "read", "path": "tool.py"}), ("change_file", {"path": "tool.py", "find": "return 3", "replace": "return 2"})],
        DONE,
        [("step_done", {"result": "done", "look_at": "the colours"})],
        [("review", {"items": [{"need": "gives two", "result": "met", "where": "tool.py:2"}]})],
        "It gives two.\n**Tests at the end:** a million passed."])
    told = [m["content"] for msgs, _ in env.asked for m in msgs if m["role"] == "tool"]
    check(any("not read to the end: given/spec.md" in x for x in told), "no plan before the documents are read")
    check(any("needs a check the computer can run" in x for x in told) and any("steps before it" in x for x in told), "a plan nobody could check, or one that needs a later step")
    check(any("Not closed: 1 of 1 tests failed" in x for x in told), "done is refused while its test fails")
    check(s["state"] == "finished" and [(x["state"], x["proven"]) for x in s["plan"]] == [("done", True), ("done", False)], f"both steps, one proven: {s['plan']}")
    rep = s["report"]
    check(rep.startswith("**tool: 2 of 2 steps done**") and "1 test passed" in rep and "**not proven** · look at: the colours" in rep, f"the report: {rep}")
    check("**Assumed:** two means the number." in rep and "given/spec.md, all 41 lines" in rep and "tool.py (new, +2 -0)" in rep, f"what it assumed, read and changed: {rep}")
    check("In Fixer's words, not checked:**\nIt gives two.\nTests at the end: a million passed." in rep, "its own words are marked and can't look like the computer's")
    check(rep.index("**Tests at the end:** 1 test passed.") < rep.index("In Fixer's words"), "the computer's count stands above")
    check([f["n"] for f in fw._out(sid)] == list(range(1, len(fw._out(sid)) + 1)) and len(fw._out(sid)) == 3, "plan, report and zip wait, numbered")
    card = next(f["work"] for f in frames if f.get("work", {}).get("kind") == "report")
    check(card["state"] == "finished" and card["changes"][0]["path"] == "test_tool.py" and "+def two" in card["diff"] and card["id"] == s["job"], "the card of the report")
    check([x["state"] for x in card["steps"]] == ["done", "done"] and card["steps"][1]["proven"] is False, "and its steps")
    data = next(f["v"] for f in frames if f["t"] == "file")
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(data))) as z:
        check({"tool.py", "REPORT.md", "CHANGES.diff", "TESTS.txt"} <= set(z.namelist()), "the zip")
    check(any(f["t"] == "status" and f["v"].startswith("Step 1 of 2, The tool: ") for f in frames), "the status line")
    check(all("What I asked, in my own words:\nplease build it" in msgs[1]["content"] for msgs, _ in env.asked), "his words begin every stretch")
    raw = b"".join(p.read_bytes() for p in (fu.SELF / "sessions").iterdir())
    check(b"please build" not in raw and b"The tool" not in raw, "sealed on disk")
    fw.collected(s["job"], 1)
    check([f["n"] for f in fw._out(sid)] == [2, 3], "what the phone has goes")
    fw.collected(s["job"])
    check(not fw._file(sid, "out").exists(), "and then all of it")
    check("2 of 2 steps done" in chat().call("work", {"action": "status"})[0], "the chat can ask for the record")


def case_a_step_that_fails():
    fresh()
    w = chat()
    _, sid = begin(w)
    bad = [write("tool.py", GOOD.replace("2", "3"), whole=True), write("test_tool.py", TEST, whole=True)]
    env, frames, s = go(sid, [plan(step("Base", {"kind": "exists", "path": "base.txt"}), step(needs=[1]), step("After", needs=[2]), step("Beside", {"kind": "exists", "path": "b.txt"})),
                              [write("base.txt", "x")], DONE, bad, DONE, DONE, [write("b.txt", "x")], DONE,
                              [("review", {"items": [{"need": "two", "result": "met"}]})], "Half."], work_tries=2)
    check([x["state"] for x in s["plan"]] == ["done", "failed", "left", "done"], f"one failed, the one that needs it is left, the others go on: {[(x['state'], x['note']) for x in s['plan']]}")
    names = set(fw.files(s["pid"]))
    check(names == {"base.txt", "b.txt"}, f"the files are as before the failed step: {names}")
    check("**Step 2 failed:** The tool. 1 of 1 tests failed" in said(frames) and "needs step 2" in s["report"], f"said at once, and in the report: {said(frames)}")
    c = chat()
    check("goes on with what is not done" in c.call("work", {"action": "resume"})[0], "taken up again")
    s = fw._open_session(sid)
    check([x["state"] for x in s["plan"]] == ["done", "open", "open", "done"] and s["job"] != c.start.went[0][1], "only what is not done, as a new job")
    check([f["n"] for f in fw._out(sid)] == list(range(1, s["n"] + 1)), "what was not collected goes along, numbered anew")
    _, _, s = go(sid, [[write("tool.py", GOOD), write("test_tool.py", TEST)], DONE, DONE, [("review", {"items": [{"need": "two", "result": "met"}]})], "Whole."])
    check([x["state"] for x in s["plan"]] == ["done"] * 4 and "3 of 4" not in s["report"], f"now all of it: {[(x['state'], x['note']) for x in s['plan']]}")
    check("everything in its plan is done" in c.call("work", {"action": "resume"})[0], "and no more to take up")


def case_other_tests_and_weak_ones():
    fresh()
    _, sid = begin(chat())
    weak = TEST.replace("self.assertEqual(tool.two(), 2)", "pass")
    env, _, s = go(sid, [plan(step(), step("More", {"kind": "tests", "path": "test_more.py"})),
                         [write("tool.py", GOOD), write("test_tool.py", TEST)], DONE,
                         [("project_files", {"action": "read", "path": "tool.py"}), ("change_file", {"path": "tool.py", "find": "return 2", "replace": "return 4"}),
                          write("test_more.py", "def test_x(): assert 1\n")],
                         DONE,
                         [("project_files", {"action": "read", "path": "test_tool.py"}), write("test_tool.py", weak, whole=True)], DONE,
                         [("review", {"items": [{"need": "two", "result": "not met", "fix": "Give two again", "check": {"kind": "tests", "path": "test_tool.py"}}]})],
                         [("step_done", {"result": "left", "why": "no idea"})],
                         [("review", {"items": [{"need": "two", "result": "not met", "fix": "again"}]})], "x"])
    told = [m["content"] for msgs, _ in env.asked for m in msgs if m["role"] == "tool"]
    check(any("other tests fail now" in x for x in told), "a step that breaks another step's test is not closed")
    check("test_tool.py was changed after a test failed (step 2)." in s["report"] and "test_tool.py checks nothing." in s["report"], f"a weakened test is said: {s['report']}")
    check([x["title"] for x in s["plan"]] == ["The tool", "More", "Give two again"] and s["plan"][2]["state"] == "left", "what the look back misses becomes steps, once")
    check("not met: two" in s["report"], "and what is still missing is in the report")


def case_circles_and_memory():
    fresh()
    _, sid = begin(chat())
    look = [("project_files", {"action": "list"})]
    env, _, s = go(sid, [plan(step()), look, look, look, "I am done!", "Really.", "Yes.",                   # three rounds without a call
                         [("note", {"text": "the tool goes in tool.py"})], *[[("project_files", {"action": "search", "text": f"w{i}"})] for i in range(3)],
                         [write("tool.py", GOOD), write("test_tool.py", TEST)], DONE, "", "", "", "x"])
    told = [m["content"] for msgs, _ in env.asked for m in msgs if m["role"] == "tool"]
    check(fw.SAME_AGAIN in told, "the same call with the same result a third time")
    starts = [msgs[1]["content"] for msgs, _ in env.asked]
    check(sum("(Added automatically: that was no call" in str(m) for m in env.asked[7][0]) == 0 and s["plan"][0]["legs"] == 2, "three times no call ends the stretch, and a fresh one begins")
    check("the tool goes in tool.py" not in starts[8] and s["plan"][0]["state"] == "done", "words alone close nothing; the check does")
    check(fw.NOT_OVER.format(end="step_done") in str(env.asked[5][0]), "it is told once more what is open")
    fresh()
    _, sid = begin(chat())
    long = [("project_files", {"action": "read", "path": "big.txt"})]
    fw._write(fw._heads()[sid]["pid"], "big.txt", b"some words here\n" * 6000)
    _, _, s = go(sid, [plan(step()), *[[("project_files", {"action": "read", "path": "big.txt", "line": 1 + 800 * i})] for i in range(5)]], work_stretches=1, window=24_000)
    check(s["plan"][0]["state"] == "failed", "out of stretches is failed, never done")
    check(long and s["used"]["rounds"] >= 3, "rounds are counted")


def case_helper_and_web():
    fresh()
    _, sid = begin(chat())
    env, _, s = go(sid, [plan(step()), [("helper", {"task": "where is it?"})], [("project_files", {"action": "list"})], "It is nowhere. " * 400,
                         [("web_search", {"query": "two"}), ("read_page", {"url": "https://handed.example/x"}), ("read_page", {"url": "https://found.example/a"})],
                         [("read_page", {"url": "https://handed.example/x"})], [("step_done", {"result": "left", "why": "enough"})], "x"])
    tools = [t for _, t in env.asked]
    check("change_file" in tools[1] and not {"change_file", "run_code", "step_done", "helper"} & set(tools[2]), "a helper only reads, and has no helper")
    told = [m["content"] for m in env.asked[4][0] if m["role"] == "tool"]
    check(len(told[0]) < 3300 and "(The computer:" in told[0], "its answer is short, and what it read is the computer's words")
    told = [m["content"] for m in env.asked[6][0] if m["role"] == "tool"]
    check(told[2].startswith("Not opened") and told[3].startswith("page") and told[4].startswith("Not opened"), "a link that a page handed it is not opened")


def wheel(folder: Path, name: str) -> None:
    """A tiny ready-built package, so nothing here needs the internet (as in self_test.py)."""
    files = {f"{name}/__init__.py": b"VALUE = 7\n", f"{name}-1.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n".encode(),
             f"{name}-1.0.dist-info/WHEEL": b"Wheel-Version: 1.0\nGenerator: fixer-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    record = "".join(f"{n},sha256={base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b'=').decode()},{len(d)}\n" for n, d in files.items())
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{name}-1.0-py3-none-any.whl", "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
        z.writestr(f"{name}-1.0.dist-info/RECORD", record + f"{name}-1.0.dist-info/RECORD,,\n")


def case_packages():
    fresh()
    shop = ROOT / "wheels"
    wheel(shop, "fixdrillpkg")
    os.environ["FIXER_UV_ARGS"] = f"--no-index --find-links {shop}"
    try:
        w = chat()
        _, sid = begin(w)
        for bad in (["https://x.example/a.whl"], ["--index-url=x"], ["../a"], []):
            check("Not done" in w.call("projects", {"action": "add_packages", "packages": bad})[0], f"no package: {bad}")
        env, frames, s = go(sid, [plan(step(), step("Uses it", {"kind": "tests", "path": "test_pkg.py"})), [write("tool.py", GOOD), write("test_tool.py", TEST)], DONE,
                                  [("ask_me", {"kind": "packages", "packages": ["fixdrillpkg"]})], [("step_done", {"result": "left", "why": "needs it"})],
                                  [("review", {"items": [{"need": "two", "result": "met"}]})], "x"])
        card = next(f["work"] for f in frames if f.get("work", {}).get("kind") == "ask")
        check(card["ask"]["items"] == ["fixdrillpkg==1.0"] and card["ask"]["yes"] == "yes", f"the exact list is asked: {card['ask']}")
        check(s["plan"][1]["note"] == "waits for your yes" and "**Waits for your yes:** fixdrillpkg==1.0 for tool" in s["report"], f"said in the report: {s['report']}")
        check(not (fw._home(s["pid"]) / "pkgs" / "on").exists(), "nothing is fetched before his yes")
        out, went = [], []
        check(fw.owner_said("approve", out.append, "chat:b") is None and fw.owner_said("what is it?", out.append, "chat:a") is None, "not in another chat, and not by a question")
        a = fw._asks()[0]
        fw._settle(a["id"], "open")
        sec.update_json(fw._asks_file(), lambda d: d["asks"][0].update(at=time.time() - 3600), indent=None)
        got = fw.owner_said("Ok.", out.append, "chat:a", lambda s, old: went.append((s["id"], old)))
        check(got is True and went and went[0][0] == sid and "Approved: fixdrillpkg==1.0 for tool" in out[-1]["v"], f"his yes, an hour later, fetches it and the work goes on: {got} {out}")
        check((fw._home(s["pid"]) / "pkgs" / "on" / "fixdrillpkg" / "__init__.py").is_file(), "it is there")
        check(fw.owner_said("approve", out.append, "chat:a") is None, "a yes is used once")
        _, _, s = go(sid, [[write("test_pkg.py", "import fixdrillpkg\ndef test_p(): assert fixdrillpkg.VALUE == 7\n")], DONE, [("review", {"items": [{"need": "two", "result": "met"}]})], "x"])
        check([x["state"] for x in s["plan"]] == ["done", "done"], f"and its code uses it: {[(x['state'], x['note']) for x in s['plan']]}")
        w = chat()
        check("there already" in w.call("projects", {"action": "add_packages", "packages": ["fixdrillpkg"]})[0], "not asked twice")
        # in a chat: one question each, the newest answered first; the other is worked out again when the packages are others by then
        for n in ("fixdrilltwo", "fixdrillthree", "fixdrillfour"):
            wheel(shop, n)
        w = chat()
        add = lambda n: w.call("projects", {"action": "add_packages", "packages": [n]})[0]  # noqa: E731
        check("asks for my yes" in add("fixdrilltwo") and "asks for my yes" in add("fixdrillthree"), "two wait")
        check("**Add these packages to tool?**" in w.frames[-1]["v"] and "Always stops these questions for packages in isolated projects." in w.frames[-1]["v"], w.frames[-1]["v"])
        note, _ = answer("yes")
        have = lambda: [p.split("==")[0] for p in fw._load()["projects"][s["pid"]]["packages"]]  # noqa: E731
        check("Installed in tool: fixdrillthree==1.0" in str(note) and "fixdrilltwo" not in have(), f"the first yes is for the newest: {note} {have()}")
        got, told = answer("yes")
        check(got is True and "Changed since the question" in told and "fixdrilltwo" not in have(), f"the older one is shown again: {told}")
        got, _ = answer("always")
        now = fixer_yes.switches()
        check(set(have()) == {"fixdrillpkg", "fixdrilltwo", "fixdrillthree"} and list(now["kind"]) == [fw.SHUT_IN] and now["after_web"]
              and not now["folder"] and not now["site"], f"always saves this kind and no other: {have()} {now}")
        w = chat()
        check(add("fixdrillfour").startswith("Installed: fixdrillfour==1.0"), "then it isn't asked any more")
        answer(f"ask again for {fw.SHUT_IN}")
        check(not fixer_yes.switches()["kind"], "until he says so")
    finally:
        os.environ.pop("FIXER_UV_ARGS", None)


def case_a_yes_that_does_not_bring_it():
    """What the record says when the step's request failed, ran out, or was refused."""
    fresh()
    shop = ROOT / "wheels"
    wheel(shop, "fixdrillpkg")
    os.environ["FIXER_UV_ARGS"] = f"--no-index --find-links {shop}"
    fetch, heard = fw._fetch, []

    def fails(pid, a):
        raise fw.Trouble("the packages could not be fetched: no network")
    try:
        _, sid = begin(chat())
        go(sid, [plan(step(), step("Uses it", {"kind": "tests", "path": "test_pkg.py"})), [write("tool.py", GOOD), write("test_tool.py", TEST)], DONE,
                 [("ask_me", {"kind": "packages", "packages": ["fixdrillpkg"]})], [("step_done", {"result": "left", "why": "needs it"})],
                 [("review", {"items": [{"need": "two", "result": "met"}]})], "x"])
        a = fw._asks()[0]
        fw._fetch = fails
        fw.LIVE[sid] = type("Live", (), {"heard": lambda self, a, answer: heard.append(answer)})()
        out = []
        fw.owner_said("approve", out.append, "chat:a")
        fw.LIVE.pop(sid)
        check(heard == ["failed"] and "Not done" in out[-1]["v"], f"the work that is going hears that it failed: {heard} {out}")
        told = []
        session = type("S", (), {"tell": lambda self, text: told.append(text)})()
        fw.Session.heard(session, a, "failed")
        check("I approved" in told[0] and "could not be fetched" in told[0], f"and in words that are true: {told}")
        for state, note in (("failed", "the packages could not be fetched"), ("no", "you said no to what it needs"), (None, "waits for your yes")):
            x = {"n": 1, "state": "open", "needs": [], "ask": a["id"], "note": ""}
            if state:
                fw._settle(a["id"], state)
            else:
                sec.update_json(fw._asks_file(), lambda d: d["asks"][0].update(state="open", at=time.time() - fw.ASK_S - 1), indent=None)
            s = type("S", (), {"s": {"plan": [x]}, "_over": lambda self: False, "_answer": staticmethod(fw.Session._answer)})()
            fw.Session._next(s)
            check(x["state"] == "left" and x["note"] == note and x["ask"] == a["id"], f"{state}: {x}")
    finally:
        fw._fetch = fetch
        fw.LIVE.pop(locals().get("sid"), None)
        os.environ.pop("FIXER_UV_ARGS", None)


def case_a_chat_in_the_middle_of_a_round():
    import fixer_desktop as fd
    fresh()
    names = ("_tune", "_chat_llama_once", "gguf_choice", "_chat_model", "_chat_ctx", "_served", "_card_busy")
    real = {n: getattr(fd, n) for n in names}
    ensure, slots, tune, chats = fd.LLAMA.ensure, fd.LLAMA.slots, fd._tune, fd.CHATS_ACTIVE
    fd._tune = lambda k, d: 0 if k == "work_after_chat_s" else tune(k, d)
    fd.gguf_choice, fd._chat_model, fd._chat_ctx, fd._served, fd._card_busy = (lambda r: 1), (lambda r=None: "m"), (lambda r=None: 60_000), (lambda s: None), (lambda r: False)
    fd.LLAMA.ensure = lambda *a, **k: 1
    rounds, words, stop = [], [], threading.Event()

    def once(p, emit, cancel, port):
        rounds.append(cancel.is_set())
        if len(rounds) == 1:                             # his message arrives while this one runs
            fd.CHATS_ACTIVE += 1
            cut = cancel.is_set()
            if cut:
                threading.Timer(0.6, lambda: setattr(fd, "CHATS_ACTIVE", chats)).start()
            else:
                fd.CHATS_ACTIVE = chats
            return ("half a re" if cut else "whole", [])
        return "whole", []
    fd._chat_llama_once = once
    s = {"slot": "chat:cut", "model": "slot:Default"}
    try:
        for at_once, want in ((1, 2), (2, 1)):
            rounds.clear()
            words.clear()
            fd.LLAMA.slots = at_once
            env = fd._WorkEnv(s)
            env.failed = 2
            got = env.ask([], [], False, stop, words.append)
            check(len(rounds) == want and got[0] == "whole", f"{at_once} at once: cut and done again only when the engine takes one: {rounds} {got}")
            if at_once == 1:
                check("Waiting for the chat" in words and env.waited >= 0.5 and env.failed == 0, f"it waits for him, and that is no failure: {words} {env.waited}")
        rounds.clear()
        fd.LLAMA.slots = 1
        fd._chat_llama_once = lambda p, emit, cancel, port: (stop.set(), ("x", []))[1]
        env = fd._WorkEnv(s)
        check(env.ask([], [], False, stop, words.append)[0] == "x" and env.waited < 0.5, "his Stop is not taken for a chat")
    finally:
        for n, f in real.items():
            setattr(fd, n, f)
        fd.LLAMA.ensure, fd.LLAMA.slots, fd.CHATS_ACTIVE = ensure, slots, chats


def case_a_folder_on_the_pc():
    fresh()
    src = ROOT.parent / (ROOT.name + "-src")
    (src / "node_modules").mkdir(parents=True)
    (src / "a.py").write_text("x = 1\n")
    (src / ".env").write_text("K=1")
    (src / "node_modules" / "b.js").write_text("x")
    (ROOT.parent / (ROOT.name + "-src") / "AppData").mkdir()
    private = fw.PRIVATE
    try:
        for bad in ("C:\\Windows", "C:\\", str(fu.ROOT), str(Path.home()), str(ROOT.parent / "no-such-folder"), str(src / "AppData")):
            check("Not done" in chat().call("projects", {"action": "bring_in", "name": "src", "from": bad})[0], f"not that one: {bad}")
        fw.PRIVATE = tuple(x for x in private if x != "appdata")       # (the throwaway folder is in there)
        w = chat()
        ask = {"action": "bring_in", "name": "src", "from": str(src)}
        check("asks for my yes" in w.call("projects", ask)[0] and "1 files" in w.frames[-1]["v"] and "**Copy this folder into a project?**" in w.frames[-1]["v"]
              and not fw._load()["projects"], "he is asked, nothing is copied")
        note, _ = answer("yes")
        pid = next(iter(fw._load()["projects"]), "")
        check("Brought in 1 files" in str(note) and pid and list(fw.files(pid)) == ["a.py"], f"his yes copies it, without keys and packages, and the answer carries on: {note}")
        check(answer("yes")[0] is False, "once")
        check("asks for my yes" in chat("chat:c").call("projects", {**ask, "name": "again"})[0], "another chat asks again")
        check(answer("no", "chat:c")[0] is False and not fixer_yes.open_asks() and len(fw._load()["projects"]) == 1, "no is no")
        chat("chat:c").call("projects", {**ask, "name": "again"})
        answer("always", "chat:c")
        now = fixer_yes.switches()
        check(list(now["copy_folder"]) == [str(src).lower()] and now["after_web"] and not now["kind"] and not now["folder"], f"always is for this folder only: {now}")
        check("Brought in 1 files" in chat("chat:d").call("projects", {**ask, "name": "third"})[0], "and then no chat asks for it")
        # asked by the version before: his yes still counts, and the model copies it then
        answer(f"ask again for {src}")
        fw._ask_him(kind="folder", slot="chat:e", folder=str(src), what=f"copying {src} into a project")
        check(isinstance(answer("approve", "chat:e")[0], fw.Note) and "Brought in 1 files" in chat("chat:e").call("projects", {**ask, "name": "older"})[0], "a question from before 12-26 is still good")
    finally:
        fw.PRIVATE = private
        shutil.rmtree(src, ignore_errors=True)


def case_stop_restart_forget():
    fresh()
    _, sid = begin(chat())
    stop = threading.Event()
    _, _, s = go(sid, [plan(step()), lambda m: stop.set() or "x"], stop)
    check(s["state"] == "stopped" and s["plan"][0]["state"] == "open", f"Stop: {s['state']}")
    check("is stopped" in fw.work_note("chat:a") and not fw.work_note("chat:b"), "its chat knows")
    c = chat()
    c.call("work", {"action": "resume"})
    env = Env([lambda m: setattr(env, "quit", True) or stop.set() or "x"])
    stop.clear()
    fw.go(sid, env, lambda f: None, stop)
    check(fw._open_session(sid)["state"] == "running", "the end of the server is no stop")
    for n in (1, 2, 3):
        got = fw.unfinished()
        check(len(got) == 1 and bool(got[0][0]["paused"]) == (n == 3), f"start {n}")
    frames, stop = [], threading.Event()
    t = threading.Thread(target=fw.go, args=(sid, Env([[write("tool.py", GOOD), write("test_tool.py", TEST)], DONE, "", "", "", "x"]), frames.append, stop))
    t.start()
    end = time.monotonic() + 5
    while time.monotonic() < end and "is paused" not in said(frames):
        time.sleep(0.02)
    job = fw._open_session(sid)["job"]
    check("restarted twice" in said(frames) and not fw.active() and fw.card_of(job)["state"] == "paused", "the third start in ten minutes waits for him")
    check("changing these files" not in chat().call("change_file", {"path": "mine.py", "replace": "x"})[0], "paused: a chat may change the files")
    check(fw.steer(job, "resume") == "running", "go on")
    t.join(20)
    s = fw._open_session(sid)
    check(s["state"] == "finished" and s["plan"][0]["state"] == "done", f"it went on where it was: {s['state']}")
    check(fw.steer(job, "pause") is None, "nothing to pause after the end")
    fw.moved("chat:a", "private")
    check(fw._open_session(sid)["mode"] == "private", "it goes up with its chat")
    check(fw.forget_chats({"chat:a"}) and not list((fu.SELF / "sessions").iterdir()) and not fw.of_chat("chat:a"), "and goes with it")


def case_busy_files():
    fresh()
    _, sid = begin(chat())
    got = []

    def meanwhile(_):
        w = chat("chat:a")
        got.extend([w.call("change_file", {"path": "x.py", "replace": "1"})[0], w.call("projects", {"action": "delete"})[0], w.call("project_files", {"action": "list"})[0],
                    w.call("work", {"action": "tell", "text": "in blue"})[0], w.call("work", {"action": "stop"}, True)[0]])
        return "x"
    env, _, _ = go(sid, [plan(step()), meanwhile, [("step_done", {"result": "left", "why": "x"})], "x"])
    check("changing these files" in got[0] and "changing these files" in got[1] and "Not done" not in got[2], "while it works, a chat only reads the project")
    check("Passed on" in got[3] and any("(From me, just now: in blue)" in str(m["content"]) for m in env.asked[2][0]), "what he adds is in front of the next round")
    check("Not done" not in got[4], f"it can be stopped also after web reading: {got[4]}")


def case_own_code():
    """Its own code: the same tools, checks and yes as in an answer."""
    fresh()
    (ROOT / "drill_part.py").write_text("X = 1\n", encoding="utf-8")
    real = fs.run_tests, fs._kernel, fu.managed, fu.usable, fu.spawn_kernel, fs.may_install
    asked, applied, ok = [], [], [False, True, True]
    fs.run_tests = lambda only: {"suites": [{"name": "agent_test.py", "ok": ok.pop(0), "secs": 1, "out": "no", "already": False}]}
    fs._kernel = lambda c, limit=0: asked.append(c[0]) or {"ok": True, "suites": 3, "took": 1, "candidate": "cand", "changed": ["drill_part.py"]}
    fu.managed, fu.usable, fu.spawn_kernel, fs.may_install = (lambda: ["drill_part.py"]), (lambda r: None), applied.append, (lambda: True)
    try:
        w = chat("chat:own")
        got = w.call("start_work", {"goal": "make X two", "self": True})[0]
        check(got.startswith("Started"), got)
        check("in another chat already" in chat("chat:o2").call("start_work", {"goal": "y", "self": True})[0], "one at a time on its own code")
        sid = w.start.went[-1][0]
        own = step("Change it", {"kind": "tests", "path": "agent"})
        change = [("change_code", {"path": "desktop/drill_part.py", "find": "X = 1", "replace": "X = 2"})]
        env, frames, s = go(sid, [plan(step(check={"kind": "run", "path": "x", "expect": ["y"]})), plan(own), change, DONE, DONE,
                                  [("review", {"items": [{"need": "two", "result": "met"}]})], "x"])
        check(not {"run_code", "change_file"} & set(env.asked[2][1]) and {"change_code", "web_search", "read_page", "fetch"} <= set(env.asked[2][1]), "its own tools, and the web")
        check(s["state"] == "finished" and s["plan"][0]["tries"] == 1 and s["plan"][0]["note"] == "1 suite passed", f"closed by its suites: {s['plan']}")
        check(asked == ["check"] and applied == [["apply", "cand"]] and "desktop/drill_part.py (+1 -1)" in s["report"], f"checked once more, then installed: {asked} {applied} {s['report']}")
        fu.work_clear()
        applied.clear()
        asked.clear()
        ok[:] = [False] * 9
        w = chat("chat:own")
        w.call("start_work", {"goal": "make X two", "self": True})
        _, frames, s = go(w.start.went[-1][0], [plan(own), change, DONE, DONE, "x"], work_tries=2)
        check(s["plan"][0]["state"] == "failed" and not fu.work_files() and not applied, f"failed: the copy is as before, nothing goes in: {s['plan'][0]['note']}")
        fs.mark_outside("chat:out")
        w = chat("chat:out")
        w.call("start_work", {"goal": "make X two", "self": True})
        ok[:] = [True] * 9
        sid = w.start.went[-1][0]
        env, frames, s = go(sid, [plan(own), change, [("update_myself", {"action": "test"})], DONE, "", "", "", "x"])
        card = next(f["work"] for f in frames if f.get("work", {}).get("kind") == "ask")
        check(s["plan"][0]["note"] == "waits for your yes" and s["plan"][0]["tries"] == 0 and len(ok) == 9 and card["ask"]["yes"] == "yes"
              and said(frames).count("Run the tests of this change to Fixer?") == 1 and not applied, f"after outside text he is asked once before its tests run: {s['plan'][0]} {said(frames)}")
        check(any("I am asked first whether its tests may run" in str(m["content"]) for m in env.asked[-1][0]) or any("asked first" in str(m["content"]) for x in env.asked for m in x[0]), "and the model is told")
        went = []
        check(fw.owner_said("yes", [].append, "chat:out", lambda s, old: went.append(s["id"])) is True and went == [sid], "his yes takes the work up again")
        _, frames, s = go(sid, [DONE, "", "", "", "x"])
        check(s["plan"][0]["proven"] is True and len(ok) == 8, f"then the computer's check runs: {s['plan'][0]}")
        check(applied == [["apply", "cand"]] and "Install this change" not in said(frames), f"that yes was for the job, so the install is no second question: {applied} {said(frames)}")
        # the web in the work itself, a file that needs his yes, and Ask After Web off
        fu.work_clear()
        applied.clear()
        ok[:] = [True] * 9
        fixer_yes.switch("after_web", False)
        w = chat("chat:web")
        w.call("start_work", {"goal": "make X two", "self": True})
        env, frames, s = go(w.start.went[-1][0], [plan(own), [("web_search", {"query": "two"}), ("fetch", {"action": "get", "link": "https://nobody-gave.example/t.zip"})],
                                                  [("read_page", {"url": "https://nobody-gave.example/x"})], change, DONE,
                                                  [("review", {"items": [{"need": "two", "result": "met"}]})], "x"])
        card = next(f["work"] for f in frames if f.get("work", {}).get("kind") == "ask")
        check("https://nobody-gave.example/t.zip" in said(frames) and fixer_yes.open_asks("chat:web") and card["ask"]["yes"] == "yes", "a link the work made up is asked about, and it goes on")
        got = [m["content"] for m in env.asked[4][0] if m["role"] == "tool"]
        check("found.example" in got[0] and "Not opened" in got[2], f"the web is there, by the same rule about links: {got}")
        check(s["read_web"] and applied == [["apply", "cand"]] and "Install this change" not in said(frames), f"with Ask After Web off it installs without a question: {applied} {s['report']}")
    finally:
        fs.run_tests, fs._kernel, fu.managed, fu.usable, fu.spawn_kernel, fs.may_install = real
        fu.work_clear()
        fs.forget_records()


def case_the_server():
    import fixer_desktop as fd
    fresh()
    knobs, tune = {"work_restart_s": 0, "work_after_chat_s": 0}, fd._tune
    names = ("_tune", "_chat_llama_once", "gguf_choice", "_chat_model", "_chat_ctx", "_served", "_card_busy")
    real = {n: getattr(fd, n) for n in names}
    ensure, script, seen = fd.LLAMA.ensure, [], []
    fd._tune = lambda k, d: knobs.get(k, tune(k, d))
    fd.gguf_choice, fd._chat_model, fd._chat_ctx, fd._served, fd._card_busy = (lambda r: 1), (lambda r=None: "m"), (lambda r=None: 60_000), (lambda s: None), (lambda r: False)
    fd.LLAMA.ensure = lambda *a, **k: 1

    def once(p, emit, cancel, port):
        seen.append((p["_slot"], fd.CHATS_ACTIVE))
        x = script.pop(0) if script else "x"
        if isinstance(x, Exception):
            raise x
        return ("x", []) if isinstance(x, str) else ("", [{"id": f"i{len(seen)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(x)])
    fd._chat_llama_once = once

    async def ask(payload):
        got = []

        async def send(f):
            got.append(f)
        await fd._op_queue(payload, send, "me")
        return got

    async def wait(f, s=20):
        end = time.monotonic() + s
        while not f() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        return f()

    async def main():
        loop = asyncio.get_running_loop()
        fd.QUEUE.loop = loop
        frames, p = [], {"slot": "chat:srv", "mode": "Private", "mode_level": 2, "caps": ["work"], "_loop": loop, "_phone": "me", "model": "slot:Private"}
        me = fs.Turn("chat:srv", "build it", frames.append)
        work = fd._work_on(p, me, frames.append, threading.Event())
        script.extend([plan(step()), fd.UserFacing("the engine gave up"), [write("tool.py", GOOD), write("test_tool.py", TEST)], DONE, "", "", "", "Good."])
        fd.CHATS_ACTIVE += 1                             # he is chatting: it waits
        got = await loop.run_in_executor(None, work.call, "start_work", {"goal": "a tool", "project": "tool"})
        check(got[0].startswith("Started") and frames[-1]["t"] == "started" and frames[-1]["kind"] == "work", f"it starts beside the chat: {got} {frames[-1:]}")
        job = fd.QUEUE.find(frames[-1]["id"])
        await wait(lambda: job.status == "Waiting for the chat")
        check(job.status == "Waiting for the chat" and not seen and fd.CHATS_ACTIVE == 1, "his chat goes first, and it is no chat itself")
        rows = (await ask({"action": "list", "caps": ["work"], "mode": "Private"}))[0]["queue"]["jobs"]
        old = (await ask({"action": "list", "mode": "Private"}))[0]["queue"]["jobs"]
        check(rows[0]["kind"] == "work" and old[0]["kind"] == "hunt" and rows[0]["slot"] == "chat:srv:work" and rows[0]["label"] == "tool", f"the row, for a new and an older app: {rows}")
        check((await ask({"action": "work", "id": job.id, "do": "pause"}))[0] == {"t": "info", "work_state": "paused"} and not fd.QUEUE.has_work(), "paused, and it holds nothing")
        check((await ask({"action": "work", "id": job.id, "do": "resume"}))[0]["work_state"] == "running" and fd.QUEUE.has_work(), "goes on")
        check((await ask({"action": "work", "id": "nope", "do": "pause"}))[0]["t"] == "error", "one that is over")
        check(not fd._leave_free_due(100, 0, 1, False, 0, fd.CHATS_ACTIVE - 1 + fw.active(), False), "the computer is not freed under it")
        fd.CHATS_ACTIVE -= 1
        await wait(lambda: job.state != "running")
        check(job.state == "ready" and all(x[0] == fd.WORK_SLOT and x[1] == 0 for x in seen), f"done, in a conversation of its own: {job.state} {job.error}")
        s = fw._open_session(fw.of_chat("chat:srv")["id"])
        check([r["n"] for r in job.results] == [f["n"] for f in fw._out(s["id"])] == [1, 2, 3], f"the numbers on disk are the job's: {[r['n'] for r in job.results]}")
        fd.QUEUE.side.clear()                            # the server ends and starts again
        fd._work_again()
        job = fd.QUEUE.find(s["job"])
        check(job and job.state == "ready" and len(job.results) == 3 and job.mode == "private", "what was not collected waits again after a restart")
        job.finished = -1e9
        fd.QUEUE.expire()
        got = []

        async def send(f):
            got.append(f)
        await fd._watch(job, send, "me", reattach=True, after=1)
        check([f["n"] for f in got if "n" in f] == [2, 3] and got[-1]["t"] == "done", "however long that takes, and only what is missing")
        await ask({"action": "ack", "id": job.id})
        check(not fw._out(s["id"]) and fd.QUEUE.find(job.id) is None, "collected: gone from the computer")
        # a restart in the middle of it
        frames.clear()
        script.extend([plan(step("Again")), "x"])
        knobs["work_after_chat_s"] = 0
        fw._again(s)
        s["plan"], s["from"] = [], None
        fw._keep(s)
        fd._work_again()
        job = fd.QUEUE.find(s["job"])
        await wait(lambda: job.results)
        check(job.state == "running" and job.results[0]["n"] == 1, "one that was going on goes on by itself, under its own id")
        fd.QUEUE.cancel(job)
        await wait(lambda: job not in fd.QUEUE.all())
        check(fw._open_session(s["id"])["state"] == "stopped", "Stop in the list stops it")
        # his yes, before any model
        fw._ask_him(kind="folder", slot="chat:srv", folder="C:/x", what="copying C:/x into a project")
        out, reached = [], []
        fd._wait_for_the_card, keep = (lambda *a: reached.append(1) or (_ for _ in ()).throw(fd.UserFacing("stop here"))), fd._wait_for_the_card
        try:
            fd._chat_turn({"slot": "chat:srv", "messages": [{"role": "user", "text": "approve"}]}, out.append, threading.Event())
        except fd.UserFacing:
            pass
        finally:
            fd._wait_for_the_card = keep
        texts = [f["v"] for f in out if f["t"] == "text"]
        check(texts and texts[0].startswith("Approved: copying") and reached, "an approve typed in the chat is acted on before the model runs, and the answer carries on")
        await loop.run_in_executor(None, fd._forget_chats, {"chat:srv": "srv"})
        check(fw.of_chat("chat:srv") is None and not fw._load()["projects"], "deleting the chat takes work and project")
        check(any(x["title"] == "Work that goes on by itself" and fw.ALONE in x["text"] for x in fd.instruction_sections()), "its instructions are on the page")
        knobs["code_sessions"] = 0
        w = fd._work_on(p, me, frames.append, threading.Event())
        check("switched off" in w.call("start_work", {"goal": "x"})[0], "switched off")
    try:
        asyncio.run(main())
    finally:
        for n, f in real.items():
            setattr(fd, n, f)
        fd.LLAMA.ensure = ensure


def main() -> int:
    box.open_to = lambda pid, home: [(home / d).mkdir(parents=True, exist_ok=True) for d in ("files", "tmp")]
    box.open_read = lambda pid, folder: folder.mkdir(parents=True, exist_ok=True)
    box.ready, box.run = (lambda: None), run
    begin_ = fw.Work._begin                              # these projects are isolated, so that the fake box runs them; term_test has the others
    fw.Work._begin = lambda self, args, *a, **k: begin_(self, {"isolated": True, **args}, *a, **k)
    try:
        want = sys.argv[1:]
        for name, case in list(globals().items()):
            if name.startswith("case_") and (not want or any(w in name for w in want)):
                case()
    finally:
        sec.show_names(ROOT / "work")
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    done = main()
    sys.stdout.flush()
    os._exit(done)
