"""Checks of the skills I can drop in (brain_skills.py, 12-24): what the model is told, what it can open and what it never
can, the phone's switches. Fakes only, throwaway folders; Windows (junctions, the hidden folder).

    python desktop/run_tests.py skills
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path
from unittest import mock

HOME = tempfile.mkdtemp(prefix="fixer-skills-test-")
os.environ["FIXER_HOME"] = HOME
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import brain_skills as bs  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self  # noqa: E402

checks = failed = 0
logged: list[str] = []
COUNT = __import__("itertools").count()
BODY = "walrus-instructions"


class Ear(logging.Handler):
    def emit(self, r):
        logged.append(r.getMessage())


logging.getLogger().addHandler(Ear())


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


DIR = fd.SKILLS_DIR
shutil.rmtree(DIR, ignore_errors=True)
DIR.mkdir(parents=True)


def skill(name: str, text: str, folder: Path | None = None, **more) -> Path:
    d = (folder or DIR) / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_bytes(text.encode("utf-8"))
    for rel, data in more.items():
        p = d / rel.replace("__", "/").replace("_dot_", ".")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return d


def talk(steps, text="hi", slot=None):
    saw, tools, frames = [], [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        tools.append({t["function"]["name"] for t in p["_tools"]})
        step = steps[min(len(saw), len(steps)) - 1]
        if isinstance(step, str):
            return step, []
        return "", [{"id": f"c{len(saw)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
    real = fd._chat_llama_once, fd._web_results
    fd._chat_llama_once = model
    fd._web_results = lambda q, n, page=1: [{"title": "T", "url": "https://a.example/", "content": "page"}]
    try:
        p = {"instructions": "me", "slot": slot or f"chat:{next(COUNT)}", "messages": [{"role": "user", "text": text}]}
        fd._chat_agent(p, frames.append, threading.Event(), 1)
    finally:
        fd._chat_llama_once, fd._web_results = real
    told = "\n".join(m["content"] for m in saw[-1] if m["role"] == "tool")
    return saw[0][0]["content"], tools[0], frames, told


def op(**p):
    out: list = []
    try:
        fd.job_skills(p, out.append, threading.Event())
    except fd.UserFacing as e:
        return str(e)
    return {s["name"]: s for s in out[-1]["skills"]}


# ---- 1. the shape other agents use
skill("hermes", "---\nname: Hermes Style\nversion: 1.2.0\nmetadata:\n  hermes:\n    tags: [a, b]\n    description: not this one\n"
                "description: >\n  Folded over\n  two lines.\nlicense: MIT\n---\n# Title\nDo it.\n")
skill("quoted", '﻿---\r\nname: quoted\r\ndescription: "In quotes: yes"\r\n---\r\nBody\r\n')
skill("bare", "# A heading\n\nJust instructions, no header.\n")
found = {s["name"]: s for s in bs.find(DIR)}
check(found["hermes"]["description"] == "Folded over two lines." and found["hermes"]["title"] == "Hermes Style"
      and not found["hermes"]["problem"], "unknown and nested header keys are passed over, a folded description is joined")
check(found["quoted"]["description"] == "In quotes: yes", "quotes, a BOM and Windows line ends")
check(found["bare"]["description"] == "Just instructions, no header." and not found["bare"]["problem"], "no header at all works")

# ---- 2. there at the next message, gone when taken out, and hidden like my other files
system, tools, _, _ = talk(["ok"])
check("- hermes: Folded over two lines." in system and "open_skill" in tools, "listed, with the tool")
check("find_skills" not in system and "a script in one is only text" not in system
      and "a script in one is only text" in bs.TOOLS[0]["function"]["description"], "what is said once is on the tool")
skill("later", "---\ndescription: Came afterwards.\n---\nx")
check("- later: Came afterwards." in talk(["ok"])[0], "put in between two messages: there without a restart")
shutil.rmtree(DIR / "later")
check("later" not in talk(["ok"])[0], "taken out: gone")
for d in list(DIR.iterdir()):
    shutil.rmtree(d)
system, tools, _, _ = talk(["ok"])
check("open_skill" not in tools and "I keep skills" not in system and "find_skills" not in system,
      "no skills: nothing is said and there is no tool")

other = Path(tempfile.mkdtemp(prefix="fixer-skills-home-"))
(other / "skills").mkdir()                              # what the server does before it hides, on a home without it
check(sec.tuck(other) == [], "an empty skills folder is hidden")
store = sec.skills_folder(other)
bs.make_first(store)
try:
    shown = subprocess.run(["cmd", "/d", "/c", "dir", "/s", "/b", "/a", str(other / "skills")],
                           capture_output=True, text=True).stdout
    check("My skills" not in shown and "web-research" not in shown and "SKILL.md" not in shown,
          "an ordinary listing shows no skill, on the very first start too")
    check([s["name"] for s in bs.find(sec.at(other, "skills/My skills"))] == ["picture-prompt", "web-research"],
          "the store still finds them")
finally:
    sec.open_up(other)
shutil.rmtree(other, ignore_errors=True)

# ---- 3. what is sent
long = "".join(f"line {i} of the long one\n" for i in range(1500))
skill("a", f"---\ndescription: Alpha.\n---\n{BODY}\n", refs__template_dot_txt="the template", long_dot_md=long)
system, _, frames, told = talk([[("open_skill", {"name": "a"})], "ok"])
check("- a: Alpha." in system and BODY not in system, "names and one line each, not the instructions")
check('My own instructions for this, from my skill "a":' in told and BODY in told and "description: Alpha." in told
      and "Other files in this skill: long.md, refs/template.txt" in told, "the whole SKILL.md and the names of the rest")
check({"t": "status", "v": "Using your skill: a"} in frames, "it says which")
_, _, _, told = talk([[("open_skill", {"name": "A", "file": "refs\\template.txt"})], "ok"])
check('The file refs/template.txt of my skill "a":\nthe template' in told, "a file inside it, by name")
_, _, _, told = talk([[("open_skill", {"name": "a"})], [("open_skill", {"name": "a", "file": "SKILL.md"})], "ok"])
check("You already have this above." in told and told.count(BODY) == 1, "not twice")
s = bs.Skills(DIR)
got, start, parts = "", None, 0
while True:
    s.room = bs.SHARE
    part = s.open({"name": "a", "file": "long.md", **({"start": start} if start else {})}, 10 ** 6)
    parts += 1
    check(len(part) <= bs.PART, "one answer is bounded")
    body = part.split("\n", 1)[1]
    more = re.search(r"\n\nThere is more: open it again with start: (\d+)\.$", body)
    got += body[:more.start()] if more else body
    if not more or parts > 9:
        break
    start = more[1]                                     # as a string, the way local models send it
check(got == long and parts > 2, "a long file goes on by start with nothing lost")
check("past the end" in s.open({"name": "a", "file": "long.md", "start": 10 ** 7}, 10 ** 6), "past the end says so")
results = []
ba.run([{"role": "system", "content": "x"}, {"role": "user", "content": "go"}], bs.TOOLS,
       lambda m, t, c: (results.__init__(x["content"] for x in m if x["role"] == "tool") or "ok", []) if len(m) > 2 else
       ("", [{"id": str(i), "name": "open_skill", "arguments": json.dumps({"name": "a", "file": "long.md", "start": i * 100})}
             for i in range(6)]),
       None, None, None, lambda f: None, threading.Event(), 8000, skills=bs.Skills(DIR))
check(sum(map(len, results)) <= 8000 + 6 * 100 and any("No room" in r for r in results), "several at once stay within the room")
s = bs.Skills(DIR)
s.room = 4000
first = s.open({"name": "a", "file": "long.md"}, 8000)
check(len(first) <= 4000 and "No room" in s.open({"name": "a"}, 8000), "a turn's skills take no more than their share")
for i in range(45):
    skill(f"many-{i:02}", "---\ndescription: " + "word " * 300 + "\n---\n")
s = bs.Skills(DIR)
check(len(s.list) == bs.LISTED and len(s.prompt()) < len(bs.HOW) + 6000, "the list is bounded")
for i in range(45):
    shutil.rmtree(DIR / f"many-{i:02}")

# ---- 4. nothing run, nothing that isn't text, nothing from outside the folder
marker = Path(HOME) / "ran.txt"
outside = Path(HOME) / "outside"
outside.mkdir()
(outside / "leak-marker.txt").write_text("outside-secret " * 1000, encoding="utf-8")
(Path(HOME) / "secret.txt").write_text("outside-secret", encoding="utf-8")
d = skill("safe", "Run run.py.\n", run_dot_py=f"open(r'{marker}', 'w').write('x')\n", big_dot_txt="y" * (bs.MAX_FILE + 1),
          nul_dot_bin=b"ab\0cd", bad_dot_txt=b"\xff\xfe\xfa")
skill("huge", "z" * (bs.MAX_FILE + 1))
subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(d / "out"), str(outside)], capture_output=True, check=True)
subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(d / "loop"), str(d)], capture_output=True, check=True)
s = bs.Skills(DIR)


def opened(file: str) -> str:
    s.room = bs.SHARE
    return s.open({"name": "safe", "file": file}, 10 ** 6)


check("too big" in opened("big.txt"), "a huge file is refused")
check("isn't text" in opened("nul.bin") and "isn't text" in opened("bad.txt"), "a file that isn't text is refused")
huge = next(x for x in bs.find(DIR) if x["name"] == "huge")
check("too big" in huge["problem"] and "- huge" not in s.prompt(), "a huge SKILL.md is named a problem and never listed")
for bad in ("..", "../a/SKILL.md", "a/../../x", "..\\x", "..\\..\\..\\secret.txt", str(Path(HOME) / "secret.txt"), "/secret.txt",
            "C:secret.txt", "SKILL.md:s", "out/leak-marker.txt", "out\\leak-marker.txt"):
    said = opened(bad)
    check("no file called" in said and "outside-secret" not in said, f"refused: {bad}")
check("switched on" in s.open({"name": "..", "file": "secret.txt"}, 10 ** 6), "a name is a skill, not a path")
check("open(r'" in opened("run.py") and not marker.exists(), "a script is only text, never run")
listed = bs.files(DIR, "safe")
check(listed == ["SKILL.md", "bad.txt", "big.txt", "nul.bin", "run.py"], f"links are not followed: {listed}")
check(bs.size(DIR, "safe") < bs.MAX_FILE + 2000, "nor counted")
subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(DIR / "linked"), str(outside)], capture_output=True, check=True)
check("linked" not in {x["name"] for x in bs.find(DIR)}, "a skill folder that is a link is not a skill")
os.rmdir(DIR / "linked")

# ---- 5. my own instruction, not outside content
talk([[("open_skill", {"name": "a"})], "ok"], slot="clean")
check(not fixer_self.is_outside("clean"), "opening one leaves the chat clean")
talk([[("open_skill", {"name": "a"})], [("web_search", {"query": "x"})], "ok"], slot="clean")
check(fixer_self.is_outside("clean"), "what it has the model fetch from the web still counts")

# ---- 6. the phone's switches
mine = op()
check(mine["a"]["on"] and mine["a"]["size"] > len(long) and mine["a"]["description"] == "Alpha." and "problem" in mine["huge"],
      "the list says size, on and what is wrong")
check(not op(action="set", name="A", on=False)["a"]["on"] and fd._read_owner()["skills_off"] == ["a"], "off, and kept")
system, _, _, told = talk([[("open_skill", {"name": "a"})], "ok"])
check("- a:" not in system and "no skill called a switched on" in told and BODY not in told, "off: not listed, not openable")
check(not op()["a"]["on"], "still off when read again")
check(op(action="set", name="a", on=True)["a"]["on"] and "skills_off" not in fd._read_owner(), "on again")
for bad in ({"action": "run"}, {"action": "set", "name": "nope", "on": True}, {"action": "set", "name": "a", "on": "yes"},
            {"action": "remove", "name": ".."}, {"action": "remove", "name": "../.."}, {"action": "remove"}):
    check(isinstance(op(**bad), str), f"refused: {bad}")
check((DIR / "a").is_dir() and DIR.is_dir(), "and nothing went")
kept = fd.MODEL_SETTINGS.read_bytes() if fd.MODEL_SETTINGS.exists() else None
for damaged in ('{"skills_off": "a"}', '{"skills_off": [1]}', "not json at all {"):
    fd.MODEL_SETTINGS.write_text(damaged, encoding="utf-8")
    system, tools, _, _ = talk(["ok"])
    check("I keep skills" not in system and "open_skill" not in tools, f"nothing offered with {damaged}")
    check(isinstance(op(), str) and isinstance(op(action="set", name="a", on=True), str)
          and isinstance(op(action="remove", name="a"), str) and (DIR / "a").is_dir()
          and fd.MODEL_SETTINGS.read_text(encoding="utf-8") == damaged, f"said, and left alone: {damaged}")
if kept is None:
    fd.MODEL_SETTINGS.unlink()
else:
    fd.MODEL_SETTINGS.write_bytes(kept)
op(action="set", name="safe", on=False)
with open(DIR / "safe" / "run.py", "rb"):
    said = op(action="remove", name="safe")
check("open on your computer" in str(said) and (DIR / "safe" / "SKILL.md").is_file(), "something open: nothing is deleted")
left = op(action="remove", name="safe")
check("safe" not in left and not (DIR / "safe").exists() and "a" in left and (DIR / "a" / "long.md").is_file(),
      "removal deletes that skill's folder only")
check((outside / "leak-marker.txt").is_file() and not list(DIR.glob(".gone-*")), "and nothing a link in it pointed to")
check("skills_off" not in fd._read_owner(), "its switch is forgotten with it")
check("skills" in fd.JOBS and "skills" in fd.IMMEDIATE, "the phone can ask")

# ---- 7. the log
logged.clear()
talk([[("open_skill", {"name": "a"})], "ok"])
line = next(x for x in logged if x.startswith("chat turn:"))
check(line.endswith("skills=a") and BODY not in line, f"the log names what was opened: {line}")
logged.clear()
talk(["ok"])
check(next(x for x in logged if x.startswith("chat turn:")).endswith("skills=none"), "or none")

# ---- 8. the two examples
fresh = Path(HOME) / "fresh" / "skills"
fresh.parent.mkdir()
bs.make_first(fresh)
made = {x["name"]: x for x in bs.find(fresh)}
check(set(made) == {"picture-prompt", "web-research"} and not any(x["problem"] for x in made.values())
      and made["web-research"]["description"] == "Research a question on the web and answer with sources.", "both, and usable")
(fresh / "picture-prompt" / "SKILL.md").write_text("mine now", encoding="utf-8")
shutil.rmtree(fresh / "web-research")
(fresh / ".gone-0123abcd").mkdir()
bs.make_first(fresh)
check((fresh / "picture-prompt" / "SKILL.md").read_text(encoding="utf-8") == "mine now" and not (fresh / "web-research").exists(),
      "an edited one stays mine, a deleted one stays deleted")
check(not (fresh / ".gone-0123abcd").exists(), "a half-finished removal is cleared")
shutil.rmtree(fresh / "picture-prompt")
bs.make_first(fresh)
check(not list(fresh.iterdir()), "an empty folder is left empty")

# ---- the tray opens it and never makes it
icon_menu = types.SimpleNamespace(SEPARATOR=None)
with mock.patch.dict(sys.modules, {"pystray": types.SimpleNamespace(Menu=icon_menu, MenuItem=None, Icon=None),
                                   "PIL": mock.MagicMock()}):
    import tray  # noqa: E402
opened_at, told_ = [], []
me = types.SimpleNamespace(icon=types.SimpleNamespace(notify=lambda *a: told_.append(a)))
empty = Path(HOME) / "no-home"
empty.mkdir()
with mock.patch.object(tray, "ROOT", empty), mock.patch.object(tray, "LOG", empty / "tray.log"), \
        mock.patch.object(os, "startfile", opened_at.append, create=True):
    tray.Tray.open_skills(me)
    check(not opened_at and told_ and not list(empty.glob("*skills*")), "no folder yet: said, not made")
    (empty / "skills" / "My skills").mkdir(parents=True)
    tray.Tray.open_skills(me)
    check(opened_at == [str(empty / "skills" / "My skills")], "opens it")

print(f"{checks} checks, {failed} failed", flush=True)
shutil.rmtree(HOME, ignore_errors=True)
os._exit(1 if failed else 0)
