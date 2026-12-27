"""The terminal of the chat (12-25): programs of a project run for real, as the owner's own user, behind the wall of fixer_wall.py.
A change to this file always asks the owner.

Every program starts through fixer_wall.start; there is no other way here. Its place is the project's folder
(Projects/<name>, or the hidden folder of a sealed mode's project). Its environment is built from nothing: no key or token of
the owner's is in it, and what the package tools keep goes into tools/cache.

A run is a `Job`. Its whole output is a file in this start's own hidden folder; the model gets the beginning and the end with
line numbers and can read any part. A job in the background lives over answers. It ends on the owner's word, with its project or
its chat, or with the server; the next message then says so.

What asks him first (fixer_hands puts the question together): a folder of his that a command names or works in, once a job and for
the one program it names (a folder that is not there is made for the run and taken away if it stays empty); the
first run after this chat read outside things (Ask After Web), once a job. Installs from the official indexes do not.
What is refused outright is in REFUSED: a pattern catches mistakes, the wall is what holds."""
from __future__ import annotations

import codecs
import json
import os
import re
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import brain_agent
import fixer_ask
import fixer_box as box
import fixer_secure as sec
import fixer_self as fs
import fixer_update as fu
import fixer_wall as wall
import fixer_work as fw
import fixer_yes

NAMES, DOES = ("terminal", "terminal_jobs"), ("terminal",)
Trouble = fw.Trouble
MOST, FORE, LONG = 6, 10, 120                            # jobs in the background; minutes in the foreground: usual, most
HEAD, TAIL, PAGE, KEPT = 2000, 8000, 9000, 50 * 2 ** 20  # characters given to the model; of one read; bytes kept of one output
FREE_GB = 10                                             # a run ends before the disk is full
ENDED_KEPT = 40                                          # finished jobs whose output can still be read
BOOT = os.urandom(6).hex()                               # this start of the server
JOBS: dict[str, "Job"] = {}
_LOCK = threading.RLock()                                # held for no longer than a look at JOBS takes
_LEAVING = threading.Event()                             # the server is ending (end_all)
wall.LOG[:] = [lambda line: fu._log(line)]
_SCRATCH: dict[str, Path] = {}                           # a chat without a project runs its commands in a folder of its own

LINK = re.compile(r"https?://[^\s\"'<>)\]]+", re.I)
LOCAL = re.compile(r"https?://(?:localhost|0\.0\.0\.0|127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|\[::)", re.I)
# pages that tools name in their own help and errors: no sign that anything was fetched
HELP = re.compile(r"https?://(?:www\.)?(?:docs\.python\.org|peps\.python\.org|packaging\.python\.org|pip\.pypa\.io|setuptools\.pypa\.io|"
                  r"pyinstaller\.org|docs\.pytest\.org|(?:docs\.)?npmjs\.com|nodejs\.org|vite(?:js)?\.dev|react\.dev|nextjs\.org|webpack\.js\.org|"
                  r"eslint\.org|typescriptlang\.org|doc\.rust-lang\.org|aka\.ms|go\.microsoft\.com|learn\.microsoft\.com|git-scm\.com)"
                  r"(?=[/:?#]|[.,;:]*$)", re.I)
FETCHES = re.compile(r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|start-bitstransfer|aria2c|yt-dlp|urlopen|urlretrieve|webclient)\b"
                     r"|\brequests\.|\bgit\b[^;&|\n]*\b(?:clone|pull|fetch|submodule|ls-remote)\b|\bgh\s+\w", re.I)
INSTALL = re.compile(r"^\s*(?:&\s*)?(?:\S*python[\w.]*(?:\.exe)?\s+-m\s+)?\S*?\b(?:pip3?|uv|npm|pnpm|yarn|cargo|dotnet|go)(?:\.exe|\.cmd)?\s+"
                     r"(?:pip\s+|mod\s+)?(?:install|i|ci|add|sync|restore|get|tidy|download|create|init|fetch|update|upgrade)\b", re.I)
OTHER_INDEX = re.compile(r"--(?:extra-)?index(?:-url)?\b|--registry\b|--find-links\b|\s-[if]\s|git\+|--source\b", re.I)
_END = r"[\\/]*(?:\*[.*]*)?(?=['\"\s;)]|$)"
_AIMS = (r"(?:[cd]:(?:[\\/]+(?:users[\\/]+[^\\/'\"\s;]+|users|fixerdesktop))?" + _END + r"|c:[\\/]+windows\b|(?:~|\$home|\$env:(?:userprofile|systemroot|windir|systemdrive)"
         r"|%(?:userprofile|systemroot|windir|systemdrive)%)" + _END + ")")
REFUSED = [(re.compile(p, re.I), why) for p, why in (
    (r"\bfixerctl\b|\bfixer_update\.py\b|put fixer back|\bself[\\/]+(?:start\.py|kernels?|anchor)|fixer.{0,80}\b(?:un)?install\.ps1\b",
     "Fixer is not installed, changed or stopped from inside a job. Its own code goes through change_code and update_myself"),
    (r"\bformat(?:\.com)?\s+[a-z]:|\bformat-volume\b|\bclear-disk\b|\bdiskpart\b|\bcipher\b\s+/w|\bbcdedit\b|\bvssadmin\b.*\bdelete\b",
     "wiping or formatting a disk can't be undone"),
    (r"\b(?:remove-item|ri|rm|rmdir|rd|del|erase)\b[^;&|\n]*?['\"\s]" + _AIMS,
     "that would delete Windows, the whole user folder or all of Fixer. Name the folder that is meant"),
    (r"-verb\s+runas|\brunas(?:\.exe)?\s|\bsudo\s|\bschtasks\b.*/(?:create|change|run)|\b(?:register|set|start)-scheduledtask\b|\bsc(?:\.exe)?\s+(?:create|config|start)\b|"
     r"\bnew-service\b|\bwmic\b.*\bcall\b|win32_process|\binvoke-(?:cim|wmi)method\b",
     "programs here have no administrator rights and start nothing through Windows' own services"),
    (r"\bcmdkey\b|\bvaultcmd\b|\blogin data\b|\bcookies\.sqlite\b|[\\/]network[\\/]cookies\b|\blogins\.json\b|\.ssh[\\/]+id_|\bprotecteddata\b|"
     r"\bcryptunprotectdata\b|\bgit\s+credential\b", "saved keys, passwords and browser logins are not read"))]


# ---------------------------------------------------------------- one run

class Job:
    def __init__(self, label: str, slot: str, mode: str, pid: str, cwd: Path, background: bool, ident: str = ""):
        self.id, self.label, self.slot, self.mode, self.pid = ident or os.urandom(3).hex(), label, slot, mode, pid
        self.cwd, self.background, self.outside, self.told = cwd, background, False, False
        self.at, self.secs, self.code, self.ended = time.time(), 0.0, None, ""
        self.size, self.tail = 0, bytearray()
        self.did: dict | None = None                     # the states of the project before and after it, when it changed files
        self.run = self.inw = self.ear = None
        self.grants, self.leave, self.done, self.lock = [], [], threading.Event(), threading.RLock()
        self.made, self.appeared = [], []                # folders of his made for it; ones that run by themselves and are there since

    @property
    def file(self) -> Path:
        return _outs() / f"{self.id}.txt"

    def text(self) -> str:
        """Its output so far, as lines: no colours, and of a line that was written over again and again the last."""
        try:
            raw = self.file.read_bytes()
        except OSError:
            raw = b""
        if (more := self.size - len(raw)) > 0:           # over what is kept: the end of it follows from memory
            tail = bytes(self.tail)
            raw += tail[-more:] if more <= len(tail) else f"\n(… {more - len(tail):,} bytes were not kept …)\n".encode() + tail
        return _plain(raw)

    def last(self) -> str:
        return next((x.strip() for x in reversed(_plain(bytes(self.tail[-2000:])).split("\n")) if x.strip()), "")

    def first(self) -> str:
        """The computer's own line about it."""
        return self._how() + (f" {new_there(self.appeared)}" if self.appeared else "")

    def _how(self) -> str:
        return {"": f"Running for {time.time() - self.at:.0f} s.",
                "exit": f"Exit code {_code(self.code)} after {self.secs:.1f} s.",
                "time": f"Stopped after {self.secs / 60:.1f} minutes, still running.",
                "stopped": f"Stopped after {self.secs:.0f} s.",
                "disk": f"Stopped after {self.secs:.0f} s: the disk is nearly full."}[self.ended]

    def end(self, how: str, seconds: float | None = None) -> bool:
        """Ends it and all it started; True: all of it is over. The lock is held only while the program is stopped. What can take long (the
        rest of its output, shutting the folders it was given) goes on beside it. `seconds`: the longest this waits, None: until it is over."""
        until = None if seconds is None else time.monotonic() + seconds
        if not self.lock.acquire(timeout=-1 if seconds is None else max(0.0, seconds)):
            return False
        try:
            if mine := not self.ended:
                try:
                    if self.run is not None:
                        code = self.run.code
                        self.run.stop()
                        self.code = code if how == "exit" else self.run.code
                except Exception as e:                   # noqa: BLE001
                    fu._log("a program was not stopped: " + type(e).__name__)
                self.secs, self.ended = time.time() - self.at, how
        finally:
            self.lock.release()
        if mine and self.run is not None:                # (one that has not begun: start() sees that it is ended, and clears up)
            threading.Thread(target=self._over, daemon=True).start()
        return self.done.wait(None if until is None else max(0.0, until - time.monotonic()))

    def _over(self) -> None:
        try:
            self.ear.join(10)
            if self.inw is not None:
                self.inw, w = None, self.inw
                os.close(w)
            self.let_go()
        except Exception as e:                           # noqa: BLE001
            fu._log("a job was not cleared up: " + type(e).__name__)
        finally:
            _note_down()
            self.done.set()

    def let_go(self) -> None:
        """The folders it was given are shut again, and its own small files go."""
        for g in self.grants:
            try:
                g.end()
                self.appeared += getattr(g, "appeared", [])
            except wall.Off as e:
                fu._log(f"a folder stays open to programs until the next start: {e}")
        if self.made:
            made, self.made = self.made, []
            try:
                _carry({"do": "unmkdir", "made": made})
            except Trouble as e:
                fu._log(f"an empty folder stays: {e}")
        for p in self.leave:
            p.unlink(missing_ok=True)


def new_there(folders: list[str]) -> str:
    return "New since it ran: " + ", ".join(f"`{x}`" for x in folders[:4]) + (f" and {len(folders) - 4} more" if len(folders) > 4 else "") + \
        ". What lies there starts or signs in by itself."


def _carry(job: dict) -> list:
    """A job for the program that reaches his folders (fixer_courier.py)."""
    import fixer_place                                   # (it leans on the project tools: so not at the top)
    try:
        return fixer_place._courier(job)
    except fixer_place.Trouble as e:
        raise Trouble(str(e)) from None


def _code(c) -> str:
    return "?" if c is None else str(c) if c < 2 ** 31 else hex(c)


def _plain(raw: bytes) -> str:
    text = raw.decode("utf-16-le" if raw[:2] == codecs.BOM_UTF16_LE else "utf-8", "replace").replace("\r\n", "\n")
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])", "", text)
    return "\n".join(x.rstrip("\r").rsplit("\r", 1)[-1] for x in text.split("\n")).replace("\0", "")


def _outs() -> Path:
    """Where the outputs are: new and nameless at every start, and nothing behind the wall can read it."""
    d = sec.run_folder(fu.ROOT, "jobs")
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        wall.close_reading(d)
    return d


def tool_dirs() -> list[str]:
    """The folders of the tools that are there (fixer_tools.py knows them, once it is here)."""
    try:
        import fixer_tools
        return [str(x) for x in fixer_tools.path_dirs()]
    except ModuleNotFoundError as e:
        if e.name != "fixer_tools":
            raise
        return [str(fu.ROOT / "tools")]


def python_for(top: Path) -> str:
    """The project's own Python, or the one this program's was made from. Never Fixer's own with its packages."""
    mine = top / ".venv" / "Scripts" / "python.exe"
    return str(mine if mine.is_file() else Path(sys.base_prefix) / "python.exe")


_LOOKED_UP = {"GIT_CONFIG_GLOBAL": ".gitconfig", "RUSTUP_HOME": ".rustup"}     # what git and cargo read in his folder: his name, his compilers
# ---- the names of his folders in a command
# A program's home is inside (12-27). His own words would lead elsewhere then, so the names for his folders in the command itself are
# led to his: the shell gets FIXER_HIS_HOME, and what is asked about (places) reads them the same way (_spelled). Its children don't.
_END_NAME = r"(?![\w])"
_TILDE = r"(?<![\w/\\.~\-])~(?=[\\/])"
_CMD_HIS = re.compile(r"%(?:userprofile|home)%|%homedrive%%homepath%", re.I)
_PS_HIS = re.compile(r"\$(\{?)env:homedrive\}?\$\{?env:homepath(\}?)|\$(\{?)env:(?:userprofile|home)" + _END_NAME + r"(\}?)", re.I)
_SH_HIS = re.compile(r"\$(\{?)(?:home|userprofile)" + _END_NAME + r"(\}?)", re.I)
_SH_TILDE = re.compile(r"(?<![\w/\\.~\-\"'])~(?=[/\s;|&)]|$)")
_ARG_HIS = re.compile(_CMD_HIS.pattern + r"|\$\{?env:(?:userprofile|home)" + _END_NAME + r"\}?|\$\{home\}|\$home\b|" + _TILDE, re.I)


def for_shell(command: str, shell: str) -> str:
    """The command as the shell gets it. `shell`: powershell (whose own $HOME and ~ are set in front of it), cmd or bash."""
    command = _CMD_HIS.sub("%FIXER_HIS_HOME%", command)
    if shell == "powershell":
        return _PS_HIS.sub(lambda m: "$" + (m[1] or m[3] or "") + "env:FIXER_HIS_HOME" + (m[2] or m[4] or ""), command)
    if shell == "bash":
        return _SH_TILDE.sub("$FIXER_HIS_HOME", _SH_HIS.sub(lambda m: "$" + m[1] + "FIXER_HIS_HOME" + m[2], command))
    return command


def his_named(word: str) -> str:
    """An argument of a program that no shell reads (fixer_links.py): the names of his user folder, written out."""
    his = os.environ.get("USERPROFILE", "")
    return _ARG_HIS.sub(lambda _: his, word) if his else word


def environment(top: Path, job: str = "", **more: str) -> dict[str, str]:
    tools_, own = fu.ROOT / "tools", os.path.normcase(str(fu.ROOT))
    cache, win = tools_ / "cache", os.environ.get("SystemRoot", r"C:\Windows")
    dirs = [str(p) for p in (top / ".venv" / "Scripts", top / "node_modules" / ".bin") if p.is_dir()]
    dirs += [*tool_dirs(), str(tools_ / "npm"), sys.base_prefix, f"{win}\\System32", win, f"{win}\\System32\\WindowsPowerShell\\v1.0"]
    dirs += [d for d in os.environ.get("PATH", "").replace('"', "").split(os.pathsep) if d and not os.path.normcase(d).startswith(own)]
    # a sealed mode's project has its home in its own hidden folder: nothing of its chat stays in the one the others share
    sealed = _under(str(top), box.place())
    env = wall.environment(os.pathsep.join(dict.fromkeys(dirs)), top / ".home" if sealed else None)
    his = os.environ.get("USERPROFILE", "")
    if his:
        env.update({k: p for k, x in _LOOKED_UP.items() if os.path.exists(p := os.path.join(his, x))})
    env.update({
        "npm_config_userconfig": str(cache / "npmrc"), "npm_config_prefix": str(tools_ / "npm"),
        "HF_HOME": str(cache / "hf"), "GH_CONFIG_DIR": str(cache / "gh"),
        "DOTNET_CLI_HOME": str(cache / "dotnet"), "GOPATH": str(cache / "go"), "GOCACHE": str(cache / "gobuild"),
        # git without the logins that Windows keeps for him
        "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "PIP_NO_INPUT": "1",
        "PIP_REQUIRE_VIRTUALENV": "1", "NO_COLOR": "1", "FIXER_JOB": job or "1"})
    if (top / ".venv").is_dir():
        env["VIRTUAL_ENV"] = str(top / ".venv")
    return {**env, **more}


def bash() -> str:
    """A copy of Git's bash under tools (his own can't start behind the wall while a window of it is open)."""
    return next((str(p) for d in ("*/bin/bash.exe", "*/usr/bin/bash.exe") for p in sorted((fu.ROOT / "tools").glob(d))), "")


def _shell(command: str, shell: str, ident: str, env: dict) -> tuple[list[str] | str, list[Path]]:
    """(what is started, files to clear away after it). `env` gets the name that leads to his user folder."""
    pwsh = shutil.which("pwsh", path=env["PATH"])
    env["FIXER_HIS_HOME"] = os.environ.get("USERPROFILE") or env["USERPROFILE"]
    if shell == "bash":
        if not (exe := bash()):
            raise Trouble("bash is not here; use powershell or cmd")
        return [exe, "-lc", for_shell(command, "bash")], []
    if shell == "cmd" or (not shell and not pwsh and "&&" in command):       # (the older PowerShell doesn't know &&)
        one = " & ".join(x for x in for_shell(command, "cmd").splitlines() if x.strip())
        return f'"{env.get("ComSpec", "cmd.exe")}" /d /s /c "chcp 65001>nul & {one}"', []
    if shell not in ("", "powershell"):
        raise Trouble("shell is powershell, cmd or bash")
    f = fu.ROOT / "tmp" / f"job-{ident}.ps1"
    # in front on the first line, so that the line numbers in its errors are those of the command
    f.write_text("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false);"
                 "Set-Variable -Name HOME -Value $env:FIXER_HIS_HOME -Force;(Get-PSProvider FileSystem).Home=$env:FIXER_HIS_HOME;" + for_shell(command, "powershell")
                 + "\n$fxok=$?;if($fxok){exit 0};if($LASTEXITCODE){exit $LASTEXITCODE};exit 1\n", encoding="utf-8-sig")
    return [pwsh or "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(f)], [f]


@contextmanager
def held(lock, name: str, cancel=None):
    """The lock, waited for in short steps: Stop ends the wait, and so does an erase of everything. The log is told of a long wait and of a long hold, in numbers only.
    Gives a dict whose "files" may say how many files it was about: a number the caller has already, as nothing is counted here."""
    more, since, stop = {}, time.monotonic(), wall._Either(cancel, wall.ERASING)

    def told(what: str) -> None:
        try:
            if (took := time.monotonic() - since) > wall.SLOW_S:
                n = more.get("files")
                fu._log(f"terminal: {what} the {name} lock {took:.0f} s" + (f", {n} files" if isinstance(n, int) else ""))
        except Exception:                                # noqa: BLE001 - a line for the log never takes the place of what the call gives
            pass
    while not lock.acquire(timeout=0.2):
        if stop.is_set():
            raise Trouble("stopped")
    try:
        told("waited for")
        since = time.monotonic()
        if stop.is_set():
            raise Trouble("stopped")
        yield more
    finally:
        lock.release()
        told("held")


def start(argv, label: str, *, slot: str, mode: str, pid: str, cwd: Path, env: dict, minutes: float | None, feed: bytes | None = None,
          background: bool = False, folders=(), leave=(), ident: str = "", cancel=None, window: bool = False, make=()) -> Job:
    """Starts it behind the wall. `minutes` None: no limit. `folders`: those of the project and of his that it may write.
    `window`: its windows open on his screen; otherwise nobody sees them. `make`: folders of his that he said yes to and that are
    not there yet: made now, and taken away afterwards if they stayed empty.
    `cancel`: once it is set, what has not begun never does; nor while everything is erased. The job is in JOBS from the first, so that
    whoever ends jobs finds it."""
    job = Job(label, slot, mode, pid, cwd, background, ident)
    job.leave = list(leave)
    in_r = in_w = out_r = out_w = None

    def stopped() -> bool:
        return bool(job.ended) or wall.ERASING.is_set() or (cancel is not None and cancel.is_set())

    def listen():
        try:
            with open(job.file, "ab", buffering=0) as f:
                while got := os.read(out_r, 65536):
                    if job.size < KEPT:
                        f.write(got[:KEPT - job.size])
                    job.size += len(got)
                    job.tail.extend(got)
                    del job.tail[:-200_000]
        except OSError:                                  # (the disk is full: the program goes on, unheard)
            while os.read(out_r, 65536):
                pass
        finally:
            os.close(out_r)
    try:
        with _LOCK:
            if background and sum(j.background and not j.ended for j in JOBS.values()) >= MOST:
                raise Trouble(f"{MOST} jobs run in the background already; stop one first")
            JOBS[job.id] = job
        if stopped():
            raise Trouble("stopped")
        if why := wall.ready():
            raise Trouble(why)
        run_name = f"{os.getpid()}:{job.id}"             # (a folder of his is open to one run at a time)
        for d in make:
            job.made += _carry({"do": "mkdir", "folder": d})
        for d in (*folders, *make):                      # (opening one can take long: nobody waits for a lock of ours meanwhile)
            job.grants.append(wall.Grant(d, cancel, run=run_name))
        out_r, out_w = os.pipe()
        if background or feed is not None:
            in_r, in_w = os.pipe()
        job.file.write_bytes(b"")
        if stopped():
            raise Trouble("stopped")
        job.at = time.time()
        run = wall.start(argv, cwd, env, stdin=in_r, stdout=out_w, shown=window, run=run_name)
        with job.lock:
            if not stopped():
                job.ear = threading.Thread(target=listen, daemon=True)
                job.ear.start()
                job.run, job.inw = run, in_w if background else None
        if job.run is None:                              # ended while it began
            run.stop()
            raise Trouble("stopped")
    except BaseException as e:
        try:
            job.ended = job.ended or "stopped"
            for f in (in_w, out_r):
                if f is not None:
                    os.close(f)
            job.let_go()
        finally:
            job.done.set()
            try:
                _gone(job)
            except wall.Off:                             # (the place of the outputs could not be made: there is no file)
                pass
        if isinstance(e, wall.Off):
            raise Trouble(str(e)) from e
        raise
    finally:
        for f in (in_r, out_w):
            if f is not None:
                os.close(f)

    def tell():
        try:
            with os.fdopen(in_w, "wb") as f:
                f.write(feed)
        except OSError:                                  # it ended without reading it
            pass

    def watch():
        end = None if minutes is None else time.monotonic() + minutes * 60
        looked, how = 0.0, "exit"
        while job.run.wait(0.2) is None and not job.ended:
            now = time.monotonic()
            if end is not None and now > end:
                how = "time"
                break
            if now - looked > 3:
                looked = now
                if shutil.disk_usage(fu.ROOT).free < FREE_GB * 2 ** 30:
                    how = "disk"
                    break
        job.end(how)
    if background:
        if feed:
            _type(job, feed)
        _note_down()
    elif in_w is not None:
        threading.Thread(target=tell, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    for old in [j for j in list(JOBS.values()) if j.done.is_set()][:-ENDED_KEPT]:
        _gone(old)
    return job


def _type(job: Job, data: bytes) -> None:
    def put():
        try:
            os.write(job.inw, data)
        except (OSError, TypeError):                     # it ended meanwhile
            pass
    t = threading.Thread(target=put, daemon=True)        # (a program that doesn't read would hold the answer)
    t.start()
    t.join(2)


def follow(job: Job, emit, cancel, me=None) -> None:
    """Waits for it; his phone sees what it is at. Stop ends it."""
    said, t = "", time.monotonic()
    while not job.done.wait(0.25):
        if cancel is not None and cancel.is_set():
            job.end("stopped")
            break
        line = brain_agent._plain(job.last(), 80)
        now = f"Running: {brain_agent._plain(job.label, 60)}" + (f" · {line}" if line else "")
        if now != said and (not said or time.monotonic() - t >= 1):
            said, t = now, time.monotonic()
            emit({"t": "status", "v": now})
    job.done.wait(20)
    job.told = True
    if getattr(me, "until", 0):                          # waiting for a program is no work of the model's
        me.until += job.secs


def _gone(job: Job) -> None:
    JOBS.pop(job.id, None)
    try:
        job.file.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------- what ended with the server, a project, a chat

def _list_file() -> Path:
    return fu.SELF / "jobs.json"


def _note_down() -> None:
    """What runs in the background now, sealed, so that the next start can say what ended with this one."""
    if _LEAVING.is_set():                                # (what ends because the server ends stays on the list)
        return
    try:
        now = [{"boot": BOOT, "id": j.id, "slot": j.slot, "label": j.label[:200]} for j in list(JOBS.values()) if j.background and not j.ended]
        if now or _list_file().exists():
            sec.update_json(_list_file(), lambda d: d.update(jobs=[x for x in d.get("jobs") or [] if x["boot"] != BOOT][-50:] + now), indent=None)
    except Exception as e:                               # noqa: BLE001
        fu._log("the list of jobs was not written: " + type(e).__name__)


def note(slot) -> str:
    """For the end of his message: what runs in the background here, and what ended since."""
    slot, out = str(slot or "chat"), []
    try:
        for j in [j for j in list(JOBS.values()) if j.background and j.slot == slot]:
            if not j.ended:
                out.append(f"{j.id} is running: {j.label[:100]}")
            elif not j.told:
                j.told = True
                out.append(f"{j.id} has ended: {j.label[:100]}. {j.first()[:-1]}")
        if _list_file().exists():
            lost = [x for x in sec.load_json_object(_list_file()).get("jobs") or [] if x["boot"] != BOOT and x["slot"] == slot]
            if lost:
                out += [f"{x['id']} ended because Fixer restarted: {x['label'][:100]}" for x in lost]
                sec.update_json(_list_file(), lambda d: d.update(jobs=[x for x in d.get("jobs") or [] if x not in lost]), indent=None)
    except Exception as e:                               # noqa: BLE001 - his message goes on without it
        fu._log("the jobs were not named: " + type(e).__name__)
    return "(Added automatically: jobs in the background: " + "; ".join(out) + ".)" if out else ""


def end_project(pid: str) -> None:
    """Its programs end before its folder goes or moves."""
    mine = [j for j in list(JOBS.values()) if j.pid == pid]
    kill(mine)
    for j in mine:
        if j.end("stopped", 20):                         # (the caller holds the projects: never for ever)
            _gone(j)


fw.ENDS[:] = [end_project]


def kill(jobs: list[Job] | None = None) -> int:
    """Stops the programs of these jobs (None: of all), each beside the others and without waiting for any lock of a job. How many."""
    on = [j.run for j in (list(JOBS.values()) if jobs is None else jobs) if not j.ended and j.run is not None]
    for run in on:
        threading.Thread(target=run.stop, daemon=True).start()
    return len(on)


def end_all(seconds: float = 5) -> None:
    """The server ends: every program ends and is waited for a moment, so that its files can go. The list of what ran in the
    background stays as it is, so that the next start can say what ended with this one."""
    jobs = [j for j in list(JOBS.values()) if not j.ended and j.run is not None]
    if jobs:
        _LEAVING.set()
    kill(jobs)
    until = time.monotonic() + seconds
    for j in jobs:
        j.run.wait(max(0.0, until - time.monotonic()))


def forget(slots: set[str] | None, seconds: float | None = None) -> bool:
    """Deleted chats (lower case; None: every chat): their jobs end, and what those printed goes. `seconds`: the longest it waits for
    them; one that is not over by then stays in the list, and the answer is False."""
    fine, until = True, None if seconds is None else time.monotonic() + seconds
    try:
        mine = [j for j in list(JOBS.values()) if slots is None or j.slot.casefold() in slots]
        kill(mine)
        for j in mine:
            if j.end("stopped", None if until is None else max(0.0, until - time.monotonic())):
                _gone(j)
            else:
                fine = False
        for s in [s for s in list(_SCRATCH) if slots is None or s.casefold() in slots]:
            shutil.rmtree(_SCRATCH[s], ignore_errors=True)
            if _SCRATCH[s].exists():
                fine = False
            else:
                _SCRATCH.pop(s, None)
        if _list_file().exists():
            sec.update_json(_list_file(), lambda d: d.update(jobs=[x for x in d.get("jobs") or [] if slots is not None and x["slot"].casefold() not in slots]),
                            indent=None)
        return fine
    except Exception as e:                               # noqa: BLE001
        fu._log("the jobs of a deleted chat were not all cleared: " + type(e).__name__)
        return False


# ---------------------------------------------------------------- what the model sees of an output

def _rows(text: str) -> list[str]:
    rows = text.split("\n")
    while rows and not rows[-1].strip():
        rows.pop()
    return rows


def _numbered(rows: list[str], first: int) -> str:
    return "\n".join(f"{n}: {x}" for n, x in enumerate(rows, first))


def shown(text: str, ident: str, head: int = HEAD, tail: int = TAIL) -> str:
    """The first and the last of it with line numbers, and how to get at the rest."""
    rows = _rows(text)
    if not rows:
        return "(It printed nothing.)"
    if sum(map(len, rows)) + len(rows) <= head + tail:
        return _numbered(rows, 1)
    a = b = size = 0
    while a < len(rows) and size + len(rows[a]) < head:
        size += len(rows[a]) + 1
        a += 1
    size = 0
    while b < len(rows) - a and size + len(rows[-1 - b]) < tail:
        size += len(rows[-1 - b]) + 1
        b += 1
    out = [_numbered(rows[:a], 1)] if a else []
    if not b:                                            # a last line that is longer than all of that
        return "\n".join([*out, f"(… cut: {ident} has {len(rows)} lines, some very long …)", f"{len(rows)}: … {rows[-1][-tail:]}"])
    if a + b < len(rows):
        out.append(f"(… lines {a + 1} to {len(rows) - b} are left out: terminal_jobs read, id {ident}, from_line …)")
    return "\n".join([*out, _numbered(rows[len(rows) - b:], len(rows) - b + 1)])


def page(text: str, first: int, room: int = PAGE) -> str:
    rows = _rows(text)
    if first > len(rows):
        return f"It has {len(rows):,} lines."
    out, size, n = [], 0, first
    while n <= len(rows) and (not out or size + len(rows[n - 1]) < room):
        out.append(f"{n}: {rows[n - 1][:room]}")
        size += len(out[-1]) + 1
        n += 1
    return "\n".join(out) + (f"\n(Lines {first} to {n - 1} of {len(rows):,}. Go on with from_line {n}.)" if n <= len(rows) else
                             f"\n(That is the end: {len(rows):,} lines.)")


def from_outside(command: str, said: str) -> bool:
    """Did it bring words in from outside? It fetches something or names a link, or its output does. A plain install from the
    official indexes does not, whatever links the tool prints."""
    links = lambda t: [u for u in LINK.findall(t) if not LOCAL.match(u)]  # noqa: E731
    if FETCHES.search(command) or links(command):
        return True
    parts = [x for x in re.split(r"&&|\|\||[;&\n]", command) if x.strip() and not re.match(r"\s*(?:cd|set-location|echo|write-\w+)\b", x, re.I)]
    if parts and all(INSTALL.match(x) for x in parts) and not OTHER_INDEX.search(command):
        return False
    return any(not HELP.match(u) for u in links(said))


# ---------------------------------------------------------------- where it runs, and what it names

def _under(p: str, top) -> bool:
    p, top = os.path.normcase(p), os.path.normcase(str(top)).rstrip("\\")
    return p == top or p.startswith(top + "\\")


_KNOWN = {"mydocuments": "documents", "personal": "documents", "documents": "documents", "desktop": "desktop", "desktopdirectory": "desktop",
          "downloads": "downloads", "userprofile": "", "profile": "", "mypictures": "Pictures", "my pictures": "Pictures",
          "startup": r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"}
_FOLDER_CALL = re.compile(r"\[(?:System\.)?Environment\]::GetFolderPath\(\s*(?:\[(?:System\.)?Environment\+SpecialFolder\]::|[\"'])(\w+)[\"']?\s*(?:,[^)]*)?\)"
                          r"|\bshell:(Personal|Documents|Desktop|Downloads|Profile|My Pictures|Startup)\b", re.I)


def _spelled(command: str, known=None) -> str:
    """The command with the names Windows has for his folders written out, read as for_shell leads them. `known(name)`: desktop,
    documents or downloads where Windows has them. Names that lead a program to its own folders inside (APPDATA, TEMP) stay."""
    home = os.environ.get("USERPROFILE", "")
    own = {"userprofile": home, "home": home, "fixer_his_home": home}
    inside = ("appdata", "localappdata", "temp", "tmp", "homepath", "homedrive")

    def name(m):
        k = next(x for x in m.groups() if x)
        return own.get(k.lower()) or (m[0] if k.lower() in inside else os.environ.get(k, m[0]))

    def folder(m):
        k = _KNOWN.get((m[1] or m[2]).lower())
        if k is None:
            return m[0]
        if k in ("desktop", "documents", "downloads"):
            return "'" + str((known and known(k)) or os.path.join(home, k.capitalize())) + "'"
        return "'" + (os.path.join(home, k) if k else home) + "'"
    text = re.sub(r"%homedrive%%homepath%|\$env:homedrive\$env:homepath", lambda _: home, command, flags=re.I)
    text = re.sub(r"\$(?:env:(\w+)|\{env:(\w+)\})", name, _FOLDER_CALL.sub(folder, text), flags=re.I)
    text = re.sub(r"%(\w+)%", name, text)
    return re.sub(r"(?<![\w$])(?:\$home\b|\$\{home\})|(?<![\w/\\.~-])~(?=[\\/\s\"';|&)]|$)", lambda _: home, text, flags=re.I)


def _open(p: str) -> bool:
    return any(_under(p, fu.ROOT / x) for x in wall.OPEN)


_HANDED: dict[str, list[str]] = {}                       # chat -> the models its runs may read (fixer_place.py, the models tool)


def hand_out(slot: str, paths) -> None:
    """From now on a command of this chat may name these: a model's folder or file. It is only read: the wall lets nothing write there."""
    with _LOCK:
        had = _HANDED.setdefault(slot, [])
        had += [str(p) for p in paths if str(p) not in had]


_FILE_NAME = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")


def places(command: str, top: Path, cwd: Path, given=(), known=None, files: set | None = None) -> list[str]:
    """Folders outside the project that the command names, each as it is named: it need not be there yet. A file that is named stands
    for the folder it is in, which is then in `files`. Programs it starts there, and Windows' own, don't count, nor does a model in
    `given` (hand_out)."""
    text, out = _spelled(command, known), []
    hits = re.finditer(r"[\"']([A-Za-z]:[\\/][^\"'\n|<>*?]*)|(?<![\w\"'])([A-Za-z]:[\\/][^\s\"'|<>*?;,)\]}]*)", text)
    found = [(m[1] or m[2], text[m.end():m.end() + 1] in ("*", "?")) for m in hits]
    found += [(os.path.join(cwd, m[0]), False) for m in re.finditer(r"(?<![\w.:\\/])\.\.(?:[\\/][^\s\"'|<>*?;,)\]}]*|(?=[\s\"';]|$))", text)]
    system = [os.environ[k] for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(k)]

    def covered(p):
        return any(_under(p, s) for s in (*system, *given)) or _under(p, top) or _open(p)

    for said, wild in found:
        if wild and not said.endswith(("\\", "/")):     # "report*.txt": what is in front of the * is only the start of a name
            said = os.path.dirname(said)
        if len(cut := re.split(r"(?<=[\\/])[^\\/]*[$%`{]", said, maxsplit=1)) > 1:        # a part that is only known when it runs
            said = cut[0]
        p = os.path.abspath(said)
        if covered(p) or (p.lower().endswith((".exe", ".cmd")) and os.path.isfile(p)):
            continue
        if _under(p, fu.ROOT):
            raise Trouble("that names a part of Fixer itself, which programs can't change. Its own code goes through my_code and change_code; "
                          "models with open gives a run the folder of one model to read")
        named_file = os.path.isfile(p) or (not os.path.isdir(p) and not said.endswith(("\\", "/")) and bool(_FILE_NAME.search(os.path.basename(p))))
        if named_file:
            p = os.path.dirname(p)
        if covered(p) or not os.path.isdir(os.path.splitdrive(p)[0] + "\\"):
            continue
        if p.lower() not in [x.lower() for x in out]:
            out.append(p)
        if named_file and files is not None:
            files.add(p)
    return out


_RUNS_ANYTHING = {"python", "python3", "pythonw", "py", "node", "deno", "bun", "npx", "npm", "pnpm", "yarn", "pip", "pip3", "uv", "uvx", "powershell", "pwsh",
                  "cmd", "bash", "sh", "wsl", "ruby", "perl", "java", "cscript", "wscript", "mshta", "rundll32", "regsvr32", "msiexec", "start", "call",
                  "iex", "dotnet", "cargo", "go", "make", "git", "curl", "wget", "tar", "7z", "ls", "dir", "cp", "copy", "mv", "move", "rm", "del", "erase",
                  "rd", "rmdir", "md", "mkdir", "cat", "type", "echo", "cd", "set", "sc", "ac", "ni", "ri", "ren", "xcopy", "robocopy", "where", "if",
                  "for", "foreach", "icacls", "attrib", "findstr", "more", "tee", "gci", "gc", "sl", "pushd", "popd", "mklink"}
_CMDLET = re.compile(r"(?:add|clear|compare|compress|convert\w*|copy|disable|enable|expand|export|find|for|format|get|group|import|install|invoke|join|measure|move|"
                     r"new|out|read|register|remove|rename|resolve|save|select|send|set|show|sort|split|start|stop|tee|test|update|use|wait|where|write)-\w+")


def who_writes(command: str, top: Path, cwd: Path, pid: str, slot: str) -> str:
    """What a yes to write in a folder is for: the program, when the command is one program called by its name, else the project
    (or the chat without one), so that a corrected script of it is not asked again."""
    line = command.strip()
    first = re.match(r"(?:&\s*)?([A-Za-z0-9][\w.+-]*)(?=\s|$)", line)
    name = re.sub(r"\.(?:exe|cmd|bat)$", "", first[1].lower()) if first else ""
    if name and name not in _RUNS_ANYTHING and not _CMDLET.fullmatch(name) and not re.search(r"[;&|\n`<>]|\$\(", line[first.end():]) \
            and not any((d / (name + e)).is_file() for d in (cwd, top) for e in ("", ".exe", ".cmd", ".bat", ".ps1", ".py")):
        return name
    return f"project:{pid}" if pid else slot.lower()


def _scratch(slot: str) -> Path:
    with _LOCK:
        d = _SCRATCH.get(slot)
        if d is None or not d.is_dir():
            d = _SCRATCH[slot] = fu.ROOT / "tmp" / ("chat-" + os.urandom(6).hex())
            d.mkdir(parents=True)
        return d


def _place(work, pid: str, slot: str, where: str) -> tuple[Path, Path, list[str]]:
    """(the project's folder, where it runs, a folder of his that this takes)."""
    top, where = fw._at(pid) if pid else _scratch(slot), where.strip().strip('"')
    if re.match(r"[A-Za-z]:[\\/]|~[\\/]|[$%]", where):
        p = Path(os.path.abspath(_spelled(where)))
        if not p.is_dir():
            raise Trouble(f"there is no folder {where[:120]}")
        if _under(str(p), top) or _open(str(p)):
            return top, p, []
        try:
            wall._allowed(p)
        except wall.Off as e:
            raise Trouble(str(e)) from None
        return top, p, [str(p)]
    if where in ("", ".") or not pid or where == work.turn.name:
        return top, top, []
    p = fw.path_in(pid, where)
    if not p.is_dir():
        raise Trouble(f"there is no folder {where[:80]} in the project")
    return top, p, []


# ---------------------------------------------------------------- the tools

def tools() -> list[dict]:
    fn, s = brain_agent._fn, brain_agent._s
    return [
        fn("terminal", "Run a command for real on my PC, in the folder of our code project (or in where): any language, internet, installs, builds, "
           "tests, git. Python packages: pip install puts them into the project's .venv. A finished program goes to me with place. background: for "
           "servers and watchers; it goes on over answers. Nothing it runs is seen on my PC's screen, unless window is true. What you make for "
           "yourself stays in the project until I ask for it on my PC. The computer asks me when a yes is needed: never ask for it yourself. Never say "
           "something works unless a run showed it.", {
               "command": s("the command or a short script"), "where": s("another folder: in the project, or a whole path of mine"),
               "shell": {"type": "string", "enum": ["powershell", "cmd", "bash"]},
               "minutes": {"type": "number", "description": f"{FORE} unless it needs more, {LONG} at most"},
               "background": {"type": "boolean"}, "window": {"type": "boolean", "description": "true: I asked to see or use its window on my PC"},
               "input": s("what it reads as typed input"), "why": {"type": "string"}}, ["command"]),
        fn("terminal_jobs", "Runs of terminal: list them, read any part of an output, type a line into one in the background, stop one.", {
            "action": {"type": "string", "enum": ["list", "read", "type", "stop"]}, "id": s("the job"), "text": s("type: the line"),
            "from_line": {"type": "integer", "description": "read: the first line; without it the start and the end"}}, ["action"])]


WAITS = ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it is for, "
         "and stop.")


def words(command: str) -> str:
    """What a run is called: its first line."""
    lines = [x.strip() for x in command.splitlines() if x.strip()]
    line = next((x for x in lines if not x.startswith("#")), "")
    return line[:120] + ("…" if len(line) > 120 or len(lines) > 1 else "")


def refused(command: str) -> None:
    for p, why in REFUSED:
        if p.search(command):
            raise Trouble(why)


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    if name == "terminal_jobs":
        return _jobs(args, ctx)
    command = str(args.get("command") or "").strip()
    if len(command) > 20_000:
        raise Trouble("that is too long for one command; put it in a file of the project and run that")
    refused(command)
    if why := wall.ready():                              # (the open folders are made there too)
        raise Trouble(why)
    pid = _project(ctx)
    top, cwd, there = _place(ctx.work, pid, ctx.slot, str(args.get("where") or ""))
    files: set = set()
    named = places(command, top, cwd, _HANDED.get(ctx.slot, ()), getattr(ctx.env, "known_folder", None), files)
    named = there + [p for p in named if not any(_under(p, h) for h in there)]
    # his yes is asked only for what it could open; the rest is read, and said so afterwards (a folder on another computer is asked
    # about as before: the wall can't hold a program there either way)
    shut = {p: why for p in named if (why := wall.why_not(p)) and not wall.another_computer(p)}
    appdata = os.path.join(os.environ.get("USERPROFILE") or str(Path.home()), "AppData")
    shut.update({p: "new folders are not made in AppData" for p in named if not os.path.isdir(p) and _under(p, appdata)})
    his = [p for p in named if p not in shut]
    part = {"do": "terminal", "path": pid or "chat", "folders": his, "who": who_writes(command, top, cwd, pid, ctx.slot),
            "files": [p for p in his if p in files], "where": there, "shut": [[p, why] for p, why in shut.items() if os.path.isdir(p)],
            "args": {k: args[k] for k in ("command", "where", "shell", "minutes", "background", "input", "window") if args.get(k) not in (None, "")},
            **({"why": str(args["why"])[:300]} if args.get("why") else {})}
    if asks(part, ctx):
        return WAITS, False
    return _go(part, ctx)


def _project(ctx) -> str:
    """The chat's project, once something may run in it ("" = none)."""
    work = ctx.work
    if work and not work.runs:
        raise Trouble("running code is switched off on this computer (run_code in its settings)")
    if not work or not work.turn.pid:
        return ""
    with held(fw._LOCK, "projects", ctx.cancel):
        work._named()
        work._busy_with()
        if work.isolated():
            raise Trouble("this project is isolated: run_code runs its Python shut in, and nothing else runs in it")
    return work.turn.pid


def _allowed_before(who: str, folder: str, ctx) -> bool:
    """Did he say yes to this program writing in this very folder? (An answer given before 12-27 counts for the folder it names.)"""
    key = f"{who}|{folder}"
    return fixer_yes.always("writes", key) or fixer_yes.agreed(ctx.slot, "write:" + key, ctx.pid) \
        or fixer_yes.always("run_folder", folder) or fixer_yes.agreed(ctx.slot, "run:" + folder, ctx.pid)


def asks(part: dict, ctx) -> bool:
    """Notes down what of this needs his yes first. True: it waits."""
    for x in ctx.grant["no"]:
        d = x if ":" in x else ctx.env.known_folder(x)
        if d and any(_under(f, d) for f in [*(part.get("folders") or []), *(p for p, _ in part.get("shut") or [])]):
            raise Trouble("my message says to leave that folder alone")
    who = part.get("who") or ""
    new = [f for f in part.get("folders") or [] if not _allowed_before(who, f, ctx)]
    if new:
        ctx.need(part, "folder", saves=[["writes", f"{who}|{f}"] for f in new], ok=[f"write:{who}|{f}" for f in new])
    if ctx.web():
        ctx.need(part, "web", saves=[["after_web", ""]])
    return any(n["part"] is part for n in ctx.needs)


# ---- what of it is said in a question (fixer_ask.py). The patterns name what they find and nothing else: none says a command is safe

_DOES = tuple((words, re.compile(p, re.I)) for words, p in (
    ("deletes files", r"(?<![\w$-])(?:remove-item|ri|rm|rmdir|rd|del|erase|rimraf|unlink|shred|clear-content|clear-recyclebin)(?![\w-])|\.delete\(|"
                      r"\brobocopy\b[^\n;|&]*/(?:mir|purge|move)|\bgit\s+(?:clean|rm|reset\s+--hard)|\s-delete\b|\bos\.(?:remove|unlink|rmdir)\b|"
                      r"\.(?:unlink|rmdir)\(|\brmtree\b|send2trash"),
    ("replaces or moves files", r"(?<![\w$.-])(?:move-item|mv|move|mi|rename-item|ren|rni|set-content|out-file|copy-item|cp|copy|cpi|xcopy|robocopy|"
                                r"expand-archive)(?![\w-])|(?<![-=<>])>(?![>=&])(?!\s*(?:\$null|/dev/null|nul\b))|\bos\.(?:replace|rename)\b|"
                                r"\bshutil\.(?:move|copy\w*)|\.rename\(|\bwrite_(?:text|bytes)\(|\bopen\([^)\n]*[\"'][wa]b?\+?[\"']"),
    ("runs hidden code", r"(?<![\w-])-(?:e|ec|en|enc\w*)\s+[\"']?[A-Za-z0-9+/=]{16,}|frombase64string|\bbase64\s+(?:-d|--decode)\b|b64decode|"
                         r"(?<![\w-])(?:iex|invoke-expression|eval)(?![\w-])|\bexec\(|\[scriptblock\]::create|\bcertutil\b[^\n]*-decode"),
    ("downloads", FETCHES.pattern),
    ("installs packages", r"\b(?:pip3?|uv|npm|pnpm|yarn|cargo|winget|choco|scoop|gem|apt|apt-get)(?:\.exe|\.cmd)?\s+(?:pip\s+)?(?:install|i|add)(?![\w-])|"
                          r"\binstall-(?:module|package|script)\b")))
_NEVER_LEFT = 3                                          # the first of _DOES: what is said of a command also when it is shown
# words that stand where a program would and are none: of the shells themselves
_OWN_WORDS = frozenset("""if else elseif elif fi then do done for foreach while until switch case esac break continue function filter param
    return exit throw try catch finally begin process end in class trap data cd chdir sl pushd popd pwd ls dir gci cat type gc echo write printf
    mkdir md ni cp copy cpi mv move mi rm del erase rmdir rd ri ren rni sc ac sleep select where sort measure ft fl fw group tee ii
    iex irm iwr set export source test true false read rem title cls clear pause call start local unset shift wait kill ps gps spps saps
    man help new touch head tail grep findstr find wc cut tr sed awk xargs chmod chown ln du df env which alias ver setlocal endlocal goto
    color chcp more and or not eval exec""".split())
_VERBS = frozenset("""add approve assert backup block checkpoint clear close compare compress confirm connect convert convertfrom convertto copy
    debug deny disable disconnect dismount enable enter exit expand export find foreach format get grant group hide import initialize install
    invoke join limit lock measure merge mount move new open optimize out pop protect publish push read receive register remove rename repair
    request resolve restart restore resume revoke save search select send set show skip sort split start step stop submit suspend switch sync
    tee test trace unblock uninstall unlock unprotect unpublish unregister update use wait watch where write""".split())


def _does(text: str) -> list[str]:
    """What the patterns find, with the sites named in it: words sent to a site are not only in the details."""
    does = [words for words, p in _DOES if p.search(text)]
    hosts = list(dict.fromkeys(h.lower() for h in re.findall(r"(?i)\b(?:https?|ftp|wss?)://(?:[^\s/@'\"]*@)?([\w.-]+)", text)))
    if hosts:
        named = fixer_ask.clean(hosts[0], 40) + (f" and {len(hosts) - 1} more sites" if len(hosts) > 1 else "")
        if "downloads" in does:
            does[does.index("downloads")] = f"downloads from {named}"
        else:
            does.append(f"names {named}")
    return does


def _starts(command: str) -> list[str]:
    """The programs it starts by name, three at most."""
    text = re.sub(r"(?m)^\s*(?:#|::|rem\s).*$", "", command)
    found = [a or b or c for a, b, c in re.findall(r"""(?i)(?:\bstart-process\s+(?:-filepath\s+)?|(?<!&)&\s+)(?:"([^"\n]+)"|'([^'\n]+)'|([\w.\\/:~-]+))""", text)]
    text = re.sub(r""""[^"\n]*"|'[^'\n]*'""", '""', text)
    for part in re.split(r"\n|;|\|\|?|&&|[{}]|\$\w+\s*=", text):
        m = re.match(r"\s*([A-Za-z~.\\/][\w.+:\\/~-]*)(?=\s|$)", part)
        found += [m[1]] if m else []
    out = []
    for x in found:
        name = re.sub(r"(?i)\.(?:exe|cmd|bat)$", "", x.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1])
        low = name.lower()
        if re.fullmatch(r"[A-Za-z][\w+.-]*", name) and low not in _OWN_WORDS and low.partition("-")[0] not in _VERBS and low not in [o.lower() for o in out]:
            out.append(name[:24])
    return out[:3]


def _and_does(what: str, does: list[str]) -> str:
    words = ", ".join(does)
    return f"{what}. {words[0].upper()}{words[1:]}" if words else what


def summed_command(command: str, shell: str = "") -> str:
    """A command in one line: itself when it is one short line, else what kind, how long, and what the patterns find in it."""
    one, does = command.strip(), _does(command)
    if "\n" not in one and len(one) <= 100:
        return _and_does(fixer_ask.code(one), [x for x, _ in _DOES[:_NEVER_LEFT] if x in does and x != "replaces or moves files"])
    lines = sum(bool(x.strip()) for x in command.splitlines())
    kind = {"bash": "bash", "cmd": "cmd"}.get(shell, "PowerShell")
    what = f"a {kind} script of {lines:,} lines" if lines > 1 else f"a long {kind} command of {len(one):,} characters"
    starts = _starts(command)                            # (named as far as the line has room)
    while starts and len(_and_does(what, [*does, f"starts {', '.join(starts)}"])) > 110:
        starts.pop()
    return _and_does(what, [*does, *([f"starts {', '.join(starts)}"] if starts else [])])


def writer(who: str) -> str:
    """The program a yes to write in a folder is for; "" = it is for a project or a chat (who_writes)."""
    return "" if ":" in who or who in ("", "chat") else fixer_ask.clean(who, 30)


def _tagged(folder: str, part: dict) -> str:
    """A folder of his in full, and what of it he might not expect."""
    said = [x for x, on in (("on another computer", wall.another_computer(folder)), ("new folder", not os.path.isdir(folder)),
                            ("everything in it", folder in (part.get("files") or []))) if on]
    return fixer_ask.path(folder) + (f" ({', '.join(said[:2])})" if said else "")


def _writes(parts: list[dict], things: list[str]) -> tuple[str, list, str, str]:
    """(the first line, the lines of Where, what follows them, why it asks) for runs that may write in folders of his. `things`: what each
    part is called. Every program is named with the folders that are its own."""
    mine = [(p, thing) for p, thing in zip(parts, things) if p.get("folders")]
    rest = [thing for p, thing in zip(parts, things) if not p.get("folders")]
    groups: dict = {}                                    # who writes -> {folder: how it is said}
    for p, _ in mine:
        groups.setdefault(p.get("who") or "", {}).update({f: _tagged(f, p) for f in p["folders"]})
    folders = list(dict.fromkeys(f for g in groups.values() for f in g))
    who = (writer(next(iter(groups))) if len(groups) == 1 else "") or (mine[0][1] if len(mine) == 1 else f"{len(mine)} commands")
    lead = "Let" if not rest else f"Run {rest[0] if len(rest) == 1 else f'{len(rest)} commands'} and let"
    head = f"{lead} {who} write in " + (f"{len(folders)} of your folders?" if len(folders) > 1 else f"{fixer_ask.folder(folders[0])}?")
    if len(head) > fixer_ask.HEAD:
        head = f"{lead} {who} write in a folder of yours?"
    where: list = []
    for w, own in groups.items():                        # as many on a line as fit, each in full
        name, first = f"{writer(w) or 'a command'}: " if len(groups) > 1 else "", True
        for said in own.values():
            if not first and len(where[-1]) + 2 + len(said) <= 108:
                where[-1] = fixer_ask.Exact(f"{where[-1]}, {said}")
            else:
                where.append(fixer_ask.Exact(name + said))
            first = False
    if any(wall.another_computer(f) for f in folders):
        where.append("On another computer a program can't be held to one folder")
    after = f"{'It' if len(mine) == 1 else 'They'} can change and delete anything {'in it' if len(folders) == 1 else 'there'}, with no undo"
    soft = "it runs there" if all(p.get("where") for p, _ in mine) else "the command names " + ("it" if len(folders) == 1 else "them")
    return head, where, after, soft


def _python(part: dict, ctx) -> tuple[str, str]:
    """(what it is called in a first line, its line) for a run of the project's Python (run_code)."""
    a = part["args"]
    kind, path = str(a.get("what") or "tests"), str(a.get("path") or "")
    if kind == "words":
        code = str(a.get("text") or "")
        lines = sum(bool(x.strip()) for x in code.splitlines())
        does = _does(code) + (["starts programs"] if re.search(r"\bsubprocess\b|\bos\.(?:system|startfile|popen)\b", code) else [])
        return "a Python script", _and_does(f"Python code of {lines} line{'' if lines == 1 else 's'}", does)
    if kind == "file":
        return "a Python script", f"the project's file {fixer_ask.code(path, 60)}"
    return "the project's tests", "the project's tests" + (f" in {fixer_ask.code(path, 60)}" if path else "")


def summed(parts: list[dict], ctx) -> "fixer_ask.Sum":
    """The one question for the runs and packages that wait."""
    work = ctx.work
    name = fixer_ask.clean(work.turn.name, 30) if work and work.turn.pid else ""
    project = f"the {name} project" if name else "the project"
    read, words = ctx.read(), fixer_ask.said(next((p["why"] for p in parts if p.get("why")), ""))
    if all(p.get("kind") == "packages" for p in parts):
        names = [fixer_ask.clean(x, 40) for p in parts for x in p["args"].get("packages") or []]
        return fixer_ask.Sum(f"Add {names[0] if len(names) == 1 else f'{len(names)} packages'} to {project}?", what=[", ".join(names)],
                             where=[f"only {project}"], source="the package index", why=fixer_ask.why(read, words=words),
                             more=len(", ".join(names)) > 100, line=("Add", f"{len(names)} packages to {project}"))
    folders = any(p.get("folders") for p in parts)
    things, what, whole, does = [], [], True, []
    for p in parts:
        a = p["args"]
        if p.get("kind") == "code":
            thing, line = _python(p, ctx)
            whole = False
        elif p.get("kind") == "packages":
            thing, line = "a command", "installs " + ", ".join(fixer_ask.clean(x, 40) for x in a.get("packages") or [])
        else:
            command = str(a.get("command") or "")
            thing = "a script" if "\n" in command.strip() else "a command"
            line = summed_command(command, str(a.get("shell") or ""))
            whole = whole and "\n" not in command.strip() and len(command.strip()) <= 100
            does += _does(command)
        more = [x for x, on in (("keeps running in the background", a.get("background") is True), ("shows its window on your screen", a.get("window") is True),
                                ("is given typed input", bool(a.get("input")))) if on]
        whole = whole and not a.get("input")
        things.append(thing)
        what.append(_and_does(line, more))
    if len(parts) > 3:
        what = [_and_does(f"{len(parts)} commands and scripts", [x for x, _ in _DOES if x in does])]
        whole = False
    thing = things[0] if len(parts) == 1 else f"{len(parts)} commands"
    if not folders:
        head = f"Run {thing}?"
        where, after, soft = [f"the {name} project, in Fixer's folder" if name else "Fixer's folder"], "", ""
    else:
        head, where, after, soft = _writes(parts, things)
    return fixer_ask.Sum(head, what=what, where=where, after=after, why=fixer_ask.why(read, words=words, soft=soft, tail="Programs can read your files and go online"
                         if read is not None else ""), must=bool(folders or does), more=not whole, line=("Run", what[0] if len(what) == 1 else f"{len(parts)} commands"))


def describe(part: dict, ctx) -> list[str]:
    """Everything about it, for the details of a question: the whole command or script, with its line breaks."""
    a = part["args"]
    if part.get("kind") == "packages":
        out = ["From the package index:", fixer_ask.block("pip install " + " ".join(map(str, a.get("packages") or [])))]
    elif part.get("kind") == "code":
        kind, path = str(a.get("what") or "tests"), fixer_ask.clean(a.get("path") or "")
        if kind == "words":
            out = ["The Python code:", fixer_ask.block(a.get("text"))]
        else:
            out = [f"Runs the project's file `{path}`." if kind == "file" else "Runs the project's tests" + (f" in `{path}`." if path else ".")]
        if a.get("args"):
            out += ["Its arguments:", fixer_ask.block("\n".join(map(str, a["args"])))]
    else:
        out = ["The command:", fixer_ask.block(a.get("command"))]
    if a.get("input"):
        out += ["What it is given as typed input:", fixer_ask.block(a["input"])]
    out += ["It keeps running in the background."] if a.get("background") is True else []
    out += ["Its window shows on your screen."] if a.get("window") is True else []
    if part.get("folders"):
        out.append("Writes in: " + ", ".join(_tagged(f, part) for f in part["folders"]) + ". It can change and delete anything there, with no undo.")
    return [*out, "Programs can read your files and go online."]


def approved(part: dict, ctx) -> str:
    """Carries out what he said yes to; what it printed goes to the answer."""
    if (ctx.pid or "chat") != part["path"]:
        raise Trouble("that project is not open in this chat now: open it and run it again")
    if part.get("kind") == "code":
        return ctx.work._run(part["args"])
    if part.get("kind") == "packages":
        return ctx.work._packages(part["args"])
    refused(part["args"]["command"])
    return _go(part, ctx)[0]


def _go(part: dict, ctx) -> tuple[str, bool]:
    a, work, pid = part["args"], ctx.work, "" if part["path"] == "chat" else part["path"]
    command, back, said, before, was = a["command"], a.get("background") is True, "", {}, 0
    top, cwd, _ = _place(work, pid, ctx.slot, str(a.get("where") or ""))
    minutes = a.get("minutes") if isinstance(a.get("minutes"), (int, float)) else FORE
    if pid:
        with held(fw._LOCK, "projects", ctx.cancel) as lock:       # before it runs: what it writes may be read while it is still running
            work._taint()
            fw.unbox(pid)
            was = fw.snapshot(pid, "before " + words(command)[:80], cancel=ctx.cancel)
            before = _look(pid)
            lock["files"] = len(before)
        if re.search(r"\bpip3?\b[^;&|\n]*\binstall\b", command, re.I) and "venv" not in command:
            said = venv(work, ctx.emit, ctx.cancel, ctx.me)
            before = _look(pid)                          # (making it can take minutes)
    given, make, cant = [fw._at(pid)] if pid else [], [], [f"{p} ({why})" for p, why in part.get("shut") or []]
    for f in part.get("folders") or []:
        if not os.path.isdir(f) and not wall.why_not(f):
            make.append(f)
            continue
        try:
            given.append(wall._allowed(f))
        except wall.Off as e:
            cant.append(f"{f} ({e})")                    # (programs can read there and no more)
    feed = (str(a["input"]).rstrip("\n") + "\n").encode("utf-8") if a.get("input") else None
    ident = os.urandom(3).hex()
    env = environment(top, ident)
    argv, leave = _shell(command, str(a.get("shell") or ""), ident, env)
    job = start(argv, words(command), slot=ctx.slot, mode=ctx.mode, pid=pid, cwd=cwd, env=env, feed=feed, background=back, folders=given, leave=leave,
                minutes=None if back else min(float(LONG), max(0.02, float(minutes))), ident=ident, cancel=ctx.cancel, window=a.get("window") is True, make=make)
    if back:
        ctx.emit({"t": "status", "v": "Running: " + brain_agent._plain(job.label, 60)})
        job.done.wait(4)                                 # one that can't start says so here
        job.told = bool(job.ended)
    else:
        follow(job, ctx.emit, ctx.cancel, ctx.me)
    out = job.text()
    job.outside = from_outside(command, out)
    if job.outside:
        fs.mark_outside(ctx.slot)
        ctx.me.took_in = True
    made = _after(work, pid, job, before, ctx.me, f"`{words(command)[:80]}`", was)
    lines = [said + job.first() + f" Job {job.id}" + ("." if job.ended else ": it goes on in the background.")]
    if job.ended == "time":
        lines.append("Use background for what goes on, more minutes for a long build.")
    if cant:
        lines.append("Programs can only read in " + ", ".join(cant) + ".")
    if made:
        lines.append("Changed: " + ", ".join(made[:20]) + (f" and {len(made) - 20} more" if len(made) > 20 else "") + ".")
    if job.ended and job.code and re.search(r"is denied|permissionerror|eperm|eacces", out, re.I):
        lines.append("Programs write in the project, tools and temp only. place puts a file in a folder of mine.")
    if m := re.search(r"(?:cache[\\/]+home|\.home)[\\/]+(Documents|Desktop|Downloads|Pictures)\b", _near(out, pid, top), re.I):
        lines.append(f"This {m[1].capitalize()} is Fixer's own, in {_near(env['USERPROFILE'], pid, top)}: not mine.")
    if job.appeared and hasattr(ctx, "lines"):
        ctx.lines.append(new_there(job.appeared))         # said by the computer itself
    return "\n".join(lines) + "\n\n" + shown(_near(out, pid, top), job.id), job.outside or bool(pid and work.turn.outside)


def _look(pid: str) -> dict:
    return {r: (s.st_size, s.st_mtime_ns) for r, s in fw.files(pid).items()}


def _near(text: str, pid: str, top: Path) -> str:
    """Names as he knows them. Where a sealed mode's project lies is not told."""
    text = text.replace(str(top) + os.sep, "")
    return text.replace(str(top), ".") if pid and top.parent.name != "Projects" else text


def _after(work, pid: str, job: Job, before: dict, me, name: str, was: int = 0) -> list[str]:
    """What a run changed is kept as a state, and the line under the answer says how it ended."""
    made = []
    if pid:
        now = _look(pid)
        made = sorted([r for r, s in now.items() if before.get(r) != s] + [r + " (deleted)" for r in before if r not in now])
        with held(fw._LOCK, "projects") as lock:         # (also after Stop: what it changed can be undone)
            lock["files"] = len(now)
            work._taint()
            if made:
                if len(made) > 200:        # (a new state of 3,000 files took 27 s, 12-25)
                    work.emit({"t": "status", "v": "Keeping a state for undo"})
                work.turn._seen = None
                job.did = {"pid": pid, "a": was, "b": fw.snapshot(pid, "after " + name.strip("`")), "n": len(made)}
        work.ran.append([work.turn.name, f"{name}: " + (f"exit code {_code(job.code)}" if job.ended == "exit" else job.first()[:-1].lower()), True])
    end = job.text()[-4000:]
    if work:
        work.failing = f"{name}: {job.first()}\n{end[-1500:]}" if job.ended not in ("", "exit") or job.code else ""
    if made or new(me, (name, end)):                     # the same command with the same end again is no headway
        me.moved = True
    return made


def new(me, what) -> bool:
    """Was this not seen in this answer yet?"""
    seen = me.__dict__.setdefault("ran_here", [])
    if what in seen:
        return False
    seen.append(what)
    return True


def _mine(ctx) -> list[Job]:
    return [j for j in list(JOBS.values()) if j.mode == ctx.mode and (j.slot == ctx.slot or (j.pid and j.pid == ctx.pid))]


def _jobs(args: dict, ctx) -> tuple[str, bool]:
    act, want = str(args.get("action") or "list"), str(args.get("id") or "").strip()
    mine = _mine(ctx)
    if act == "list":
        return "\n".join(f"{j.id}: {j.label}. {j.first()}" + (" In the background." if j.background and not j.ended else "") for j in mine) \
            or "Nothing has run here.", False
    j = next((j for j in reversed(mine) if (j.id == want if want else act == "read" or not j.ended)), None)
    if not j:
        raise Trouble("there is no such job; list shows them")
    near = lambda: _near(j.text(), j.pid, fw._at(j.pid) if j.pid else j.cwd)  # noqa: E731
    if act == "type":
        if j.ended or j.inw is None:
            raise Trouble("only a job that runs in the background takes typed input")
        had = len(near())
        _type(j, (str(args.get("text") or "") + "\n").encode("utf-8"))
        j.done.wait(1.5)
        body = shown(near()[had:].lstrip("\n"), j.id)
    elif act == "stop":
        j.end("stopped")
        j.told = ctx.me.moved = True
        return f"{j.id} is stopped, with all it started.", False
    elif act == "read":
        at = args.get("from_line")
        body = page(near(), at) if isinstance(at, int) and at > 0 else shown(near(), j.id)
    else:
        raise Trouble("the actions are list, read, type and stop")
    j.told = j.told or bool(j.ended)
    if new(ctx.me, (j.id, body)):
        ctx.me.moved = True
    j.outside = j.outside or from_outside(j.label, body)
    return j.first() + "\n\n" + body, j.outside


# ---------------------------------------------------------------- what the project tools run (fixer_work.py)

def _run_in(work, argv: list[str], label: str, minutes: float, feed: bytes | None = None, leave=(), ident: str = "", **more: str) -> Job:
    pid = work.turn.pid
    if why := wall.ready():
        raise Trouble(why)
    try:
        with held(fw._LOCK, "projects", work.cancel):
            fw.unbox(pid)
    except BaseException:
        for p in leave:
            p.unlink(missing_ok=True)
        raise
    job = start(argv, label, slot=work.slot, mode=fw.mode_of(pid), pid=pid, cwd=fw._at(pid), env=environment(fw._at(pid), ident, **more),
                minutes=min(float(LONG), max(0.02, float(minutes))), feed=feed, folders=[fw._at(pid)], leave=leave, ident=ident, cancel=work.cancel)
    work.did = {"job": job.id}
    follow(job, work.emit, work.cancel, work.me)
    return job


def run_python(work, argv: list[str], minutes: float, feed: bytes, label: str) -> box.Ran:
    """Python of a project, for real. `argv` as fixer_box.run takes it."""
    if why := wall.ready():
        raise Trouble(why)
    pid, ident, leave = work.turn.pid, os.urandom(3).hex(), []
    report, code = fu.ROOT / "tmp" / f"report-{ident}.json", feed.decode("utf-8", "replace") if argv[0] == "-" else ""
    if argv[0] == box.tester():
        leave = [fu.ROOT / "tmp" / f"tests-{ident}.py"]
        leave[0].write_text(box.TESTS, encoding="utf-8")
        argv = [str(leave[0]), *argv[1:]]
    added = fw._home(pid) / "pkgs" / "on"                # (packages of before 12-25)
    job = _run_in(work, [python_for(fw._at(pid)), *argv], label, minutes, feed, leave, ident, FIXER_BOX_REPORT=str(report), PYTHONDONTWRITEBYTECODE="1",
                  PYTHONPATH=os.pathsep.join([str(fw._at(pid)), *([str(added)] if added.is_dir() else [])]))
    got, out = None, job.text()
    try:
        if report.stat().st_size < 100_000:
            got = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    report.unlink(missing_ok=True)
    if from_outside(code, out):
        fs.mark_outside(work.slot)
        work._taint()
    if new(work.me, (label, out[-4000:])):
        work.me.moved = True
    return box.Ran(job.code if job.code is not None else 1, job.ended, job.secs, shown(out, job.id) if len(out) > HEAD + TAIL else out, 0,
                   got if isinstance(got, dict) else None)


def venv(work, emit, cancel, me=None) -> str:
    """The project's own place for Python packages, made when the first one is wanted."""
    if (fw._at(work.turn.pid) / ".venv" / "Scripts" / "python.exe").is_file():
        return ""
    job = _run_in(work, [str(Path(sys.base_prefix) / "python.exe"), "-m", "venv", ".venv"], "python -m venv .venv", 5)
    if job.ended != "exit" or job.code:
        raise Trouble("the project's place for packages could not be made: " + job.text()[-400:])
    return "Made .venv for its packages. "


def pip(work, specs: list[str]) -> str:
    """Packages from the official index into the project."""
    said = venv(work, work.emit, work.cancel)
    job = _run_in(work, [python_for(fw._at(work.turn.pid)), "-m", "pip", "install", *specs], "pip install " + " ".join(specs), 30)
    work.me.moved = True
    if job.ended != "exit" or job.code:
        raise Trouble(f"{job.first()}\n{shown(job.text(), job.id, 500, 3000)}")
    return said + f"Installed: {', '.join(specs)}. run_code and terminal can use them."


class Alone:
    """What a session of work that goes on by itself has instead of the hands of an answer: its project, and no question."""

    def __init__(self, work):
        self.work, self.me, self.emit, self.cancel, self.slot = work, work.me, work.emit, work.cancel, work.slot
        self.pid, self.mode, self.grant, self.needs, self.env = work.turn.pid, fw.mode_of(work.turn.pid), {"no": []}, [], None

    def web(self) -> bool:
        return False                                     # (asked before: fixer_work.Session)

    def need(self, part, why, **_):
        raise Trouble("a folder of mine needs my yes in the chat; stay inside the project")


# ---------------------------------------------------------------- what goes along into a fresh part of a long answer

def carry(ctx) -> list[str]:
    out, mine = [], _mine(ctx)
    if run := [f"{j.id}: {j.label[:100]}" for j in mine if j.background and not j.ended]:
        out.append("Running in the background: " + "; ".join(run) + ".")
    if done := [f"{j.label[:100]} ({j.first()[:-1].lower()}, job {j.id})" for j in mine if j.ended][-8:]:
        out.append("The last commands: " + "; ".join(done) + ". terminal_jobs reads what they printed.")
    return out
