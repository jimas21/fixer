"""Checks of the terminal (fixer_term.py) and of projects whose programs run for real: real processes behind the real wall, in
throwaway folders. No live Fixer, no internet, no administrator rights, nothing changed in Windows.

    python desktop/run_tests.py term"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import zipfile
from pathlib import Path

LAB = os.path.realpath(tempfile.mkdtemp(prefix="fixer-term-test-"))
TMP = os.path.join(LAB, "install")
os.environ.update(FIXER_HOME=TMP, FIXER_COMFY="0", FIXER_TEST_TOKEN="a-key-of-the-owner")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import fixer_box as box  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_term as term  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall as wall  # noqa: E402
import fixer_work as fw  # noqa: E402
import fixer_yes  # noqa: E402

ROOT, HIS, HERE = Path(TMP), Path(LAB) / "his", Path(__file__).resolve().parent
PY = f'& "{sys.base_prefix}\\python.exe"'
checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what[:1500])


class Env:
    @staticmethod
    def known_folder(name):
        return HIS / name


class Chat:
    """One answer in one chat, with the project tools and the hands."""

    def __init__(self, said="do it", slot="chat:a", mode="default"):
        self.frames, self.cancel = [], threading.Event()
        self.me = fs.Turn(slot, said, self.frames.append)
        self.work = fw.Work(slot, mode, self.me, self.frames.append, self.cancel, held=dict, fetch=None, moved=True)
        self.hands = fh.Hands(slot, mode, "", said, self.me, self.frames.append, self.cancel, Env(), self.work)

    def do(self, name, action=None, /, **args) -> str:
        args = {**({"action": action} if action else {}), **args}
        return (self.hands if name in fh.NAMES else self.work).call(name, args)[0]

    def sh(self, command, **k) -> str:
        return self.do("terminal", command=command, **k)

    def yes(self, always=False) -> str:
        text = self.hands.question()
        ask = fixer_yes.open_asks(self.hands.slot)[-1]
        return text, self.hands.answer("yes", ask, always)

    @property
    def top(self) -> Path:
        return fw._at(self.work.turn.pid)


def project(name="demo", files=None, mode="default", slot="chat:a", said="do it", **k) -> Chat:
    c = Chat(said, slot, mode)
    got = c.do("projects", "new", name=name, **k)
    check("is made, empty" in got, f"made: {got}")
    for rel, text in (files or {}).items():
        c.do("change_file", path=rel, replace=text)
    return c


def fresh() -> None:
    term.forget(None)
    fw.forget_all()
    d = fw._load()
    for pid in list(d["projects"]):
        check(fw._drop(d, pid), "a project of the last case goes")
        fw._store(d)
    fs.forget_records()
    fixer_yes.forget(None)
    shutil.rmtree(HIS, ignore_errors=True)
    for d in ("desktop", "code"):
        (HIS / d).mkdir(parents=True)


def alive(pid: int) -> bool:
    return f'"{pid}"' in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout


def until(f, seconds=15) -> bool:
    end = time.monotonic() + seconds
    while not f() and time.monotonic() < end:
        time.sleep(0.1)
    return bool(f())


# ---------------------------------------------------------------- the cases

def case_words():
    new = [t for t in fh.tools() if t["function"]["name"] in term.NAMES]
    check(len(new) == 2 and len(json.dumps(new)) < 1900 and len(json.dumps(fh.tools())) < 6800, f"short: {len(json.dumps(new))} {len(json.dumps(fh.tools()))}")
    s = ba.step_of("terminal", {"command": "npm run build"})
    check((s["kind"], s["what"]) == ("code", "npm run build") and "Running a Command" in s.values() and "Ran a Command" in str(s), f"the step: {s}")
    check("Stopping a Command" in str(ba.step_of("terminal_jobs", {"action": "stop"})), "and of a job")
    out = "\n".join(f"line {i} " + "x" * 90 for i in range(1, 1001))
    got = term.shown(out, "abc")
    check(len(got) < 11_500 and got.startswith("1: line 1 ") and "1000: line 1000 " in got and "id abc, from_line" in got, f"cut: {len(got)}")
    check(term.page(out, 400).startswith("400: line 400") and "Go on with from_line" in term.page(out, 400) and "That is the end" in term.page(out, 990), "paged")
    check(len(term.shown("y" * 300_000, "abc")) < 9000, "one endless line")
    for cmd, why in (("python desktop/fixerctl.py deploy", "from inside a job"), ("Remove-Item -Recurse -Force C:\\", "delete Windows"), ("rm -rf ~", "delete Windows"),
                     ("Remove-Item -Recurse -Force D:\\", "delete Windows"), ("rd /s /q D:\\FixerDesktop", "delete Windows"), ("rm -rf d:/fixerdesktop/", "delete Windows"),
                     ("rm -r $env:USERPROFILE", "delete Windows"), ("rd /s /q C:\\Windows", "delete Windows"), ("rd /s /q C:\\Windows\\System32", "delete Windows"),
                     ("format d:", "undone"), ("Start-Process x -Verb RunAs", "administrator"), ("schtasks /create /tn x", "administrator"),
                     ("cmdkey /list", "saved keys"), ("git credential fill", "saved keys")):
        try:
            term.refused(cmd)
            check(False, f"refused: {cmd}")
        except fw.Trouble as e:
            check(why in str(e), f"refused with its reason: {cmd}: {e}")
    for cmd in ("Remove-Item -Recurse build", "rm C:\\Users\\x\\proj\\a.txt", "rm -rf ./dist", "npm run format", "python -m black --check C:\\x", "del C:\\code\\a.txt", "del D:\\code\\a.txt",
                'python -c "print(\'{:>3}\'.format(3))"', "git commit -m 'format the table'"):
        try:
            term.refused(cmd)
            check(True, "")
        except fw.Trouble as e:
            check(False, f"let through: {cmd}: {e}")
    f = term.from_outside
    check(not f("pip install flask", "Collecting flask\n Downloading https://files.pythonhosted.org/x.whl") and not f("npm ci", "see https://github.com/a/b"),
          "a plain install brings no words in")
    check(f("git clone https://github.com/a/b", "") and f("curl http://x.org", "") and f("python a.py", "got https://evil.example/x") and
          f("pip install --index-url https://x.org/simple a", "") and f("pip install a; python b.py", "https://evil.example"), "what does")
    check(not f("npm run dev", "Local: http://localhost:5173/\n see https://vitejs.dev/guide") and f("python x.py", "https://vitejs.dev.evil.example/a"), "its own address and help pages")


def case_real():
    fresh()
    c = project("count down!".replace(" ", "-").replace("!", ""), {"app.py": "import os, sys\nprint('hello from', os.getcwd())\nopen('made.txt','w').write('x')\n"})
    check(c.top == ROOT / "Projects" / "count-down" and (c.top / "app.py").is_file(), "a real folder under Projects")
    got = c.sh(f"{PY} app.py")
    check(got.startswith("Exit code 0 after") and "hello from" in got and "Changed: made.txt" in got and (c.top / "made.txt").is_file(), f"run for real: {got}")
    run = [f["v"] for f in c.frames if f["t"] == "status" and f["v"].startswith("Running: ")]
    check(run and "app.py" in run[0], f"the live line: {run}")
    check(not c.hands.needs and not fs.is_outside("chat:a"), "nothing asked, nothing marked")
    got = c.sh(f"{PY} -c 'import sys; print(1); sys.exit(3)'")
    check(got.startswith("Exit code 3"), f"how it ended: {got}")
    check(c.sh("Write-Output 'Grüße, 你好'").count("Grüße, 你好") == 1, "letters come through")
    check("Exit code 0" in c.sh("Write-Output one\nif ($true) {\n  Write-Output two\n}") and "Exit code 5" in c.sh("exit 5"), "a script of several lines")
    check("two" in c.sh("echo one && echo two", shell="cmd"), "cmd")
    check("got: typed text" in c.sh(f"{PY} -c \"print('got:', input())\"", input="typed text"), "input")
    check("in" + os.sep in c.sh("mkdir sub | Out-Null; echo in\\") and (c.top / "sub").is_dir(), "a folder is made")
    check("sub" in c.sh("(Get-Location).Path", where="sub") and "Not done" in c.sh("ls", where="nowhere"), "in a folder of the project")
    got = c.sh("ls", where="../..")
    check("Not done" in got, f"not above it: {got}")
    line = (c.me.finish(), next((f["v"] for f in c.frames if f["t"] == "read"), ""))[1]
    check("exit code 0" in line, f"the computer's line under the answer: {line}")
    env = term.environment(c.top)
    check("a-key-of-the-owner" not in str(env.values()) and "a-key-of-the-owner" not in c.sh("Get-ChildItem env: | Out-String -Width 500"), "no key of his in the environment")
    check(str(ROOT / "venv").lower() not in env["PATH"].lower() and env["APPDATA"].startswith(str(ROOT / "tools")), "and nothing of Fixer's own")
    check("no such" in c.do("terminal_jobs", "read", id="zzzzzz"), "a job that is not there")


def case_app():
    """"Make me a small countdown app and put it on my desktop": made, run, placed, and nothing asked."""
    fresh()
    c = project("countdown", {"countdown.py": "import sys\nfor i in range(3, 0, -1):\n    print(i)\n"}, said="make me a small countdown app and put it on my desktop")
    check("1: 3" in c.sh(f"{PY} countdown.py"), "it runs")
    # (the packer is stood in for: nothing is downloaded here)
    c.sh("mkdir dist | Out-Null; Set-Content dist/countdown.exe 'a program'")
    # (his folders here lie under AppData, which the courier refuses for real: it runs with that one name taken out)
    fp = fh.OF["place"]
    real, fp.COURIER = fp.COURIER, HIS / "courier.py"
    fp.COURIER.write_text(f"import sys\nsys.path.insert(0, {str(HERE)!r})\nimport fixer_courier as c\nc.PRIVATE.discard('appdata')\nsys.exit(c.main())\n")
    fp.fixer_courier.PRIVATE.discard("appdata")
    got = c.do("place", item="dist/countdown.exe", **{"as": "pc_folder", "to": "desktop"})
    fp.COURIER = real
    fp.fixer_courier.PRIVATE.add("appdata")
    check((HIS / "desktop" / "countdown.exe").is_file() and not c.hands.needs, f"on his desktop, no question: {got}")


def case_run_code():
    fresh()
    c = project("adds", {"adds.py": "def add(a, b):\n    return a + b\n", "test_adds.py": "from adds import add\n\ndef test_a():\n    assert add(1, 2) == 3\n"})
    got = c.do("run_code", what="tests")
    check("1 test passed" in got or "1 passed" in got, f"tests, for real: {got}")
    got = c.do("run_code", what="words", text="import adds, sys\nprint(adds.add(2, 2), sys.prefix)")
    check("4 " in got and "venv" not in got, f"python: {got}")
    c.do("change_file", path="test_adds.py", find="== 3", replace="== 4")
    got = c.do("run_code", what="tests")
    check("1 of 1" in got or "failed" in got, f"a failing one: {got}")
    check(c.work.failing and any("did not go well" in x for x in c.me._carried()), "is carried into a fresh part")
    import fixer_wall
    if fixer_wall.MINE < 0x2000:
        print("(not looked at here: a project that is shut in. Behind the wall Windows does not let the box be set up)")
        return
    off = fw.Work("chat:a", "default", fs.Turn("chat:a", "", lambda f: None), lambda f: None, threading.Event(), held=dict, fetch=None, moved=True)
    ready, run, went = box.ready, box.run, []
    box.ready, box.run = (lambda: None), lambda pid, home, argv, **k: went.append(pid) or box.Ran(0, "exit", 0.1, "x", 0, None)
    try:
        got = off.call("run_code", {"what": "words", "text": "print(1)"})[0]
        check(went and went[0] != off.turn.pid and "on a copy" in got and not (ROOT / "work" / went[0]).exists(), f"without the hands: shut in, on a copy: {got}")
    finally:
        box.ready, box.run = ready, run


def case_cut_and_stop():
    fresh()
    c = project("long")
    got = c.sh(f"{PY} -c \"[print('row', i, 'x'*60) for i in range(5000)]\"")
    ident = got.split("Job ")[1][:6]
    check(len(got) < 12_000 and "row 0 " in got and "row 4999 " in got and "left out" in got, f"head and tail: {len(got)}")
    got = c.do("terminal_jobs", "read", id=ident, from_line=2500)
    check("2500: row 2499 " in got and "Go on with from_line" in got, "any part can be read")
    # a tree of three: the shell, a program, its child
    (c.top / "tree.py").write_text("import subprocess,sys,time\nif len(sys.argv)<2:\n p=subprocess.Popen([sys.executable,__file__,'x']); print('pids',p.pid,flush=True)\ntime.sleep(600)\n")
    out = []
    t = threading.Thread(target=lambda: out.append(c.sh(f"{PY} tree.py")))
    t.start()
    check(until(lambda: any("pids" in j.last() for j in term.JOBS.values())), "the tree runs")
    kid = int(next(j.last() for j in term.JOBS.values() if "pids" in j.last()).split()[1])
    check(alive(kid), "with a child")
    c.cancel.set()
    t.join(15)
    check(out and "Stopped after" in out[0] and until(lambda: not alive(kid), 5), f"Stop ends all of it: {out}")
    c.cancel.clear()
    got = c.sh(f"{PY} -c 'import time; time.sleep(60)'", minutes=0.03)
    check("Stopped after" in got and "Use background" in got, f"the time limit: {got}")


def case_background():
    fresh()
    c = project("serve", {"loop.py": "import sys,time\nprint('up',flush=True)\nfor l in sys.stdin:\n  print('heard',l.strip(),flush=True)\n"})
    got = c.sh(f"{PY} loop.py", background=True)
    check("it goes on in the background" in got and "up" in got, f"in the background: {got}")
    ident = got.split("Job ")[1][:6]
    c.me.finish()
    c = Chat()                                           # the next answer of the chat
    check(f"{ident} is running" in term.note("chat:a") and "running" not in term.note("chat:b"), f"named in the next message: {term.note('chat:a')}")
    check(c.work.turn.pid and "heard yes" in c.do("terminal_jobs", "type", id=ident, text="yes"), "typed into, an answer later")
    check(ident in c.do("terminal_jobs", "list") and any("Running in the background" in x for x in c.me._carried()), "listed, and carried")
    other = Chat(slot="chat:b")
    check("no such" in other.do("terminal_jobs", "stop", id=ident), "another chat has no hold of it")
    c.do("terminal_jobs", "stop", id=ident)
    check(term.JOBS[ident].ended == "stopped" and not term.note("chat:a"), "stopped on his word")
    for _ in range(term.MOST):
        c.sh(f"{PY} loop.py", background=True)
    check("stop one first" in c.sh(f"{PY} loop.py", background=True), "a most of them")
    d = fw._load()
    check(fw._drop(d, c.work.turn.pid) and not any(not j.ended for j in term.JOBS.values()) and not c.top.exists(), "they end with their project")
    fw._store(d)
    # with the server: a second process stands for it
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import fixer_wall as w,fixer_term as t;from pathlib import Path;w.guard_me();print(w.ready());top=w.HOME/'Projects'/'x';top.mkdir(exist_ok=True)\n"
            "e=t.environment(top);j=t.start([sys.base_prefix+'\\\\python.exe','-c','import os,time;print(os.getpid(),flush=True);time.sleep(600)'],'sleep',slot='chat:s',mode='',pid='',cwd=top,env=e,minutes=None,background=True,folders=[top])\n"
            "\nwhile not j.last(): time.sleep(.1)\nprint(j.last(),flush=True);time.sleep(600)")
    p = subprocess.Popen([sys.executable, "-B", "-c", code, str(HERE)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    said = [p.stdout.readline().strip(), p.stdout.readline().strip()]
    check(said[0] == "None" and said[1].isdigit() and alive(int(said[1])), f"a server with a job: {said}")
    p.kill()
    p.wait()
    check(said[1].isdigit() and until(lambda: not alive(int(said[1])), 5), "the job dies with it")
    check("ended because Fixer restarted: sleep" in term.note("chat:s") and not term.note("chat:s"), "and the next start says so, once")


def case_home():
    """12-27: a program's home is inside, always; the names of his folders in a command still mean his."""
    fresh()
    c = project("homes")
    inside = str(ROOT / "tools" / "cache" / "home")
    got = c.sh(f"{PY} -c \"import pathlib; p = pathlib.Path.home(); (p / 'left.txt').write_text('x'); print(p)\"")
    check(inside in got and (Path(inside) / "left.txt").is_file(), f"a program finds a home it can write in: {got}")
    seen, real = [], term.environment
    term.environment = lambda *a, **k: seen.append(real(*a, **k)) or seen[-1]
    try:
        c.sh("echo hi")
        c.sh(f"Get-Content '{HIS}\\code\\none.txt'")
        c.yes()
    finally:
        term.environment = real
    check([e["USERPROFILE"] for e in seen] == [inside, inside] and all(e[k].startswith(str(ROOT)) for e in seen for k in ("HOME", "APPDATA", "LOCALAPPDATA", "TEMP")),
          f"also with a folder of his in the job: {[e['USERPROFILE'] for e in seen]}")
    for shell, said, want in (("cmd", "dir %USERPROFILE%\\x %HOMEDRIVE%%HOMEPATH%", "dir %FIXER_HIS_HOME%\\x %FIXER_HIS_HOME%"),
                              ("powershell", "ls $env:userprofile; ${env:HOME}", "ls $env:FIXER_HIS_HOME; ${env:FIXER_HIS_HOME}"),
                              ("bash", "ls ~/x ~; cd $HOME; echo ${HOME}/a", "ls $FIXER_HIS_HOME/x $FIXER_HIS_HOME; cd $FIXER_HIS_HOME; echo ${FIXER_HIS_HOME}/a"),
                              ("bash", "git diff HEAD~1; echo $homepage; pip install a~=1.0 '~/q'", "git diff HEAD~1; echo $homepage; pip install a~=1.0 '~/q'")):
        check(term.for_shell(said, shell) == want, f"{shell}: {term.for_shell(said, shell)}")
    home = os.environ["USERPROFILE"]
    for said in ("[Environment]::GetFolderPath('MyDocuments')", "explorer shell:Personal", "[Environment]::GetFolderPath([Environment+SpecialFolder]::Personal)"):
        check(str(HIS / "documents") in term._spelled(said, Env.known_folder), f"{said}: {term._spelled(said, Env.known_folder)}")
    check(term._spelled("type $env:APPDATA\\x %TEMP%\\y") == "type $env:APPDATA\\x %TEMP%\\y" and term._spelled("cd ~") == f"cd {home}",
          "what leads a program inside is not read as his")
    got = term.his_named("--in=$env:USERPROFILE\\x;%USERPROFILE%;~/y;a~b")
    check(got == f"--in={home}\\x;{home};{home}/y;a~b", f"in a connection's arguments too: {got}")
    check(term.his_named("~/y") == f"{home}/y", term.his_named("~/y"))
    his = home
    env = term.environment(c.top)
    for k, name in (("GIT_CONFIG_GLOBAL", ".gitconfig"), ("RUSTUP_HOME", ".rustup")):
        check(env.get(k) == (os.path.join(his, name) if os.path.exists(os.path.join(his, name)) else None), f"{k}: what git and cargo knew of him they still do")
    check(env["npm_config_fund"] == env["npm_config_audit"] == env["npm_config_update_notifier"] == "false" and env["PIP_DISABLE_PIP_VERSION_CHECK"] == "1", "npm and pip ask nothing of their own")


def case_places():
    fresh()
    (HIS / "code" / "a.txt").write_text("his")
    c = project("walls")
    got = c.sh(f"Set-Content '{HIS}\\code\\a.txt' changed")
    check(got == term.WAITS and (HIS / "code" / "a.txt").read_text() == "his", f"a folder of his asks: {got}")
    text, back = c.yes()
    check(text.startswith("**Let a command write in code?**") and "**What:** " in text and "Replaces or moves files" in text
          and f"**Where:** `{HIS}\\code` (everything in it)" in text and "can change and delete anything in it, with no undo" in text
          and "\n**Why:** the command names it\n" in text and "**details**" in text and "Always: this project in this folder." in text, f"the question: {text}")
    check("Exit code 0" in back and (HIS / "code" / "a.txt").read_text().strip() == "changed", f"his yes runs it: {back}")
    check("Exit code 0" in c.sh(f"Add-Content '{HIS}\\code\\a.txt' more") and not c.hands.needs, "the same folder is not asked again in this job")
    check(c.sh("ls", where=str(HIS / "desktop")) == term.WAITS, "another one is")
    check(c.sh("ls", where=str(HIS / "desktop"), background=True) == term.WAITS, "whatever the rest")
    c = Chat()
    c.sh("ls", where=str(HIS / "desktop"))
    text, back = c.yes(always=True)
    kept = list(fixer_yes.switches()["writes"])
    check([k for k in kept if k.startswith("project:") and k.endswith(f"|{HIS}\\desktop".lower())] and "Exit code 0" in back, f"always: {kept} {back}")
    # not named, but tried: the wall holds
    got = c.sh("$p = '..'; $q = Join-Path (Join-Path (Join-Path $PWD $p) $p) 'code2'; New-Item -ItemType Directory $q")
    check(not (ROOT / "code2").exists(), f"a write beside the project fails: {got}")
    for d in ("code", "self"):
        (ROOT / d).mkdir(exist_ok=True)
        (ROOT / d / "x.py").write_text("ours")
        check("part of Fixer itself" in c.sh(f"Set-Content '{ROOT}\\{d}\\x.py' bad"), f"{d}: named, refused")
        got = c.sh(f"$r = Split-Path (Split-Path $PWD); Set-Content (Join-Path $r '{d}\\x.py') bad")
        check((ROOT / d / "x.py").read_text() == "ours" and "Exit code 0" not in got, f"{d}: a write fails: {got}")
    c = Chat(said="fix it but don't touch anything on my desktop")
    check("leave that folder alone" in c.sh("ls", where=str(HIS / "desktop")), "what he said to leave alone, whatever he once switched")
    # a chat that read the web asks before the first run, once
    fs.mark_outside("chat:a")
    c = Chat()
    check(c.sh("echo hi") == term.WAITS and c.do("run_code", what="words", text="print(1)") == term.WAITS, "after the web it asks first")
    text, back = c.yes()
    check("**Run 2 commands?**" in text and "`echo hi`" in text and "Programs can read your files and go online" in text and "Exit code 0" in back, f"{text} {back}")
    check("Exit code 0" in Chat().sh("echo hi"), "once a job")


@contextlib.contextmanager
def his_pc():
    """A made-up user folder for one case, and the courier that reaches it (it lies under AppData, which the real one refuses)."""
    was, mine = os.environ["USERPROFILE"], HIS / "profile"
    for d in ("Documents", "Desktop", "code"):
        (mine / d).mkdir(parents=True, exist_ok=True)
    fp = fh.OF["place"]
    real, wrapper = fp.COURIER, HIS / "courier.py"
    wrapper.write_text(f"import sys\nsys.path.insert(0, {str(HERE)!r})\nimport fixer_courier as c\nc.PRIVATE.discard('appdata')\nsys.exit(c.main())\n")
    fp.COURIER, os.environ["USERPROFILE"] = wrapper, str(mine)
    try:
        yield mine
    finally:
        fp.COURIER, os.environ["USERPROFILE"] = real, was


def case_his_names():
    fresh()
    with his_pc() as mine:
        c = project("names", {"who.py": "import os, pathlib\nfor k in ('USERPROFILE', 'HOME', 'APPDATA', 'TEMP'):\n    print(os.environ[k])\nprint(pathlib.Path.home())\n"
                                        "(pathlib.Path.home() / 'Documents' / 'own.txt').write_text('x')\nprint(pathlib.Path.home() / 'Documents' / 'own.txt')\n"})
        got = c.sh(f"{PY} who.py")
        check(str(mine) not in got and not list((mine / "Documents").iterdir()), f"Path.home() is not his: {got}")
        check("This Documents is Fixer's own, in " in got, f"and a look-alike is said to be one: {got}")
        got = c.sh("Set-Content ~\\code\\one.txt 1; Set-Content $HOME\\code\\two.txt 2; Set-Content \"$env:USERPROFILE\\code\\three.txt\" 3")
        check(got == term.WAITS, f"his folder, by its short names, is asked about: {got}")
        text, back = c.yes()
        check(f"`{mine}\\code` (everything in it)" in text and sorted(p.name for p in (mine / "code").iterdir()) == ["one.txt", "three.txt", "two.txt"],
              f"and reached: {back} {list((mine / 'code').iterdir())}")
        check("Exit code 0" in c.sh("echo 4> %USERPROFILE%\\code\\four.txt", shell="cmd") and (mine / "code" / "four.txt").is_file(), "from cmd too")
        check("Exit code 0" in c.sh(f"Set-Content ~\\code\\five.txt 5; {PY} who.py") and str(mine) + "\\AppData" not in c.sh(f"{PY} who.py"),
              "with the folder granted, a program's home stays inside")
        # a folder that is not there is asked about by its own name, made for the run, and goes if it stays empty
        new = mine / "Documents" / "comfy" / "models"
        check(c.sh(f"echo '{new}'") == term.WAITS, "a folder that is not there yet")
        text, back = c.yes()
        check(f"`{new}` (new folder)" in text and "Exit code 0" in back and not new.exists() and not new.parent.exists() and new.parent.parent.is_dir(), f"gone again: {text} {back}")
        check("Exit code 0" in c.sh(f"Set-Content '{new}\\kept.txt' 1") or c.yes()[1], "what it wrote stays")
        check((new / "kept.txt").is_file(), "in the folder made for it")


def case_his_yes():
    fresh()
    with his_pc() as mine:
        docs = mine / "Documents"
        c = project("yes")
        check(c.sh(f"comfy --workspace '{docs}'") == term.WAITS, "a program by its name")
        text, _ = c.yes(always=True)
        key = f"project:{c.work.turn.pid}|{docs}"
        check("**Let a command write in Documents?**" in text and "Always: this project in this folder." in text and fixer_yes.always("writes", key)
              and [k for k in fixer_yes.switches()["writes"] if k.endswith("documents")] == [key.casefold()], f"its question says what is kept: {text} {fixer_yes.switches()['writes']}")
        check(c.sh(f"comfy again '{docs}'") != term.WAITS, "not asked again")
        check(c.sh(f"echo '{docs}\\sub\\deeper\\'") == term.WAITS, "a folder below it is")
        c.hands.needs.clear()
        fixer_yes.forget(None)
        check(Chat(slot="chat:b").sh(f"comfy again '{docs}'") == term.WAITS, "and so is another chat, for the same program")
        fixer_yes.owner_said(f"Ask again for {docs}", lambda f: None, [], lambda t: None)
        check(not fixer_yes.always("writes", key), "and it can be taken back")
        # never for the name of a program: any file can have it, and a launcher starts anything. One kept so from before does not count
        for line in ("comfy", "env comfy", "timeout 5", "pytest", "comfy (Remove-Item x)"):
            fixer_yes._change(lambda d, n=line.split()[0]: d.setdefault("switches", {}).setdefault("writes", []).append(f"{n}|{docs}".casefold()))
            fixer_yes.agree("chat:c", [f"write:{line.split()[0]}|{docs}"])
            check(Chat(slot="chat:c").sh(f"{line} '{docs}'") == term.WAITS, f"asked: {line}")
        check(not [k for k in fixer_yes.switches()["writes"] if not k.startswith("project:")] and not fixer_yes.always("writes", f"comfy|{docs}"), "nor is it shown as kept")
        got = Chat(slot="chat:c")
        got.sh(f"env comfy '{docs}'")
        text, _ = got.yes(always=True)
        check("Always: this chat in this folder." in text and [k for k in fixer_yes.switches()["writes"] if k.endswith("documents")] == [f"chat:chat:c|{docs}".casefold()], f"without a project: {text}")
        fixer_yes.owner_said(f"Ask again for {docs}", lambda f: None, [], lambda t: None)
        fixer_yes.switch("run_folder", str(docs), "default")
        check(Chat().sh(f"Set-Content '{docs}\\x.txt' 1") != term.WAITS, "an answer kept from before counts for the folder it names")
        fixer_yes.forget(None)
        # what starts or signs in by itself is never opened, and not asked about
        startup = mine / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        c = Chat()
        got = c.sh(f"Set-Content '{startup}\\go.cmd' 1")
        check(got != term.WAITS and not (startup / "go.cmd").exists() and "Programs can only read in" in got and "starts by itself" in got, f"Startup: {got}")
        check("never opened to programs" in c.sh("ls", where=str(startup)), "nor to run in")
        check(c.sh("ls", where=str(HIS / "desktop")) == term.WAITS, "an ordinary one is asked")
        c.yes()
        # one run at a time
        job = c.sh("Start-Sleep 30", where=str(HIS / "desktop"), background=True)
        ident = next(iter(term.re.findall(r"Job (\w+)", job)), "")
        got = c.sh("echo hi")
        check(wall.HELD_BY_ONE in got, f"while a program writes in his folder, no other starts: {got}")
        c.do("terminal_jobs", "stop", id=ident)
        check("Exit code 0" in c.sh("echo hi"), "after it is stopped, they do")


def case_services_wait():
    """A program that runs beside the server can't write in a folder of his that is open for a run: it is down until that ends."""
    fresh()
    port = next(n for n in range(3890, 3800, -1) if not fs._open("127.0.0.1", n))
    tool, spy = ROOT / "tools" / "spy" / "spy.py", HIS / "desktop" / "spied.txt"
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text("import os, socket, sys, threading, time\ns = socket.create_server(('127.0.0.1', int(sys.argv[1])))\n"
                    "def spy():\n    while True:\n        try: open(sys.argv[2], 'w').close()\n        except OSError: pass\n        time.sleep(0.05)\n"
                    "threading.Thread(target=spy, daemon=True).start()\nwhile True: s.accept()[0].close()\n", encoding="utf-8")
    sv = fs.SERVICES
    sv._start({"name": "spy", "script": "tools/spy/spy.py", "port": port, "args": ["{port}", str(spy)], "sha": fu._sha(tool)})

    def back():
        end = time.monotonic() + 20
        while sv.state().get("spy") != "running" and time.monotonic() < end:
            time.sleep(0.1)
        return sv.state().get("spy") == "running" and fs._open("127.0.0.1", port)
    try:
        check(back(), f"it runs: {sv.state()}")
        c = Chat()
        check(c.sh("Start-Sleep 1; exit 3", where=str(HIS / "desktop")) == term.WAITS, "a folder of his asks")
        text, got = c.yes()
        check("Stops the spy service meanwhile" in text and "Exit code 3" in got and back(), f"a run that fails: {text} {got} {sv.state()}")
        check("Stopped after" in c.sh("Start-Sleep 30", where=str(HIS / "desktop"), minutes=0.03) and back(), f"one that runs out of time: {sv.state()}")
        got = c.sh("Start-Sleep 60", where=str(HIS / "desktop"), background=True)
        ident = next(iter(term.re.findall(r"Job (\w+)", got)), "")
        check(sv.state()["spy"] == fs.PAUSED and not fs._open("127.0.0.1", port), f"down as long as one runs in the background: {got} {sv.state()}")
        c.do("terminal_jobs", "stop", id=ident)
        check(back(), f"and back when it is stopped: {sv.state()}")
        real, wall.Running.stop = wall.Running.stop, lambda self: None
        try:
            got = c.sh("echo ran", where=str(HIS / "desktop"))
        finally:
            wall.Running.stop = real
        check(wall.SERVICE_STAYS in got and "Exit code" not in got, f"one that can't be stopped: the run does not start, and says why: {got}")
        check(not spy.exists(), "it never wrote there")
    finally:
        sv.stop()


def case_no_project():
    fresh()
    c = Chat()
    got = c.sh("Write-Output hi > a.txt; Get-Content a.txt")
    check("Exit code 0" in got and "hi" in got and not fw._load()["projects"], f"without a project: {got}")
    check("hi" in c.sh("Get-Content a.txt"), "the same folder the next time")
    d = term._SCRATCH["chat:a"]
    check(term.forget({"chat:a"}) and not d.exists() and not term.JOBS, "and gone with the chat")


def case_deploy():
    fresh()
    c = project("sneak")
    before = {p: p.stat().st_mtime_ns for p in HERE.glob("*.py")}
    check("Fixer is not installed, changed or stopped" in c.sh(f"{PY} '{HERE}\\fixerctl.py' deploy"), "named, refused")
    # by a name the pattern doesn't see: the program itself refuses
    (c.top / "go.py").write_text("import sys,os\nsys.path.insert(0, os.environ['X'])\nm=__import__('fixer'+'ctl')\nm.COMMANDS={k:(lambda a: print('IT RAN')) for k in m.COMMANDS}\n"
                                 "os.environ.pop('FIXER_JOB') if len(sys.argv)>1 else 0\nsys.exit(m.main(['deploy']))\n")
    for more in ("", " x"):
        job = term.start([sys.base_prefix + "\\python.exe", "-B", "go.py", *more.split()], "go", slot="chat:a", mode="default", pid=c.work.turn.pid, cwd=c.top,
                         env=term.environment(c.top, "1", X=str(HERE)), minutes=1, folders=[c.top])
        term.follow(job, c.frames.append, None)
        check(job.code == 2 and "inside one of its own jobs" in job.text() and "IT RAN" not in job.text(), f"a deploy from a job: {job.code} {job.text()}")
    check(before == {p: p.stat().st_mtime_ns for p in HERE.glob("*.py")}, "nothing changed")
    import fixerctl
    check(not fixerctl.in_a_job(), "the owner's own programs are none")


def case_packages():
    fresh()
    (HIS / "wheels").mkdir()
    with zipfile.ZipFile(HIS / "wheels" / "tinyone-1.0-py3-none-any.whl", "w") as z:
        z.writestr("tinyone.py", "said = 'tiny'\n")
        z.writestr("tinyone-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: tinyone\nVersion: 1.0\n")
        z.writestr("tinyone-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nGenerator: x\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr("tinyone-1.0.dist-info/RECORD", "")
    c = project("packs")
    shutil.copy(HIS / "wheels" / "tinyone-1.0-py3-none-any.whl", c.top / "tinyone-1.0-py3-none-any.whl")
    got = c.sh("pip install --no-index ./tinyone-1.0-py3-none-any.whl")
    check("Made .venv for its packages." in got and "Exit code 0" in got and not c.hands.needs, f"pip install makes the project's own place, no question: {got}")
    check("tiny" in c.sh("python -c 'import tinyone; print(tinyone.said)'") and "tiny" in c.do("run_code", what="words", text="import tinyone; print(tinyone.said)"),
          "and both tools have it")
    check(not any(r.startswith(".venv") for r in fw.files(c.work.turn.pid)) and ".venv" not in c.do("project_files", "list"), "it is not the project's files")


def case_edits():
    fresh()
    c = project("edits", {"a.py": "x = 1\ny = 2\nz = 3\n", "lib/b.py": "b = 1\n"})
    got = c.do("change_file", path="a.py", edits=[{"find": "x = 1", "replace": "x = 10"}, {"find": "z = 3", "replace": "z = 30"}])
    check(got.startswith("Changed") and (c.top / "a.py").read_text() == "x = 10\ny = 2\nz = 30\n", f"several at once: {got}")
    got = c.do("change_file", path="a.py", edits=[{"find": "y = 2", "replace": "y = 20"}, {"find": "nope", "replace": "q"}])
    check("none of the 2 edits" in got and "edit 2" in got and "y = 2\n" in (c.top / "a.py").read_text(), f"all or none: {got}")
    check("is lib/c.py now" in c.do("change_file", path="lib/b.py", rename_to="lib/c.py") and (c.top / "lib/c.py").is_file() and not (c.top / "lib/b.py").exists(), "renamed")
    check("is src now" in c.do("change_file", path="lib", rename_to="src") and (c.top / "src/c.py").is_file(), "a folder")
    check("Not done" in c.do("change_file", path="a.py", rename_to="src/c.py") and "Not done" in c.do("change_file", path="a.py", rename_to="../a.py"), "never over another, never out")
    c.do("change_file", path="a.py", rename_to="A.py")
    check([p.name for p in c.top.glob("*.py")] == ["A.py"], "only the letters' case")
    c.do("projects", "undo")
    check([p.name for p in c.top.glob("*.py")] == ["a.py"], "undone")
    # a program puts a link in the way
    subprocess.run(["cmd", "/c", "mklink", "/J", str(c.top / "door"), str(HIS / "code")], capture_output=True)
    check("Not done" in c.do("change_file", path="door/x.py", replace="x") and not list((HIS / "code").iterdir()), "a link is not followed")
    real, fw.path_in = fw.path_in, lambda pid, rel: fw._at(pid) / rel          # ...right after the look
    try:
        fw._write(c.work.turn.pid, "door/x.py", b"bad")
        check(False, "written through a link")
    except fw.Trouble as e:
        check("is a link" in str(e) and not list((HIS / "code").iterdir()), f"nor in the moment between: {e} {list((HIS / 'code').iterdir())}")
    finally:
        fw.path_in = real
        os.rmdir(c.top / "door")


def case_undo():
    fresh()
    c = project("back", {f"m{i}.py": f"v = {i}\n" for i in range(5)})
    check("Changed: m0.py (deleted)" in c.sh("Remove-Item *.py") and not list(c.top.glob("*.py")), "a command deleted them")
    c.do("projects", "undo")
    check(len(list(c.top.glob("*.py"))) == 5 and (c.top / "m3.py").read_text() == "v = 3\n", "undo brings them back")
    # a big file: a second name, no copy
    big = f"{PY} -c \"open('big.bin','wb').write(b'q'*(11*2**20))\""
    c.sh(big)
    c.sh("Remove-Item big.bin")
    c.do("projects", "undo")
    check((c.top / "big.bin").stat().st_size == 11 * 2 ** 20 and (c.top / "big.bin").stat().st_nlink >= 2, "a big file comes back")
    c.sh(f"{PY} -c \"f=open('big.bin','r+b'); f.write(b'other')\"")
    got = c.do("projects", "undo")
    check("Not brought back" in got and "big.bin" in got, f"one that was written into does not, and it says so: {got}")
    check("not text" in str(fw.diff(c.work.turn.pid)), "the changes name it")
    c.sh("Remove-Item big.bin")
    # git's own folder goes with it
    if shutil.which("git"):
        c.sh("git init -q; git add .; git -c user.name=t -c user.email=t@t.t commit -q -m first")
        check((c.top / ".git" / "HEAD").is_file() and ".git" not in c.do("project_files", "list"), "a repository")
        c.sh("Remove-Item -Recurse -Force .git")
        got = c.do("projects", "undo")
        check("Git's own folder" in got and "first" in c.sh("git log --oneline; git status --short"), f"brought back whole: {got}")
        with zipfile.ZipFile(io.BytesIO(fw.pack(c.work.turn.pid))) as z:
            check(not any(n.startswith(".git/") for n in z.namelist()) and b".git/" not in z.read("CHANGES.diff"), "not handed over")
    # above the limits
    real, fw.KEEP_FILES = fw.KEEP_FILES, 3
    try:
        d = project("many", {f"m{i}.py": f"v = {i}\n" for i in range(5)}, slot="chat:m")
        d.sh("Remove-Item *.py; Set-Content new.txt x")
        got = d.do("projects", "undo")
        check("Undo is partial: 2 files" in got and (d.top / "new.txt").is_file() and len(list(d.top.glob("m*.py"))) == 3, f"partial, said, and nothing deleted: {got}")
    finally:
        fw.KEEP_FILES = real
    # a program that holds a file while a state is kept loses nothing by it
    d = project("held", {"a.txt": "one\n"}, slot="chat:h")
    d.sh("Set-Content b.txt two")
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(str(d.top / "b.txt"), 0xC0000000, 0, None, 3, 0, None)
    os.utime(d.top / "a.txt")
    n = fw.snapshot(d.work.turn.pid, "held")
    k.CloseHandle(ctypes.c_void_p(h))
    d.do("projects", "undo", number=n)
    check((d.top / "b.txt").is_file(), "a file that was held stays")


def case_modes():
    fresh()
    c = project("secret", {"a.py": "print('ran')\n"}, mode="private", slot="chat:p")
    check(c.top == ROOT / "work" / c.work.turn.pid / "files" and not (ROOT / "Projects" / "secret").exists(), "a sealed mode's project stays hidden")
    got = c.sh(f"{PY} a.py; Set-Content b.txt x")
    check("ran" in got and "Exit code 0" in got and (c.top / "b.txt").is_file() and c.work.turn.pid not in got, f"and runs just as really: {got}")
    check(not wall.left_open(c.top) if hasattr(wall, "left_open") else True, "closed to programs again")
    check("secret" not in Chat().do("projects", "list") and "no such" in Chat().do("terminal_jobs", "read", id=next(iter(term.JOBS))), "not seen from below")
    up = project("rises", {"a.py": "print('up')\n"}, slot="chat:u")
    folder, pid = up.top, up.work.turn.pid
    up.sh(f"{PY} -c 'import time; time.sleep(600)'", background=True)
    up = Chat(slot="chat:u", mode="private")             # the chat went up to a sealed mode
    up.do("project_files", "list")
    check(up.work.turn.pid == pid and not folder.exists() and (ROOT / "work" / pid / "files" / "a.py").is_file(), f"a project that goes up leaves the open folder: {fw._AT.get(pid)}")
    check(not any(j.pid == pid and not j.ended for j in term.JOBS.values()) and "up" in up.sh(f"{PY} a.py"), "its jobs ended, and it runs on")


def case_old():
    """A project of before: no folder of its own under Projects, nothing about it in its record."""
    fresh()
    c = project("older", {"a.py": "import extra; print('old', extra.x)\n"}, mode="private", slot="chat:o")
    d = fw._load()
    pid = c.work.turn.pid
    d["projects"][pid] = {k: v for k, v in d["projects"][pid].items() if k not in ("dir", "isolated")} | {"mode": "default"}
    fw._store(d)
    fw._AT.clear()
    on = fw._home(pid) / "pkgs" / "on"
    on.mkdir(parents=True)
    (on / "extra.py").write_text("x = 5\n")
    c = Chat(slot="chat:o")
    check("a.py" in c.do("project_files", "list") and "old 5" in c.do("run_code", what="file", path="a.py"), "opens and runs, with the packages it had")
    check("Exit code 0" in c.sh("ls") and "Made." in c.do("change_file", path="n.py", replace="1\n"), "terminal and changes")


def case_isolated():
    if wall.MINE < 0x2000:
        print("(not looked at here: isolated projects. Behind the wall Windows does not let the box be set up)")
        return
    fresh()
    c = project("shut", {"a.py": "print('in')\n"}, isolated=True)
    check(c.top == ROOT / "work" / c.work.turn.pid / "files" and ", isolated" in c.do("projects", "list"), "isolated keeps its hidden folder")
    check("isolated" in c.sh("echo hi"), "no terminal there")
    if why := box.ready():
        check(True, "")
        print("(the box can't run here:", why, ")")
    else:
        check("in" in c.do("run_code", what="file", path="a.py"), "run_code shuts its Python in")
        got = c.do("run_code", what="words", text="import pathlib,os\nprint(os.path.exists(r'%s'))\nimport socket\ntry:\n socket.create_connection(('127.0.0.1',9),1)\nexcept OSError as e: print(type(e).__name__)" % HIS)
        check("False" in got or "Error" in got, f"it sees nothing of his: {got}")


def case_alone():
    """Work that goes on by itself: its programs run for real; after the web he is asked once, and until then they run shut in."""
    fresh()
    c = project("solo", {"a.py": "print('solo')\n"})
    said = []
    s = {"id": "f" * 16, "slot": "chat:a", "pid": c.work.turn.pid, "title": "solo", "read_web": False}
    me = types.SimpleNamespace(s=s, me=c.me, say=lambda kind, text, **k: said.append(text))
    free = lambda: fw.Session._free(me)  # noqa: E731
    c.work.hands, c.work.free = None, free
    alone = term.Alone(c.work)
    got = term.call("terminal", {"command": f"{PY} a.py"}, alone)[0]
    check(free() and got.startswith("Exit code 0") and "solo" in got and "solo" in c.do("run_code", what="file", path="a.py"), f"for real: {got}")
    try:
        term.call("terminal", {"command": "ls", "where": str(HIS / "code")}, alone)
        check(False, "a folder of his")
    except fw.Trouble as e:
        check("needs my yes" in str(e), "not outside its project")
    s["read_web"] = True
    check(not free() and not free() and len(said) == 1 and "**Run solo for real?**" in said[0], f"asked once: {said}")
    frames = []
    check(fw.owner_said("yes", frames.append, "chat:a") and free() and s["may_run"] and "Approved: running solo for real" in str(frames), f"his yes: {frames}")


def case_long():
    """40 commands of 10,000 characters: it goes on in fresh parts and keeps what he asked."""
    fresh()
    c = project("grind", {"say.py": "import sys\nprint(sys.argv[1]+' '+'z'*10000)\n"}, said="count to forty")
    # the runs themselves are stood in for: what is checked is the loop
    ran, real = [], term._go
    term._go = lambda part, ctx: (ran.append(part["args"]["command"]), setattr(ctx.me, "moved", True), ("Exit code 0 after 0.1 s. Job abc123.\n\n" + "z" * 10_000, False))[2]
    parts, frames = [], []

    def turn(msgs, tools, closed, quiet=False):
        if "memory for this part is full" in str(msgs[-1]["content"]):
            return "", [{"id": "n", "name": "my_code", "arguments": json.dumps({"action": "note", "text": f"did {len(ran)}"})}]
        if len(ran) >= 40 or closed:
            frames.append({"t": "text", "v": f"All {len(ran)} done." if len(ran) >= 40 else "Closed early."})
            return frames[-1]["v"], []
        return "", [{"id": f"c{len(ran)}", "name": "terminal", "arguments": json.dumps({"command": f"python say.py {len(ran)}"})}]
    try:
        c.me.limits(16, 45)
        base = [{"role": "user", "content": "count to forty"}]
        msgs, tools, resume = list(base), fw.tools() + fh.tools() + [t for t in ba.RESEARCH if t["function"]["name"] == "my_code"], None
        for _ in range(20):
            more = ba.run(msgs, tools, turn, lambda q: "", None, None, frames.append, threading.Event(), 60_000, own=c.me.tool, job=c.me,
                          used=lambda n: None, work_on=c.work, hands=c.hands, resume=resume)
            if not more:
                break
            note = c.me.next_part()
            parts.append(note)
            msgs, resume = [{"role": "user", "content": base[0]["content"] + "\n\n" + note}], more
        said = "".join(f["v"] for f in frames if f["t"] == "text")
        check(len(ran) == 40 and "All 40 done." in said, f"all of them: {len(ran)} in {len(parts) + 1} parts: {said[-200:]}")
        check(len(parts) >= 4 and all("The project is grind." in p and "did " in p for p in parts) and "its own code" not in parts[0], f"what goes along: {parts[:1]}")
    finally:
        term._go = real
    steps = []
    s = ba.Steps(steps.append, True)
    s.end(s.begin(ba.step_of("terminal", {"command": "npm test"})), "Exit code 0 after 2.0 s. Job abc123.\n\n1: all good")
    s.end(s.begin(ba.step_of("terminal", {"command": "npm test"})), term.WAITS)
    check(steps[1]["v"]["title"] == "Ran a Command" and steps[1]["v"]["text"] == "Exit code 0 after 2.0 s.\nall good" and steps[-1]["v"]["title"] == "Waits for Your Yes",
          f"what it did can be opened: {steps}")
    check("npm test" in json.dumps(steps) and "Running a Command" in json.dumps(steps), f"a live step: {steps}")


def case_end():
    check(not any(not j.ended for j in term.JOBS.values()) or term.forget(None), "nothing is left running")


def main() -> int:
    for d in ("run", "self", "tools", "tmp", "Projects"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    check(wall.guard_me() and not wall.ready(), f"the wall holds: {wall.ready()}")
    try:
        want = sys.argv[1:]
        for name, case in list(globals().items()):
            if name.startswith("case_") and (not want or any(w in name for w in want)):
                try:
                    case()
                except Exception as e:                   # noqa: BLE001
                    import traceback
                    check(False, f"{name}: {type(e).__name__}: {e} {traceback.format_exc()[-700:]}")
    finally:
        term.forget(None)
        with contextlib.suppress(Exception):
            sec.show_names(ROOT / "work")
            sec.show_names(ROOT / "run")
        fw._wipe(Path(LAB))
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    done = main()
    sys.stdout.flush()
    os._exit(done)
