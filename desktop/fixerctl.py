"""fixerctl: the ONE way to control the Fixer Desktop install, for a person or a coding session (11-18).

    python fixerctl.py status            who is running: trays, server, port, leftovers (read-only)
    python fixerctl.py stop              stop everything (server, ComfyUI, chat model) and end every tray
    python fixerctl.py start             start exactly one tray, detached, only if none is running
    python fixerctl.py restart           stop, then start
    python fixerctl.py deploy [--force]  copy this folder's files into the install, check them, restart
                                         (refuses while a job is running or waiting unless --force)
                                         12-23: first brings in what Fixer changed in the install itself (a three-way
                                         merge per file; --drop-fixer-changes throws those away instead), afterwards
                                         saves the install as a known-good generation. --kernel also refreezes the
                                         recovery code and the pinned checks (fixer_update.py: read its top).
    python fixerctl.py own               Fixer's own updates: the generation running, its workbench, the last outcome
    python fixerctl.py history           the saved generations, newest first
    python fixerctl.py undo [generation] take back Fixer's last update of itself (or go to a named generation)
    python fixerctl.py adopt             only bring Fixer's own changes into this folder
    python fixerctl.py handover [name]   what Fixer only prepared, kept sealed: the list, or one's changes shown here;
                                         with --to FOLDER its files are written there, readable
    python fixerctl.py self on|off       may Fixer install its own changes (off: it only hands them over)

Never kill Fixer processes by hand: the tray owns the server, and hand kills are how duplicates got made.
The install folder comes from FIXER_HOME (default D:\\FixerDesktop), the port from FIXER_PORT (default 8765).
Standard library only, so it runs from the repo's desktop folder and from the install alike. tray.py imports this
file for the shared stop routine, the single-instance mutex and the job object.

Note on D:\\FixerDesktop\\venv: it is a uv venv, so venv\\Scripts\\python.exe is a small launcher that starts the real
Python 3.12 as a CHILD. One logical process therefore shows up as two in a process list, and Popen.pid is the launcher's.
"""
from __future__ import annotations

import ast
import contextlib
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
PORT = int(os.environ.get("FIXER_PORT", "8765"))
TRAY_MUTEX = os.environ.get("FIXER_TRAY_MUTEX", r"Global\FixerDesktopTray")
NO_WINDOW = 0x08000000
TALKS = ""
DEPLOY_FILES = ["fixer_desktop.py", "brain_agent.py", "brain_files.py", "brain_memory.py", "brain_skills.py", "skill_store.py", "capabilities.py", "browser_service.py", "video_scan.py", "fixer_secure.py", "comfy_guard.py", "tray.py", "taehv.py", "pair.py", "fixerctl.py", "client_test.py", "uninstall.ps1",
                "trace_test.py", "browser_test.py", "fixer_update.py", "fixer_self.py", "fixer_box.py", "fixer_work.py", "fixer_role.py", "fixer_face.py", "fixer_yes.py", "fixer_hands.py", "fixer_ask.py", "fixer_fetch.py", "fixer_place.py", "fixer_blind.py", "fixer_knobs.py", "fixer_learn.py", "fixer_links.py", "fixer_courier.py", "fixer_wall.py", "fixer_term.py", "fixer_code.py", "fixer_tools.py", "fixer_engines.py", "tool_starters.py", "fixer_probe.py", "fixer_anchor.py", "fixer_drill.py", "fixer_tunnel.py", "fixer_flows.py", "fixer_train.py"]
SHELLS = {"powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "bash.exe", "sh.exe"}
OWN_SCRIPTS = re.compile(r"""(^|[\\/"\s])(tray|pair|fixerctl)\.py\b""")

# Texts of the owner's own that stood in the code before 12-25: file, constant, its name in wording.json, which part of it
# (None: all; a pattern: its first group; a tuple: that entry). Names only: the texts themselves are in no tracked file.
WORDING = (
    ("brain_agent.py", "PERSONALITY", "personality", None), ("brain_agent.py", "FORMER", "former", None),
    ("brain_agent.py", "MY_WORD", "my_word", None), ("brain_agent.py", "PROMPT_CRAFT", "picture_rule", r"masterpiece\. (.+)\Z"),
    ("fixer_desktop.py", "ENHANCE_KEEP", "writer_rule", r"\A(.+?)\n- Plain"), ("fixer_desktop.py", "OWN_WORDS", "change_rule", None),
    ("fixer_desktop.py", "LYRIC_RULES", "lyrics_rule", ("explicit",)),
    ("fixer_desktop.py", "EXPLICIT_PATTERN_DEFAULT", "explicit_pattern", None),
    ("fixer_desktop.py", "ADULT_TOGGLES_DEFAULT", "adult_toggles", None), ("fixer_desktop.py", "PICK_PRIORITY", "pick_priority", None))

_sleep = time.sleep          # the tests swap these two for a fake clock
_mono = time.monotonic


# ------------------------------------------------------------------ the matching rule (pure)

def _n(p) -> str:
    return str(p or "").lower().replace("/", "\\").strip().strip('"')


def _under(path: str, root: str) -> bool:
    """True when path is root itself or inside it. D:\\FixerDesktop2 is NOT under D:\\FixerDesktop."""
    return path == root or path.startswith(root.rstrip("\\") + "\\")


def is_leftover(pid, exe, cmdline, ppid, root, protect=()) -> bool:
    """Does this process belong to the Fixer Desktop install at `root` and have nothing to do with the tray
    tooling? Includes: llama-server and ComfyUI's python under root, the venv python running fixer_desktop.py, and
    the base-python child of any launcher whose command line names root's fixer_desktop.py, comfy_guard.py or comfyui.
    Excludes: pids in `protect` (this process and its launcher parent), anything running tray.py / pair.py /
    fixerctl.py, shells, and anything not under root. `ppid` is part of the signature so callers pass the whole row;
    protection of a launcher parent is done by putting its pid in `protect`."""
    if pid in protect:
        return False
    r = _n(root)
    e = _n(exe)
    c = _n(cmdline)
    name = e.rsplit("\\", 1)[-1]
    if name in SHELLS:
        return False
    if OWN_SCRIPTS.search(c):
        return False
    named = re.compile(re.escape(r) + r"\\(fixer_desktop\.py|comfy_guard\.py|comfyui|comfy-private)(?=$|[\\\"'\s])")
    if e and _under(e, r):
        if name in ("python.exe", "pythonw.exe") and _under(e, r + "\\venv\\scripts"):
            if "multiprocessing.spawn" in c and "spawn_main" in c:        # the server's spawned helper names no path
                return True
            return bool(named.search(c)) and "fixer_desktop.py" in c      # the venv launcher of the server
        # 12-25: Fixer's engines are in basalt\\engine; one under test in basalt\\build (its python names it) is not Fixer's
        engine = _under(e, r + "\\basalt\\engine") and r + "\\basalt\\build\\" not in c
        return _under(e, r + "\\llama") or engine or _under(e, r + "\\comfyui") or _under(e, r + "\\comfy-private") \
            or bool(named.search(c))
    # exe outside root (the base-python child of a launcher): only a python may match by command line, so an editor or
    # viewer that merely has root's files in its arguments is never swept
    return name in ("python.exe", "pythonw.exe") and bool(named.search(c))


def is_tray(exe, cmdline, root=None) -> bool:
    """A python process running THIS install's tray.py (under root) or this repo's desktop\\tray.py; the launcher and
    its base-python child both match. Another project's tray.py does not."""
    e = _n(exe).rsplit("\\", 1)[-1]
    if e not in ("python.exe", "pythonw.exe"):
        return False
    r = _n(ROOT if root is None else root)
    mine = _n(HERE / "tray.py")
    for m in re.finditer(r'"([^"]*tray\.py)"|(\S*tray\.py)\b', str(cmdline or ""), re.I):
        p = _n(m.group(1) or m.group(2))
        if p == mine or _under(p, r):
            return True
    return False


# ------------------------------------------------------------------ windows plumbing

def _k32():
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    V = ctypes.c_void_p
    k.CreateMutexW.restype, k.CreateMutexW.argtypes = V, [V, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenMutexW.restype, k.OpenMutexW.argtypes = V, [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.CloseHandle.argtypes = [V]
    k.OpenProcess.restype, k.OpenProcess.argtypes = V, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetExitCodeProcess.argtypes = [V, ctypes.POINTER(wintypes.DWORD)]
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = V, [V, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [V, ctypes.c_int, V, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [V, V]
    k.TerminateJobObject.argtypes = [V, ctypes.c_uint]
    return k


def acquire_single(name: str = TRAY_MUTEX):
    """Takes the named mutex. Returns a handle (keep it alive for the life of the process), or None when another
    process already holds it. If the mutex cannot be made for another reason, carries on (returns 1)."""
    k = _k32()
    h = k.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not h:
        return None if err == 5 else 1                  # 5 = access denied: someone else's, so it exists
    if err == 183:                                      # ERROR_ALREADY_EXISTS
        k.CloseHandle(h)
        return None
    return h


def release_single(h):
    if h and h != 1:
        _k32().CloseHandle(h)


def single_held(name: str = TRAY_MUTEX) -> bool:
    """Is some process holding the tray mutex right now? (Does not take it.)"""
    k = _k32()
    h = k.OpenMutexW(0x00100000, False, name)           # SYNCHRONIZE
    if h:
        k.CloseHandle(h)
        return True
    return ctypes.get_last_error() == 5


class Job:
    """A Windows job object that kills everything in it when its handle closes (so when the owner dies, however).
    Nested jobs are fine on Windows 10+; the server keeps its own job for its children."""

    def __init__(self):
        self.h = None
        if sys.platform != "win32":
            return
        try:
            from ctypes import wintypes
            k = self._k = _k32()

            class Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class Extended(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_ulonglong * 6),
                            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

            h = k.CreateJobObjectW(None, None)
            info = Extended()
            info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if h and k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.h = h
        except Exception:
            self.h = None

    def add(self, proc) -> bool:
        """Puts a Popen in the job. False (and carries on) if Windows refuses."""
        if not self.h:
            return False
        try:
            return bool(self._k.AssignProcessToJobObject(self.h, int(proc._handle)))
        except Exception:
            return False

    def terminate(self):
        if self.h:
            try:
                self._k.TerminateJobObject(self.h, 1)
            except Exception:
                pass

    def close(self):
        """Closing the handle kills whatever is still inside."""
        if self.h:
            try:
                self._k.CloseHandle(self.h)
            except Exception:
                pass
            self.h = None


def pid_alive(pid) -> bool:
    if not pid:
        return False
    k = _k32()
    h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5             # access denied means it exists
    try:
        from ctypes import wintypes
        code = wintypes.DWORD()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
    finally:
        k.CloseHandle(h)


def kill_tree(pid) -> bool:
    """taskkill /T /F. Never raises (11-18): False when taskkill hung or could not run, or failed and the pid lives on."""
    try:
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], creationflags=NO_WINDOW, capture_output=True,
                           timeout=30)
        return r.returncode == 0 or not pid_alive(pid)   # "not found" means it is already gone
    except (subprocess.TimeoutExpired, OSError, Exception):  # noqa: BLE001 - a stop must never die here
        return False


def resume_process(proc) -> bool:
    """11-18: resumes a Popen started with CREATE_SUSPENDED. Popen closes the primary thread's handle, so this uses
    ntdll's NtResumeProcess on the process handle (present in every Windows since XP). False if it could not."""
    if sys.platform != "win32":
        return False
    try:
        nt = ctypes.WinDLL("ntdll")
        nt.NtResumeProcess.restype, nt.NtResumeProcess.argtypes = ctypes.c_long, [ctypes.c_void_p]
        return nt.NtResumeProcess(ctypes.c_void_p(int(proc._handle))) == 0
    except Exception:                                   # noqa: BLE001
        return False


def _ps(script: str, env: dict | None = None, timeout: int = 30, strict: bool = False) -> str:
    """strict: a non-zero exit code raises (callers that must tell "failed" from "nothing there")."""
    e = dict(os.environ, **(env or {}))
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script],
                       capture_output=True, creationflags=NO_WINDOW, timeout=timeout, env=e)
    if strict and r.returncode:
        raise RuntimeError(f"powershell exited {r.returncode}")
    return r.stdout.decode("utf-8", "replace")


# ------------------------------------------------------------------ the server

def port_open(port: int = PORT) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _sec():
    """fixer_secure, from beside this file (in the frozen recovery code too)."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import fixer_secure
    return fixer_secure


def local_headers() -> dict:
    """12-24: what the server's this-PC-only pages ask for. {} when the key can't be read: it then shows as not answering."""
    if TALKS:                                            # a server whose key only its own version of the code can read (fixer_update._talk_as)
        try:
            r = subprocess.run([sys.executable, "-I", "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import fixer_secure; "
                                "print(json.dumps(fixer_secure.local_headers(sys.argv[2])))", TALKS, str(ROOT)], capture_output=True, timeout=20,
                               creationflags=NO_WINDOW)
            return json.loads(r.stdout.decode().strip().splitlines()[-1])
        except Exception:                                # noqa: BLE001
            return {}
    return _sec().local_headers(ROOT)


def state(port: int = PORT) -> dict | None:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/local/state", headers=local_headers())
        with urllib.request.urlopen(req, timeout=2) as r:
            return json.loads(r.read())
    except Exception:
        return None


def ask_quit(port: int = PORT) -> str:
    """Asks the server to shut itself down. 'ok' (it said so), 'old' (no /local/quit: an older server) or 'down'."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/local/quit", data=b"", method="POST",
                                     headers={"X-Fixer-Local": "1", **local_headers()})   # 11-18: refused without
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()
        return "ok"
    except urllib.error.HTTPError:
        return "old"
    except Exception:
        return "down"


def port_pids(port: int = PORT) -> list[int]:
    try:
        out = _ps(f"(Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue)"
                  ".OwningProcess", timeout=20)
    except Exception:
        return []
    return [int(x) for x in out.split() if x.isdigit()]


def process_rows(root=ROOT) -> list[dict]:
    """One Get-CimInstance call, filtered inside PowerShell: processes that mention root or a tray/pair/fixerctl
    script. Returns [{pid, ppid, name, exe, cmd}]. None if the call fails (so "could not look" is not "nothing there")."""
    script = (
        "$ErrorActionPreference='Stop';$r=$env:FX_ROOT;"
        "$rows=@(Get-CimInstance Win32_Process | Where-Object {"
        "($_.ExecutablePath -and $_.ExecutablePath.IndexOf($r,[StringComparison]::OrdinalIgnoreCase) -ge 0) -or "
        "($_.CommandLine -and ($_.CommandLine.IndexOf($r,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or "
        "$_.CommandLine -match 'tray\\.py|fixerctl\\.py|pair\\.py')) -or "
        "(-not $_.ExecutablePath -and -not $_.CommandLine -and $_.Name -match '^pythonw?\\.exe$')} | "
        "Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine);"
        "ConvertTo-Json -InputObject $rows -Compress")
    try:
        # a successful listing always prints JSON ("[]" when empty): blank output or a non-zero exit is a failed call
        out = _ps(script, {"FX_ROOT": str(root)}, timeout=40, strict=True)
        if not out.strip():
            return None
        data = json.loads(out)
    except Exception:
        return None
    if isinstance(data, dict):
        data = [data]
    rows = [{"pid": d.get("ProcessId"), "ppid": d.get("ParentProcessId"), "name": d.get("Name") or "",
             "exe": d.get("ExecutablePath") or "", "cmd": d.get("CommandLine") or ""} for d in data]
    # 12-25: Windows names no path and no command line for a server that closed itself (process_lock). The launcher that started it
    # lives as long as it does and has both, so it is told by that.
    launchers = {d["pid"]: d for d in rows if "fixer_desktop.py" in _n(d["cmd"]) and is_leftover(d["pid"], d["exe"], d["cmd"], d["ppid"], root)}
    for d in rows:
        if not d["exe"] and not d["cmd"] and d["ppid"] in launchers:
            d.update(exe=launchers[d["ppid"]]["exe"], cmd=launchers[d["ppid"]]["cmd"])
    return rows


def find_leftovers(root=ROOT, protect=(), rows=None) -> list[dict]:
    rows = process_rows(root) if rows is None else rows
    return [d for d in rows or [] if is_leftover(d["pid"], d["exe"], d["cmd"], d["ppid"], root, protect)]


def find_trays(protect=(), rows=None) -> list[dict]:
    rows = process_rows(ROOT) if rows is None else rows
    return [d for d in rows or [] if d["pid"] not in protect and is_tray(d["exe"], d["cmd"])]


def install_owned(pid, root=ROOT, protect=()) -> bool | None:
    """Is this pid one of the install's own processes (is_leftover rule)? Used before killing a port owner.
    None when the process list could not be read: unknown, which is not the same as "not ours"."""
    rows = process_rows(root)
    if rows is None:
        return None
    for d in rows:
        if d["pid"] == pid:
            return is_leftover(d["pid"], d["exe"], d["cmd"], d["ppid"], root, protect)
    return False


# ------------------------------------------------------------------ stop everything

def _gone(port, proc, spid) -> bool:
    return (not port_open(port)) and (proc is None or proc.poll() is not None) and not (spid and pid_alive(spid))


def _wait(port, proc, spid, secs) -> bool:
    end = _mono() + secs
    while True:
        if _gone(port, proc, spid):
            return True
        if _mono() >= end:
            return False
        _sleep(0.5)


def stop_everything(root=ROOT, port=PORT, proc=None, job=None, protect=(), wait=20.0, say=lambda s: None) -> dict:
    """The one stop routine (tray Turn off, tray Quit, fixerctl stop).
    1. ask the server to quit itself (/local/quit) and wait up to `wait` s for the port and the tray's own child to go;
    2. if that failed (or the server is an older one with no /local/quit): terminate the tray's job, taskkill the
       child, else the pid /local/state reports, else whatever owns the port;
    3. sweep leftovers that belong to this install (is_leftover) and kill them;
    4. confirm. Returns what it found. report["ok"] is True when the port is closed and nothing is left.
    11-18: never raises on a kill: a pid that could not be killed is listed in report["unkilled"]."""
    protect = set(protect)
    rep = {"polite": False, "old_server": False, "forced": False, "killed": [], "swept": [], "port_closed": False,
           "remaining": [], "ok": False, "foreign": [], "unkilled": [], "unlisted": False}

    def kill(pid, into):
        """11-18: kill_tree, noting the pid in rep["unkilled"] when it could not be killed (ok is then False)."""
        if not kill_tree(pid):
            rep["unkilled"].append(pid)
            say(f"could not kill pid {pid}")
        rep[into].append(pid)

    st = state(port)
    spid = (st or {}).get("pid")
    # 11-20: the server on this port may be ANOTHER install's (the live one, while a test install in another folder
    # is stopped or uninstalled). Asking it to quit stopped the owner's live server once; only this install's own.
    owned = install_owned(spid, root, protect) if spid and pid_alive(spid) and spid not in protect else True
    if owned is None:
        # the process list could not be read (a PC that is thrashing): whose server this is, is not known. Touch
        # nothing and do not report a stop that did not happen.
        say(f"could not list the running programs, so cannot tell whether the server on port {port} (pid {spid}) is "
            "this install's; not touching it")
        rep["remaining"] = [spid]
        rep["port_closed"] = not port_open(port)
        return rep                                         # ok stays False
    if not owned:
        say(f"the server on port {port} belongs to another install (pid {spid}); not touching it")
        rep["foreign"].append(spid)
        st = spid = None
        for d in find_leftovers(root, protect):
            kill(d["pid"], "swept")
        rows = process_rows(root)
        rep["unlisted"] = rows is None
        rep["remaining"] = [d["pid"] for d in find_leftovers(root, protect, rows)] if rows is not None else []
        rep["port_closed"] = True                          # nothing of THIS install holds it
        rep["ok"] = not rep["remaining"] and not rep["unlisted"]
        return rep
    alive = port_open(port) or (proc is not None and proc.poll() is None) or bool(spid and pid_alive(spid))
    clean = not alive
    if alive:
        answer = ask_quit(port)
        if answer == "ok":
            say("asked the server to quit")
            clean = _wait(port, proc, spid, wait)
            rep["polite"] = clean
        else:
            rep["old_server"] = answer == "old"
            say("older server, no quit request" if answer == "old" else "server not answering")
            clean = _gone(port, proc, spid)
    if not clean:
        rep["forced"] = True
        say("forcing it to stop")
        if job is not None:
            job.terminate()
        if proc is not None and proc.poll() is None:
            kill(proc.pid, "killed")
        if spid and pid_alive(spid) and spid not in protect:
            kill(spid, "killed")
        elif not spid and port_open(port):
            for pid in port_pids(port):
                if pid in protect:
                    continue
                owner = install_owned(pid, root, protect)
                if owner:
                    kill(pid, "killed")
                else:
                    rep["foreign"].append(pid)
                    say(f"port {port} is held by another program (pid {pid}); not touching it" if owner is not None
                        else f"could not list the running programs to tell who holds port {port} (pid {pid}); "
                             "not touching it")
        _wait(port, proc, spid, 5)
    left = find_leftovers(root, protect)
    for d in left:
        kill(d["pid"], "swept")
    if left:
        say("swept leftovers: " + ", ".join(f'{d["name"]} {d["pid"]}' for d in left))
        _sleep(1)
    rows = process_rows(root)
    rep["unlisted"] = rows is None                         # the final listing could not be read: not a confirmed stop
    if rows is None:
        say("could not list the running programs to confirm nothing is left")
    rep["remaining"] = [d["pid"] for d in find_leftovers(root, protect, rows)] if rows is not None else []
    rep["port_closed"] = not port_open(port)
    # 11-18: a pid we could not kill that is still alive is not a stop (one that died anyway does not count)
    still = [p for p in rep["unkilled"] if pid_alive(p)]
    rep["ok"] = rep["port_closed"] and not rep["remaining"] and not still and not rep["unlisted"]
    return rep


# ------------------------------------------------------------------ starting a tray detached

def launch_detached(exe, args, cwd, say=lambda s: None) -> tuple[str, int | None]:
    """Starts a process that does NOT die when the caller's job object closes. Returns (method, pid).
    1. Win32_Process.Create through CIM: the new process is a child of the WMI host, outside the caller's job.
    2. Popen with CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB (refused when the caller's
       job forbids breakaway); last resort the same without breakaway."""
    cmd = subprocess.list2cmdline([str(exe)] + [str(a) for a in args])
    try:
        out = _ps("$ErrorActionPreference='Stop';$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
                  "-Arguments @{CommandLine=$env:FX_CMD;CurrentDirectory=$env:FX_CWD};"
                  "\"$($r.ReturnValue) $($r.ProcessId)\"", {"FX_CMD": cmd, "FX_CWD": str(cwd)}, timeout=40).split()
        if len(out) == 2 and out[0] == "0" and out[1].isdigit() and int(out[1]) > 0:
            return "cim", int(out[1])
        say(f"CIM create gave {out}")
    except Exception as ex:
        say(f"CIM create failed: {type(ex).__name__}")
    base = NO_WINDOW | 0x00000200                        # CREATE_NEW_PROCESS_GROUP; DETACHED_PROCESS opened a visible console
    for flags, label in ((base | 0x01000000, "popen-breakaway"), (base, "popen")):
        try:
            p = subprocess.Popen([str(exe)] + [str(a) for a in args], cwd=str(cwd), creationflags=flags,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 close_fds=True)
            return label, p.pid
        except OSError as ex:
            say(f"{label} refused: {ex}")
    return "none", None


# ------------------------------------------------------------------ commands

def _me() -> set:
    return {os.getpid(), os.getppid()}


_HOLDING = False                                        # this process holds the update lock (a deploy restarting)


def _fu():
    """12-23: fixer_update for THIS install: the generations, the one lock, what Fixer changed itself."""
    import fixer_update as fu
    if Path(fu.ROOT) != Path(ROOT) or fu.PORT != PORT:
        fu.configure(home=ROOT, port=PORT, mutex=TRAY_MUTEX)
    return fu


def _updating() -> str | None:
    """Who holds the update lock (Fixer installing its own update, or a deploy), or None. Stopping or starting in the
    middle of that would leave a mix of old and new files running."""
    if _HOLDING:
        return None
    try:
        fu = _fu()
        if not fu.SELF.is_dir():
            return None
        lock = fu.Lock("fixerctl")
        if lock.take():
            lock.release()
            return None
        return fu.holder()
    except Exception:                                   # noqa: BLE001 - never in the way of a stop
        return None


def _refuse_while_updating() -> bool:
    who = _updating()
    if who:
        print(f"{who} is running; wait for it to finish (a few minutes) and try again")
    return bool(who)


def cmd_status(args) -> int:
    rows = process_rows(ROOT)
    if rows is None:
        print("could not list the running programs (the PC may be busy); the lists below may be incomplete")
        rows = []
    me = _me()
    trays = find_trays(me, rows)
    print(f"install: {ROOT}   port: {PORT}")
    print("trays: " + (", ".join(str(t["pid"]) for t in trays) if trays else "none")
          + ("   (mutex held)" if single_held() else "   (mutex free)"))
    st = state(PORT)
    print(f"port {PORT}: " + ("answering" if port_open(PORT) else "closed"))
    if st is not None:
        print(f"server pid: {st.get('pid', 'not reported (older server)')}")
        print("state: " + json.dumps(st, sort_keys=True))
    else:
        print("server: no answer on /local/state")
    left = find_leftovers(ROOT, me, rows)
    print("install processes (server, chat model, ComfyUI): " + ("none" if not left else ""))
    for d in left:
        print(f"  pid {d['pid']}  {d['name']}  {d['cmd'][:110]}")
    try:                                                # 12-23: what Fixer changed itself since the last deploy
        fu = _fu()
        if fu.SELF.is_dir():
            mine = [c["rel"] for c in fu.pending()]
            print(f"generation: {fu.current()}   " + ("Fixer's own changes not yet in the repo: " + ", ".join(mine) if mine
                                                    else "nothing changed by Fixer itself since the last deploy"))
            added = fu.bundle_packages(fu.installed_bundles())
            if added:                                   # they live only in this install: a rebuilt venv would lack them
                print("packages Fixer added to itself (not in requirements-lock.txt): " + ", ".join(added))
            if fu.running_services():
                print("services it runs: " + ", ".join(f"{x.get('name')} ({x.get('script')}, port {x.get('port')})" for x in fu.running_services()))
    except Exception:                                   # noqa: BLE001
        pass
    return 0


def cmd_stop(args) -> int:
    if _refuse_while_updating():
        return 3
    rep = stop_everything(ROOT, PORT, protect=_me(), say=print)
    # 11-22: one listing, and a failed one (None) is "could not confirm", never "no trays". It is listed again only
    # after trays were ended (the first listing is stale then), and that one can fail the same way.
    rows = process_rows(ROOT)
    unlisted = rows is None
    trays = find_trays(_me(), rows or [])
    for t in trays:
        kill_tree(t["pid"])
    if trays:
        print("ended trays: " + ", ".join(str(t["pid"]) for t in trays))
        _sleep(1)
        rep2 = find_leftovers(ROOT, _me())              # a tray's end closes its job: catch anything still there
        for d in rep2:
            kill_tree(d["pid"])
        rows = process_rows(ROOT)
        unlisted = rows is None
    left_trays = find_trays(_me(), rows or [])
    print(f"server: {'stopped by asking it' if rep['polite'] else 'stopped by force' if rep['forced'] else 'was not running'}")
    print(f"port {PORT}: {'closed' if rep['port_closed'] else 'STILL OPEN'}")
    if rep["swept"]:
        print("swept leftovers: " + ", ".join(map(str, rep["swept"])))
    if rep["remaining"] or left_trays:
        print("STILL RUNNING: " + ", ".join(map(str, rep["remaining"] + [t["pid"] for t in left_trays])))
    if rep.get("unlisted") or unlisted:
        print("could not list the running programs, so a leftover cannot be ruled out")
    ok = rep["ok"] and not left_trays and not unlisted
    if ok:                                              # nothing runs now: what jobs had while they ran goes
        try:
            if not _sec().wipe_work(ROOT):
                print("some temporary files could not be deleted; the next start tries again")
        except Exception as ex:                         # noqa: BLE001
            print(f"temporary files not deleted: {type(ex).__name__}")
    print("everything is stopped" if ok else "NOT everything stopped")
    return 0 if ok else 1


def cmd_start(args) -> int:
    if _refuse_while_updating():
        return 3
    if not _HOLDING:                                    # 12-23: an update of Fixer's own that was cut short is undone first
        try:
            fu = _fu()
            lock = fu.Lock("starting Fixer")
            if fu.SELF.is_dir() and lock.take():
                try:
                    if fu.recover():
                        print("an update Fixer was installing had been cut short; the previous files were put back")
                finally:
                    lock.release()
        except Exception as ex:                         # noqa: BLE001
            print(f"(could not check for an unfinished update: {type(ex).__name__})")
    if single_held() or find_trays(_me()):
        print("a tray is already running; not starting another")
        return 0
    tray = ROOT / "tray.py"
    if not tray.is_file():
        print(f"no tray.py in {ROOT}")
        return 1
    exe = ROOT / "venv" / "Scripts" / "pythonw.exe"
    if not exe.is_file():
        exe = ROOT / "venv" / "Scripts" / "python.exe"
    if not exe.is_file():
        print(f"no venv python in {ROOT}")
        return 1
    method, pid = launch_detached(exe, [tray], ROOT, say=print)
    if pid is None:
        print("could not start the tray")
        return 1
    end = _mono() + 25
    while _mono() < end:
        if single_held():
            print(f"tray started (pid {pid}, via {method})")
            return 0
        _sleep(0.5)
    print(f"tray process {pid} started ({method}) but did not take its mutex within 25 s")
    return 1


def cmd_restart(args) -> int:
    rc = cmd_stop(args)
    if rc:
        return rc
    return cmd_start(args)


def _differs(a: Path, b: Path) -> bool:
    return not b.is_file() or a.read_bytes() != b.read_bytes()


def _put(src: Path, dst: Path):
    """Copies via a temp file beside dst, then swaps it in, so a file is never left half written."""
    tmp = dst.with_name(dst.name + ".new")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def _autostarts() -> bool:
    """Does the tray start the server by itself? (tray.json, the same default as the tray: yes)"""
    try:
        return bool(json.loads((ROOT / "tray.json").read_text(encoding="utf-8")).get("on_at_login", True))
    except Exception:
        return True


def _eol_like(data: bytes, like: bytes | None) -> bytes:
    lf = data.replace(b"\r\n", b"\n")
    return lf.replace(b"\n", b"\r\n") if like is not None and b"\r\n" in like else lf


def _take_in(fu, args) -> int:
    """12-23: what Fixer changed in the install itself, and no deploy folder has been seen to hold yet, is brought into
    THIS folder first, file by file with a three-way merge, so a deploy never silently undoes it (and Fixer never has
    to write outside its own folder). It is forgotten only once a folder already has it, or with --drop-fixer-changes.
    0 = go on. The files it changes here are left uncommitted, for whoever deploys to look at and commit."""
    took, stuck, new_files = [], [], []
    for ch in fu.pending():
        name = ch["rel"].rsplit("/", 1)[-1]
        here = HERE / name
        cur = here.read_bytes() if here.is_file() else None
        if "--drop-fixer-changes" in args:
            print(f"dropping Fixer's own change to {name}")
            fu.forget_own(ch["rel"])
            continue
        if ch.get("gone"):                              # Fixer deleted (or renamed) it
            if cur is None:
                fu.forget_own(ch["rel"])
            elif fu._lf(cur) == fu._lf(ch["base"]):
                here.unlink()
                took.append(name + " (deleted: take it out of DEPLOY_FILES and install.ps1 too)")
            else:
                stuck.append(name + " (deleted there, changed here)")
            continue
        merged = fu._merge3(cur or b"", ch["base"], ch["new"])
        if merged is None:
            stuck.append(name)
        elif fu._lf(merged) == fu._lf(cur or b""):
            fu.forget_own(ch["rel"])                    # this folder has it already: nothing left to carry
        else:
            here.write_bytes(_eol_like(merged, cur))
            took.append(name)
            if cur is None:
                new_files.append(name)
    if took:
        print("brought in from the install (Fixer's own changes, now uncommitted here: look at them, then commit): "
              + ", ".join(took))
    added = fu.bundle_packages(fu.installed_bundles())
    if added:
        print("Fixer's code may import packages it added to itself, which exist only in this install: " + ", ".join(added)
              + ". Add them to requirements-lock.txt if a fresh install is to run this code.")
    if new_files:
        print("new files Fixer made: " + ", ".join(new_files) + " (add them to DEPLOY_FILES and install.ps1 if they are to stay)")
    if stuck:
        print("Fixer changed these in the install and they changed here too, in the same places: " + ", ".join(stuck)
              + ".\nNothing was deployed. Its versions are the install's own files; merge them in by hand, or deploy with "
              "--drop-fixer-changes to throw Fixer's versions away.")
        return 4
    return 0


def _point_startup() -> None:
    """The Startup shortcut, if there is one, starts Fixer through self/start.pyw (the recovery code first, then the
    tray). Only ever for the real install."""
    lnk = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Fixer Desktop.lnk"
    stub = ROOT / "self" / "start.pyw"
    if str(ROOT).lower() != r"d:\fixerdesktop" or not lnk.is_file() or not stub.is_file():
        return
    _ps("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:FX_LNK);$s.TargetPath=$env:FX_PY;"
        "$s.Arguments='\"'+$env:FX_STUB+'\"';$s.WorkingDirectory=$env:FX_ROOT;$s.Save()",
        {"FX_LNK": str(lnk), "FX_PY": str(ROOT / "venv" / "Scripts" / "pythonw.exe"), "FX_STUB": str(stub), "FX_ROOT": str(ROOT)})


def _after_deploy(fu, args, seen: bool) -> None:
    """12-23: the install as it is now becomes an owner generation (what a failed self-update falls back on, once a real
    chat message has been answered by it: tested in the background), the checks and the readable source go with it."""
    gen = fu.adopt_owner(suites_from=HERE, repo=HERE.parent, proven=False)
    k = fu.kernel_dir()
    if k is None or "--kernel" in args or "--drop-fixer-changes" in args:        # (those may be in the recovery code too)
        name, changed = fu.refresh_kernel(suites_from=HERE)
        print(f"recovery code frozen as {name}: " + (", ".join(changed) if changed else "nothing changed"))
        _point_startup()
    else:
        stale = [n for n in fu.KERNEL_FILES if (ROOT / n).is_file() and (not (k / n).is_file() or (k / n).read_bytes() != (ROOT / n).read_bytes())]
        stale += [n for n in sorted(fu.PINNED) if (HERE / n).is_file() and (not (k / "pins" / n).is_file()
                                                                           or (k / "pins" / n).read_bytes() != (HERE / n).read_bytes())]
        if stale:
            print("the frozen recovery code and pinned checks were NOT refreshed, and these differ from them: " + ", ".join(stale)
                  + ". When that is meant: deploy --kernel")
    if seen:
        try:
            fu.spawn_kernel(["prove", gen])
            print(f"saved as generation {gen}; a real chat message is testing it in the background")
            k = fu.kernel_dir()
            print("when it has answered, this deploy is kept as the way back (Put Fixer Back.cmd)" if k and (k / "fixer_anchor.py").is_file() else
                  "no way back is kept yet: the recovery code here is from before that (deploy --kernel)")
        except Exception as ex:                         # noqa: BLE001
            print(f"saved as generation {gen}, not yet proven ({ex})")
    else:
        print(f"saved as generation {gen} (the server is off, so it was not tested; the way back that was kept stays as it is)")


def _by_hand() -> None:
    """12-27: with the VPN on, the checks of a deploy run by the owner's hand still run: behind the wall, their Python kept off the
    internet (fixer_wall.BY_HAND). The server never sets this."""
    with contextlib.suppress(Exception):
        import fixer_wall
        fixer_wall.BY_HAND[:] = [True]


def cmd_deploy(args) -> int:
    global _HOLDING
    if HERE.resolve() == ROOT.resolve():
        print("this fixerctl.py already runs from the install; run it from the repo's desktop folder to deploy")
        return 1
    try:
        fu = _fu()
    except Exception as ex:                             # noqa: BLE001 - an install without the update code still deploys
        fu = None
        print(f"(deploying without the self-update steps: {type(ex).__name__}: {ex})")
    lock = fu.Lock("a deploy") if fu else None
    if lock and not lock.take(wait=120):
        print(f"{fu.holder()} is running; try again in a few minutes")
        return 3
    _HOLDING = True
    try:
        if fu:
            _by_hand()
            if fu.journal().get("state") in fu.IN_FLIGHT:
                fu._resume()                            # puts the files back and starts Fixer again as it was
                print("an update Fixer was installing had been cut short; the previous files were put back first")
            if "--drop-fixer-changes" in args and fu.sealed_as():
                print("Nothing was deployed: Fixer itself changed how records are sealed, and without that change they would not open. "
                      "Undo it first (the tray's Undo, or fixerctl.py undo), then deploy.")
                return 4
            rc = _take_in(fu, args)
            if rc:
                return rc
        rc = _deploy_files(args)
        if rc == 0 and fu:
            try:
                _after_deploy(fu, args, state(PORT) is not None)
            except Exception as ex:                     # noqa: BLE001 - the deploy itself is done
                print(f"(deployed, but it could not be saved as a known-good generation: {type(ex).__name__}: {ex})")
        return rc
    finally:
        _HOLDING = False
        if lock:
            lock.release()


def cmd_adopt(args) -> int:
    fu = _fu()
    lock = fu.Lock("fixerctl adopt")
    if not lock.take(wait=30):
        print(f"{fu.holder()} is running; try again in a few minutes")
        return 3
    try:
        rc = _take_in(fu, args)
        if not rc and not fu.pending():
            print("Fixer has changed nothing itself since the last deploy")
        return rc
    finally:
        lock.release()


def cmd_own(args) -> int:
    print(json.dumps(_fu().status(), indent=1))
    return 0


def cmd_history(args) -> int:
    return _fu().cmd_history(args)


def cmd_undo(args) -> int:
    """Through the frozen recovery code, waited for: stops Fixer, puts the generation before back, proves it."""
    fu = _fu()
    k = fu.kernel_dir()
    if k is None:
        print("there is no frozen recovery code in this install yet (deploy --kernel)")
        return 1
    r = subprocess.run([fu._python(), *fu.fresh_python(), str(k / "fixer_update.py"), "--home", str(ROOT), "--port", str(PORT),
                        "--mutex", TRAY_MUTEX, "back", *args], creationflags=NO_WINDOW)
    return r.returncode


def cmd_handover(args) -> int:
    """The sealed hand-overs (self/handover/<stamp>.sealed). Shown on screen; only --to writes readable files."""
    import base64
    import io
    import zipfile
    import fixer_secure as sec
    args, to = list(args), None
    if "--to" in args:
        i = args.index("--to")
        if i + 1 >= len(args):
            print("--to needs a folder")
            return 2
        to = Path(args[i + 1])
        del args[i:i + 2]
    want, found = " ".join(args).strip(), False
    for p in sorted((ROOT / "self" / "handover").glob("*.sealed")):
        if want and p.stem != want:
            continue
        found = True
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(sec.read_text(p) or ""))) as z:
            if not want:
                print(f"{p.stem}   " + ", ".join(n for n in z.namelist() if n != "CHANGES.txt"))
            elif to:
                z.extractall(to)
                print(f"written, readable by anything on this PC: {to}")
            else:
                sys.stdout.buffer.write(z.read("CHANGES.txt") + b"\n")
    if not found:
        print("no such hand-over" if want else "no hand-overs")
    return 0 if found or not want else 1


def cmd_self(args) -> int:
    fu = _fu()
    if args and args[0] in ("on", "off"):
        fu._save(fu.SELF / "settings.json", {"install": args[0] == "on"})
    s = fu._load(fu.SELF / "settings.json", {}) or {}
    print("Fixer may install its own changes: " + ("yes" if s.get("install") is True else "no (it only hands them over)"))
    return 0


def _keep_wording() -> str:
    """Once, before the code that holds them is replaced: the owner's own texts, from the installed files into the sealed
    wording.json. Never touches one that is there. "" = done or nothing to do; else why nothing may be deployed."""
    p = ROOT / "wording.json"
    if p.is_file():
        return ""
    found, moved, trees = {}, [], {}
    for file, name, key, part in WORDING:
        try:
            if file not in trees:
                trees[file] = ast.parse((ROOT / file).read_bytes()).body if (ROOT / file).is_file() else []
        except SyntaxError as ex:
            return f"{file} in the install can't be read ({ex.msg})"
        node = next((n for n in trees[file] if isinstance(n, ast.Assign) and [getattr(t, "id", "") for t in n.targets] == [name]), None)
        if node is None:
            continue
        try:
            text = ast.literal_eval(node.value)
        except ValueError:                               # no plain text: this install reads wording.json already
            moved.append(name)
            continue
        try:
            found[key] = text if part is None else re.search(part, text, re.S)[1] if isinstance(part, str) else text[part[0]]
        except (TypeError, KeyError):
            return f"{name} in the install is not as expected"
    if not found:
        return ""
    if moved:
        return "only a part of it still stands in the installed code (not " + ", ".join(moved) + ")"
    sec = _sec()
    try:
        sec.save_settings(p, json.dumps(found, ensure_ascii=False, indent=1), ROOT)
        same = sec.load_settings(p) == json.loads(json.dumps(found))
    except Exception as ex:                              # noqa: BLE001
        same, ex_name = False, type(ex).__name__
    else:
        ex_name = "it did not read back"
    if not same:
        p.unlink(missing_ok=True)
        return f"wording.json could not be written ({ex_name})"
    print(f"the owner's own wording is now in wording.json ({len(found)} texts)")
    try:
        cfg = sec.load_settings(ROOT / "phone_config.json")
    except Exception:                                    # noqa: BLE001
        cfg = {}
    if gone := [k for k in ("base_instructions", "photo_tools", "picture_pattern") if not cfg.get(k)]:
        print("phone_config.json has no " + ", ".join(gone) + ": a new app build uses its neutral text for that")
    return ""


def _deploy_files(args) -> int:
    st = state(PORT)
    if st and (st.get("busy") or st.get("waiting", 0) > 0) and "--force" not in args:
        print(f"refusing: a job is running or waiting (busy={st.get('busy')}, waiting={st.get('waiting')}). "
              "Wait for it, or use --force.")
        return 2
    py = ROOT / "venv" / "Scripts" / "python.exe"
    if not py.is_file():
        print(f"no venv python in {ROOT}")
        return 1
    todo = [n for n in DEPLOY_FILES if (HERE / n).is_file() and _differs(HERE / n, ROOT / n)]
    for n in todo:                                       # check the new files BEFORE they replace working ones
        if not n.endswith(".py"):
            continue                                     # uninstall.ps1: PowerShell, not Python
        r = subprocess.run([str(py), "-c", "import sys;compile(open(sys.argv[1],'rb').read(),sys.argv[1],'exec')", str(HERE / n)], capture_output=True, text=True, timeout=60,
                           creationflags=NO_WINDOW)
        if r.returncode:
            print(f"{n} does not compile; nothing was copied:\n{r.stderr.strip()[-400:]}")
            return 1
    if why := _keep_wording():
        print(f"the owner's own wording could not be kept, so nothing was copied: {why}")
        return 1
    backed = []

    def put_back() -> bool:
        ok = True
        for n in backed:                                 # every file that was backed up, even if one restore fails
            try:
                _put(ROOT / (n + ".bak"), ROOT / n)
                print(f"restored {n}")
            except Exception as ex:
                ok = False
                print(f"could not restore {n}: {ex}")
        if not _sec().knows_style(ROOT, _sec().STYLE):                 # that version reads plain settings and folders in their old places
            try:
                cmd_stop([])
                _sec().open_up(ROOT)
            except Exception as ex:
                ok = False
                print(f"could not lay the settings and folders open again: {ex}")
        return ok

    try:
        for n in todo:
            if (ROOT / n).is_file():                     # keep the working file as n.bak until the server is seen back
                shutil.copyfile(ROOT / n, ROOT / (n + ".bak"))
                backed.append(n)
            _put(HERE / n, ROOT / n)
            print(f"copied {n}")
    except Exception as ex:                              # a copy failed part way: do not leave a mix of old and new
        print(f"copying failed ({ex}); putting the previous files back")
        put_back()
        return 1
    if not todo:
        print("install already matches this folder")
    rc = cmd_restart(args)
    if not todo:
        return rc
    if rc:
        print(f"the restart failed (code {rc}) after the new files were copied; putting the previous ones back")
    elif not _autostarts():
        return 0                                         # no server to wait for: the .bak files stay
    else:
        end = _mono() + 90
        while _mono() < end:
            if state(PORT) is not None:                  # the new server answers: its plain copies of the old code go
                for n in backed:
                    try:
                        (ROOT / (n + ".bak")).unlink()
                    except OSError:
                        print(f"could not delete {n}.bak")
                return 0
            _sleep(1)
        if not st:
            return 0                                     # it was off before: nothing says the new files are at fault
        print("the server did not come back within 90 s with the new files; putting the previous ones back")
    if not put_back():
        print("some previous files could not be put back; check the .bak files in the install folder")
        return 1
    rc = cmd_restart(args)
    print("the previous files are back; `fixerctl.py log` says why the new ones failed"
          if not rc else "the previous files are back but the restart failed too")
    return 1


def cmd_log(args) -> int:
    """The end of server.log, opened: `log [lines]`. Mind where the output goes: a coding session keeps what it prints."""
    n = int(args[0]) if args and args[0].isdigit() else 60
    print("\n".join(_sec().read_log(ROOT / "server.log").splitlines()[-n:]))
    return 0


def _exported(p: Path) -> Path:
    """What the last readable copy of a settings file held: sealed beside it, one of its .bak files."""
    return p.with_name(p.name + ".bak-exported")


def cmd_settings(args) -> int:
    """The sealed settings files. `settings` lists them; `settings NAME --export FILE` writes a readable copy for editing;
    `settings NAME --import FILE` takes it back (sealed) and deletes nothing: what Fixer changed since the export stays, unless
    that copy changes the same setting. Putting a plain file in place by hand works
    too: it is read at once and sealed at the next start."""
    sec = _sec()
    if not args:
        for n in sec.SETTINGS:
            p = ROOT / n
            print(f"{n:24} {'-' if not p.is_file() else 'sealed' if sec.is_sealed(p) else 'readable'}")
        return 0
    if len(args) != 3 or args[0] not in sec.SETTINGS or args[1] not in ("--export", "--import"):
        print(cmd_settings.__doc__)
        return 2
    p, other = ROOT / args[0], Path(args[2])
    if args[1] == "--export":
        text = sec.read_text(p)
        if text is None:
            print(f"there is no {args[0]}")
            return 1
        other.write_text(text, encoding="utf-8")
        with contextlib.suppress(Exception):             # what the copy began from, sealed, for the way back
            sec.save_settings(_exported(p), text, ROOT)
        print(f"written to {other}: anyone can read that copy, so delete it when you are done")
        return 0
    try:
        text = other.read_text(encoding="utf-8-sig")
        new = json.loads(text)
        if not isinstance(new, dict):
            raise ValueError("not a settings file")
    except (OSError, ValueError) as ex:
        print(f"{other} was not taken: {ex}")
        return 1
    with sec.file_lock(p):                               # the lock the server takes for its own changes (_change_local)
        now, kept = {}, []
        try:
            now, base = sec.load_json_object(p), sec.load_json_object(_exported(p))
        except sec.ConfigUnreadable:
            base = {}                                    # nothing to compare with: the copy counts, whole
        if base and base != now:
            for k in {*base, *now} - {k for k in {*base, *new} if base.get(k, ...) != new.get(k, ...)}:
                if now.get(k, ...) != base.get(k, ...):
                    kept.append(k)
            text = json.dumps({**{k: v for k, v in new.items() if k not in kept}, **{k: now[k] for k in kept if k in now}}, indent=2)
        if args[0] == "local.json" and sec.vpn_on(ROOT):     # 12-27: a copy never turns the VPN off
            d = json.loads(text)
            try:
                stays = float(d.get("vpn")) >= 1
            except (TypeError, ValueError):
                stays = False
            if not stays:
                d["vpn"] = 1
                text = json.dumps(d, indent=2)
                print("the VPN stays on: only the app's page or `fixerctl.py vpn --off` turns it off")
        for attempt in range(10):                        # Windows refuses while the server is reading it
            try:
                sec.save_settings(p, text, ROOT)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                _sleep(0.05)
        with contextlib.suppress(Exception):             # the same copy may be edited and taken in again
            if base:
                sec.save_settings(_exported(p), json.dumps(new), ROOT)
    if kept:
        print("kept as Fixer changed them since the export: " + ", ".join(sorted(kept)))
    if args[0] == "local.json":
        try:
            _fu()
            import fixer_knobs
            fixer_knobs.imported(now, json.loads(text))
        except Exception as ex:                          # noqa: BLE001 - only the history misses it
            print(f"not written in the settings' history ({type(ex).__name__})")
    print(f"{args[0]} replaced" + (" and sealed" if sec.is_sealed(p) else ""))
    return 0


def cmd_open_up(args) -> int:
    """For repairs, or before an older checkout is deployed: settings readable again, folders in their old places. Fixer must
    be stopped; its next start seals and hides everything again."""
    if state(PORT) is not None or port_open(PORT) or find_leftovers():
        print("stop Fixer first (fixerctl.py stop)")
        return 2
    _sec().open_up(ROOT)
    print("open; the next start of Fixer closes it again")
    return 0


def _family(rows: list[dict], root=ROOT) -> set[int]:
    """Every program of this install and everything those started, at any depth. (The chat model's own server is a Python
    started by the engine: nothing on its command line says Fixer, only who started it.)"""
    mine = {d["pid"] for d in find_leftovers(root, rows=rows)}
    while True:
        more = {d["pid"] for d in rows if d["ppid"] in mine} - mine
        if not more:
            return mine
        mine |= more


def _listening(pids: set[int]) -> list[int]:
    out = _ps("Get-NetTCPConnection -State Listen -ErrorAction Stop | ForEach-Object { \"$($_.OwningProcess) $($_.LocalPort)\" }",
              timeout=30, strict=True)
    pairs = [x.split() for x in out.splitlines() if x.strip()]
    return sorted({int(port) for pid, port in pairs if int(pid) in pids})


def _visible(folder: Path) -> int | None:
    """How many names an ordinary listing shows under `folder`, as `dir /s` would. None = it is not there."""
    if not folder.is_dir():
        return None
    r = subprocess.run(["cmd", "/d", "/c", "dir", "/s", "/b", "/a", str(folder)], capture_output=True, creationflags=NO_WINDOW, timeout=120)
    return len([x for x in r.stdout.splitlines() if x.strip()])


def _answers_keyless(port: int, path: str) -> bool:
    """Does the page hand anything to a program that shows no key? Only yes or no: nothing of it is printed."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=4) as r:
            return bool(r.read(1))
    except Exception:
        return False


def _change_local(how) -> None:
    """local.json changed in place, under the lock the server takes for its own changes."""
    sec, p = _sec(), ROOT / "local.json"
    with sec.file_lock(p):
        try:
            d = sec.load_settings(p)
        except FileNotFoundError:
            d = {}
        if not isinstance(d, dict):
            raise ValueError("not a settings file")
        how(d)
        sec.save_settings(p, json.dumps(d, indent=2), ROOT)


def cmd_vpn(args) -> int:
    """Fixer's VPN. `vpn` says how it stands; `vpn --off` turns it off, also while the server is stopped. The sign-in is typed
    on the phone."""
    sec = _sec()
    import fixer_tunnel
    if args not in ([], ["--off"]):
        print(cmd_vpn.__doc__)
        return 2
    if args:
        try:
            fixer_tunnel.write_switch(ROOT, False, _change_local)
        except Exception as ex:                          # noqa: BLE001
            print(f"not turned off, the VPN stays on ({type(ex).__name__})")
            return 1
        print("the VPN is off")
        return 0
    try:
        region = str(sec.load_settings(ROOT / "local.json").get("vpn_region") or "auto")
    except Exception:                                    # noqa: BLE001
        region = "auto"
    print(f"switch   {'on' if sec.vpn_on(ROOT) else 'off'}")
    print(f"sign-in  {'saved' if fixer_tunnel.Account(ROOT).signed_in() else 'none'}")
    print(f"region   {region}")
    print(f"program  {'ready' if fixer_tunnel.Program(ROOT, None).present() else 'not installed'}")
    return 0


def cmd_private(args) -> int:
    """Checks, from the outside, that an ordinary command finds nothing: hidden folders, sealed files, local ports. Prints
    verdicts only, never names or contents. Exit 0 = all closed."""
    sec, bad = _sec(), 0

    def say(ok: bool, what: str):
        nonlocal bad
        bad += not ok
        print(("ok    " if ok else "OPEN  ") + what)
    for rel in ("run", *sec.HIDDEN):
        n = _visible(ROOT / rel)
        if n is not None:
            say(n == 0, f"folder {rel}: " + ("nothing to see" if n == 0 else f"{n} names visible"))
    loose = [n for n in ("skills", "skill-store") if (ROOT / ".fixer-private" / n).exists()]     # reachable by a plain name
    say(not loose, "skills and their list: " + ("behind the hidden name" if not loose else "under a plain name"))
    n = _visible(ROOT / "tmp")
    say(not n, f"folder tmp: {n or 0} names visible")
    names = [ROOT / n for n in (*sec.SETTINGS, "keys.json", "macros.json", "civitai_token", "hf_token", "local_key", "hidden.json", "pia_account")]
    names += [p for n in sec.SETTINGS for p in ROOT.glob(n + ".bak*")]
    plain = [p.name for p in names if p.is_file() and not sec.is_sealed(p)]
    say(not plain, "settings, styles, keys and their old copies: " + ("sealed" if not plain else "readable: " + ", ".join(plain)))
    store = sec.at(ROOT, ".fixer-private")
    named = [p for p in store.iterdir() if p.suffix in (".safetensors", ".inside", ".part") and not re.fullmatch(r"[0-9a-f]{32}", p.stem)] \
        if store.is_dir() else []
    say(not named, "add-on files: " + ("random names" if not named else f"{len(named)} under their own name"))
    log = ROOT / "server.log"
    lines = [x for x in log.read_bytes().split(b"\n") if x.strip()] if log.is_file() else []
    say(all(x.startswith(sec.LOG_MARK) for x in lines), "server.log")
    try:
        ports = _listening(_family(process_rows() or []))
    except Exception as ex:
        ports = []
        say(False, f"the open ports could not be listed ({type(ex).__name__})")
    for p in ports:
        tell = [x for x in ("/local/state", "/queue", "/history", "/v1/models", "/api/logs", "/metrics", "/render") if _answers_keyless(p, x)]
        status = " (its status page, whether a model is loaded, answers without one)" if _answers_keyless(p, "/health") else ""
        say(not tell, f"port {p}: " + ("needs a key" + status if not tell else "answers without a key on " + ", ".join(tell)))
    if state(PORT) is not None and PORT not in ports:
        say(False, f"port {PORT} answers but was not among the ports found, so this check is not complete")
    print("Not covered: Fixer's program code, the names of the chat models in the basalt folder, and anything outside "
          f"{ROOT} (the source folder, Claude's session logs).")
    return 1 if bad else 0


COMMANDS = {"status": cmd_status, "stop": cmd_stop, "start": cmd_start, "restart": cmd_restart, "deploy": cmd_deploy,
            "own": cmd_own, "history": cmd_history, "undo": cmd_undo, "adopt": cmd_adopt, "self": cmd_self,
            "handover": cmd_handover, "log": cmd_log, "settings": cmd_settings, "open-up": cmd_open_up, "private": cmd_private,
            "vpn": cmd_vpn}


def in_a_job() -> bool:
    """Was this started by a program of a project (fixer_wall.py)? Those have fewer rights than anything the owner starts."""
    if os.environ.get("FIXER_JOB"):
        return True
    if sys.platform != "win32":
        return False
    a, k, P = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32"), ctypes.c_void_p
    token, size, buf = P(), ctypes.c_ulong(), ctypes.create_string_buffer(256)
    k.GetCurrentProcess.restype = P
    a.GetSidSubAuthorityCount.restype, a.GetSidSubAuthority.restype = ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(ctypes.c_ulong)
    if not a.OpenProcessToken(P(k.GetCurrentProcess()), 8, ctypes.byref(token)):
        return True
    ok = a.GetTokenInformation(token, 25, buf, 256, ctypes.byref(size))          # its integrity level
    k.CloseHandle(token)
    if not ok:
        return True
    sid = P(P.from_buffer(buf).value)
    if a.GetSidSubAuthority(sid, a.GetSidSubAuthorityCount(sid)[0] - 1)[0] >= 0x2000:
        return False
    # the checks of a change run behind the wall as well (fixer_update._run_scratch): there it works on their throwaway install, and no other
    here = Path(os.path.realpath(ROOT))
    return not any(p.name.startswith("fixer-gate-") and p.parent.name == "tmp" and p.parent.parent.name == "self" for p in here.parents)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in COMMANDS:
        print(__doc__.split("\n\n")[0])
        print("commands: " + ", ".join(COMMANDS))
        return 2
    if in_a_job():
        print("Not done: Fixer can't be changed from inside one of its own jobs.")
        return 2
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main())
