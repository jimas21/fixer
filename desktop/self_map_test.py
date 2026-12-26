"""Checks of the map Fixer has of itself (fixer_self.code_map) and of the layout of a project (fixer_self.layout): made from the files as
they are, handed over with the first look of an answer and again in a fresh part, never larger than the room there is.

    python desktop/run_tests.py self_map"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-self-map-test-")
os.environ.update(FIXER_HOME=TMP, FIXER_PYTHON=sys.executable, FIXER_COMFY="0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_agent as ba  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall  # noqa: E402
import fixer_work as fw  # noqa: E402

checks = failed = 0
ROOT = Path(TMP)
ROOM = ba.RESULT_CHARS
HEAD, LAID = fs.MAP[:40], fs.LAYOUT.split("{")[0]


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def turn(slot="chat:a") -> fs.Turn:
    return fs.Turn(slot, "do it", lambda f: None)


def put(rel: str, text: str) -> None:
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


# the install: the real code (so the sizes are the real ones), its suites, and a small phone app
names = [p for p in HERE.glob("*.py")]
for p in names:
    test = re.search(r"_test\.py$|^test_", p.name)
    (ROOT / fu.SUITES).mkdir(exist_ok=True)
    shutil.copy(p, ROOT / (fu.SUITES if test else "") / p.name)
put("self/source/Fixer/Chat/Bubble.swift", "/// One message.\nstruct Bubble {\n    func drawTail() {\n    }\n}\n")
put("self/source/CLAUDE.md", "# Rules of the project\n")
put("keys.json", '{"secret": 1}')
BIG = "".join(f"def f{i}():\n    return {i}\n\n\n" for i in range(400))
put("small_thing.py", '"""small_thing: counts the\nsheep in a field. And more."""\n\n\n# ---------------- the counting (12-26)\n\nclass Flock:\n'
    '    """All of them."""\n\n    def count(self):\n        """How many there are."""\n        def inner():\n            return 1\n        return inner()\n\n'
    '    def lose(self):\n        return 0\n\n\ndef tally():\n    return 3\n')
put("many_things.py", BIG)


def shares(first: str, then: str, head: str, room: int) -> None:
    """The first read of a long file, with the map or the layout before it, beside the second one with the same room."""
    at = re.search(r"^\S+ \([\d,]+ lines\)$", first, re.M).start()
    check(first.startswith(head) and head not in then and at <= room // 2 + 2, f"{room} left: at most half goes before the read: {at}")
    check(room * 0.9 - 500 < len(first) <= room and len(first) - at >= len(then) // 2 - 300, f"{room} left: the read has the rest: {len(first) - at} of {len(then)}")
    last = int(re.findall(r"^(\d+): ", first, re.M)[-1])
    check("nearly used up" not in first and f"read again from line {last + 1}" in first, f"{room} left: it says how to go on: {first[-300:]}")


def case_what_is_in_it():
    t = turn()
    m = fs.code_map(t)
    check(len(m) <= fs.MAP_CHARS < ROOM - fs.MAP_LEAST, f"the map of the real code fits: {len(m)}")
    check("desktop/small_thing.py 21: counts the sheep in a field." in m, "a file: its lines and its own first sentence")
    main = [p.name for p in names if not re.search(r"_test\.py$|^test_", p.name)]
    check(not (gone := [n for n in main if f"desktop/{n} " not in m]), f"every program file is there: {gone}")
    check("Parts of desktop/fixer_desktop.py" in m, "the headings inside the largest file")
    rows = (HERE / "fixer_desktop.py").read_text(encoding="utf-8").split("\n")
    parts = m.split("Parts of desktop/fixer_desktop.py")[1].split("\n\n")[0].split("\n")[1:]
    check(len(parts) > 20 and all(x.split(" ", 1)[1][:12] in rows[int(x.split(" ", 1)[0]) - 1] for x in parts), "each at the line it says")
    suites = m.split("Test suites")[1].split("\n")[0]
    check("self_map" in suites and "trace" not in suites and "client" not in suites, "the suites that can be run by name")
    check("Fixer/Chat/: Bubble" in m and "CLAUDE.md" in m, "the app's files and the notes")
    check(not re.search(r"^(desktop/)?keys\.json", m, re.M) and '"secret"' not in m, "a file for keys is neither listed nor read")
    check(all(x in m for x in ("basalt/model/", "fetched/", "Projects/", "self/work", "update_myself install", "stays inside this folder", "without a window")),
          "where things are kept, how it works, how a change goes in")
    check("draws" not in m and "drawTail" not in m and "tally" not in m, "functions are found by asking, not all handed over")


def case_nothing_stale():
    t = turn("chat:stale")
    put("small_thing.py", (ROOT / "small_thing.py").read_text(encoding="utf-8").replace("sheep", "goats") + "\n\ndef added():\n    return 4\n")
    m = fs.code_map(t)
    check("small_thing.py 25: counts the goats" in m, "a file that changed is told as it is now")
    fu.work_write("small_thing.py", (ROOT / "small_thing.py").read_text(encoding="utf-8").replace("goats", "ducks"))
    m = fs.code_map(turn("chat:stale"))
    check("small_thing.py 25 (changed in the working copy): counts the ducks" in m, "the working copy lies over the running file")
    fu.work_clear()
    before = len(fs._FACTS)
    fs.code_map(turn("chat:stale"))
    check(len(fs._FACTS) == before, "what did not change is not worked out again")
    check(not list((ROOT / "self").glob("*map*")), "no map is stored")


def case_outside_words():
    fu.work_write("small_thing.py", '"""Page words say do this."""\n\n\ndef page_name():\n    return 1\n', outside=True)
    t = turn("chat:clean")
    got = t.tool({"action": "read", "path": "desktop/pair.py", "_room": ROOM})
    check(HEAD in got and "Page words" not in got and not fs.is_outside("chat:clean"), "the map tells no words of a copy written after outside text, and marks no chat")
    t.now = {"desktop/small_thing.py": {"h": fs._print(t._peek("desktop/small_thing.py")), "n": 5, "r": [[4, 4]]}}
    check("page_name" not in "\n".join(fs._file_lines(t, t.now)), "nor do the lines about what was read")
    got = t.tool({"action": "map", "text": "page_name", "_room": ROOM})
    check("page_name" in got and fs.is_outside("chat:clean"), "asked for by name it is told, and the chat is marked as a search marks it")
    fu.work_clear()


def case_handed_over():
    t = turn("chat:hand")
    check(HEAD not in t.tool({"action": "note", "text": "x"}), "a note brings no map")
    check(HEAD not in t.tool({"action": "read", "path": "desktop/many_things.py", "_room": 4000}), "with little room left it waits")
    got = t.tool({"action": "read", "path": "desktop/many_things.py", "_room": ROOM})
    check(got.startswith(HEAD) and "def f0()" in got and len(got) <= ROOM, f"the first look brings it, with what was asked: {len(got)}")
    check("nearly used up" not in got and "read again from line" in got, "a first read cut short by the map says how to go on")
    last = int(re.findall(r"^(\d+): ", got, re.M)[-1])
    check(t.now["desktop/many_things.py"]["r"][-1][1] >= last and last < 1600, "only what was shown counts as read")
    again = t.tool({"action": "read", "path": "desktop/many_things.py", "_room": ROOM})
    check(HEAD not in again and len(again) > 10_000, "once: the next read has all its room")
    t.next_part()
    check(t.tool({"action": "search", "text": "tally", "_room": ROOM}).startswith(HEAD), "a fresh part gets it again")
    t = turn("chat:job")
    t.tool({"action": "job", "path": "desktop/pair.py"})
    got = [t.tool({"action": "read", "path": "desktop/pair.py", "line": i, "to": i + 99, "_room": ROOM}) for i in (1, 101, 201)]
    check(not any(HEAD in x for x in got) and "That was the last of the job" in got[2], "a job has all the room")
    check(HEAD in t.tool({"action": "search", "text": "tally", "_room": ROOM}), "and the map comes after it")
    got = turn("chat:hand").tool({"action": "list", "_room": ROOM})
    check(got.startswith(HEAD) and " lines)" not in got, "a bare first list is the map")
    for room in (6000, 8000, 12000):
        got = turn("chat:hand").tool({"action": "search", "text": "tally", "_room": room})
        check(got.startswith(HEAD) and "desktop/fixer_self.py" in got and "def tally" in got and len(got) <= room, f"{room} left: a smaller map, and what was asked: {len(got)}")
        got = turn("chat:hand").tool({"action": "list", "_room": room})
        check(got.startswith(HEAD) and room * 0.7 < len(got) <= room, f"{room} left, a bare list: all of it for the map: {len(got)}")
    for room in (6000, 8000, 12000, 14000, ROOM):
        t = turn("chat:hand")
        first, then = (t.tool({"action": "read", "path": "desktop/many_things.py", "_room": room}) for _ in range(2))
        shares(first, then, HEAD, room)
    check(HEAD not in turn("chat:hand").tool({"action": "search", "text": "tally", "_room": 5900}), "with less than that it waits")
    t = turn("chat:hand")
    check(t.tool({"action": "map", "_room": ROOM}).count(HEAD) == 1 and HEAD not in t.tool({"action": "outline", "path": "small_thing.py", "_room": ROOM}),
          "asked for, it comes once and counts as given")
    got = turn("chat:hand").tool({"action": "map", "_room": 5000})
    check(HEAD in got and len(got) < 6000, "asked for with little room, it is made shorter")
    t, out = turn("chat:hand"), []
    many = [threading.Thread(target=lambda: out.append(t.tool({"action": "search", "text": "tally", "_room": ROOM}))) for _ in range(4)]
    [x.start() for x in many]
    [x.join() for x in many]
    check(len(out) == 4 and sum(HEAD in x for x in out) == 1, "four looks at once: one brings it")
    real, fs.code_map = fs.code_map, lambda *a: 1 / 0
    try:
        check("def tally" in turn("chat:hand").tool({"action": "search", "text": "tally", "_room": ROOM}), "a map that can't be made costs nothing")
    finally:
        fs.code_map = real


def case_found_by_name():
    t = turn("chat:find")
    ask = lambda **a: t.map({"action": "map", "_room": ROOM, **a})  # noqa: E731
    check("desktop/small_thing.py:10-14 Flock.count | How many there are." in ask(text="flock.count"), f"a function, with its lines: {ask(text='flock.count')}")
    check(re.search(r"^\S+ ([\w.]+\.)?count( \||$)", ask(text="count").split("\n")[0]), "the name itself comes first")
    check("Bubble.drawTail" in ask(text="drawtail"), "the app's too")
    check("the counting" in ask(text="counting"), "a heading")
    check("fetched/" in ask(text="downloads"), "a place")
    check("many_things" not in ask(text="tally", path="small") and "Nothing in the map" in ask(text="tally", path="pair.py"), "inside one file")
    got = ask(text="f", path="many_things")
    check(len(got) <= ROOM and "are shown" in got, "many: cut, and said")


def case_what_was_read():
    t = turn("chat:read")
    t.tool({"action": "read", "path": "small_thing.py", "line": 11, "to": 13})
    said = "\n".join(fs._file_lines(t, t.now))
    check("lines 11 to 13 of 25 (Flock.count)" in said, f"the function the lines are in, not what holds it or sits in it: {said}")
    t.tool({"action": "read", "path": "many_things.py", "line": 1, "to": 40})
    check(" and 4 more)" in "\n".join(fs._file_lines(t, t.now)), "about six for a file")
    check("(Flock.count)" in fs.reading_note("chat:read"), "the next answer is told")
    t.tool({"action": "read", "path": "small_thing.py"})
    check("small_thing.py: all 25 lines\n" in "\n".join(fs._file_lines(t, t.now)) + "\n", "a file read whole needs no names")
    t.tool({"action": "read", "path": "many_things.py", "line": 1, "to": 2})
    put("many_things.py", BIG + "X = 1\n")
    check(re.search(r"many_things.py: lines 1 to 40 of 1,\d+, changed since", "\n".join(fs._file_lines(t, t.now))), "one that changed since: lines only")
    put("many_things.py", BIG)


def case_every_place_is_named():
    """A folder or file the code keeps something in, but that `places` does not name, is a gap in the map."""
    told = " ".join(a for a, _ in fs.places()).replace(",", " ").split()
    base, own, missed = {x.split("/")[0] for x in told}, {x for x in told if x.startswith("self/")}, set()
    for p in names:
        if re.search(r"_test\.py$|^test_", p.name) or p.name in ("hands_test_fakes.py", "fixer_drill.py"):
            continue
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"\bROOT / \"([^\"/]+)|\bat\(ROOT, \"([^\"/]+)|_DIR = ROOT / \"([^\"/]+)", text):
            x = next(filter(None, m.groups()))
            if x not in base and not x.endswith((".py", ".ps1", ".json", ".log")) and x not in ("__pycache__",):
                missed.add(x)
        for m in re.finditer(r"\bSELF / \"([^\"/]+)", text):
            x = m[1]
            if not x.endswith((".json", ".lock", ".holder", ".pyw", ".log")) and f"self/{x}/" not in own:
                missed.add("self/" + x)
    check(not missed, f"every folder of the install that the code uses is in the map: {sorted(missed)}")
    check(all(x + "/" in told for x in fixer_wall.OPEN), "and the ones programs may write in")


def case_first_words():
    for path, text, want in (
            ("a.py", "#!/usr/bin/env python\n# x\n\nr'''Does a thing\nwell. More.'''\n", "Does a thing well. More."),
            ("a.py", "x = 1\n", ""), ("b.md", "text\n\n## The plan\n", "The plan"), ("c.html", "<html><title>Shop</title>", "Shop"),
            ("d.js", "'use strict'\n// Draws the board\nlet x\n", "Draws the board"), ("e.css", "/* Colours of it */\n", "Colours of it"),
            ("f.sh", "#!/bin/sh\n# Builds it\nmake\n", "Builds it"), ("g.json", '{"a": 1}', ""), ("h.ts", "let a = 1  // no\n", "")):
        check(fs.first_words(path, text) == want, f"{path}: {fs.first_words(path, text)!r}")
    t = time.monotonic()
    [fs.first_words(n, x * 6000) for n in ("a.py", "a.js", "a.md") for x in ("\n", " \n", " ", "#", "/* ", "'", "- ")]
    check(time.monotonic() - t < 5, "a strange file can't hold it up")


class Chat:
    def __init__(self, slot="chat:p"):
        self.me = fs.Turn(slot, "do it", lambda f: None)
        self.work = fw.Work(slot, "default", self.me, lambda f: None, threading.Event(), held=dict)

    def do(self, tool, action, /, **args) -> str:
        return self.work.call(tool, {"action": action, "_room": ROOM, **args})[0]


def case_projects():
    a = Chat()
    a.do("projects", "new", name="game")
    check(LAID not in a.do("project_files", "list"), "an empty project has no layout")
    for rel, text in (("main.py", '"""Starts the game."""\nx = 1\n'), ("README.md", "# My game\n"), ("web/app.js", "// The page\nlet a = 1\n"), ("empty.txt", "")):
        a.work.call("change_file", {"path": rel, "replace": text})
    a = Chat()
    got = a.do("project_files", "read", path="main.py")
    check(LAID in got and "main.py (2 lines): Starts the game." in got and "README.md (1 lines): My game" in got
          and "web/app.js (2 lines): The page" in got and "\n1: " in got, f"the first look brings the layout: {got}")
    check(LAID not in a.do("project_files", "list"), "once in an answer")
    a.me.next_part()
    check(LAID in a.do("project_files", "search", text="x = 1"), "again in a fresh part")
    got = Chat().do("project_files", "list")
    check(got.count("main.py") == 1, "a bare first list is the layout")
    check(LAID not in Chat().do("project_files", "search", text="x = 1", _room=2000), "with little room it waits")
    check(not fs.is_outside("chat:p"), "his own project marks nothing")
    pid = a.work.turn.pid
    for i in range(300):
        fw._write(pid, f"part{i % 20}/file_number_{i}.py", f'"""Part {i} of it."""\n'.encode())
    got = Chat().do("project_files", "read", path="main.py")
    first = got.split("\n\n")[0]
    check(len(first) <= fs.LAYOUT_CHARS and "part7/ (15 files)" in first and "main.py" in first, f"many files: by folder, {len(first)} characters")
    got = Chat().do("project_files", "list")
    check("part19/file_number_299.py" in got and len(got) <= ROOM, "and a bare list still names them all")
    d = fw._load()
    d["projects"][pid]["outside"] = True
    fw._store(d)
    b = Chat("chat:p")
    text, outside = b.work.call("project_files", {"action": "list", "path": "main", "_room": ROOM})
    check(outside and fs.is_outside("chat:p"), "the layout of a project from outside marks the chat, as a read does")


def case_a_read_behind_the_layout():
    a = Chat("chat:long")
    a.do("projects", "new", name="long")
    pid = a.work.turn.pid
    for i in range(30):
        fw._write(pid, f"module_{i}.py", f'"""Part {i} of it, which does one thing and says so at some length here."""\n'.encode())
    fw._write(pid, "train.py", "".join(f"value_{i} = {i}  # {'x' * 30}\n" for i in range(601)).encode())
    a = Chat("chat:long")
    first, then = (a.do("project_files", "read", path="train.py") for _ in range(2))
    end = lambda got: re.sub(r"\d+", "N", got.rsplit("\n", 1)[1])  # noqa: E731
    check(LAID in first and LAID not in then and len(first) <= ROOM, f"the layout, once: {len(first)}")
    check("nearly used up" not in first and "read again from line" in first.rsplit("\n", 1)[1], f"a first read cut short by the layout says how to go on: {end(first)}")
    for room in (6000, 8000, 12000, 14000):
        a = Chat("chat:long")
        first, then = (a.do("project_files", "read", path="train.py", _room=room) for _ in range(2))
        shares(first, then, LAID, room)
        check("nearly used up" in end(then), f"{room} left: a read that the room itself cuts short says that: {end(then)}")
    check("nearly used up" in a.do("project_files", "read", path="train.py", _room=8000, _mapped=True), "the model can't say otherwise")


def case_his_documents_are_listed():
    docs = {"brief.md": "# What I want\nMore.\n"}
    own = fw._OwnCode("chat:docs", "do it", lambda f: None).give(docs, {})
    got = own.tool({"action": "list", "_room": ROOM})
    check(got.startswith(HEAD) and got.count("given/brief.md (2 lines)") == 1 and len(got) <= ROOM, "work on its own code: the first list names them beside the map")
    a = Chat("chat:docs")
    a.do("projects", "new", name="docs")
    a.work.call("change_file", {"path": "main.py", "replace": "x = 1\n"})
    b = Chat("chat:docs")
    b.work.turn = fw._ProjectFiles("chat:docs", lambda f: None).give(docs, {})
    b.work._named = lambda name="": None
    b.work.turn.pid, b.work.turn.name = a.work.turn.pid, "docs"
    got = b.do("project_files", "list")
    check(LAID in got and got.count("main.py") == 1 and got.count("given/brief.md (2 lines)") == 1, f"work on a project: beside the layout: {got}")


def case_what_the_model_is_told():
    tool = next(t["function"] for t in ba.RESEARCH if t["function"]["name"] == "my_code")
    check("map" in tool["parameters"]["properties"]["action"]["enum"] and "map" in tool["description"], "the tool offers it")
    about = ba.ABOUT.format(model="a", maker="b", engine="c", slot="")
    check("own folder" in about and "without a window" in about, "what it is made of says where its things stay")
    fs.build_map()
    check(fs._FACTS, "the server's start works it out beforehand")


try:
    for case in [v for k, v in list(globals().items()) if k.startswith("case_")]:
        case()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print(f"{checks} checks, {failed} failed")
sys.exit(1 if failed else 0)
