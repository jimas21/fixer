"""fixer_update: Fixer changes its own code, and always finds its way back (12-23).

The requirement: it makes its own updates and reloads, and on a failure goes back immediately, so that there is never
a lock-out.  In two sentences: it keeps the last good copy; unless the new one answers a real message the way
the phone sends it, the old one returns.

    python fixer_update.py status            which generation runs, what is on the workbench, the last outcome
    python fixer_update.py history           the generations, newest first
    python fixer_update.py log [tray] [n]    the last lines of self/update.log, or of the tray's log (both are sealed)
    python fixer_update.py check             put the workbench through the gates (prints JSON; installs nothing)
    python fixer_update.py apply <candidate> install a checked candidate, prove it, or go back (runs detached)
    python fixer_update.py back [generation] undo Fixer's last update (or go to a named generation)
    python fixer_update.py launch            what Windows starts at login: undo an update that was cut short, then the tray
    python fixer_update.py recover           only undo an update that was cut short
    --home / --port / --mutex before the command pick another install (the tests use them)

WHAT IS HERE
  generations    self/gens/<id>/: a full copy of the install's own code (see managed()) with a sha256 of each file. One
                 is saved before anything changes, so there is always a known-good set to put back.
  the workbench  self/work/: the copies the chat changes (change_code). Nothing in it runs.
  check          builds a candidate (the install with the workbench laid over it) and puts it through the gates: only
                 files of its code, made from the code that is running now, everything parses, the server boots in a scratch
                 folder (--selfcheck), the test suites pass. The suites in PINNED come from the frozen kernel; one that the
                 change changes runs both as frozen and as changed. What failed goes back to the chat, so it can fix its own
                 change. All of that runs behind the write wall (_run_scratch), with one folder of its own to write in; without the wall
                 it is not run. A change to what guards Fixer (deep_parts) passes only with the owner's yes to exactly it, and runs the
                 drills of the way back as well (DEEP_SUITES). A
                 workbench that was written after the chat read anything from
                 outside (the web, a file, a picture) is only parsed: it is run and installed once the OWNER has said
                 yes to exactly that workbench (work_approve; his plain yes in the chat, fixer_self.approved). A word here is
                 for one try: a failed check, an install that did not happen or went back uses it up (work_unapprove), and it ends with
                 the server he gave it to: one that a power cut left behind counts for nothing. The server gives it anew for the next tries at
                 the same change, which his one yes covers (fixer_self._beyond); what an outcome was the fault of is in fault_of.
  apply          a separate process, outside the tray's job object: proves the running version first (if that already
                 fails, nothing is touched), waits until nothing is being made, saves the current state, stops Fixer,
                 swaps the files, starts it and proves it: /local/state from a new process, its own /local/health, and
                 fixer_probe: a real sealed chat sent the way the phone sends it. If anything fails it puts the previous
                 generation back, with the pairing files as they were, and starts that; if that does not come up either,
                 the last one the owner deployed, and after that the kept copy of it (the anchor).
  the anchor     self/anchor (fixer_anchor.py): a copy of the owner's last deploy that proved itself, and of the one before. Nothing in a
                 chat writes there. It comes after the last deploy in the order of going back, and "Put Fixer Back.cmd" in the
                 install's folder puts it back by hand, with its own recovery code.
  sealing        a change to how records are sealed or shaped must bring seal_back.py, a program that turns the records of today back into what the
                 version before reads. It is tried on made-up records first (fixer_drill.sealing); without one that works, such
                 a change is not installed. The trial runs for a change to any file of STORES. Every going-back to before that change runs it (put, _convert_to).
  the journal    self/journal.json says how far an update got. launch (what Windows starts at login) and guard (a second
                 process watching the first) read it: an update cut short by a power cut or a killed process is undone
                 before anything else happens.

  packages       (12-23: every addition is asked for by the owner and needs his approval) Fixer may add Python
                 packages to itself, or put another version in place of one it has. ask_packages works out exactly what would come
                 (uv, against what is installed: ready-built wheels only, each with its fingerprint) and saves that list;
                 the owner approves it in the chat; approve() then fetches exactly those into a bundle folder
                 (self/site/<id>). Nothing in the venv is ever changed. A generation lists its bundles, and one file in
                 the venv (fixer_bundles.pth) names the bundles of the generation that runs: going back drops them too.
  services       the same way, a generation lists the programs that may run beside the server (a script of its own code, or a
                 program under tools/ behind the wall, on a port of this PC only), each approved by the owner. self/services.json is
                 the list of the generation that runs; the server starts those and nothing else (fixer_self.Services).

THE RULES THAT MAKE IT SAFE
  1. All of this runs from self/kernels/<hash>/, a copy made when the OWNER refreshes it (fixerctl deploy --kernel),
     or when an update that changed it stayed, and the new copy passed every drill of fixer_drill on throwaway installs,
     run and judged by the copy in charge (_promote). No recovery code ever judges itself; the one before stays behind it.
  2. Everything Fixer runs, it may rewrite (12-26). The files in PROTECTED, the suites in PINNED and the parts named in STATIC are
     deep: always one yes, to a question written here that names each part and what it guards, and never without a kept deploy
     (the anchor) to go back to. The next tries at the same change go with that yes, as far as fixer_self._beyond says. What is not seen as deep is under WHAT REMAINS.
  3. Nothing here writes outside the install folder. The repo takes Fixer's changes in when it next deploys (pending(),
     fixerctl deploy); Fixer never pushes them out.
  4. What the chat wrote never runs without the wall before it is installed: the checks, a trial of recovery code, a seal_back.py on trial.
     It can read what the owner can, but not the keys that stand for him (fixer_secure.PROOF), reach the network, and write in its own
     folder only. One such run at a time (Trials). Written after outside text, it runs on his yes, or with Ask After Web off. The recovery code and the kept deploys are
     looked at after every run as well, and put back should something have changed them (hold_fixed, put_fixed_back).

WHAT REMAINS (12-26, plainly): code that is installed into Fixer runs as Fixer, as the owner's Windows user, in the same process as what
  guards it. So the deep question names honest changes; it is no wall. A list of names can be gone around: exec, a name put together while
  running, a guard's own object handed out and changed, a library. Of the server's large functions in BIG only the constants they read are
  watched, and one step down what is handed the whole request (_handed), not all they call (that is nearly the whole file, and would make
  every change deep). In a suite nothing is looked for. A suite that says it passed can be made to say so by the code it tests (_in_bed). Programs
  of a project or the terminal have a higher rank than a trial, so one that runs meanwhile can write in its folder.
  What holds: after web reading an install and a test run ask him, once for a job, as long as Ask After Web is on; with it off, or in a job he said
  yes to, they go ahead, but for what is deep. What the chat wrote runs behind the wall until it is installed;
  the way back, whose kept copy the server's own process may not write (fixer_anchor); and his own deploy from the repository, last.

Standard library only.
"""
from __future__ import annotations

import ast
import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_HOME = r"D:\FixerDesktop"
DEFAULT_PORT, DEFAULT_MUTEX = "8765", r"Global\FixerDesktopTray"
NO_WINDOW, BELOW_NORMAL = 0x08000000, 0x00004000

SUITES = "checks"                # the test suites, beside the code in the install
# 12-26: every file may be changed. These are the deep ones: a change to one of them is always asked about, with what it guards
PROTECTED = {"fixer_update.py", "fixerctl.py", "fixer_probe.py", "fixer_self.py", "fixer_secure.py", "pair.py",
             "comfy_guard.py", "uninstall.ps1", "run_tests.py", "skill_store.py", "fixer_box.py", "fixer_work.py",
             "fixer_yes.py", "fixer_hands.py", "fixer_ask.py", "fixer_fetch.py", "fixer_place.py", "fixer_courier.py",
             "fixer_wall.py", "tray.py", "fixer_tools.py", "fixer_engines.py", "fixer_knobs.py", "fixer_term.py", "fixer_code.py", "fixer_learn.py", "fixer_links.py", "fixer_anchor.py", "fixer_drill.py",
             "brain_memory.py", "seal_back.py", "fixer_tunnel.py", "fixer_role.py"}          # 12-25: his yes, and what it lets out
KERNEL_FILES = ("fixer_update.py", "fixerctl.py", "fixer_probe.py", "fixer_secure.py", "pair.py", "fixer_anchor.py", "fixer_drill.py",
                "fixer_wall.py")
GUARDS = {"fixer_update.py": "installing changes and going back", "fixerctl.py": "starting, stopping and deploying", "fixer_probe.py": "the test message after an install",
          "fixer_self.py": "how Fixer changes its own code", "fixer_secure.py": "how files are sealed, and where Fixer may write", "pair.py": "pairing a phone",
          "tray.py": "starting the server and watching it", "comfy_guard.py": "the lock on the picture engine", "uninstall.ps1": "uninstalling", "run_tests.py": "running the tests",
          "skill_store.py": "which skills come in", "fixer_box.py": "shutting in the code of projects", "fixer_work.py": "what a long piece of work may do",
          "fixer_yes.py": "what counts as your yes", "fixer_hands.py": "when you are asked", "fixer_ask.py": "what a question says", "fixer_fetch.py": "what is fetched from the web",
          "fixer_place.py": "where fetched files go", "fixer_courier.py": "files outside Fixer", "fixer_wall.py": "the wall around programs",
          "fixer_tools.py": "which programs are installed", "fixer_knobs.py": "which settings ask", "fixer_term.py": "what the terminal may do",
          "fixer_learn.py": "which skills are kept", "fixer_engines.py": "how the chat engine is started",
          "fixer_links.py": "connections, and their keys", "fixer_code.py": "the page for coding", "fixer_anchor.py": "Put Fixer Back", "fixer_drill.py": "the trial of new recovery code",
          "brain_memory.py": "how chats and memories are kept and sealed", "seal_back.py": "turning sealed records back",
          "fixer_tunnel.py": "how Fixer goes online", "fixer_role.py": "the characters: 18 or over, and how they are kept"}
NEEDED = {"fixer_desktop.py", "tray.py", "fixer_self.py", *KERNEL_FILES}      # without one of these nothing starts, or nothing goes back
# suites that guard: the safety behaviour and the going-back itself. The frozen kernel's copies run on every change, also on one that
# changes them; what no longer holds is listed in the question
PINNED = {"explicit_safe_test.py", "guard_test.py", "session_test.py", "lookup_test.py", "tray_test.py", "uninstall_test.py",
          "update_test.py", "anchor_test.py", "recovery_test.py", "recovery_cuts_test.py", "resealed_test.py", "self_test.py", "self_yes_test.py", "self_rules_test.py", "self_more_test.py", "probe_test.py", "song_test.py", "browser_test.py",
          "skill_store_test.py", "agent_test.py", "hands_test.py", "hands_test_fakes.py", "memory_test.py", "box_test.py", "work_test.py", "work_session_test.py", "fetch_test.py", "ask_test.py", "knobs_test.py", "learn_test.py", "links_test.py", "tools_test.py", "engines_test.py", "wall_test.py", "term_test.py", "code_mode_test.py",     # 12-25: alone in testing _blocked
          "tunnel_test.py", "vpn_leak_test.py", "vpn_test_fakes.py"}
NOT_SUITES = {"client_test.py", "trace_test.py", "video_scan_e2e.py"}      # tools that need the live server
# A run of code that is not installed yet is always behind the wall. This suite can't be: it sets up the box for projects, and Windows gives a
# program behind the wall nothing in a folder that a box may use. So it is not run in a check; he is told when the change is about the box
NOT_WALLED = {"box_test.py"}
# The long drills of going back, with real power cuts: only for a change to what guards Fixer (none of it is in an ordinary file)
DEEP_SUITES = {"anchor_test.py", "recovery_test.py", "recovery_cuts_test.py", "resealed_test.py"}
MANY = DEEP_SUITES | {"update_test.py"}                  # these start whole installs, many at a time: not all of them beside each other (lanes)
# the deep parts of the other files (compared without running anything), with the names of their file that they read (_watched)
STATIC = {"brain_agent.py": ("MY_WORD", "owner_text", "_read_wording", "_blocked", "Links"),
          "fixer_desktop.py": ("handle", "_deny", "seal", "unseal", "Keys", "ReplayGuard", "confirm_pairing", "_from_this_pc", "_local_ok",
                               "_local_host_ok", "_url_host_local", "local_quit", "_safe_payload", "_words_explicit", "_explicit_rule",
                               "_song_host_public", "_SongNetGuard", "_install_song_net_guard", "_seal_configs_at_rest",
                               "_ip_not_public", "_checked_peer", "_PrivatePeer",
                               "_open_checked", "_his_links", "_HandsEnv", "_hands", "_yes_sources", "job_chat", "_chat_turn", "_chat_agent", "_chat_carry",
                               "_open_questions", "_voice_answer", "_WorkStart", "_work_on", "_hands_on", "_mode_of", "job_code",
                               "job_vpn", "_vpn_set", "_vpn_stop_programs", "job_web_lookup", "_search_at", "_search_door")}
# where a request is on its way to becoming his words: what these hand it to is deep too, one step down (_handed). The name: the call after
# which his words are taken, "" = all of it
WORDS = {"job_chat": "", "_chat_turn": "", "_chat_agent": "Turn"}
# of these, which call nearly all of their file, only the constants they read are followed, not what they call
BIG = {"handle", "local_quit", "_HandsEnv", "_hands", "_yes_sources", "job_chat", "_chat_turn", "_chat_agent", "_chat_carry", "_open_questions", "_WorkStart", "_work_on", "job_code",
       "job_vpn", "_vpn_set", "_vpn_stop_programs", "job_web_lookup", "_search_at", "_search_door"}       # 12-27: (they name the programs they stop: following that would take in the whole file)
MARKS = {"_approved", "_alone", "_again"}  # what a request carries once he said yes, or when the computer goes on by that yes: naming it on another line is deep too
# the files that guard as a whole, and the two of which parts do: what sets something in one of these from another file is named
_INTO = {"fixer_desktop.py": "the server: who may talk to Fixer, and what counts as your word", "brain_agent.py": "what the chat model may do by itself"}
# files that define how something is kept on disk: a change to one is tried on records first (fixer_drill.sealing)
STORES = {"fixer_secure.py", "brain_memory.py", "seal_back.py", "fixer_work.py", "fixer_yes.py", "fixer_self.py", "fixer_fetch.py", "fixer_place.py",
          "fixer_links.py", "fixer_learn.py", "fixer_term.py", "fixer_knobs.py", "skill_store.py", "fixer_desktop.py", "fixerctl.py", "pair.py",
          "brain_skills.py", "fixer_tools.py", "fixer_role.py"}
_ONLINE = "how Fixer goes online"
_WHO, _KEY, _RULE, _NET, _ASK = ("who may talk to Fixer", "the lock between the phone and Fixer", "the rule about explicit content", "what on your network it may reach", "what counts as your word or your yes")
PART_GUARDS = {**{n: _ASK for n in ("job_chat", "_chat_turn", "_chat_agent", "_chat_carry", "_open_questions", "_voice_answer", "_WorkStart", "_work_on", "_hands_on", "_mode_of",
                                    "job_code", *MARKS)}, "MY_WORD": _ASK, "owner_text": _ASK, "_read_wording": _ASK, "_yes_sources": _ASK, "_hands": _ASK, "_HandsEnv": _ASK, "_blocked": "which links it may open",
               "Links": "which links it may open", "_his_links": "which links it may open", "seal": _KEY, "unseal": _KEY, "Keys": _KEY, "ReplayGuard": _KEY, "confirm_pairing": "pairing a phone",
               "_safe_payload": _RULE, "_words_explicit": _RULE, "_explicit_rule": _RULE, "_seal_configs_at_rest": "sealing settings", "_song_host_public": _NET, "_SongNetGuard": _NET,
               "_install_song_net_guard": _NET, "_ip_not_public": _NET, "_checked_peer": _NET, "_PrivatePeer": _NET, "_open_checked": _NET,
               "job_vpn": _ONLINE, "_vpn_set": _ONLINE, "_vpn_stop_programs": _ONLINE,
               "job_web_lookup": _ONLINE, "_search_at": _ONLINE, "_search_door": _ONLINE}       # (any other: _WHO)
DOOR = {"handle", "_deny", "seal", "unseal", "Keys", "ReplayGuard", "confirm_pairing", "_from_this_pc", "_local_ok", "_local_host_ok", "local_quit"}
KINDS = (".json", ".ps1", ".cmd", ".txt", ".html")       # 12-26: what else may belong to its code: the shipped ones, and what Fixer makes
SHIPPED = {"uninstall.ps1", "requirements.txt", "requirements-lock.txt", "comfyui-lock.txt", "local.example.json"}
KEPT_BY_IT = {"keys.json", "macros.json", "tray.json", "hidden.json", "jobs.json", "names.json", "library.json"}      # what Fixer writes while it runs
SEALED = ("keys.json", "macros.json", ".fixer-private/library.json", "civitai_token", "hf_token", "pia_account", "vpn/door")
NOT_OURS = re.compile(r"(token|secret|credential|[.]bak|[.]new$|[.]old$)", re.I)
IN_FLIGHT = {"swapping", "probing", "reverting"}
KEEP = 12
PTH = "fixer_bundles.pth"        # in the venv's site-packages: one line per package bundle of the generation that runs
ASK_S = 24 * 3600                # how long a request waits for the owner's yes (12-25: a late plain yes counts, fixer_yes.py)
START_STUB = '''# Fixer's start (written by fixer_update; not edited by hand). The newest recovery code, else the one before, else the one of
# the owner's last deploy (fixer_anchor), else the tray.
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
try:
    k = json.load(open(os.path.join(here, "kernel.json"), encoding="utf-8"))
except Exception:
    k = {}
args = sys.argv[1:] or ["launch"]
ways = [os.path.join(here, "kernels", str(d)) for d in (k.get("now"), k.get("before")) if d]
try:
    ways += [os.path.join(here, "anchor", d, "kernel") for d in open(os.path.join(here, "anchor", "now.txt"), encoding="utf-8").read().split()]
except Exception:
    pass
for d in ways:
    p = os.path.join(d, "fixer_update.py")
    if os.path.isfile(p):
        try:
            # (nothing compiled is read or left: a cached copy beside it could be anybody's)
            rc = subprocess.call([sys.executable, "-I", "-B", "-X", "pycache_prefix=" + os.path.join(here, "none-" + os.urandom(8).hex()), p, *args], cwd=root)
            if rc in (0, 3):                             # done, or decided not to: only a kernel that broke is passed over
                sys.exit(rc)
        except Exception:
            pass
if args[0] == "launch":                                  # no recovery code could run: the tray as it is, and no handing back here
    subprocess.Popen([sys.executable, os.path.join(root, "tray.py"), "--no-handover", *args[1:]], cwd=root)
'''


def _knob(name: str, default: float) -> float:
    """Seconds. The tests shorten them (FIXER_UPDATE_BOOT_S and so on)."""
    try:
        return float(os.environ.get("FIXER_UPDATE_" + name, default))
    except ValueError:
        return default


class Trouble(Exception):
    """Something that stops an update, said in plain words."""


def configure(home=None, port=None, mutex=None) -> None:
    """Which install. A frozen kernel always works on the install it sits in, whatever the environment says; that is
    what keeps a test install's kernel away from the real one. Set before fixerctl is first used."""
    global ROOT, PORT, SELF, GENS, WORK, CANDS, SOURCE, OWN, SITE, JOURNAL, OUTCOME, CURRENT, LOCK, LOG, _FX
    if HERE.parent.name == "kernels" and HERE.parent.parent.name == "self":
        home = HERE.parents[2]
    elif HERE.name == "kernel" and HERE.parents[1].name == "anchor" and HERE.parents[2].name == "self":     # fixer_anchor.py's copy
        home = HERE.parents[3]
    if home and Path(home) in HERE.parents:              # recovery code: what it imports from beside itself is read as it is there, however it was started
        sys.dont_write_bytecode, sys.pycache_prefix = True, str(Path(home) / "self" / ("none-" + os.urandom(8).hex()))
    if home:
        os.environ["FIXER_HOME"] = str(home)
    if port:
        os.environ["FIXER_PORT"] = str(port)
    if mutex:
        os.environ["FIXER_TRAY_MUTEX"] = str(mutex)
    ROOT = Path(os.environ.get("FIXER_HOME", DEFAULT_HOME))
    PORT = int(os.environ.get("FIXER_PORT", DEFAULT_PORT))
    SELF = ROOT / "self"
    GENS, WORK, CANDS, SOURCE, OWN, SITE = (SELF / n for n in ("gens", "work", "candidates", "source", "own", "site"))
    JOURNAL, OUTCOME, CURRENT, LOCK, LOG = (SELF / n for n in ("journal.json", "outcome.json", "current.json", "update.lock",
                                                                "update.log"))
    _FX = None


_FX = None
configure()


def _fx():
    """fixerctl, from beside this file: the one stop routine, the tray's mutex, the detached start."""
    global _FX
    if _FX is None:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import fixerctl
        fixerctl.ROOT, fixerctl.PORT, fixerctl.TRAY_MUTEX = ROOT, PORT, _mutex()   # however it was first imported
        _FX = fixerctl
    return _FX


def _mutex() -> str:
    return os.environ.get("FIXER_TRAY_MUTEX", DEFAULT_MUTEX)


def _plain() -> bool:
    """The real install, on its usual port. Only then is anything started through CIM, which passes no environment on."""
    return str(ROOT).lower() == DEFAULT_HOME.lower() and str(PORT) == DEFAULT_PORT and _mutex() == DEFAULT_MUTEX \
        and not os.environ.get("FIXER_UPDATE_POPEN")


def fresh_python() -> list[str]:
    """How recovery code is started, after the name of Python: alone, and with nothing compiled read or left. Python runs a cached copy
    without asking whether it was made from the file beside it; the folder named here does not exist."""
    return ["-I", "-B", "-X", "pycache_prefix=" + str(SELF / ("none-" + os.urandom(8).hex()))]


def _way_back():
    """fixer_anchor.py from beside this file (the copy of the owner's last deploy), working on this install; None: there is none."""
    if not (HERE / "fixer_anchor.py").is_file():
        return None
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import fixer_anchor
    fixer_anchor.fu = sys.modules[__name__]
    return fixer_anchor


def _cut(point: str) -> None:
    """A power cut, for the drills: this process is gone at the named point. Never on the real install."""
    if os.environ.get("FIXER_UPDATE_CUT") == point and not _plain():
        os._exit(9)


def _log(msg: str) -> None:
    """One line per step, never request data; sealed (12-26), `fixer_update.py log` shows them. Never raises."""
    try:
        SELF.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 900_000:          # (a sealed line is about four times as long)
            LOG.write_text("", encoding="utf-8")
        at = time.strftime("%Y-%m-%d %H:%M:%S ")
        try:
            _fx()._sec().append_log(LOG, (at + msg + "\n").encode("utf-8"))
        except Exception:                                # noqa: BLE001 - that something happened is still worth a line
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(at + "(a line that could not be sealed)\n")
    except Exception:                                    # noqa: BLE001
        pass


# ------------------------------------------------------------------ files

def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _replace(tmp: Path, dst: Path) -> None:
    for i in range(240):                                 # a scanner or an editor can hold a file: up to a minute
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == 239:
                raise
            time.sleep(0.25)


def _tmp(prefix: str) -> Path:
    """A scratch folder inside the install (encrypted like the rest of it), never the Windows Temp folder. What a run that
    was cut off left there more than a day ago goes first."""
    base = SELF / "tmp"
    base.mkdir(parents=True, exist_ok=True)
    for d in base.iterdir():
        try:
            if time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix=prefix, dir=base))


def _shut(path: Path) -> None:
    """Nothing behind the wall opens this file (fixer_secure.shut), also not to hold a lock on it."""
    try:
        _fx()._sec().shut(path)
    except Exception as e:                               # noqa: BLE001 - (recovery code from before it was there)
        _log(f"{path.name} could not be shut: {type(e).__name__}")


def _write(dst: Path, data: bytes) -> None:
    """Whole or not at all: a temp file beside it, flushed to disk, then swapped in."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".new")
    with open(tmp, "wb") as f:
        if dst.name in ("keys.json", "local_key", "pia_account"):     # (fixer_secure.PROOF, wherever a copy of one is put)
            _shut(tmp)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    _replace(tmp, dst)


def _load(p: Path, default=None):
    try:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:                               # sealed (one of fixer_secure.RECORDS), or damaged
            return json.loads(_fx()._sec().read_text(p) or "")
    except Exception:                                    # noqa: BLE001
        return default


def _save(p: Path, obj) -> None:
    """Those of fixer_secure.RECORDS sealed, once every version that may read them can open them. The others stay plain on purpose: the
    start file, the tray and the recovery code read them before anything else works, and they hold no words of his."""
    text = json.dumps(obj, indent=1, ensure_ascii=False)
    if p in (OUTCOME, SELF / "ask.json", SELF / "settings.json"):
        sec = _fx()._sec()
        if sec.seals_records(ROOT):
            try:
                data = sec.sealed(text)
            except Exception:                            # noqa: BLE001
                if p != OUTCOME:
                    raise
                data = json.dumps({k: obj[k] for k in ("result", "at", "seen", "now") if k in obj}).encode("utf-8")      # how it ended, without a word of why
            return _write(p, data)
    _write(p, text.encode("utf-8"))


def _made_by_it() -> set[str]:
    """The files that are not Python and belong to the code only because Fixer made them: what the version in use (or on its way in)
    lists. Beside them lie Fixer's settings and records, which never count as code."""
    return {r for g in {current(), journal().get("gen")} for r in (manifest(g) or {}).get("files", {}) if not r.endswith(".py")}


def managed(root: Path | None = None) -> list[str]:
    """The install's own code, as relative names with forward slashes: the scripts at the top level, the test suites in checks/, and
    the data files, scripts and pages that belong to them. Never wording or settings files (a going-back must not undo those), keys,
    tokens, logs, or self/."""
    root = ROOT if root is None else Path(root)
    made, out = _made_by_it() if root == ROOT else None, []

    def ours(name: str) -> bool:
        low = name.lower()
        return not NOT_OURS.search(low) and (low.endswith(".py") or low in SHIPPED or (low.endswith(KINDS) if made is None else name in made))
    if root.is_dir():
        out += [p.name for p in sorted(root.iterdir()) if p.is_file() and ours(p.name)]
        if (root / SUITES).is_dir():
            out += [f"{SUITES}/{p.name}" for p in sorted((root / SUITES).iterdir()) if p.is_file() and p.suffix == ".py"]
    return out


def _taken(stem: str) -> bool:
    """Would a new module of this name hide one of Python's own or an installed package?"""
    if stem in getattr(sys, "stdlib_module_names", ()):
        return True
    site = ROOT / "venv" / "Lib" / "site-packages"
    return (site / stem).exists() or (site / (stem + ".py")).exists()


def usable(rel: str) -> str | None:
    """Why this can't be a file of the install's code; None when it can. What is deep is another matter (deep_parts)."""
    rel = rel.replace("\\", "/")
    name = rel.rsplit("/", 1)[-1]
    low = name.lower()
    if NOT_OURS.search(low) or low in KEPT_BY_IT or low.endswith((".log", ".sealed")):
        return f"{name} is a key, a token, a log or a record, and no code"
    if low in _fx()._sec().SETTINGS:
        return f"{name} holds settings: change those with settings"
    if rel.startswith(SUITES + "/") and ((ROOT / name).is_file() or _taken(name.rsplit(".", 1)[0])):
        return f"{rel} would stand in for {name} while the checks run; pick another name"
    if rel in managed():
        return None
    if not re.fullmatch(rf"({SUITES}/)?[a-z][a-z0-9_]{{0,40}}[.]py", rel) and not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}[.](json|ps1|cmd|txt|html)", rel):
        return "a new file has a short lowercase name ending in .py, .json, .ps1, .cmd, .txt or .html"
    if (ROOT / rel).exists():
        return f"{name} is no part of the code: Fixer keeps it for itself"
    if "/" not in rel and low.endswith(".py") and _taken(name[:-3]):
        return f"the name {name} would hide a module Python or an installed package already has; pick another"
    return None


def _const(source: bytes, name: str, default=None):
    """The value of a plain constant at the top of a file, without running it (sets and frozensets of words too)."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == [name]:
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return default
    return default


def _handed(nodes: dict[str, list]) -> set[str]:
    """The functions of this file that get the whole request from one in WORDS: they could write his words, or his yes, into it."""
    out: set[str] = set()
    for name, until in WORDS.items():
        for f in nodes.get(name, ()):
            if not isinstance(f, ast.FunctionDef) or not f.args.args:
                continue
            held, more = {f.args.args[0].arg}, True      # the request, under each name it gets here
            is_it = lambda x: isinstance(x, ast.Name) and x.id in held  # noqa: E731
            gets = lambda x: isinstance(x, ast.Call) and any(is_it(a) for a in [*x.args, *(k.value for k in x.keywords)])  # noqa: E731
            while more:
                more = False
                for x in ast.walk(f):
                    if isinstance(x, ast.Assign) and (is_it(x.value) or isinstance(x.value, ast.Dict) and any(k is None and is_it(v) for k, v in zip(x.value.keys, x.value.values))
                                                      or gets(x.value) and is_it(x.targets[0])):
                        new = {t.id for t in x.targets if isinstance(t, ast.Name)} - held
                        held, more = held | new, more or bool(new)
            end = min((x.lineno for x in ast.walk(f) if until and isinstance(x, ast.Call) and getattr(x.func, "attr", "") == until), default=1 << 30)
            out |= {x.func.id for x in ast.walk(f) if gets(x) and isinstance(x.func, ast.Name) and x.func.id in nodes and x.lineno < end}
    return out


def _watched(source: bytes, rel: str) -> dict[str, str]:
    """{name: what it guards}: the deep parts of this file, and every name at the top of it that they read, and that those read in
    turn. Of what the parts in BIG read, only the constants (followed too), and what is handed the whole request (_handed, one step):
    together they call nearly all of their file."""
    nodes = _top_nodes(ast.parse(source))
    out = {n: PART_GUARDS.get(n, _WHO) for n in STATIC.get(rel, ()) if n in nodes}
    todo, wide = sorted(out, key=lambda n: n not in BIG), set(BIG)      # (taken from the end: the small ones, which follow everything, come first)
    step = sorted(_handed(nodes)) if rel == "fixer_desktop.py" else []
    while todo or step:
        if not todo:
            new = [n for n in step if n not in out]
            out.update({n: _ASK for n in new})
            todo, step, wide = new, [], wide | set(new)
            continue
        n = todo.pop()
        for r in sorted(_read_names(nodes[n]) & set(nodes) - set(out)):
            code = any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for x in nodes[r])
            if not (n in wide and code):
                out[r] = out[n]
                wide |= {r} if n in wide else set()
                todo.append(r)
    return out


def part_changes(rel: str, new: bytes, old: bytes | None) -> tuple[list[str], list[str]]:
    """(the deep parts of this file, and what they read, that are not as they were; the names of deep parts it newly sets from another
    line or file)."""
    own, every = STATIC.get(rel, ()), {n for names in STATIC.values() for n in names} | MARKS
    was, now, read = _top(old or b""), _top(new), set(_watched(old or b"", rel)) if own else set()
    had, has = _rebinds(old or b"", every, own), _rebinds(new, every, own)
    more = {k[0] for k, v in has.items() if v > had.get(k, 0)}
    if read:                                             # what is read: also when what it holds is changed (X.clear(), vars(X).update(...))
        named = {n for n in read - every if len(n) > 3 and (n.isupper() or n[0] == "_")}
        had, has = _rebinds(old or b"", named, own, True), _rebinds(new, named, own, True)
        more |= {k[0] for k, v in has.items() if v > had.get(k, 0)}
    parts = [n for n in [*own, *sorted(read - set(own))] if n in was and was[n] != now.get(n)]
    return parts, sorted(more - set(parts))


_CHANGERS = {"update", "clear", "pop", "popitem", "setdefault", "add", "discard", "remove", "append", "extend", "insert", "difference_update",
             "intersection_update", "symmetric_difference_update", "sort", "reverse", "__setitem__", "__delitem__", "__setattr__", "__delattr__"}


def _into_guards(source: bytes) -> dict[str, tuple[str, str]]:
    """{the statement: (which guard file, what of it)}: where this file puts something into another module that guards Fixer, or
    into something taken from it: module.X = ..., setattr, vars() and __dict__, X.update(...), also when the module came
    through importlib or sys.modules. Not seen: exec, and a module or a name that is put together while running."""
    guards, out = {p[:-3] for p in PROTECTED | set(_INTO) if p.endswith(".py")} | {"__main__"}, {}       # (the server is the program that runs)
    tree = ast.parse(source)

    def known(scope, names: dict) -> dict:
        names = dict(names)

        def bind(t, got):
            if isinstance(t, ast.Name) and got and t.id not in names:
                names[t.id] = got
                return True
            return False
        again = True
        while again:
            again = False
            for x in ast.walk(scope):
                if isinstance(x, ast.Import):
                    for a in x.names:
                        if a.name in guards:
                            again |= bind(ast.Name(a.asname or a.name), (a.name, ""))
                elif isinstance(x, ast.ImportFrom):
                    for a in x.names:
                        got = (x.module, a.name) if x.module in guards else (a.name, "") if a.name in guards else None
                        again |= bind(ast.Name(a.asname or a.name), got)
                elif isinstance(x, (ast.Assign, ast.NamedExpr)):
                    for t in x.targets if isinstance(x, ast.Assign) else [x.target]:
                        again |= bind(t, of(x.value, names))
                elif isinstance(x, (ast.For, ast.comprehension)) and isinstance(x.iter, (ast.Tuple, ast.List)):
                    again |= bind(x.target, next((g for e in x.iter.elts if (g := of(e, names))), None))
        return names

    def of(x, names: dict):
        """Which guard module, and what of it, this expression is; None: no such thing."""
        if isinstance(x, ast.Name):
            return names.get(x.id)
        if isinstance(x, ast.Attribute):
            if got := of(x.value, names):
                return got[0], (got[1] + "." + x.attr).strip(".").replace(".__dict__", "").replace("__dict__", "")
            return (x.attr, "") if x.attr in guards else None
        if isinstance(x, ast.Subscript):
            key = getattr(x.slice, "value", None)
            if getattr(x.value, "attr", getattr(x.value, "id", "")) == "modules" and key in guards:
                return key, ""
            got = of(x.value, names)
            return got and (got[0], (got[1] + "." + key).strip(".") if isinstance(key, str) and not got[1] else got[1])
        if isinstance(x, ast.Call) and x.args:
            name, key = getattr(x.func, "attr", getattr(x.func, "id", "")), getattr(x.args[0], "value", None)
            if name in ("import_module", "__import__", "get", "reload") and isinstance(key, str) and key in guards:
                return key, ""
            if name in ("vars", "getattr", "reload"):
                got, more = of(x.args[0], names), getattr(x.args[1], "value", "") if name == "getattr" and len(x.args) > 1 else ""
                return got and (got[0], (got[1] + "." + str(more)).strip("."))
        return None

    def look(scope, names: dict) -> None:
        for x in ast.walk(scope):
            hits = []
            if isinstance(x, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete, ast.For, ast.With)):
                aims = x.targets if isinstance(x, (ast.Assign, ast.Delete)) else [i.optional_vars for i in x.items if i.optional_vars] if isinstance(x, ast.With) else [x.target]
                hits = [of(t, names) for a in aims for t in ast.walk(a) if isinstance(t, (ast.Attribute, ast.Subscript)) and isinstance(t.ctx, (ast.Store, ast.Del))]
            elif isinstance(x, ast.Call):
                name = getattr(x.func, "attr", getattr(x.func, "id", ""))
                if name in ("setattr", "delattr", "__setattr__", "__delattr__") and x.args and (got := of(x.args[0], names)):
                    hits = [(got[0], f"{got[1]}.{getattr(x.args[1], 'value', '') if len(x.args) > 1 else ''}".strip("."))]
                elif name in _CHANGERS and isinstance(x.func, ast.Attribute) and (got := of(x.func.value, names)):
                    direct = isinstance(x.func.value, ast.Call) or getattr(x.func.value, "attr", "") == "__dict__"
                    hits = [got] if got[1] or direct else []       # (module.update() is a function of its own)
            for got in filter(None, hits):
                got = ("fixer_desktop", got[1]) if got[0] == "__main__" else got
                out[ast.dump(x.target if isinstance(x, ast.For) else x)] = got
    top = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    all_, scopes = known(ast.Module(body=top, type_ignores=[]), {}), []
    for n in tree.body:
        scopes += n.body if isinstance(n, ast.ClassDef) else [n]
    for s in scopes:
        look(s, known(s, all_))
    return out


def lanes(run, names: list[str], at_once: int) -> list:
    """[run(name)] for each, `at_once` at a time, and of the suites in MANY never more than half of that: too many, and their waits run out."""
    many, rest, out, busy, lock = [n for n in names if n in MANY], [n for n in names if n not in MANY], {}, [0], threading.Lock()

    def work() -> None:
        while True:
            with lock:
                heavy = bool(many) and busy[0] < max(1, at_once // 2)
                if not heavy and not rest:
                    return                               # (what is left of MANY is taken by those that run one)
                n = (many if heavy else rest).pop(0)
                busy[0] += heavy
            try:
                out[n] = run(n)
            finally:
                with lock:
                    busy[0] -= heavy
    with ThreadPoolExecutor(at_once) as ex:
        for job in [ex.submit(work) for _ in range(at_once)]:
            job.result()
    return [out[n] for n in names]


def untested() -> list[str]:
    """The suites that the change on the workbench would need, and that can't be run before it is installed."""
    did = {r.rsplit("/", 1)[-1] for r in work_rels()}
    out = sorted(NOT_WALLED) if {"fixer_box.py", *NOT_WALLED} & did else []
    if {"fixer_box.py", "fixer_term.py", "fixer_work.py", "term_test.py"} & did:       # (term_test.py leaves these two out behind the wall)
        out += ["what term_test.py checks of isolated projects", "what it checks of code that runs shut in"]
    return out


def untried() -> dict[str, str]:
    """{file: why}: the changed files that keep records which the trial of stored formats (fixer_drill.sealing) does not make: those the drill
    names itself, and any other file of STORES that it knows nothing of."""
    try:
        drill = _drill()
    except ImportError:
        drill = None
    left, made = getattr(drill, "NOT_TRIED", {}), getattr(drill, "RECORDS", "")
    return {r: left.get(r) or "the trial makes no record of its kind" for r in work_rels()
            if r in left or r in STORES - {"seal_back.py"} and not re.search(rf"\b{r[:-3]}\b", made)}


def deep_parts() -> list[list[str]]:
    """What the workbench changes of what guards Fixer: [[which part, what it guards]], for the question. [] = nothing deep. It names
    honest changes; it is no wall (rule 2 at the top of this file)."""
    out, gone = [], work_gone()
    for rel, p in [*work_files().items(), *((r, None) for r in gone)]:
        name, new, old = rel.rsplit("/", 1)[-1], p.read_bytes() if p else None, (ROOT / rel).read_bytes() if (ROOT / rel).is_file() else None
        if new == old:
            continue
        if name.lower() in PROTECTED:
            out.append([f"desktop/{name}", GUARDS.get(name.lower(), "what guards Fixer")])
        elif name in PINNED:
            out.append([f"desktop/{name}", "a check that every change has to pass"])
        if rel.endswith(".py") and (new is not None or rel in STATIC):
            try:
                parts, more = part_changes(rel, new or b"", old)
                words = _watched(old, rel) if old and rel in STATIC else {}
                # (a suite puts stand-ins into all of them, and runs behind the wall only)
                sets, before = (_into_guards(new or b""), _into_guards(old or b"")) if name not in PROTECTED and not (rel.startswith(SUITES + "/") and _SUITE.fullmatch(name)) else ({}, {})
            except (SyntaxError, ValueError, RecursionError):
                continue                                 # (the gates say so)
            out += [[f"desktop/{name}, {n}", words.get(n) or PART_GUARDS.get(n, _WHO)] for n in [*parts, *more]]
            for guard, what in sorted({v for k, v in sets.items() if k not in before}):
                if guard + ".py" in _INTO and {*what.split(".")} & {*more}:
                    continue                             # (named a line above)
                out.append([f"desktop/{name}, which changes {guard}{'.' + what if what else ''} while Fixer runs", {**GUARDS, **_INTO}[guard + ".py"]])
    return out


def _digest(folder: Path, laid: list[str] | None = None) -> str:
    """One hash for a folder's managed files: their names and contents. `laid`: of the files that are not Python only these (a
    check may write data of its own beside the code)."""
    h = hashlib.sha256()
    for rel in managed(folder):
        if laid is not None and not rel.endswith(".py") and rel not in laid:
            continue
        h.update(rel.encode() + b"\0" + _sha(folder / rel).encode() + b"\n")
    return h.hexdigest()


def _forget_bytecode() -> None:
    """Python trusts a cached .pyc when the source's time and size match the ones it wrote down. A file put back can
    match by accident, so the caches go, every time."""
    for d in (ROOT / "__pycache__", ROOT / SUITES / "__pycache__"):
        shutil.rmtree(d, ignore_errors=True)


def _lf(data: bytes | None) -> bytes | None:
    return None if data is None else data.replace(b"\r\n", b"\n")


# ------------------------------------------------------------------ generations

def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()


def manifest(gen: str | None) -> dict | None:
    m = _load(GENS / gen / "manifest.json") if gen else None
    return m if isinstance(m, dict) and isinstance(m.get("files"), dict) else None


def generations() -> list[dict]:
    """Newest first."""
    out = [m for m in (manifest(d.name) for d in GENS.iterdir() if d.is_dir()) if m] if GENS.is_dir() else []
    return sorted(out, key=lambda m: m.get("at", 0), reverse=True)


def gen_ok(gen: str | None) -> bool:
    """Is every file of this generation there and unchanged?"""
    m = manifest(gen)
    if not m:
        return False
    try:
        return all(_sha(GENS / gen / "files" / rel) == sha for rel, sha in m["files"].items())
    except OSError:
        return False


def snapshot(by: str, ask: str = "", parent: str | None = None, state: str = "good", source: Path | None = None,
             bundles: list[str] | None = None, services: list[dict] | None = None, seal: str | None = None, **more) -> str:
    """Saves the managed files of `source` (the install by default) as a new generation, with the package bundles it
    runs with (those in use now, unless given) and how it seals (as now, unless given). The manifest is written last: a
    generation without one does not exist."""
    bundles = installed_bundles() if bundles is None else list(bundles)
    services = running_services() if services is None else list(services)
    source = ROOT if source is None else Path(source)
    kernel = kernel_dir()
    more.setdefault("kernel", kernel.name if kernel else None)
    more["kinds"] = True                                 # it lists more than Python (one from before 12-26 says nothing about the rest)
    gen, files = new_id(), {}
    for rel in managed(source):
        data = (source / rel).read_bytes()
        _write(GENS / gen / "files" / rel, data)
        files[rel] = hashlib.sha256(data).hexdigest()
    _save(GENS / gen / "manifest.json", {"id": gen, "parent": parent, "at": time.time(), "by": by,
                                         "state": state, "files": files, "bundles": bundles, "services": services,
                                         "seal": sealed_as() if seal is None else seal, **more})
    return gen


def drop_asks(wait: float = 900) -> bool:
    """At the start of the server: the words of requests that versions before 12-26 left in plain text in these records go. True: none is
    left. It waits for an update that is under way, which writes the same files."""
    old = lambda: [p for p in (WORK / "meta.json", *CANDS.glob("*/checked.json"), *GENS.glob("*/manifest.json"))  # noqa: E731
                   if isinstance(d := _load(p), dict) and "ask" in d]
    if not old():
        return True
    lock = Lock("old records")
    if not lock.take(wait):
        return False
    try:
        for p in old():
            _save(p, {k: v for k, v in _load(p).items() if k != "ask"})
    finally:
        lock.release()
    return not old()


def _mark(gen: str | None, state: str, why: str = "") -> None:
    m = manifest(gen)
    if m:
        m.update(state=state, why=why[:500])
        _save(GENS / gen / "manifest.json", m)


def current() -> str | None:
    c = _load(CURRENT, {})
    return c.get("gen") if isinstance(c, dict) else None


def _set_current(gen: str) -> None:
    _save(CURRENT, {"gen": gen, "at": time.time()})


def owner_gen() -> str | None:
    """The newest generation the owner deployed that was seen working and is still whole: the last resort. Not one made of a kept
    copy (fixer_anchor.as_generation) on the way back: that one has its own turn, after these."""
    return next((m["id"] for m in generations() if m.get("by") == "owner" and m.get("state") == "good" and not m.get("anchor") and gen_ok(m["id"])),
                None)


def differs(gen: str | None) -> list[str]:
    """Managed names where the install is not this generation (changed, missing, or extra)."""
    m = manifest(gen)
    if not m:
        return managed()
    out = [rel for rel, sha in m["files"].items() if not (ROOT / rel).is_file() or _sha(ROOT / rel) != sha]
    return out + _extra(m) + (
        ["(packages)"] if installed_bundles() != list(m.get("bundles") or []) else []) + (
        ["(services)"] if running_services() != list(m.get("services") or []) else [])


def _extra(m: dict) -> list[str]:
    """Files of the install's code that this generation does not have. One from before 12-26 lists only Python (and the uninstaller),
    so the others that were shipped with it are no reason to touch them."""
    return [rel for rel in managed() if rel not in m["files"] and (m.get("kinds") or rel.endswith(".py") or rel not in SHIPPED)]


def changed_between(a: str | None, b: str | None) -> list[str]:
    fa, fb = (manifest(a) or {}).get("files", {}), (manifest(b) or {}).get("files", {})
    if not all((manifest(g) or {}).get("kinds") for g in (a, b)):
        fa, fb = ({r: s for r, s in f.items() if r not in SHIPPED - {"uninstall.ps1"}} for f in (fa, fb))
    return sorted(rel for rel in {*fa, *fb} if fa.get(rel) != fb.get(rel))


def put(gen: str) -> None:
    """This generation's files into the install, checked before and after. A managed file the generation does not have
    (a module a later generation added) goes, so it cannot be imported by the older code."""
    m = manifest(gen)
    if not m or not gen_ok(gen):
        raise Trouble(f"generation {gen} is not whole")
    _convert_to(str(m.get("seal") or ""))
    for rel, sha in m["files"].items():
        dst = ROOT / rel
        if not dst.is_file() or _sha(dst) != sha:
            _write(dst, (GENS / gen / "files" / rel).read_bytes())
            _cut("put")
    for rel in _extra(m):
        (ROOT / rel).unlink(missing_ok=True)
    _use_bundles(list(m.get("bundles") or []))
    if running_services() != list(m.get("services") or []):
        _save(SELF / "services.json", list(m.get("services") or []))
    _forget_bytecode()
    left = differs(gen)
    if left:
        raise Trouble("these files did not take: " + ", ".join(left[:8]))
    _lay_open(gen)
    _talk_as(m)


def _lay_open(gen: str) -> None:
    """12-24: a generation from before settings were sealed and folders hidden finds both the way it knows them. Here, in the
    one place every way back goes through. Never raises: the older version still runs without them, and a later one mends it."""
    sec = _fx()._sec()
    if sec.knows_style(ROOT, sec.STYLE) or not (ROOT / "fixer_secure.py").is_file():
        return
    for tries in range(12):                              # a program that is just ending may still hold a file
        try:
            sec.open_up(ROOT)
            _log(f"settings and folders laid open for {gen}, which is from before they were closed")
            return
        except Exception as e:                           # noqa: BLE001
            why = type(e).__name__
            time.sleep(_knob("OPEN_S", 5))
    _log(f"settings and folders could not all be laid open for {gen} ({why})")


# ------------------------------------------------------------------ how records are sealed, and the way back from a change to it

def sealed_as() -> str:
    """Which way of sealing the records on this disk are in: "" as the owner's deploys do, else the generation of Fixer's own
    that changed it."""
    return str((_load(SELF / "seal.json", {}) or {}).get("now") or "")


def _convert_to(want: str) -> None:
    """Records of now into the way of sealing that a version reads: with the converter each such change had to bring, newest first
    (fixer_drill.sealing proved it). What it is about to change is copied first. It never stops a going-back: a version
    that runs and can't open a record is worth more than none, and the copy is kept."""
    now, chain = sealed_as(), []
    at = now
    while at and at != want and at not in chain and (SELF / "converters" / at / "info.json").is_file():
        chain.append(at)
        at = str((_load(SELF / "converters" / at / "info.json", {}) or {}).get("before") or "")
    if at != want:                                       # forwards: the newer code reads the older records (proved too)
        if want and (SELF / "converters" / want / "info.json").is_file():
            _save(SELF / "seal.json", {"now": want})
        return
    if chain:
        _keep_records(now)
    for seal in chain:
        d = SELF / "converters" / seal
        info = _load(d / "info.json", {}) or {}
        try:
            r = subprocess.run([_python(), "-B", str(d / "files" / "seal_back.py"), str(ROOT)], cwd=str(d / "files"), timeout=_knob("CONVERT_S", 900),
                               stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW if sys.platform == "win32" else 0,
                               env={**os.environ, "FIXER_HOME": str(ROOT), "PYTHONPATH": os.pathsep.join(str(SITE / b) for b in info.get("bundles") or [])})
            ok, said = r.returncode == 0, r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
        except (OSError, subprocess.SubprocessError) as e:
            ok, said = False, [type(e).__name__]
        if not ok:
            _log(f"the records could not all be brought back from {seal} ({''.join(said)[:200]}); a copy of them as they were is in self/records")
            return
        _save(SELF / "seal.json", {"now": str(info.get("before") or "")})
        _log(f"records brought back from {seal}")
    for f in (SELF / "records").glob("*/unfinished"):
        f.unlink(missing_ok=True)


def _keep_records(seal: str) -> None:
    """A copy of the sealed records as they are, before a converter changes them: self/records/<time>, the last two. While one could not
    be finished, its copy (the only one of how they were) stays, and no second one is made of what is half done."""
    have = [f for f in (SELF / "records").glob("*/unfinished") if f.read_text(encoding="utf-8") == seal]
    if have:
        return
    to = SELF / "records" / time.strftime("%Y%m%d-%H%M%S")
    look = [p for p in ROOT.iterdir() if p.is_file() and p.suffix not in (".py", ".log") and not p.name.endswith(".new")]
    for d in SELF.iterdir() if SELF.is_dir() else []:
        if d.is_file():
            look.append(d)
        elif d.name not in ("gens", "kernels", "candidates", "source", "site", "tmp", "anchor", "work", "converters", "records", "undo", "projects", "uv"):
            look += [p for p in d.rglob("*") if p.is_file()]
    try:
        look += [p for p in _fx()._sec().at(ROOT, ".fixer-private").rglob("*") if p.is_file()]       # (its outer folder lists nothing)
    except Exception as e:                               # noqa: BLE001
        _log(f"the private folder was not copied: {type(e).__name__}")
    for p in look:
        try:
            if p.stat().st_size < 100 * 1024 * 1024 and p != LOCK and p.suffix.lower() not in (".safetensors", ".gguf", ".png", ".jpg", ".webp", ".mp4"):
                _write(to / p.relative_to(ROOT), p.read_bytes())
        except OSError as e:
            _log(f"a record was not copied: {type(e).__name__}")
    _write(to / "unfinished", seal.encode())
    for old in sorted(d for d in (SELF / "records").iterdir() if not (d / "unfinished").is_file())[:-1]:
        shutil.rmtree(old, ignore_errors=True)


def prune() -> None:
    j = journal()
    keep = {current(), owner_gen(), j.get("gen"), j.get("prev")}
    for m in generations()[KEEP:]:
        if m["id"] not in keep:
            shutil.rmtree(GENS / m["id"], ignore_errors=True)
    for d in sorted(CANDS.iterdir(), reverse=True)[3:] if CANDS.is_dir() else []:
        shutil.rmtree(d, ignore_errors=True)
    back = _way_back()
    kept = [back.read(a) or {} for a in back.listed()] if back else []
    used = {b for m in [*generations(), *kept] for b in m.get("bundles") or []} | set(work_meta().get("bundles") or []) | set(installed_bundles())
    chain, at = [], sealed_as()                          # the ways back from how records are sealed now, one after another
    while at and at not in chain:
        chain.append(at)
        at = str((_load(SELF / "converters" / at / "info.json", {}) or {}).get("before") or "")
    seals = {*chain, *(str(m.get("seal") or "") for m in [*generations(), *kept])}
    for d in (SELF / "converters").iterdir() if (SELF / "converters").is_dir() else []:
        if d.name not in seals:
            shutil.rmtree(d, ignore_errors=True)
        else:
            used |= set((_load(d / "info.json", {}) or {}).get("bundles") or [])
    for d in SITE.iterdir() if SITE.is_dir() else []:    # a bundle no kept generation runs with, and nothing waits for
        if d.is_dir() and d.name not in used and time.time() - d.stat().st_mtime > 3600:
            shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ packages Fixer added to itself

def _site_packages() -> Path:
    return ROOT / "venv" / "Lib" / "site-packages"       # always this install's own, whatever python runs this


def installed_bundles() -> list[str]:
    """The package bundles the running generation uses: what the one file in the venv names."""
    try:
        return [Path(x.strip()).name for x in (_site_packages() / PTH).read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("import ")]
    except OSError:
        return []


def _use_bundles(ids: list[str]) -> None:
    """Points Python at exactly these bundles. They come after everything in the venv, so they can add modules but never replace one,
    unless one of them was approved to replace a package: then they come right before the venv's packages (never before Python's own
    modules), the newest first. No bundles: the file goes."""
    if installed_bundles() == ids:
        return
    for b in ids:
        if not (SITE / b / "bundle.json").is_file():
            raise Trouble(f"the package bundle {b} is no longer there")
    if ids:
        rows = [str(SITE / b) for b in ids]
        if any((_load(SITE / b / "bundle.json", {}) or {}).get("replaces") for b in ids):
            order = {os.path.normcase(x): -i for i, x in enumerate(rows)}
            rows.append(f"import os, sys; sys.path.sort(key=lambda p, own={order!r}, low=os.path.normcase: (1, own[low(p)]) if low(p) in own else "
                        "(2, 0) if 'site-packages' in p.lower() else (0, 0))")
        _write(_site_packages() / PTH, ("\n".join(rows) + "\n").encode("utf-8"))
    else:
        (_site_packages() / PTH).unlink(missing_ok=True)


def running_services() -> list[dict]:
    """The services of the generation that runs: what the server may start. [{"name", "script", "port"}]"""
    got = _load(SELF / "services.json", [])
    return got if isinstance(got, list) else []


def tool_file(script: str) -> Path | None:
    """The program under tools/ a service names (tools/<name>/.../x.exe or .py), or None."""
    p = (ROOT / script).resolve()
    top = (ROOT / "tools").resolve()
    return p if script.startswith("tools/") and ".." not in script and top in p.parents and p.suffix.lower() in (".exe", ".py") and p.is_file() else None


def ask_service(name: str, script: str, port, slot: str = "", args=()) -> dict:
    """Saves a request to run a program as a service, for the owner to approve. Either one of Fixer's own scripts (installed, or on the
    workbench and installed with it), or (12-26) a program under tools/, with its arguments and its print: it runs behind the wall,
    and not at all once the file is another one. The port is on this PC only. {"ok", "service", "why"}"""
    name, script = str(name or "").strip().lower(), str(script or "").strip().replace("\\", "/")
    tool = tool_file(script)
    script = script if script.startswith("tools/") else script.rsplit("/", 1)[-1]
    args = [str(x) for x in args or []]
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 0
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", name):
        return {"ok": False, "why": "a service has a short lowercase name"}
    if script.startswith("tools/"):
        if tool is None:
            return {"ok": False, "why": "there is no such program (.exe or .py) under tools"}
        if len(args) > 20 or any(len(x) > 300 or "\n" in x for x in args):
            return {"ok": False, "why": "those are too many arguments, or too long ones"}
    elif script.lower() in PROTECTED or not script.endswith(".py") or usable(script) or not (script in managed() or script in work_files()):
        return {"ok": False, "why": "its script is a file of my own code (write it with change_code first) or a program under tools"}
    taken = {int(s.get("port") or 0) for s in [*running_services(), *(work_meta().get("services") or [])] if s.get("name") != name}
    if not 3001 <= port <= 3999 or port in taken:
        return {"ok": False, "why": "its port is a free one between 3001 and 3999"}
    service = {"name": name, "script": script, "port": port, **({"args": args, "sha": _sha(tool)} if tool else {})}
    _save(SELF / "ask.json", {"kind": "service", "service": service, "at": time.time(), "slot": slot})
    _log(f"asked for the service {name} ({script}, port {port})")
    return {"ok": True, "service": service}


def ask_owner(kind: str, slot: str = "", why: str = "") -> dict:
    """A request to install what is on the workbench (kind "install") or to take the last update back ("undo") that
    waits for the owner's yes. An install request is for the workbench exactly as it is now. (12-26: only for a server of before
    then, should going back bring one: since, the server writes these into the yes book itself.)"""
    if kind not in ("install", "undo"):
        return {"ok": False, "why": "no such request"}
    _save(SELF / "ask.json", {"kind": kind, "digest": work_digest(), "at": time.time(), "slot": slot, "why": why[:300]})
    _log(f"asked the owner: {kind}")
    return {"ok": True, "kind": kind}


def waiting() -> dict | None:
    """The request in self/ask.json (it is good for a day). One at a time: the server takes it out into the yes book at once
    (fixer_self._request), where any number wait, and puts back the one he said yes to for approve()."""
    a = _load(SELF / "ask.json")
    if not isinstance(a, dict) or time.time() - float(a.get("at") or 0) > ASK_S:
        return None
    return a


def drop_request() -> None:
    (SELF / "ask.json").unlink(missing_ok=True)


DEAD_PROXY = "http://127.0.0.1:9"
VPN_PROXY: list = []             # set by the server: the address of its VPN door


def _vpn_on() -> bool:
    """Is Fixer's VPN switched on (12-27)? A frozen kernel's copy of fixer_secure from before it knows none."""
    on = getattr(_fx()._sec(), "vpn_on", None)
    return bool(on and on(ROOT))


def _vpn_surely() -> bool:
    """For ending a program: the switch says on; one bad read of it does not."""
    said = getattr(_fx()._sec(), "vpn_settled", None)
    return bool(said and said(ROOT) is True)


def _without_vpn(gen) -> bool:
    """While the VPN is on, no way back leads to a version that has none (12-27): it would go out direct."""
    return _vpn_on() and "fixer_tunnel.py" not in ((manifest(gen) or {}).get("files") or {})


def _norm(package: str) -> str:
    return re.sub(r"[-_.]+", "-", package.split("==")[0]).lower()


def bundle_packages(ids) -> list[str]:
    """The packages in these bundles, each as name==version; of one that was replaced only the last."""
    last = {_norm(p): p for b in ids or [] for p in (_load(SITE / b / "bundle.json", {}) or {}).get("packages", [])}
    return list(last.values())


def _uv(args: list[str], limit: float = 300, index: bool = False) -> tuple[int, str]:
    """uv, the package tool. `index`: a call that looks packages up (the tests point those at a folder of wheels)."""
    exe = os.environ.get("FIXER_UV") or shutil.which("uv")
    if not exe:
        raise Trouble("uv, the package tool, is not on this computer")
    more = os.environ.get("FIXER_UV_ARGS", "").split() if index else []
    # what it keeps (packages, the index, a Python should it ever want one) stays in the install; kept, so that what was fetched once
    # installs again without the network
    env = {**os.environ, "UV_CACHE_DIR": str(SELF / "uv" / "cache"), "UV_PYTHON_INSTALL_DIR": str(SELF / "uv" / "python"), "UV_TOOL_DIR": str(SELF / "uv" / "tools")}
    shut = _vpn_on()
    if shut:                                             # 12-27: nothing of it goes out around the VPN
        way = VPN_PROXY[0]() if VPN_PROXY else DEAD_PROXY  # the server's door; anywhere else, a port that leads nowhere
        env.update(HTTPS_PROXY=way, HTTP_PROXY=way, ALL_PROXY=way, NO_PROXY="127.0.0.1,localhost", UV_NO_CONFIG="1")
    how = {"text": True, "encoding": "utf-8", "errors": "replace", "stdin": subprocess.DEVNULL,
           "creationflags": NO_WINDOW if sys.platform == "win32" else 0}
    if shut:
        r = subprocess.run([exe, *args, *more], capture_output=True, timeout=limit, env=env, **how)
        return r.returncode, r.stdout + r.stderr
    # Started while off: it is watched, and ended should the switch go on meanwhile, then run again shut in (what it had fetched
    # is in its cache). Whoever wrote the switch, and also in the updater's own process.
    end = time.monotonic() + limit
    with subprocess.Popen([exe, *args, *more], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **how) as p:
        try:
            while True:
                try:
                    out, err = p.communicate(timeout=0.5)
                    return p.returncode, out + err
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= end:
                        raise subprocess.TimeoutExpired(p.args, limit) from None    # the limit, not the half second it was asked in
                    if _vpn_surely():
                        break
        finally:
            if p.poll() is None:
                _fx().kill_tree(p.pid)
                p.kill()
    return _uv(args, max(1.0, end - time.monotonic()), index)


def ask_packages(specs: list[str], slot: str = "") -> dict:
    """Works out exactly what these packages would add or replace, and saves that list for the owner to approve. Nothing is
    installed and nothing of theirs is run. A package that is named may take the place of the version Fixer runs on (12-26); the old
    one stays where it is, for going back. Only ready-built wheels from the package index, each pinned by its fingerprint.
    {"ok", "packages", "replaces": {name: the version now}, "why"}"""
    specs = [str(x).strip() for x in specs or []]
    bad = [x for x in specs if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}(==[A-Za-z0-9._!+]{1,40})?", x)]
    if bad or not specs or len(specs) > 12:
        return {"ok": False, "why": "a package is named by its name on the package index, with ==version if a certain one is "
                "meant; not a link, a file or an option" + (": " + ", ".join(bad)[:200] if bad else "")}
    counted = sorted({*installed_bundles(), *(work_meta().get("bundles") or [])})
    have = bundle_packages(counted)
    tmp = _tmp("fixer-ask-")
    try:
        named = {_norm(x) for x in specs}
        (tmp / "have.txt").write_text("\n".join(x for x in have if _norm(x) not in named) + "\n", encoding="utf-8")
        rc, out = _uv(["pip", "install", "--dry-run", "--python", _python(), "--only-binary", ":all:", "--constraint",
                       str(tmp / "have.txt"), *(x for s in specs for x in ("--upgrade-package", s.split("==")[0])), *specs], index=True)
        if rc:
            return {"ok": False, "why": "the package tool could not work it out: " + _why(out)[:600]}
        adds = [x for x in re.findall(r"^\s*\+\s+([A-Za-z0-9._-]+==\S+)", out, re.M) if x not in have]
        was = {_norm(x): x.split("==")[1] for x in [*re.findall(r"^\s*-\s+([A-Za-z0-9._-]+==\S+)", out, re.M), *have]}
        if lost := [x for x in re.findall(r"^\s*-\s+([A-Za-z0-9._-]+==\S+)", out, re.M) if _norm(x) not in {_norm(y) for y in [*adds, *have]}]:
            return {"ok": False, "why": "it would take away packages I run on: " + ", ".join(lost)[:300]}
        replaces = {_norm(x): was[_norm(x)] for x in adds if _norm(x) in was}
        if not adds:
            return {"ok": False, "nothing": True, "why": "nothing new would be installed: I have that already"}
        (tmp / "in.txt").write_text("\n".join(adds) + "\n", encoding="utf-8")
        rc, out = _uv(["pip", "compile", "--python", _python(), "--no-deps", "--generate-hashes", "--only-binary", ":all:",
                       "--no-header", "--no-annotate", str(tmp / "in.txt"), "-o", str(tmp / "req.txt")], index=True)
        req = (tmp / "req.txt").read_text(encoding="utf-8") if not rc and (tmp / "req.txt").is_file() else ""
        # every package must come with its fingerprint (a folder of wheels in the tests has none to give)
        if not req or (req.count("--hash=") < len(adds) and not os.environ.get("FIXER_UV_ARGS")):
            return {"ok": False, "why": "the packages' fingerprints could not be fetched: " + _why(out)[:600]}
        _save(SELF / "ask.json", {"kind": "packages", "specs": specs, "packages": adds, "replaces": replaces, "at": time.time(), "slot": slot,
                                  "counted": counted, "req": req})
        _log(f"asked for packages: {', '.join(adds)}")
        return {"ok": True, "packages": adds, "replaces": replaces}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _modules_of(names: set[str]) -> set[str]:
    """The top names that these packages of the venv brought."""
    out: set[str] = set()
    if names:
        import importlib.metadata as im
        for d in im.distributions(path=[str(_site_packages())]):
            if _norm(d.metadata["Name"] or "") in names:
                tops = {f.parts[0] for f in d.files or [] if f.parts and f.parts[0] not in ("..", "__pycache__")}
                out |= {t if (_site_packages() / t).is_dir() else t.split(".")[0] for t in tops if not t.endswith((".dist-info", ".data"))}
    return out


def guard_libraries(names: set[str]) -> dict[str, str]:
    """Of these packages, those that what guards Fixer runs on, straight or through another package: {name: "how files are sealed, ..."}."""
    import importlib.metadata as im
    needs = {_norm(d.metadata["Name"] or ""): {_norm(m.group()) for r in d.requires or [] if (m := re.match(r"[A-Za-z0-9._-]+", r))}
             for d in (im.distributions(path=[str(_site_packages())]) if names else ())}
    uses: dict[str, set] = {}
    for f in sorted(PROTECTED):
        try:
            tree = ast.parse((ROOT / f).read_bytes()) if f.endswith(".py") else None
        except (OSError, SyntaxError):
            continue
        uses[f] = {m.split(".")[0] for x in ast.walk(tree) for m in ([a.name for a in x.names] if isinstance(x, ast.Import) else
                   [x.module or ""] if isinstance(x, ast.ImportFrom) and not x.level else [])} if tree else set()
    out = {}
    for name in sorted(names):
        by = {name}                                      # it, and every package that needs it
        while more := {n for n, w in needs.items() if w & by} - by:
            by |= more
        tops = _modules_of(by)
        if files := [f for f, m in uses.items() if m & tops]:
            out[name] = ", ".join(dict.fromkeys(GUARDS[f] for f in files))
    return out


def approve() -> dict:
    """The owner said yes (fixer_self.approved: his own plain word in the chat, acted on before any model). What the server put
    into self/ask.json is done: packages are fetched, exactly those on the list, fingerprints checked, into a new bundle folder
    that the running Fixer does not see yet; a service is noted on the workbench; an install request makes the workbench
    as it is now good to check and install; an undo is let through. {"ok", "kind", ..., "why"}"""
    a = waiting()
    drop_request()                                       # a request is used once, whatever comes of it
    if not a:
        return {"ok": False, "why": "nothing is waiting for your yes (a request waits for a day)"}
    kind = a.get("kind") or ("service" if a.get("service") else "packages")
    if kind not in ("install", "undo", "packages", "service"):      # a skill's yes is the server's own business; never a package
        return {"ok": False, "kind": kind, "why": "that request is not one that is approved here"}
    if kind == "undo":
        return {"ok": True, "kind": "undo"}
    if kind == "install":
        if a.get("digest") != work_digest():
            return {"ok": False, "kind": "install", "why": "the working copy was changed after you were asked, so that yes "
                    "was for something else; it will ask again"}
        work_approve()
        return {"ok": True, "kind": "install"}
    still = {*installed_bundles(), *(work_meta().get("bundles") or [])}
    if not set(a.get("counted") or []) <= still:
        return {"ok": False, "kind": kind, "why": "the list was worked out with packages that have since been thrown away; ask again"}
    if kind == "service":                                # remembered on the workbench, started by the next install
        m = work_meta()
        m["services"] = [x for x in m.get("services") or [] if x.get("name") != a["service"]["name"]] + [a["service"]]
        _save(WORK / "meta.json", m)
        _log(f"approved the service {a['service']['name']}")
        return {"ok": True, "kind": "service", "service": a["service"]}
    bid = new_id()
    d, tmp = SITE / bid, _tmp("fixer-get-")
    try:
        (tmp / "req.txt").write_text(str(a.get("req") or ""), encoding="utf-8")
        pinned = ["--require-hashes"] if "--hash=" in str(a.get("req") or "") else []
        rc, out = _uv(["pip", "install", "--python", _python(), "--target", str(d), "--no-deps", *pinned,
                       "--only-binary", ":all:", "-r", str(tmp / "req.txt")], limit=1200, index=True)
        if rc or not d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
            return {"ok": False, "why": "the packages could not be fetched: " + _why(out)[:600]}
        tops = sorted({p.name if p.is_dir() else p.name.split(".")[0] for p in d.iterdir()
                       if not p.name.endswith((".dist-info", ".data")) and p.name not in ("bin", "__pycache__", "Scripts")
                       and (p.is_dir() or p.suffix in (".py", ".pyd"))})
        replaces = a.get("replaces") if isinstance(a.get("replaces"), dict) else {}
        old = _modules_of(set(replaces))                 # those names may be hidden: it is the same package, in another version
        clash = [t for t in tops if (_taken(t) and (t not in old or t in sys.stdlib_module_names)) or (ROOT / (t + ".py")).is_file()]
        # these two names are run by Python itself at every start of anything in this venv, the recovery code included
        clash += [p.name for p in d.iterdir() if p.name.split(".")[0].lower() in ("sitecustomize", "usercustomize")]
        if clash:
            shutil.rmtree(d, ignore_errors=True)
            return {"ok": False, "why": "it brings modules with names I already have (" + ", ".join(clash)[:200] + "), which "
                    "it must not hide; nothing was kept"}
        _save(d / "bundle.json", {"id": bid, "packages": a.get("packages") or [], "specs": a.get("specs") or [],
                                  "tops": tops, "replaces": replaces, "at": time.time()})
        m = work_meta()
        m.setdefault("bundles", []).append(bid)
        _save(WORK / "meta.json", m)
        _log(f"approved and fetched into bundle {bid}: {', '.join(a.get('packages') or [])}")
        return {"ok": True, "kind": "packages", "bundle": bid, "packages": a.get("packages") or []}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ the frozen kernel

def kernel_dir() -> Path | None:
    """Where the recovery code runs from: the copy the owner last froze."""
    k = _load(SELF / "kernel.json", {})
    for d in ((k or {}).get("now"), (k or {}).get("before")):
        if d and (SELF / "kernels" / str(d) / "fixer_update.py").is_file():
            return SELF / "kernels" / str(d)
    return None


def pins_dir() -> Path | None:
    k = kernel_dir()
    return k / "pins" if k and (k / "pins").is_dir() else None


def start_text(kernel: Path) -> str:
    """The start.pyw that belongs to this recovery code: START_STUB as it stands in its own fixer_update.py."""
    for node in ast.parse((kernel / "fixer_update.py").read_bytes()).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == ["START_STUB"]:
            return str(ast.literal_eval(node.value))
    raise Trouble("the recovery code has no start file")


def refresh_kernel(suites_from: Path | None = None) -> tuple[str, list[str]]:
    """The OWNER's step (fixerctl deploy --kernel): freezes the install's recovery files and the pinned suites as the new
    kernel, checks that it starts, then points self/kernel.json at it; the one before is kept. Returns (its name, the
    names that differ from the one before)."""
    suites_from = Path(suites_from) if suites_from else ROOT / SUITES
    files = {n: (ROOT / n).read_bytes() for n in KERNEL_FILES if (ROOT / n).is_file()}
    files.update({"pins/" + n: (suites_from / n).read_bytes() for n in sorted(PINNED) if (suites_from / n).is_file()})
    got = _freeze(files, trial=False)
    m = manifest(current()) or {}
    if m.get("by") == "owner" and m.get("kernel") != got[0] and not differs(m["id"]):
        # the deploy was saved a moment before, with the name of the recovery code of until now: going back to it would bring that back
        _save(GENS / m["id"] / "manifest.json", {**m, "kernel": got[0]})
    return got


def _lay_kernel(files: dict[str, bytes], trial: bool = True) -> Path:
    """These files as a kernel folder that starts; nothing uses it yet. `trial`: Fixer wrote them, so they are started behind the wall."""
    if "fixer_update.py" not in files or "fixerctl.py" not in files:
        raise Trouble("the install has no fixer_update.py and fixerctl.py to freeze")
    h = hashlib.sha256()
    for n in sorted(files):
        h.update(n.encode() + b"\0" + files[n] + b"\0")
    new = SELF / "kernels" / h.hexdigest()[:16]
    fresh = not new.is_dir()
    for n, data in files.items():
        _write(new / n, data)
    (new / "pins").mkdir(parents=True, exist_ok=True)
    args = [*fresh_python(), str(new / "fixer_update.py"), "--port", str(PORT), "--mutex", _mutex(), "status"]
    if trial:
        bed = _tmp("fixer-bed-")
        ok, said = _run_scratch(args, bed, 120)
        shutil.rmtree(bed, ignore_errors=True)
    else:
        r = subprocess.run([_python(), *args], capture_output=True, timeout=120, cwd=str(ROOT), creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        ok, said = not r.returncode, r.stderr.decode("utf-8", "replace")
    if not ok:
        if fresh:
            shutil.rmtree(new, ignore_errors=True)
        raise Trouble("the new kernel does not start: " + said[-400:])
    return new


def _use_kernel(new: Path, before: str | None) -> None:
    """This one is the recovery code from here on, with the start file that belongs to it."""
    text = start_text(new).encode("utf-8")
    with Placing() as p:
        p.done()
        _save(SELF / "kernel.json", {"now": new.name, "before": before, "at": time.time()})
        if not (SELF / "start.pyw").is_file() or (SELF / "start.pyw").read_bytes() != text:
            _write(SELF / "start.pyw", text)


def _freeze(files: dict[str, bytes], trial: bool = True) -> tuple[str, list[str]]:
    new, k = _lay_kernel(files, trial), _load(SELF / "kernel.json", {}) or {}
    name, old, before = new.name, k.get("now"), k.get("before")
    was = SELF / "kernels" / str(old)
    changed = sorted(n for n in files if not (was / n).is_file() or (was / n).read_bytes() != files[n])
    if name != old:
        # the one before is only kept if it, too, can open what this version seals and hides (fixer_secure.recovery_knows)
        style = max(_fx()._sec().STYLE, _const(files.get("fixer_secure.py", b""), "STYLE") or 0)
        before = old if _fx()._sec().knows_style(was, style) else None
    _use_kernel(new, before)
    keep = {name, old, before, *(m.get("kernel") for m in generations())}        # (a going-back takes its own recovery code back)
    for d in (SELF / "kernels").iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
    _log(f"kernel {name} frozen (was {old}); changed: {', '.join(changed) or 'nothing'}")
    return name, changed


def _new_kernel(gen: str, code: bool = True) -> dict[str, bytes]:
    """The recovery files as they are in this generation, with the fixed checks: the frozen ones, and those the generation changed
    (he was told). code=False: only those checks are new, the recovery code is the one in charge."""
    now, files = kernel_dir(), GENS / gen / "files"
    m = manifest(gen) or {}
    names = _const((files / "fixer_update.py").read_bytes(), "KERNEL_FILES", KERNEL_FILES) if code and (files / "fixer_update.py").is_file() else ()
    out = {n: (files / n).read_bytes() for n in names if (files / n).is_file()} if code else {n.name: n.read_bytes() for n in now.iterdir() if n.is_file()}
    pins = {p.name: p.read_bytes() for p in (now / "pins").iterdir() if p.is_file()}
    for rel in (m.get("promote") or {}).get("pins") or []:
        name = rel.rsplit("/", 1)[-1]
        pins.pop(name, None)
        if (files / rel).is_file():
            pins[name] = (files / rel).read_bytes()
    return {**out, **{"pins/" + n: data for n, data in pins.items()}}


def _promote(gen: str) -> str:
    """After an update that changed the recovery code or the fixed checks stayed: the new recovery code goes through the drills, run and
    judged by the one in charge, and only then takes its place; the old one stays behind it. "" = done, else why the old one
    stays in charge (with the fixed checks he approved); LATER: another check was running, so the next check does it."""
    m = manifest(gen) or {}
    todo = m.get("promote")
    if not todo:
        return ""
    why = ""
    if todo.get("code") and not todo.get("tried"):
        try:
            with Trials(wait=_knob("PROMOTE_WAIT_S", 120)):
                got = _drill().prove({n: d for n, d in _new_kernel(gen).items() if "/" not in n})
            why = "" if got["ok"] else str(got["why"] or "a drill failed")
        except Busy:
            return LATER
        except Exception as e:                           # noqa: BLE001
            why = f"it could not be tried ({type(e).__name__}: {e})"
    if todo.get("code") and not why:
        try:
            name, _ = _freeze(_new_kernel(gen))
        except Exception as e:                           # noqa: BLE001
            why = f"it could not be put in charge ({type(e).__name__}: {e})"
    if (why or not todo.get("code")) and todo.get("pins"):
        name, _ = _freeze(_new_kernel(gen, code=False))
    m.pop("promote")
    k = _load(SELF / "kernel.json", {}) or {}
    m.update(promoted=k.get("now") != m.get("kernel"), kernel=k.get("now"), kernel_why=why[:500])
    _save(GENS / gen / "manifest.json", m)
    if why:
        _log("the recovery code from before stays in charge: " + why)
    return why


def _finish_promoting() -> None:
    """What a power cut right after an install left undone."""
    if not (manifest(current()) or {}).get("promote"):
        return
    lock = Lock("trying the new recovery code")
    if lock.take(wait=5):
        try:
            if journal().get("state") not in IN_FLIGHT and (manifest(current()) or {}).get("state") == "good":
                why, o = _promote(current()), outcome() or {}
                if why and why != LATER:                 # he is told once, with what else he has not been told yet
                    _save(OUTCOME, {**o, "recovery": why} if o.get("result") == "installed" and not o.get("seen") else
                          {"result": "old_recovery", "why": why, "at": time.time(), "seen": False})
        finally:
            lock.release()


def _kernel_back(here: str, to: str) -> None:
    """An update that put new recovery code in charge was undone: that goes back too."""
    want = str((manifest(to) or {}).get("kernel") or "")
    d = SELF / "kernels" / want
    if (manifest(here) or {}).get("promoted") and want and (d / "fixer_update.py").is_file() and want != (_load(SELF / "kernel.json", {}) or {}).get("now"):
        _use_kernel(d, None)
        _log(f"the recovery code of before is in charge again ({want})")


def _talk_as(m: dict) -> None:
    """Which recovery code speaks to the server of this generation: its own, when the one in charge could not (_new_words)."""
    d = SELF / "kernels" / str(m.get("talks") or "")
    other = bool(m.get("talks")) and d.name != HERE.name and (d / "fixer_secure.py").is_file()
    _fx().TALKS = str(d) if other else ""


# ------------------------------------------------------------------ the lock, the journal, the outcome

class Lock:
    """One update or deploy at a time. An operating-system lock on self/update.lock: it is gone the moment its holder
    is, however that process ended, so there is never a stale lock to clear."""

    def __init__(self, who: str = "", place: Path | None = None):
        self.f, self.who, self.place, self.shut = None, who, place, False  # `place`: another file to lock than self/update.lock

    def take(self, wait: float = 0.0) -> bool:
        end = time.monotonic() + wait
        while True:
            try:
                SELF.mkdir(parents=True, exist_ok=True)
                f = open(self.place or LOCK, "a+b")
                if not self.shut:                        # who may read it could hold it
                    self.shut = True
                    _shut(self.place or LOCK)
                try:
                    f.seek(0)
                    if sys.platform == "win32":
                        import msvcrt
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.f = f
                    if self.place:
                        return True
                    try:
                        (SELF / "update.holder").write_text(self.who or "an update", encoding="utf-8")
                    except OSError:
                        pass
                    return True
                except OSError:
                    f.close()
            except OSError:
                pass
            if time.monotonic() >= end:
                return False
            time.sleep(0.5)

    def release(self) -> None:
        if self.f:
            try:
                self.f.close()                           # closing lets go of it
            except OSError:
                pass
            self.f = None


class Busy(Trouble):
    """Another check is running, and this one did not wait for it to end."""


LATER = "later"


class Trials:
    """`with`: held while anything that is not installed yet runs on trial (a check, a test run, a check of a plan's step, the drills of new
    recovery code). They all have one rank, so one could write in the folder of the other: only one such run goes at a time, and with it
    the runs that belong to it, side by side. Another one waits a moment, then says so (Busy). What a program of a project or of the
    terminal can write is not told apart by this: those have a higher rank than a trial."""

    def __init__(self, wait: float | None = None):
        self.lock, self.wait = Lock(place=SELF / "trial.lock"), wait

    def __enter__(self):
        if not self.lock.take(wait=_knob("TRIAL_WAIT_S", 20) if self.wait is None else self.wait):
            raise Busy("another check of Fixer's code is running now; try again when it has ended")
        return self

    def __exit__(self, *_):
        self.lock.release()


def holder() -> str:
    try:
        return (SELF / "update.holder").read_text(encoding="utf-8")[:80]
    except OSError:
        return "an update"


def journal() -> dict:
    """How far the last update got. A journal that is there but cannot be read counts as an update in flight."""
    if not JOURNAL.is_file():
        return {}
    j = _load(JOURNAL)
    return j if isinstance(j, dict) else {"state": "probing", "unreadable": True}


def _note(state: str, **more) -> None:
    j = {} if state == "staged" else journal()
    j.update(state=state, at=time.time(), pid=os.getpid(), **more)
    _save(JOURNAL, j)
    _log(f"{state} " + " ".join(f"{k}={v}" for k, v in more.items() if k != "was"))
    _cut(state)


def outcome() -> dict | None:
    return _load(OUTCOME)


# what an install can end on that no change to the code would put right
CUT_SHORT = "the update was cut short"
NOT_ITS_FAULT = (CUT_SHORT, "not everything could be stopped", "the old server is still the one answering", "a different version answered than the one installed",
                 "the files could not be put in place", "the test message could not be sent", "the updater itself failed")
OUTSIDE_GATES = {"ready", "current"}                     # of a check, the same (what its own run changed on this computer is the change's fault)


def fault_of(o: dict) -> str:
    """What an install that did not stay ended on: "change" = the change itself; "wait" = not the change, and trying again can do; "outside" = not
    the change, and he has to know. Recovery code from before 12-26 writes no "fault"."""
    why = str(o.get("why") or "")
    if o.get("fault") in ("change", "wait", "outside"):
        return o["fault"]
    if o.get("result") == "went_back":
        return "wait" if why.startswith(CUT_SHORT) else "outside" if why.startswith(NOT_ITS_FAULT) else "change"
    return "wait" if why.startswith(("work was still running", "work started while", "the running code was replaced")) else "outside"


def not_the_change(failed: list[dict]) -> bool:
    """Did a check fail only on what no change to the code would put right?"""
    return all(f.get("gate") in OUTSIDE_GATES or f.get("before") or f.get("deployed") for f in failed)


def _outcome(result: str, why: str = "", **more) -> dict:
    """What the chat tells the owner next. result: installed | went_back | not_installed | stuck. `cand`: which candidate it was. `fault`: fault_of."""
    o = {"result": result, "why": why, "at": time.time(), "seen": False, **more}
    if result in ("installed", "went_back") and sealed_as() != str((manifest(current()) or {}).get("seal") or ""):
        o["records"] = "some records could not be turned back into what this version reads; a copy of them is in self/records"
    _save(OUTCOME, o)
    _log(f"outcome {result}: {why}")
    return o


def _tail(p: Path, chars: int = 2500) -> str:
    """The end of the server's log, sealed again for outcome.json (12-24); fixer_self.outcome_note opens it."""
    sec = _fx()._sec()
    try:
        return sec.seal_str(sec.read_log(p)[-chars:])
    except Exception:                                    # noqa: BLE001
        return ""


# ------------------------------------------------------------------ the workbench

def work_files() -> dict[str, Path]:
    d = WORK / "files"
    return {p.relative_to(d).as_posix(): p for p in sorted(d.rglob("*")) if p.is_file()} if d.is_dir() else {}


def work_meta() -> dict:
    m = _load(WORK / "meta.json", {})
    return m if isinstance(m, dict) else {}


def work_read(rel: str) -> str | None:
    p = WORK / "files" / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None


def work_write(rel: str, text: str, outside: bool = False, ask: str = "", by: str = "") -> None:
    """A changed copy. Remembers the hash of the running file it started from (a copy made from code that has since
    been replaced is refused at check time), and whether the chat had read anything from outside by then: that mark is
    never taken off again, only the whole workbench can be thrown away."""
    m = _work_on(rel)
    m["gone"] = [r for r in m.get("gone") or [] if r != rel]
    m["outside"] = bool(m.get("outside")) or bool(outside)
    m.setdefault("by", {})[rel] = by                     # which chat wrote it: another chat does not install it unasked
    m.pop("ask", None)                                   # (the words of a request are not kept: versions before 12-26 did)
    _write(WORK / "files" / rel, text.encode("utf-8"))
    _save(WORK / "meta.json", m)


def _work_on(rel: str) -> dict:
    if ".." in rel or not re.fullmatch(rf"({SUITES}/)?[\w .-]+", rel):
        raise Trouble(f"{rel} is no file of the install's own code")
    m = work_meta()
    base = m.setdefault("base", {})
    if rel not in base:
        base[rel] = _sha(ROOT / rel) if (ROOT / rel).is_file() else None
    return m


def work_drop(rel: str, outside: bool = False, by: str = "") -> None:
    """The next version is without this file (12-26). One that is only on the workbench just goes from there."""
    if rel in NEEDED:
        raise Trouble(f"without {rel} nothing would start, or go back; it can be changed, not deleted")
    m = _work_on(rel)
    (WORK / "files" / rel).unlink(missing_ok=True)
    there = (ROOT / rel).is_file()
    m["gone"] = [*(r for r in m.get("gone") or [] if r != rel), *([rel] if there else [])]
    if there:
        m["outside"] = bool(m.get("outside")) or bool(outside)
        m.setdefault("by", {})[rel] = by
    else:
        m["base"].pop(rel, None)
        (m.get("by") or {}).pop(rel, None)
    _save(WORK / "meta.json", m)


def work_gone() -> list[str]:
    return sorted(work_meta().get("gone") or [])


def work_rels() -> list[str]:
    """Every file the workbench changes, the deleted ones too."""
    return sorted({*work_files(), *work_gone()})


def work_clear() -> None:
    shutil.rmtree(WORK, ignore_errors=True)


def work_digest() -> str:
    """One hash for everything on the workbench: its files, and the packages and services waiting on it. The owner's
    yes is for exactly this; any later change to the workbench needs a new one."""
    h = hashlib.sha256()
    for rel, f in work_files().items():
        h.update(rel.encode() + b"\0" + _sha(f).encode() + b"\n")
    m = work_meta()
    h.update(json.dumps([m.get("bundles") or [], m.get("services") or [], *([work_gone()] if m.get("gone") else [])], sort_keys=True).encode())
    return h.hexdigest()


def work_approve(no_longer=(), here: bool = False, digest: str = "") -> None:
    """The owner said yes to the workbench as it is now, or as it was when it had this `digest`. `no_longer`: the fixed checks he was told no longer hold. `here`: it is good for as
    long as this process runs, and for the checks it starts (a yes to a question of the server's ends with the server)."""
    m = work_meta()
    m["approved"], m["no_longer"] = digest or work_digest(), sorted(no_longer or [])
    m.pop("yes_of", None)
    if here:
        m["yes_of"] = [os.getpid(), _the_wall()._born(os.getpid())]
    _save(WORK / "meta.json", m)


def work_unapprove() -> None:
    """His yes was used, whatever came of it: the same workbench needs a new one."""
    m = work_meta()
    if m.pop("approved", None):
        m.pop("no_longer", None)
        m.pop("yes_of", None)
        _save(WORK / "meta.json", m)


def work_approved() -> bool:
    m = work_meta()
    if not m.get("approved") or m["approved"] != work_digest():
        return False
    if "yes_of" not in m:
        return True
    try:
        pid, born = m["yes_of"]
        return bool(born) and _the_wall()._born(int(pid)) == born       # (a number alone can belong to another process by now)
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ the gates

def _python(windowless: bool = False) -> str:
    if os.environ.get("FIXER_PYTHON"):
        return os.environ["FIXER_PYTHON"]
    for n in (("pythonw.exe", "python.exe") if windowless else ("python.exe",)):
        if (ROOT / "venv" / "Scripts" / n).is_file():
            return str(ROOT / "venv" / "Scripts" / n)
    return sys.executable


def _scratch_env(home: str) -> dict:
    """What candidate code is run with: a throwaway Fixer folder, and no token or key from the owner's environment. What it may
    write is the wall's to say (_run_scratch); it can still read every file the owner can, and reach the network."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("FIXER_") and not re.search(r"TOKEN|SECRET|API_?KEY|PASSWORD", k, re.I)}
    # no package index either: what is checked must not be able to add a package on the side (add_packages is the way)
    # its temporary files go into the throwaway folder as well, so they are gone with it (12-24: 522 folders were left behind)
    return {**env, "FIXER_HOME": home, "TEMP": home, "TMP": home, "FIXER_COMFY": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
            "UV_CACHE_DIR": os.path.join(home, "uv"), "UV_OFFLINE": "1", "PIP_NO_INDEX": "1", "FIXER_GPU_VIDEO": "0"}       # nor open the card's video encoder


def _end(job) -> None:
    """Ends everything in a job and waits until it is gone (a job that only closes ends its processes a moment later)."""
    import ctypes
    if not job.h:
        return
    job.terminate()
    count, end = (ctypes.c_uint32 * 12)(), time.monotonic() + 15          # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    while job._k.QueryInformationJobObject(ctypes.c_void_p(job.h), 1, ctypes.byref(count), 48, None) and count[10] \
            and time.monotonic() < end:                                   # [10]: processes still in it
        time.sleep(0.05)
    job.close()


def _the_wall():
    """fixer_wall.py from beside this file, working on this install."""
    _fx()                                                # (the folder of this code is on the path from here on)
    import fixer_wall
    fixer_wall.HOME = ROOT
    return fixer_wall


def _run_scratch(args: list[str], cwd: Path, limit: float, bundles=(), rooms=()) -> tuple[bool, str]:
    """Runs code the chat wrote, behind the wall (fixer_wall.TRIAL): it can write in `cwd`, the `rooms` and a throwaway Fixer folder, and
    nowhere else on this PC. Low priority, with the candidate's package bundles in reach. What it started ends with it. Without
    the wall it is not run. (ok, what it printed). The output goes to a file: a pipe stays open for as long as anything it
    started holds on to it."""
    gate = _tmp("fixer-gate-")
    home = gate / "home"                                 # (checks put things beside their folder too: that is the gate)
    home.mkdir()
    env = _scratch_env(str(home))
    if bundles:
        env["PYTHONPATH"] = os.pathsep.join(str(SITE / b) for b in reversed(list(bundles)))      # (the newest first, as in _use_bundles)
    try:
        wall = _the_wall()
        if why := wall.ready():
            return False, f"FAIL: not run: {why}"
        for d in (gate, cwd, *rooms):
            wall.open_trial(d)
        with tempfile.TemporaryFile(dir=SELF / "tmp") as out:
            with wall.start([_python(), *args], cwd, env, stdout=out.fileno(), rank=wall.TRIAL) as run:
                rc = run.wait(limit)
            out.seek(0)
            return rc == 0, out.read().decode("utf-8", "replace") + ("" if rc is not None else f"\nstill running after {limit:.0f} s: stopped")
    except Exception as e:                               # noqa: BLE001 - (wall.Off among them) what can't be run has not passed
        return False, f"FAIL: could not run: {e}"
    finally:
        shutil.rmtree(gate, ignore_errors=True)


def _why(out: str) -> str:
    lines = [x for x in out.splitlines() if x.strip()]
    hits = [x for x in lines if re.search(r"FAIL|Error|Traceback|stopped", x)]
    return "\n".join((hits[:10] + lines[-6:]) if hits else lines[-10:])[:1800]


def _top_nodes(tree) -> dict[str, list]:
    """Every name that is set at the top level of a file (also inside an if, try or with there), and the statements that set it."""
    out: dict[str, list] = {}

    def look(body) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.setdefault(node.name, []).append(node)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    for x in ast.walk(t):
                        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                            out.setdefault(x.id, []).append(node)
            else:
                for part in ("body", "orelse", "finalbody"):
                    look(getattr(node, part, []))
                for h in getattr(node, "handlers", []):
                    look(h.body)
    look(tree.body)
    return out


def _top(source: bytes) -> dict[str, str]:
    """The top-level definitions of a Python file, each as its syntax tree (so spacing and comments do not count)."""
    return {n: "\n".join(map(ast.dump, nodes)) for n, nodes in _top_nodes(ast.parse(source)).items()}


def _read_names(nodes: list) -> set[str]:
    """The names these definitions read, without those that are their own (arguments, what they set themselves)."""
    out: set[str] = set()
    for node in nodes:
        for part in node.body + node.decorator_list + node.bases if isinstance(node, ast.ClassDef) else [node]:
            read, own, wide = set(), set(), set()
            for x in ast.walk(part):
                if isinstance(x, ast.Name):
                    (read if isinstance(x.ctx, ast.Load) else own).add(x.id)
                elif isinstance(x, ast.arg):
                    own.add(x.arg)
                elif isinstance(x, ast.Global):
                    wide.update(x.names)
            out |= (read | wide) - (own - wide if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef)) else set())
    return out


def _parts(node) -> list:
    """Every name on the way to what is set: m.Keys.get -> get, Keys, m; globals()["Keys"] -> Keys."""
    out = []
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        out.append(node.attr if isinstance(node, ast.Attribute) else getattr(node.slice, "value", None))
        node = node.value
    return [*out, getattr(node, "id", None)]


def _rebinds(source: bytes, names: set[str], own=(), held: bool = False) -> dict[tuple[str, str], int]:
    """How often a file binds one of these names, counted by (name, how): a def or class of that name anywhere, an
    assignment to it (also += and through global), setting it or anything on it from outside (module.NAME = ...,
    NAME.method = ..., globals()["NAME"] = ..., setattr(x, "NAME", ...), x.update(NAME=...)), or, in the file whose part it
    is (`own`), an import that takes the name; with `held` also a call that changes what the name holds (NAME.clear(), vars(NAME).update(...)).
    A name in MARKS counts wherever it is named: "_approved" as a key, in update(), setdefault() or dict(...). An owner-only part that is left as it is but replaced from somewhere else
    shows up as one more of these. Not seen: exec, and a name that is put together while running."""
    n: dict[tuple[str, str], int] = {}
    for node in ast.walk(ast.parse(source)):
        hits: list = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            hits = [node.name]
        elif isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            hits = _parts(node)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("setattr", "delattr") and len(node.args) > 1:
            hits = [getattr(node.args[1], "value", None), *_parts(node.args[0])]
        elif isinstance(node, ast.Call):
            does = getattr(node.func, "attr", "")
            hits = [k.arg for k in node.keywords if does == "update" or k.arg in MARKS]
            if held and does in _CHANGERS:
                on = node.func.value
                while isinstance(on, ast.Call) and on.args:            # vars(X).update(...), getattr(X, "y").clear()
                    on = on.args[0]
                hits += _parts(on)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in MARKS:
            hits = [node.value]
        elif isinstance(node, ast.alias):
            hits = list(own) if node.name == "*" else [x for x in [(node.asname or node.name).split(".")[0]] if x in own]
        for hit in {h for h in hits if isinstance(h, str) and h in names}:
            key = (hit, type(node).__name__)
            n[key] = n.get(key, 0) + 1
    return n


def _dists() -> set[str]:
    """What is installed in this install's venv, by name and version."""
    sp = _site_packages()
    return {p.name for p in sp.glob("*.dist-info")} if sp.is_dir() else set()


def _run_bed(code: dict[str, bytes], pins: dict[str, bytes], bed: Path) -> None:
    """A folder the suites can run in: the suites, the code over them (a suite's file of the same name never stands in for
    the code it tests), the frozen pinned suites on top. All from memory: what is read before anything runs is what every
    run gets, whatever happens on disk meanwhile."""
    bed.mkdir(parents=True, exist_ok=True)
    for rel in sorted(code, key=lambda r: "/" not in r):
        (bed / rel.rsplit("/", 1)[-1]).write_bytes(code[rel])
    for name, data in pins.items():
        (bed / name).write_bytes(data)


_SUITE = re.compile(r"(.*_test|test_.*)[.]py")
_ENDED = re.compile(r"\d+ (checks|passed), 0 failed\b.*|(\d+)/\2 passed\b.*|(ok|OK)( \(.*\))?"
                    r"|=* ?\d+ passed(, \d+ (skipped|deselected|xfailed|warnings?))* in [\d.]+s( \(.*\))? ?=*")   # unittest's OK, pytest's last line


_NO_COUNT = "FAIL: it ended without its count"


def failed_before(name: str, out: str, installed: dict, pins: dict, limit: float, bundles=()) -> bool:
    """Did this suite, which now fails and says `out`, fail before the change too? One that never had a count is not taken for one that failed:
    what fails now must have failed in the same way."""
    return not _in_bed(installed, pins, [name], limit, bundles, counted=_NO_COUNT in out)[0]


def _says_passed(out: str) -> bool:
    """Does it end with the count of a suite that ran to its end, and none failed ("12 checks, 0 failed", "12 passed, 0 failed", "13/13 passed", "ok", unittest's "OK", pytest's "3 passed in 0.1s")?"""
    return any(_ENDED.fullmatch(x) for x in [x.strip() for x in out.splitlines() if x.strip()][-3:])


def _in_bed(code: dict, pins: dict, args: list[str], limit: float, bundles=(), counted: bool = True) -> tuple[bool, str]:
    """One run in a fresh folder of its own (_run_bed), which must still hold the same code when it ends. A suite has passed when it ends with
    exit code 0 and with its own count (_says_passed): code that ends the process half way through is no pass. That raises the
    bar and no more: the code under test runs in the suite's process, so code that sets out to print that line can. `counted` False: the
    exit code alone."""
    bed = _tmp("fixer-bed-")
    try:
        _run_bed(code, pins, bed)
        names = managed(bed)
        laid = _digest(bed, names)
        ok, out = _run_scratch(args, bed, limit, bundles)
        if counted and ok and _SUITE.fullmatch(args[0]) and not _says_passed(out):
            ok, out = False, out + f"\n{_NO_COUNT}. A suite ends with a line such as \"12 checks, 0 failed\""
        return (ok, out) if _digest(bed, names) == laid else (False, "FAIL: the code it ran on was changed while it ran\n" + out)
    finally:
        shutil.rmtree(bed, ignore_errors=True)


def _tree(files: Path) -> dict[str, str]:
    """What running the checks must leave as it is, each file with its hash: the candidate, the recovery code with the pinned
    checks, the saved generations, the installed code, what names the ones in use, and what Python runs at every start."""
    look = [p for d in (files, *GENS.glob("*/files"), SELF / "converters") for p in d.rglob("*") if "__pycache__" not in p.parts]
    look += [p for d in _fixed_places() for p in d.rglob("*")]       # (there, compiled copies too: see hold_fixed)
    look += [p for p in ROOT.glob("*.cmd")]
    look += [ROOT / rel for rel in managed()] + [SELF / n for n in ("kernel.json", "current.json", "services.json", "start.pyw")]
    look += [*_site_packages().glob("*.pth"), *_site_packages().glob("*.py")]
    out = {}
    for p in look:
        try:
            if p.is_file():
                out[str(p)] = _sha(p)
        except OSError:
            out[str(p)] = "unreadable"
    return out


class Placing:
    """`with`: held while something is put into _fixed_places, and while the checks look at them or put them back (12-26: a check run that
    ended just after a deploy took the copy the deploy had just kept away again). done(): something new was put there on purpose, so a
    run that began before it puts nothing back."""

    def __enter__(self):
        self.lock = Lock(place=SELF / "fixed.lock")
        if not self.lock.take(wait=_knob("PLACING_S", 120)):
            raise Trouble("the recovery code and the kept deploys are in use")
        return self

    def __exit__(self, *_):
        self.lock.release()

    @staticmethod
    def now() -> str:
        return str((_load(SELF / "fixed.json", {}) or {}).get("now") or "")

    @staticmethod
    def done() -> None:
        _save(SELF / "fixed.json", {"now": new_id()})


def _fixed_places() -> tuple[Path, ...]:
    """What no check may touch and what is put back if one did: the recovery code, and the copies of the owner's last deploys."""
    return SELF / "kernels", SELF / "anchor"


def hold_fixed() -> dict[str, bytes]:
    """All of _fixed_places, and the files that start Fixer and the way back, read before anything of a change runs. Compiled copies
    there go first: recovery code leaves none and reads none (fresh_python), so one that is there later was planted."""
    with Placing():
        _by_itself([["", str(x)] for top in _fixed_places() if top.is_dir() for x in top.rglob("__pycache__")])
        return {"": Placing.now().encode(), **{
            str(p): p.read_bytes() for p in [*(p for d in _fixed_places() for p in d.rglob("*")), *ROOT.glob("*.cmd"), SELF / "start.pyw"] if p.is_file()}}


def _by_itself(todo: list) -> None:
    """[[from, to]] moved, [["", what]] deleted, by a process of its own: the server itself may not write to the kept deploys."""
    if todo:
        subprocess.run([_python(), "-I", "-S", "-c", "import json, os, shutil, sys\nfor src, dst in json.load(sys.stdin):\n    if src:\n"
                        "        os.makedirs(os.path.dirname(dst), exist_ok=True)\n        os.replace(src, dst)\n    elif os.path.isdir(dst):\n"
                        "        shutil.rmtree(dst, ignore_errors=True)\n    elif os.path.lexists(dst):\n        os.remove(dst)\n"],
                       input=json.dumps(todo).encode(), timeout=120, creationflags=NO_WINDOW if sys.platform == "win32" else 0)


def put_fixed_back(touched, held: dict[str, bytes]) -> list[str]:
    """What running the checks changed there goes back to how it was, or everything later would run on what is there now. Returns what
    of `touched` the checks have to answer for: not what a deploy put there meanwhile, which stays."""
    try:
        with Placing():
            if Placing.now().encode() != held.get("", b""):
                ours = [str(d) for d in (*_fixed_places(), *(SELF / n for n in ("kernel.json", "start.pyw")))]
                return [p for p in touched if not p.lower().endswith(".cmd") and not any(p == o or p.startswith(o + os.sep) for o in ours)]
            _put_fixed_back(touched, held)
    except Trouble as e:
        _log(f"what the checks changed was not put back: {e}")
    return list(touched)


def _put_fixed_back(touched, held: dict[str, bytes]) -> None:
    k, tmp, todo = _load(SELF / "kernel.json", {}) or {}, _tmp("fixer-put-"), []
    for p in map(Path, touched):
        kernel = next((x for x in p.parents if x.parent == SELF / "kernels"), None)
        if kernel is not None and kernel.name not in (k.get("now"), k.get("before")):
            continue                                     # (a deploy cleared that kernel away)
        if str(p) in held:
            (tmp / str(len(todo))).write_bytes(held[str(p)])
            todo.append([str(tmp / str(len(todo))), str(p)])
        elif any(top in p.parents for top in _fixed_places()):
            todo.append(["", str(p)])
    # nor does a planted cached copy stay
    _by_itself(todo + [["", str(x)] for top in _fixed_places() if top.is_dir() for x in top.rglob("__pycache__")])
    shutil.rmtree(tmp, ignore_errors=True)


def _reads(rel: str, data: bytes) -> str:
    """"" or what is wrong with a file that is not Python, looked at without running it."""
    try:
        text = data.decode("utf-8-sig")
        if rel.lower().endswith(".json"):
            json.loads(text)
        elif rel.lower().endswith(".ps1"):
            tmp = _tmp("fixer-ps1-")
            try:
                (tmp / "it.ps1").write_bytes(data)
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "$e=$null;$t=$null;[void][Management.Automation.Language.Parser]::"
                                    "ParseFile($env:FIXER_PARSE,[ref]$t,[ref]$e);$e|%{\"line $($_.Extent.StartLineNumber): $($_.Message)\"}"],
                                   capture_output=True, timeout=60, env={**os.environ, "FIXER_PARSE": str(tmp / "it.ps1")}, creationflags=NO_WINDOW)
                return r.stdout.decode("utf-8", "replace").strip()[:300]
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"[:300]
    return ""


def check() -> dict:
    """_check, one at a time (Trials). {"busy": True, ...}: another one was running, so nothing was tried."""
    _finish_promoting()
    trials = Trials()
    try:
        return _check(trials)
    except Busy as e:
        return {"ok": False, "busy": True, "failed": [{"gate": "ready", "name": "the checks", "why": str(e)}]}
    finally:
        trials.__exit__()


def _check(trials: Trials) -> dict:
    """The workbench through the gates. {"ok", "candidate", "changed", "failed": [{"gate", "name", "why"}], "took", ...}.
    Installs nothing; a candidate that passes can be handed to apply. A workbench marked "outside" is parsed and
    compared but never run, and never passes, until he said yes to it. One that changes what guards Fixer runs, and then waits for his
    yes as well: "needs_approval", with "deep" (deep_parts) and "no_longer" (the fixed checks it changes and that no longer hold)."""
    t0 = time.time()
    work, meta = work_files(), work_meta()
    cand = new_id()
    cdir, failed, changed, already, seal, talks = CANDS / cand, [], [], [], "", False
    outside, deep, no_longer = bool(meta.get("outside")), deep_parts(), []
    fresh = [b for b in meta.get("bundles") or [] if (SITE / b / "bundle.json").is_file()]   # approved, not yet in use
    bundles = [*installed_bundles(), *(b for b in fresh if b not in installed_bundles())]
    added = [s for s in meta.get("services") or [] if isinstance(s, dict)]                   # approved, not yet running
    services = [s for s in running_services() if s.get("name") not in {a.get("name") for a in added}] + added

    def done(ok: bool, **more) -> dict:
        res = {"ok": ok, "candidate": cand, "changed": changed, "failed": failed, "already_failing": already,
               "outside": outside, "packages": bundle_packages(fresh), "services": [s.get("name") for s in added],
               "deep": deep, "no_longer": no_longer, "not_run": untested(), "took": round(time.time() - t0, 1), **more}
        if ok:
            _save(cdir / "checked.json", {"digest": digest, "base": base, "changed": changed,
                                          "bundles": bundles, "base_bundles": base_bundles, "services": services,
                                          "new_services": [s.get("name") for s in added], "seal": seal, "talks": talks,
                                          "packages": bundle_packages(fresh), "at": time.time()})
        else:
            shutil.rmtree(cdir, ignore_errors=True)
        _log(f"check {cand}: {'passed' if ok else 'failed ' + ', '.join(f['name'] for f in failed)} ({res['took']} s)")
        return res

    if kernel_dir() is None or pins_dir() is None:
        failed.append({"gate": "ready", "name": "self-update", "why": "it is not set up on this computer yet: the owner "
                       "deploys once with fixerctl deploy --kernel"})
        return done(False)
    files = cdir / "files"
    for rel in managed():
        _write(files / rel, (ROOT / rel).read_bytes())
    for rel, src in [*work.items(), *((r, None) for r in work_gone())]:
        no = usable(rel)
        if no:
            failed.append({"gate": "mine to change", "name": rel, "why": no})
            continue
        now = _sha(ROOT / rel) if (ROOT / rel).is_file() else None
        if meta.get("base", {}).get(rel) != now:
            failed.append({"gate": "current", "name": rel, "why": "the running file was replaced after this copy was made "
                           "from it; read it again and make the change again"})
            continue
        if src is None:
            (files / rel).unlink(missing_ok=True)
            changed.append(rel)
            continue
        data = src.read_bytes()
        if not (files / rel).is_file() or (files / rel).read_bytes() != data:
            _write(files / rel, data)
            changed.append(rel)
    if failed:
        return done(False)
    if not changed and not fresh and not added:
        return done(False, nothing=True)
    if deep and not _anchored():
        failed.append({"gate": "ready", "name": "the way back", "why": "a change to what guards Fixer needs a kept deploy to go back to, and there is none "
                       "yet: he deploys once with the server on (fixerctl deploy --kernel)"})
        return done(False)
    for s_ in services:                                  # a service's script is part of the code that is installed
        script = str(s_.get("script"))
        if script.startswith("tools/"):
            tool = tool_file(script)
            if s_ in added and (tool is None or _sha(tool) != s_.get("sha")):
                failed.append({"gate": "service", "name": str(s_.get("name")), "why": f"{script} is gone, or another file than the one he said yes to; ask again"})
        elif script not in managed(files):
            failed.append({"gate": "service", "name": str(s_.get("name")), "why": f"its script {script} is not part of my code"})
    if failed:
        return done(False)
    for rel in changed:                                  # it reads right
        if not (files / rel).is_file():
            continue
        try:
            if rel.endswith(".py"):
                _top((files / rel).read_bytes())
            elif why := _reads(rel, (files / rel).read_bytes()):
                failed.append({"gate": "parses", "name": rel, "why": why})
        except (SyntaxError, ValueError) as e:
            failed.append({"gate": "parses", "name": rel, "why": f"line {getattr(e, 'lineno', '?')}: {getattr(e, 'msg', e)}"})
    if failed:
        return done(False)
    if outside and not work_approved():                  # written after outside text: not run or installed without his yes
        return done(False, needs_approval=True)          # (or without the word of the server, which gives it when Ask After Web is off)
    try:
        trials.__enter__()                               # from here on it runs
    except Busy:
        shutil.rmtree(cdir, ignore_errors=True)
        raise
    fixed = hold_fixed()
    venv_before, before, pins = _dists(), _tree(files), pins_dir()
    # everything a run is made from is read here, before anything of the candidate's has run: a file that it changes and
    # puts back later reaches no run, and what a pass names (the digests) is what the runs were made from
    code = {rel: (files / rel).read_bytes() for rel in managed(files)}
    installed = {rel: (ROOT / rel).read_bytes() for rel in managed()}
    pinned = {p.name: p.read_bytes() for p in pins.iterdir() if p.is_file()}
    digest, base, base_bundles = _digest(files), _digest(ROOT), installed_bundles()

    def left_alone() -> bool:
        """After anything of the candidate's has run: everything outside its own folder is as it was. The recovery code and
        its pinned checks are put back, or every later check would run on what is there now."""
        after = _tree(files)
        touched = put_fixed_back(sorted(p for p in {*before, *after} if before.get(p) != after.get(p)), fixed)
        if touched:
            failed.append({"gate": "left alone", "name": "files outside the checks", **({"deployed": True} if Placing.now().encode() != fixed.get("", b"") else {}), "why": "these changed while the checks ran, "
                           "which must touch nothing but their own folder (or the owner deployed just then): "
                           + ", ".join(os.path.relpath(p, ROOT) for p in touched)[:600] + "; tell the owner exactly this"})
        return bool(touched)

    if "fixer_desktop.py" in code:                       # it boots
        ok, out = _in_bed(code, pinned, ["-u", "fixer_desktop.py", "--selfcheck"], _knob("SELFCHECK_S", 180), bundles)
        if not ok:
            failed.append({"gate": "starts", "name": "fixer_desktop.py --selfcheck", "why": _why(out)})
        if left_alone() or not ok:                       # nothing it left behind is there when the checks run
            return done(False)
    if STORES & set(changed):                            # today's records must still open after going back
        how = _drill().sealing(code, installed, bundles, base_bundles)
        if how.get("why"):
            failed.append({"gate": "sealing", "name": "the records", "why": how["why"]})
        seal = "new" if how.get("converter") else ""
        if left_alone() or how.get("why"):
            return done(False)
    names = {rel.rsplit("/", 1)[-1] for rel in code} | set(pinned)
    suites = sorted(n for n in names if re.fullmatch(r".*_test[.]py|test_.*[.]py", n) and n not in NOT_SUITES | NOT_WALLED
                    and (deep or n not in DEEP_SUITES))
    # a fixed check that is changed runs as it was frozen, and as it is now
    touched = {r.rsplit("/", 1)[-1] for r in changed} & PINNED
    mine = {n: code[f"{SUITES}/{n}"] for n in touched if f"{SUITES}/{n}" in code}
    about = lambda n: n in touched or any(re.search(rf"\b{t[:-3]}\b", pinned.get(n, b"").decode("utf-8", "replace")) for t in touched)  # noqa: E731
    limit, at_once = _knob("SUITE_S", 900), int(_knob("AT_ONCE", 4))
    bad = []
    # the checks still pass, each in a folder of its own. The pinned ones first: no suite the change can write runs beside them or has run before them
    for group in ([n for n in suites if n in PINNED], [n for n in suites if n not in PINNED]):
        ran = lanes(lambda n: _in_bed(code, pinned, [n], limit, bundles), group, at_once)
        bad += [(n, out) for n, (ok, out) in zip(group, ran) if not ok]
        if left_alone():
            break
    again = [n for n in suites if n in PINNED and about(n) and (n in mine or n not in touched)] if not any(f["gate"] == "left alone" for f in failed) else []
    for n, (ok, out) in zip(again, lanes(lambda n: _in_bed(code, {**{k: v for k, v in pinned.items() if k not in touched}, **mine}, [n], limit, bundles), again, at_once)):
        if not ok:
            failed.append({"gate": "check", "name": n, "why": "as you changed it: " + _why(out)})
    no_longer = sorted(n for n, _ in bad if n in PINNED and about(n))
    bad = [(n, out) for n, out in bad if n not in no_longer]
    here = {rel.rsplit("/", 1)[-1] for rel in installed}
    for name, out in bad:                                # was it failing before the change too? then it is not this change
        too = name in here and failed_before(name, out, installed, pinned, limit, base_bundles)
        if too and name not in PINNED:
            already.append(name)
        else:                                            # (a pinned check is never excused: it could hide what the change broke)
            failed.append({"gate": "pinned check" if name in PINNED else "check", "name": name, **({"before": True} if too else {}), "why": _why(out) + (
                "\nIt fails on the version that is running too, and this check must pass: tell the owner exactly this" if too else
                "\nIf the change means that this check no longer fits, change the check too: he is then told that it no longer holds, and asked"
                if name in PINNED and deep else "")})
    if not any(f["gate"] == "left alone" for f in failed):
        left_alone()
    moved = sorted(venv_before ^ _dists())
    if moved:                                            # something the checks ran installed or removed a package
        failed.append({"gate": "packages", "name": "the venv", "why": "running the checks changed what is installed in my "
                       "Python (" + ", ".join(moved)[:300] + "). Packages are only ever added with add_packages, which the "
                       "owner approves; tell him exactly this"})
    talks = _new_words(set(changed), installed, code, seal)
    if not failed and (deep or no_longer) and not (work_approved() and set(no_longer) <= set(work_meta().get("no_longer") or [])):
        return done(False, needs_approval=True, suites=len(suites))
    return done(not failed, suites=len(suites))


def _anchored() -> bool:
    back = _way_back()
    return bool(back) and any(back.whole(a) for a in back.listed())


def _new_words(changed: set, installed: dict, code: dict, seal: str) -> bool:
    """May the recovery code in use no longer be able to open the door of the new version, or read its key? Then the new recovery code
    is tried before anything is installed, and only talks for the old one (apply)."""
    if not {"fixer_probe.py", "pair.py", "fixer_secure.py"} & changed:
        return False
    if seal or _const(code.get("fixer_secure.py", b""), "STYLE") != _const(installed.get("fixer_secure.py", b""), "STYLE"):
        return True
    return "fixer_desktop.py" in changed and bool(DOOR & set(part_changes("fixer_desktop.py", code["fixer_desktop.py"], installed.get("fixer_desktop.py"))[0]))


# ------------------------------------------------------------------ stopping, starting, proving

def _drill():
    """fixer_drill.py from beside this file, working on this install."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import fixer_drill
    fixer_drill.fu = sys.modules[__name__]
    return fixer_drill


def _me() -> set:
    return {os.getpid(), os.getppid()}


def _was() -> dict:
    """What was running before we touch anything: that is what must be running afterwards."""
    fx = _fx()
    st = fx.state(PORT)
    return {"tray": bool(fx.single_held(_mutex())), "server": st is not None or fx.port_open(PORT),   # hung counts as on
            "pid": (st or {}).get("pid")}


def _stop_all() -> bool:
    """Server, engines and every tray of this install, through the one stop routine. True when nothing is left."""
    fx, me = _fx(), _me()
    rep = fx.stop_everything(ROOT, PORT, protect=me, say=_log)
    rows = fx.process_rows(ROOT)
    trays = fx.find_trays(me, rows or [])
    for t in trays:
        fx.kill_tree(t["pid"])
    if trays:
        time.sleep(1)
        for d in fx.find_leftovers(ROOT, me):            # a tray's end closes its job: catch what is still there
            fx.kill_tree(d["pid"])
        rows = fx.process_rows(ROOT)
    end = time.monotonic() + 10
    while fx.single_held(_mutex()) and time.monotonic() < end:
        time.sleep(0.5)
    ok = bool(rep.get("ok")) and rows is not None and not fx.find_trays(me, rows) and not fx.single_held(_mutex())
    _log(f"stopped ok={ok} polite={rep.get('polite')} forced={rep.get('forced')} remaining={rep.get('remaining')}")
    return ok


def _spawn(exe: str, args: list, cwd: Path, must_escape: bool = False) -> int | None:
    """A process that outlives the caller. The real install: through CIM, which puts it outside the caller's job
    objects (must_escape: nothing else will do, because the caller is about to be stopped). A test install (another
    folder, port or mutex) is started directly so that it inherits those, which a CIM start would not pass on."""
    fx = _fx()
    if _plain():
        method, pid = fx.launch_detached(exe, args, cwd, say=_log)
        if must_escape and method != "cim":
            if pid:
                fx.kill_tree(pid)
            return None
        return pid
    for flags in (NO_WINDOW | 0x00000200 | 0x01000000, NO_WINDOW | 0x00000200):   # hidden console, own group, (out of the job).
        # Not DETACHED_PROCESS: with no console at all, the venv python's real child gets a new, visible one
        try:
            return subprocess.Popen([str(exe)] + [str(a) for a in args], cwd=str(cwd), creationflags=flags, close_fds=True,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid
        except OSError as e:
            _log(f"start refused: {e}")
    return None


def spawn_kernel(command: list[str]) -> int:
    """For the server: starts a command of the FROZEN kernel in a process that the coming stop cannot take with it.
    Raises Trouble (and nothing has been touched) when that cannot be had."""
    k = kernel_dir()
    if k is None:
        raise Trouble("self-update is not set up on this computer yet")
    pid = _spawn(_python(True), [*fresh_python(), k / "fixer_update.py", "--home", ROOT, "--port", PORT, "--mutex", _mutex(), *command],
                 ROOT, must_escape=True)
    if pid is None:
        raise Trouble("the updater could not be started outside Fixer itself, so nothing was changed")
    return pid


def _start(on: bool | None = None, extra=()) -> bool:
    """One tray, if none is running. on=True: with the server on whatever its own setting; on=False: with it off;
    None: the tray's own setting decides (a start at login). True when a tray holds the mutex."""
    fx = _fx()
    if fx.single_held(_mutex()):
        return True
    tray = ROOT / "tray.py"
    if not tray.is_file():
        return False
    flag = [] if on is None else ["--on"] if on else ["--no-autostart"]
    if _spawn(_python(True), [tray, *flag, *extra], ROOT) is None:
        return False
    end = time.monotonic() + _knob("TRAY_S", 120 if on is None else 40)
    while time.monotonic() < end:
        if fx.single_held(_mutex()):
            return True
        time.sleep(0.5)
    return False


def _probe() -> tuple[bool, str]:
    """The real proof, from frozen code: a sealed chat through /v1, the way the phone sends it (fixer_probe.py)."""
    k = Path(_fx().TALKS) if getattr(_fx(), "TALKS", "") else kernel_dir()
    probe = (k / "fixer_probe.py") if k else None
    if not probe or not probe.is_file():                 # only a test install goes without one
        return (False, "the frozen recovery code has no probe (deploy --kernel)") if _plain() else (True, "")
    limit = _knob("DEEP_S", 420)
    try:
        r = subprocess.run([_python(), *fresh_python(), str(probe), "--home", str(ROOT), "--port", str(PORT)], capture_output=True,
                           timeout=limit + 30, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "FIXER_PROBE_S": str(int(limit))},
                           creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        got = next((json.loads(x) for x in reversed(r.stdout.splitlines()) if x.strip().startswith("{")), None)
    except subprocess.TimeoutExpired:
        return False, f"a real chat message got no answer within {limit:.0f} s"
    except Exception as e:                               # noqa: BLE001
        return False, f"the test message could not be sent ({type(e).__name__})"
    if isinstance(got, dict) and got.get("ok") is True:
        return True, ""
    return False, "a real chat message, sent the way the phone sends it, failed: " + str((got or {}).get("why") or
                                                                                      r.stderr[-300:] or "no answer")[:500]


def _healthy(gen: str, deep: bool, was: dict) -> tuple[bool, str]:
    """Is it back? (ok, why not). A NEW server process must answer /local/state; `deep` then has it pass its own
    /local/health and the real chat probe, which allows for a cold model load."""
    fx = _fx()
    if not was.get("server"):
        return (True, "") if fx.single_held(_mutex()) else (False, "the tray did not stay up")
    boot = _knob("BOOT_S", 120)
    end, st = time.monotonic() + boot, None
    while time.monotonic() < end:
        st = fx.state(PORT)
        if st is not None:
            break
        time.sleep(1)
    if st is None:
        return False, f"the server did not answer within {boot:.0f} s"
    if was.get("pid") and st.get("pid") == was.get("pid"):
        return False, "the old server is still the one answering"
    if st.get("gen") not in (None, gen):
        return False, "a different version answered than the one installed"
    if not deep:
        return True, ""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/local/health", data=b"{}", method="POST",
                                     headers={"X-Fixer-Local": "1", "Content-Type": "application/json", **_fx().local_headers()})
        with urllib.request.urlopen(req, timeout=_knob("HEALTH_S", 120)) as r:
            got = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return False, f"its self-test is missing or failed to run (HTTP {e.code})"
    except Exception as e:                               # noqa: BLE001
        return False, f"it stopped answering during its self-test ({type(e).__name__})"
    if not (isinstance(got, dict) and got.get("ok") is True):
        return False, "its self-test failed: " + str((got or {}).get("why") or "no reason given")[:600]
    return _probe()


def _wait_idle(secs: float) -> bool:
    """Until nothing is being made, lined up or answered (twice in a row), or the server is not running at all."""
    fx = _fx()
    end, calm, silent = time.monotonic() + secs, 0, None
    held_end = time.monotonic() + min(secs, _knob("HELD_S", 600))
    while True:
        st = fx.state(PORT)
        if st is None and not fx.port_open(PORT):
            return True
        # "held": answers and pictures that are finished but the phone has not collected; a restart loses them, so they
        # are waited for too, though not for ever (a phone that is off would otherwise hold every update up)
        # "stopping": answers he stopped whose tool has not let go yet; they count as chatting no more, but still write
        waiting_for_phone = bool(st and st.get("held")) and time.monotonic() < held_end
        calm = calm + 1 if st is not None and not (st.get("busy") or st.get("waiting") or st.get("chatting") or st.get("stopping")
                                                  or waiting_for_phone) else 0
        if calm >= 2:
            return True
        # a server that holds the port but has stopped answering is making nothing: a hung version must stay undoable
        silent = None if st is not None else silent or time.monotonic()
        if silent and time.monotonic() - silent > _knob("HUNG_S", 30):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(_knob("CALM_S", 2))


def _keep_sealed(gen: str) -> None:
    """The pairing and other sealed files, byte for byte and never opened, for the minutes an update is on trial: new
    code may rewrite them at start in a way only it can read."""
    for rel in SEALED:
        there = _fx()._sec().at(ROOT, rel)
        if there.is_file():
            _write(GENS / gen / "sealed" / rel, there.read_bytes())


def _put_sealed(gen: str | None) -> None:
    d = GENS / str(gen) / "sealed"
    for rel in SEALED if gen and d.is_dir() else ():
        there = _fx()._sec().at(ROOT, rel)
        if (d / rel).is_file() and (not there.is_file() or there.read_bytes() != (d / rel).read_bytes()):
            _write(there, (d / rel).read_bytes())
            _log(f"put {rel} back as it was before the update")


def _drop_sealed(gen: str | None) -> None:
    if gen:
        shutil.rmtree(GENS / gen / "sealed", ignore_errors=True)


# ------------------------------------------------------------------ changing generation, and going back

def _go(to: str, frm: str | None, was: dict, deep: bool) -> tuple[bool, str]:
    _note("swapping", gen=to, prev=frm, was=was)
    if not _stop_all():
        return False, "not everything could be stopped"
    if was.get("pid") and not _fx().pid_alive(was["pid"]):
        was = {**was, "pid": None}                       # (it is gone: Windows may give the new server its number)
    put(to)
    _set_current(to)
    _note("probing")
    if not was.get("tray"):
        return True, ""                                  # nothing was running: the files are in place, and that is all
    if not _start(on=bool(was.get("server"))):
        return False, "the tray did not start"
    return _healthy(to, deep, was)


def _chain(prev: str | None) -> list[str]:
    """Where to go back to, in order: the generation before, then the last one the owner deployed. After those, _last_ways."""
    return [g for g in dict.fromkeys([prev, owner_gen()]) if g and gen_ok(g) and not _without_vpn(g)]


def _last_ways(tried: list[str]):
    """After _chain: the copies of the owner's last proven deploys that nothing in a chat can write (fixer_anchor.py), each made a
    generation again when its turn comes. One that is what was tried already is passed over."""
    back, seen = _way_back(), [(manifest(g) or {}).get("files") for g in tried]
    for a in back.listed() if back else []:
        try:
            files = (back.read(a) or {}).get("files")
            if files not in seen and not (_vpn_on() and "fixer_tunnel.py" not in (files or {})):
                yield back.as_generation(a)
        except Exception as e:                           # noqa: BLE001
            _log(f"the kept deploy {a} can't be used: {type(e).__name__}: {e}")


def _retreat(bad: str | None, chain: list[str], was: dict, why: str, **more) -> dict:
    log_tail = _tail(ROOT / "server.log")
    _note("reverting", why=why[:500])
    _mark(bad, "bad", why)
    for i, gen in enumerate(itertools.chain(chain, _last_ways(chain))):
        try:
            _stop_all()
            put(gen)
            _put_sealed(bad)
            _set_current(gen)
            if not was.get("tray") or (_start(on=bool(was.get("server"))) and _healthy(gen, False, {**was, "pid": None})[0]):
                _drop_sealed(bad)
                _note("reverted", now=gen)
                return _outcome("went_back", why, gen=bad, now=gen, log=log_tail, last_resort=i > 0, **more)
        except Exception as e:                           # noqa: BLE001
            _log(f"going back to {gen} failed: {type(e).__name__}: {e}")
    try:                                                 # neither came up: that is the PC, not the code. Leave the newest good code.
        if chain:
            _stop_all()
            put(chain[0])
            _set_current(chain[0])
            if was.get("tray"):
                _start(on=bool(was.get("server")))
    except Exception as e:                               # noqa: BLE001
        _log(f"leaving {chain[0]} in place failed: {type(e).__name__}: {e}")
    _note("stuck", why=why[:500])
    return _outcome("stuck", why, gen=bad, now=chain[0] if chain else None, log=log_tail, **more)


def recover() -> dict | None:
    """Undoes an update that was cut short (power cut, killed updater). The caller holds the lock. None = nothing to do. A yes that a
    cut-off check left behind goes in any case: this runs before every start."""
    work_unapprove()
    j = journal()
    if j.get("state") not in IN_FLIGHT:
        return None
    fx = _fx()
    was = j.get("was") if isinstance(j.get("was"), dict) else {"tray": False, "server": False}
    if fx.single_held(_mutex()) or fx.port_open(PORT):
        _stop_all()
    if (SELF / "kernels" / str(j.get("kernel") or "-") / "fixer_update.py").is_file():       # "Put Fixer Back" was cut off: its recovery code comes too
        try:
            _use_kernel(SELF / "kernels" / j["kernel"], None)
        except Exception as e:                           # noqa: BLE001
            _log(f"the kept recovery code could not be put in charge: {type(e).__name__}")
    why = CUT_SHORT + " (the computer or the updater stopped part way)"
    which = {"cand": j["cand"]} if j.get("cand") else {}
    bad = j.get("gen") if (manifest(j.get("gen")) or {}).get("state") in ("pending", "bad") else None
    _mark(bad, "bad", why)
    ways = _chain(j.get("prev") or current())
    for gen in itertools.chain(ways, _last_ways(ways)):
        try:
            put(gen)
            _put_sealed(bad)
            _drop_sealed(bad)
            _set_current(gen)
            _note("reverted", now=gen)
            return {**_outcome("went_back", why, gen=j.get("gen"), now=gen, **which), "was": was}
        except Exception as e:                           # noqa: BLE001
            _log(f"recover to {gen} failed: {type(e).__name__}: {e}")
    _note("stuck", why=why)
    return {**_outcome("stuck", why, gen=j.get("gen"), **which), "was": was}


def _resume() -> None:
    """recover() for a caller that goes on to change things: Fixer was stopped to put the files back, so it is started
    again as it was, and waited for. What comes next then sees it running (and proves itself on it)."""
    was = (recover() or {}).get("was") or {}
    if was.get("tray") and _start(on=bool(was.get("server"))) and was.get("server"):
        end = time.monotonic() + _knob("BOOT_S", 120)
        while _fx().state(PORT) is None and time.monotonic() < end:
            time.sleep(1)


def _save_current_state() -> str:
    """Makes sure what is installed right now is a generation: the one on record if the files still match it, else a
    fresh one (someone deployed or edited by hand since)."""
    cur = current()
    if cur and gen_ok(cur) and not differs(cur):
        return cur
    gen = snapshot("found", parent=cur)
    _set_current(gen)
    return gen


def apply(cand: str) -> dict:
    """Installs a candidate that passed check(), proves it, or goes back. Meant to run detached (cmd_apply)."""
    lock = Lock("Fixer is installing its own update")
    if not lock.take():
        return {"result": "busy", "why": holder() + " is running"}
    was = {"tray": False, "server": False}
    new = prev = None

    def left_out(why: str, fault: str, **more) -> dict:
        return _outcome("not_installed", why, cand=cand, fault=fault, **more)
    try:
        _resume()
        cdir = CANDS / cand
        chk = _load(cdir / "checked.json")
        work_unapprove()                                 # one word, one try: the next one needs the server's again (fixer_self)
        (cdir / "checked.json").unlink(missing_ok=True)
        if not isinstance(chk, dict) or chk.get("digest") != _digest(cdir / "files"):
            return left_out("those are not the files that passed the checks", "outside")
        if chk.get("base") != _digest(ROOT) or list(chk.get("base_bundles") or []) != installed_bundles():
            return left_out("the running code was replaced after the checks (a deploy?); check again", "wait")
        if shutil.disk_usage(ROOT).free < 200 * 1024 * 1024:
            return left_out("the disk is almost full, and going back needs room", "outside")
        was = _was()
        prev = _save_current_state()
        new = snapshot("fixer", parent=prev, state="pending", source=cdir / "files",
                       bundles=list(chk.get("bundles") or []), services=list(chk.get("services") or []))
        if chk.get("seal"):                              # it seals another way: its converter back is kept apart, before anything is changed
            for rel in managed(GENS / new / "files"):
                _write(SELF / "converters" / new / "files" / rel, (GENS / new / "files" / rel).read_bytes())
            _save(SELF / "converters" / new / "info.json", {"before": sealed_as(), "bundles": list(chk.get("bundles") or []), "at": time.time()})
            _save(GENS / new / "manifest.json", {**(manifest(new) or {}), "seal": new})
        did = set(chk.get("changed") or [])
        code, pins = bool(did & set(KERNEL_FILES)), sorted(r for r in did if r.rsplit("/", 1)[-1] in PINNED)
        if code or pins:                                 # after it stayed: _promote
            _save(GENS / new / "manifest.json", {**(manifest(new) or {}), "promote": {"code": code, "pins": pins}})
        _note("staged", gen=new, prev=prev, was=was, cand=cand)
        if chk.get("talks"):                             # the one in charge may not be able to speak to it: the new one is tried first
            files = _new_kernel(new)
            try:
                with Trials(wait=_knob("PROMOTE_WAIT_S", 120)):
                    got = _drill().prove({n: d for n, d in files.items() if "/" not in n})
            except Busy as e:
                got = {"ok": False, "busy": True, "why": str(e)}
            if not got["ok"]:
                _mark(new, "skipped", got["why"])
                _note("idle")
                return left_out("it changes the door or how records are sealed, and its own recovery code did not pass its trial: "
                                + got["why"], "wait" if got.get("busy") else "change", gen=new)
            m = manifest(new)
            m.update(talks=_lay_kernel(files).name)
            m["promote"]["tried"] = True
            _save(GENS / new / "manifest.json", m)
        time.sleep(_knob("SETTLE_S", 4))                 # the answer that asked for this is still on its way out
        idle = _knob("IDLE_S", 900)
        if not _wait_idle(idle):
            _mark(new, "skipped", "busy")
            _note("idle")
            return left_out(f"work was still running after {idle / 60:.0f} minutes; ask again when it is quiet", "wait", gen=new)
        if was.get("server"):                            # is the version running NOW able to pass? if not, the PC is the trouble
            ok, why = _probe()
            if not ok:
                _mark(new, "skipped", why)
                _note("idle")
                return left_out("before changing anything, the version that is running did not pass the "
                                "test either, so nothing was touched: " + why, "outside", gen=new)
            if (manifest(prev) or {}).get("by") == "owner" and (manifest(prev) or {}).get("state") == "unproven":
                _mark(prev, "good")                      # it just answered a real chat: it can be the last resort
            if not _wait_idle(idle):                     # the test took a while: did work start meanwhile?
                _mark(new, "skipped", "busy")
                _note("idle")
                return left_out("work started while I was testing; ask again when it is quiet", "wait", gen=new)
        _keep_sealed(new)
        try:
            ok, why = _go(new, prev, was, deep=True)
        except Exception as e:                           # noqa: BLE001
            ok, why = False, f"the files could not be put in place ({type(e).__name__}: {e})"
        if not ok:
            return _retreat(new, _chain(prev), was, why, cand=cand, fault=fault_of({"result": "went_back", "why": why}))
        _drop_sealed(new)
        _mark(new, "good")
        _note("confirmed", gen=new)
        _remember_own(prev, new)
        try:
            stays = _promote(new)
        except Exception as e:                           # noqa: BLE001 - it is installed and works; the next check goes on with this
            stays = f"it could not be put in charge ({type(e).__name__})"
        late = {"bundles": [b for b in work_meta().get("bundles") or [] if b not in (chk.get("bundles") or [])],
                "services": [x for x in work_meta().get("services") or [] if x not in (chk.get("services") or [])]}
        work_clear()
        if late["bundles"] or late["services"]:          # approved while this install was running: for the next one
            _save(WORK / "meta.json", late)
        res = _outcome("installed", gen=new, prev=prev, cand=cand, files=chk.get("changed") or [], packages=chk.get("packages") or [],
                       services=chk.get("new_services") or [], **({"recovery": stays or "new"} if code else {}))
        prune()
        return res
    except Exception as e:                               # noqa: BLE001 - never leave it half done
        _log(f"apply failed: {type(e).__name__}: {e}")
        if new and journal().get("state") == "confirmed" and journal().get("gen") == new:
            return _outcome("installed", gen=new, prev=prev, cand=cand)   # it is installed and proven; only the tidying up failed
        if journal().get("state") in IN_FLIGHT:
            return _retreat(new, _chain(prev), was, f"the updater itself failed ({type(e).__name__})", cand=cand, fault="outside")
        return left_out(f"the updater failed before anything was changed ({type(e).__name__}: {e})", "outside")
    finally:
        lock.release()


def back(target: str | None = None) -> dict:
    """Undoes Fixer's last update: back to the generation it was made from, proved the same way; if that one does not
    come up, it returns to where it was. Only an update Fixer made itself is undone this way; a named `target` (the
    owner, from the command line) goes anywhere."""
    lock = Lock("Fixer is undoing its last update")
    if not lock.take():
        return {"result": "busy", "why": holder() + " is running"}
    try:
        _resume()
        here = _save_current_state()
        m = manifest(here) or {}
        if not target and m.get("by") != "fixer":
            return {"result": "nothing", "why": "the version running now is one the owner put there"
                    + (" or changed by hand" if m.get("by") == "found" else "") + "; there is no update of mine to undo"}
        to = target or m.get("parent")
        if not to or not gen_ok(to):
            return {"result": "nothing", "why": "the version before is no longer kept"}
        if _without_vpn(to):
            return {"result": "nothing", "why": "That version has no VPN. Turn the VPN off first."}
        was = _was()
        _note("staged", gen=to, prev=here, was=was)
        if not _wait_idle(_knob("IDLE_S", 900)):
            _note("idle")
            return _outcome("not_installed", "work was still running; ask again when it is quiet")
        try:
            ok, why = _go(to, here, was, deep=bool(was.get("server")))
        except Exception as e:                           # noqa: BLE001
            ok, why = False, f"the files could not be put in place ({type(e).__name__}: {e})"
        if not ok:
            return _retreat(None, _chain(here), was, "going back did not work, so I stayed where I was: " + why)
        _mark(here, "undone")
        _note("confirmed", gen=to)
        _kernel_back(here, to)
        _remember_own(here, to)
        return _outcome("installed", gen=to, prev=here, undo=True, files=changed_between(here, to))
    finally:
        lock.release()


# ------------------------------------------------------------------ the owner's deploy, and what the repo takes in

def adopt_owner(suites_from: Path | None = None, repo: Path | None = None, proven: bool = True) -> str:
    """After the owner deployed (fixerctl deploy): the suites into checks/, the install saved as an owner generation
    (the last resort from now on only if `proven`: the server was seen working), the readable source refreshed. The
    caller holds the lock. Returns the generation."""
    if suites_from:
        keep = set()
        for p in sorted(Path(suites_from).glob("*.py")):
            if not (ROOT / p.name).is_file():            # everything in the repo's folder that is not installed code
                data = p.read_bytes()
                if not (ROOT / SUITES / p.name).is_file() or (ROOT / SUITES / p.name).read_bytes() != data:
                    _write(ROOT / SUITES / p.name, data)
                keep.add(p.name)
        for p in (ROOT / SUITES).iterdir() if (ROOT / SUITES).is_dir() else []:
            if p.is_file() and p.suffix == ".py" and p.name not in keep:
                p.unlink()
    gen = snapshot("owner", parent=current(), state="good" if proven else "unproven")
    _set_current(gen)
    if repo:
        _mirror(Path(repo))
    if journal().get("state") in IN_FLIGHT | {"stuck", "staged"}:
        _note("confirmed", gen=gen)                      # a person just put a set in place
    prune()
    _log(f"owner generation {gen} proven={proven}")
    return gen


def _mirror(repo: Path) -> None:
    """The rest of the source (the phone app, the notes) for the chat to read, inside the install: the files git tracks."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, timeout=30,
                           creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        names = [n for n in r.stdout.decode("utf-8", "replace").split("\0") if n]
    except Exception:                                    # noqa: BLE001
        return
    if r.returncode or not names:
        return
    kinds = {".py", ".swift", ".md", ".json", ".yml", ".sh", ".ps1", ".html", ".txt"}
    want = {n for n in names if Path(n).suffix.lower() in kinds and "Assets.xcassets" not in n
            and not re.search(r"(token|secret|credential|local[.]json|[.]env)", n, re.I) and (repo / n).is_file()
            and (repo / n).stat().st_size < 2_000_000}
    for n in want:
        data = (repo / n).read_bytes()
        if not (SOURCE / n).is_file() or (SOURCE / n).read_bytes() != data:
            _write(SOURCE / n, data)
    for p in list(SOURCE.rglob("*")) if SOURCE.is_dir() else []:
        if p.is_file() and p.relative_to(SOURCE).as_posix() not in want:
            p.unlink()


def _merge3(cur: bytes, base: bytes, new: bytes) -> bytes | None:
    """`cur` with the change base -> new brought in (git merge-file; line endings aside). None when they clash, or git
    is not there. Never part of going back: only of remembering what Fixer changed."""
    d = _tmp("fixer-merge-")
    try:
        for n, data in (("cur", cur), ("base", base), ("new", new)):
            (d / n).write_bytes(_lf(data))
        r = subprocess.run(["git", "merge-file", "-p", str(d / "cur"), str(d / "base"), str(d / "new")], capture_output=True,
                           timeout=60, creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        return r.stdout if r.returncode == 0 else None
    except Exception:                                    # noqa: BLE001
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _remember_own(frm: str | None, to: str | None) -> None:
    """After an update of Fixer's own stayed (or was undone): per file, what Fixer has changed that no deploy folder has
    been seen to hold yet, as a pair in self/own: the file before Fixer's first such change, and that file with only
    Fixer's changes on it. A deploy brings the pair into its folder (fixerctl deploy) and forgets it once a folder
    already has it; an undo that takes everything back empties the pair. Never raises."""
    try:
        fa, fb = (manifest(frm) or {}).get("files", {}), (manifest(to) or {}).get("files", {})
        for rel in changed_between(frm, to):
            base = (GENS / frm / "files" / rel).read_bytes() if rel in fa else b""
            new = (GENS / to / "files" / rel).read_bytes() if rel in fb else b""
            bp, np = OWN / (rel.replace("/", "@") + ".base"), OWN / (rel.replace("/", "@") + ".new")
            first, whole = base, new
            if bp.is_file() and np.is_file():            # an earlier change of Fixer's to this file is still waiting
                carried = _merge3(np.read_bytes(), base, new)
                if carried is not None:
                    first, whole = bp.read_bytes(), carried
            gone = rel not in fb and bool(first)         # Fixer deleted it
            if _lf(first) == _lf(whole) and not gone:
                forget_own(rel)
            else:
                _write(bp, first)
                _write(np, whole)
                mark = OWN / (rel.replace("/", "@") + ".gone")
                _write(mark, b"") if gone else mark.unlink(missing_ok=True)
    except Exception as e:                               # noqa: BLE001
        _log(f"remembering own changes failed: {type(e).__name__}: {e}")


def pending() -> list[dict]:
    """What Fixer changed itself that no deploy folder has been seen to hold yet: [{"rel", "base", "new", "gone"}] (bytes), for
    the repo to take in before it deploys over them (fixerctl deploy: a three-way merge per file)."""
    out = []
    for bp in sorted(OWN.glob("*.base")) if OWN.is_dir() else []:
        np = bp.with_suffix(".new")
        if np.is_file():
            out.append({"rel": bp.name[:-5].replace("@", "/"), "base": bp.read_bytes(), "new": np.read_bytes(), "gone": bp.with_suffix(".gone").is_file()})
    return out


def forget_own(rel: str) -> None:
    for end in (".base", ".new", ".gone"):
        (OWN / (rel.replace("/", "@") + end)).unlink(missing_ok=True)


# ------------------------------------------------------------------ commands

def status() -> dict:
    cur, j, o = current(), journal(), outcome() or {}
    m = manifest(cur) or {}
    k = kernel_dir()
    back = _way_back()
    return {"install": str(ROOT), "generation": cur, "made_by": m.get("by"), "matches_install": bool(cur) and not differs(cur),
            "owner_generation": owner_gen(), "kept_deploys": back.listed() if back else [], "journal": j.get("state"), "workbench": work_rels(),
            "workbench_outside": bool(work_meta().get("outside")), "kernel": k.name if k else None,
            "packages": bundle_packages(installed_bundles()), "services": running_services(),
            "waiting_for_approval": _asked(),
            "last": {x: o.get(x) for x in ("result", "why", "gen", "now", "at")},
            "own_changes": [p["rel"] for p in pending()]}


def _asked() -> list[str]:
    """The first line of each question that waits for the owner (the yes book, fixer_yes.py)."""
    try:
        got = _fx()._sec().load_json_object(SELF / "yes.json").get("asks") or []
        return [str(a.get("what")) for a in got if time.time() - float(a.get("at") or 0) < ASK_S]
    except Exception:                                    # noqa: BLE001 - only shown
        return []


def cmd_status(args) -> int:
    print(json.dumps(status(), indent=1))
    return 0


def cmd_history(args) -> int:
    cur = current()
    for m in generations():
        print(f"{'*' if m['id'] == cur else ' '} {m['id']}  {m.get('by', '?'):6} {m.get('state', '?'):8} "
              f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(m.get('at', 0)))}  "
              f"{', '.join(changed_between(m.get('parent'), m['id']))[:60] if m.get('parent') else ''}  {str(m.get('why') or '')[:50]}")
    return 0


def cmd_log(args) -> int:
    """`log [tray] [lines]`: the end of self/update.log, or of the tray's log, opened."""
    n = next((int(a) for a in args if a.isdigit()), 60)
    print("\n".join(_fx()._sec().read_log(ROOT / "tray.log" if "tray" in args else LOG, 1 << 30).splitlines()[-n:]))
    return 0


def cmd_check(args) -> int:
    res = check()
    print(json.dumps(res))
    return 0 if res["ok"] else 1


def _with_guard() -> None:
    if os.environ.get("FIXER_UPDATE_CUT") and not _plain():
        return                                           # a power cut takes the guard too
    me = [sys.executable, *fresh_python(), str(Path(__file__).resolve()), "--home", str(ROOT), "--port", str(PORT), "--mutex", _mutex()]
    _spawn(me[0], [*me[1:], "guard", str(os.getpid())], ROOT)   # if this process dies part way, that one puts it right


def cmd_ask(args) -> int:
    res = ask_packages([a for a in args if not a.startswith("--slot=")], next((a[7:] for a in args if a.startswith("--slot=")), ""))
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_ask_service(args) -> int:
    plain = [a for a in args if not a.startswith(("--slot=", "--args="))]
    more = next((json.loads(a[7:]) for a in args if a.startswith("--args=")), [])
    res = ask_service(*(plain + ["", "", ""])[:3], slot=next((a[7:] for a in args if a.startswith("--slot=")), ""), args=more)
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_ask_owner(args) -> int:
    plain = [a for a in args if not a.startswith("--")]
    res = ask_owner(plain[0] if plain else "", next((a[7:] for a in args if a.startswith("--slot=")), ""),
                    next((a[6:] for a in args if a.startswith("--why=")), ""))
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_approve(args) -> int:
    res = approve()
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_apply(args) -> int:
    if not args:
        print("apply needs a candidate")
        return 2
    _with_guard()
    res = apply(args[0])
    print(json.dumps(res))
    return 0 if res.get("result") == "installed" else 1


def cmd_back(args) -> int:
    _with_guard()
    res = back(args[0] if args else None)
    print(json.dumps(res))
    return 0 if res.get("result") == "installed" else 3     # 3: it ran and decided; the start stub must not try again


def cmd_recover(args) -> int:
    lock = Lock("recovery")
    if not lock.take():
        print(holder() + " is running")
        return 1
    try:
        res = recover()
    finally:
        lock.release()
    print(json.dumps(res))
    return 0


def cmd_prove(args) -> int:
    """After an owner's deploy (fixerctl starts this in the background): has the server that is running answer its own
    health check and a real sealed chat. Only then does that generation count as the last resort; until then the one
    before it stays that. Changes no file of the install."""
    gen = args[0] if args else current()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/local/health", data=b"{}", method="POST",
                                     headers={"X-Fixer-Local": "1", "Content-Type": "application/json", **_fx().local_headers()})
        with urllib.request.urlopen(req, timeout=_knob("HEALTH_S", 120)) as r:
            got = json.loads(r.read() or b"{}")
        ok, why = (got.get("ok") is True, str(got.get("why") or "")) if isinstance(got, dict) else (False, "no answer")
    except Exception as e:                               # noqa: BLE001
        ok, why = False, f"its health check did not answer ({type(e).__name__})"
    if ok:
        ok, why = _probe()
    if current() == gen and not differs(gen):            # still what is installed: a later deploy or update has its own
        _mark(gen, "good" if ok else "unproven", why)
        if ok and _way_back():                           # only here: the one copy that nothing else ever writes
            lock = Lock("keeping the deploy")
            if lock.take(wait=60):
                try:
                    _way_back().write(gen)
                except Exception as e:                   # noqa: BLE001 - the one kept before stays
                    _log(f"the deploy could not be kept as the way back: {type(e).__name__}: {e}")
                finally:
                    lock.release()
    _log(f"prove {gen}: {'good' if ok else 'not proven: ' + why}")
    print(json.dumps({"ok": ok, "why": why, "gen": gen}))
    return 0 if ok else 1


def cmd_guard(args) -> int:
    """Watches the updater. If it is gone while the journal says an update was in flight, puts things right and starts
    Fixer again as it was."""
    fx = _fx()
    pid = int(args[0])
    while fx.pid_alive(pid):
        time.sleep(1)
    lock = Lock("recovery")
    if journal().get("state") not in IN_FLIGHT or not lock.take(wait=15):
        return 0
    try:
        res = recover()
        was = (res or {}).get("was") or {}
        if res and was.get("tray"):
            _start(on=bool(was.get("server")))
    finally:
        lock.release()
    return 0


def cmd_launch(args) -> int:
    """What starts Fixer at login (and fixerctl start): first undo an update that was cut short, then the tray. If the
    tray does not come up on files Fixer changed itself, the last ones the owner deployed are put back, once."""
    fx = _fx()
    lock = Lock("starting Fixer")
    if not lock.take(wait=_knob("LAUNCH_WAIT_S", 5)):
        return 0                                         # an update is running: it starts the tray itself when it is done
    try:
        recover()
        if fx.single_held(_mutex()):
            return 0
        if _start(None, args):
            return 0
        own = owner_gen()
        if own and differs(own) and not _without_vpn(own):
            _log("the tray did not start; putting the owner's last deploy back")
            _stop_all()
            put(own)
            _set_current(own)
            _outcome("went_back", "Fixer did not start on its own changes", now=own, last_resort=True)
            if _start(None, args):
                return 0
        for gen in _last_ways([own] if own else []):
            _log("the tray still did not start; putting the kept copy of the owner's deploy back")
            _stop_all()
            put(gen)
            _set_current(gen)
            _outcome("went_back", "Fixer did not start on its own changes", now=gen, last_resort=True)
            if _start(None, args):
                return 0
        return 1
    finally:
        lock.release()


COMMANDS = {"status": cmd_status, "history": cmd_history, "check": cmd_check, "apply": cmd_apply, "back": cmd_back,
            "recover": cmd_recover, "guard": cmd_guard, "launch": cmd_launch, "prove": cmd_prove, "ask": cmd_ask,
            "approve": cmd_approve, "ask-service": cmd_ask_service, "ask-owner": cmd_ask_owner, "log": cmd_log}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opts = {}
    while len(argv) >= 2 and argv[0] in ("--home", "--port", "--mutex"):
        opts[argv[0][2:]] = argv[1]
        argv = argv[2:]
    if opts:
        configure(**opts)
    if not argv or argv[0] not in COMMANDS:
        print(__doc__.split("\n\n")[2])
        return 2
    try:
        return COMMANDS[argv[0]](argv[1:])
    except Trouble as e:
        print(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
