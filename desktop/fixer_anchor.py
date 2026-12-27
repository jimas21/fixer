"""fixer_anchor: the one copy no chat can write, and "Put Fixer Back.cmd" (12-26).

self/anchor/<id>/ holds the owner's last deploy that proved itself: its code (files), the recovery code that proved it (kernel, with
its fixed checks), start.pyw, the list of its packages and services, and the settings as they were. self/anchor/now.txt names it,
and under it the one before: a deploy first takes in what Fixer changed itself, so one copy could hold a bad change.

  who writes it   only fixer_update.cmd_prove, for a generation the owner deployed, after it answered a real sealed chat. A deploy with
                  the server off, or one that did not prove itself, leaves everything here as it is.
  who can't       no tool of a chat: change_code and update_myself know only the install's own code (fixer_update.managed), programs
                  of the terminal are behind the wall (fixer_wall), place puts nothing into the install, the server's own code is kept
                  out (fixer_secure.confine), and what the checks run is behind the wall too (fixer_update._run_scratch; anything changed here is put back all
                  the same). Code that is installed runs as the owner: what keeps it out is confine, in the server's process only.
  going back      the version before, then the owner's last deploy, then this (fixer_update._last_ways). By hand: "Put Fixer Back.cmd"
                  in the install's folder. It runs the copy's own recovery code, so it needs no server, phone, chat or model.

    python fixer_anchor.py list
    python fixer_anchor.py back [1|2] [--settings] [--off]      1: the last deploy, 2: the one before; without a number it asks

Standard library only."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

GIVEN = {n: os.environ.get(n) for n in ("FIXER_HOME", "FIXER_PORT", "FIXER_TRAY_MUTEX")}     # (fixer_update sets the first of these itself)
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_update as fu  # noqa: E402  (its functions name the module they belong to: fixer_update._way_back)

CMD = "Put Fixer Back.cmd"
MORE_SETTINGS = ("tray.json", "self/settings.json")
SAID = 10                                                # exit code: it was said what is wrong; the copy before would say the same
CMD_TEXT = r"""@echo off
rem Puts Fixer back to the last deploy that worked. Needs no server, phone or chat model. Made by fixer_anchor.py.
setlocal
cd /d "%~dp0"
if not exist "self\anchor\now.txt" goto none
set "PY=venv\Scripts\python.exe"
"%PY%" -I -S -B -c "" >nul 2>&1 || set "PY=py"
"%PY%" -I -S -B -c "" >nul 2>&1 || goto nopython
for /f "usebackq tokens=1" %%i in ("self\anchor\now.txt") do (
  if exist "self\anchor\%%i\kernel\fixer_anchor.py" (
    "%PY%" -I -S -B -X "pycache_prefix=%~dp0self\none-%RANDOM%%RANDOM%" "self\anchor\%%i\kernel\fixer_anchor.py" back %* && goto end
    if errorlevel 10 goto end
  )
)
echo It could not be put back. Run this again, or run: python desktop\fixerctl.py deploy
set RC=1
goto wait
:nopython
echo Fixer could not be put back: no Python on this PC can be started. Nothing was changed.
set RC=1
goto wait
:none
echo No deploy has been kept yet.
set RC=1
goto wait
:end
set RC=%errorlevel%
:wait
if "%~1"=="" pause
exit /b %RC%
"""


def home() -> Path:
    return fu.SELF / "anchor"


def listed() -> list[str]:
    """The kept deploys, the newest first (at most two)."""
    try:
        names = (home() / "now.txt").read_text(encoding="utf-8").split()
    except OSError:
        return []
    return [n for n in names if (home() / n / "anchor.json").is_file()][:2]


def read(ident: str) -> dict | None:
    a = fu._load(home() / ident / "anchor.json")
    return a if isinstance(a, dict) and isinstance(a.get("sums"), dict) else None


def whole(ident: str) -> bool:
    """Is every file of it there and as it was kept?"""
    a = read(ident)
    try:
        return bool(a) and all(fu._sha(home() / ident / rel) == sha for rel, sha in a["sums"].items())
    except OSError:
        return False


def write(gen: str) -> str | None:
    """Keeps this generation as the owner's last proven deploy. None: it is not one, and nothing was changed."""
    with fu.Placing():
        return _write(gen)


def _write(gen: str) -> str | None:
    m, kernel = fu.manifest(gen) or {}, fu.kernel_dir()
    if m.get("by") != "owner" or m.get("state") != "good" or fu.current() != gen or not fu.gen_ok(gen) or fu.differs(gen) \
            or kernel is None or not (kernel / "fixer_anchor.py").is_file():
        return None
    parts = {"files/" + rel: (fu.GENS / gen / "files" / rel).read_bytes() for rel in m["files"]}
    parts.update({"kernel/" + p.relative_to(kernel).as_posix(): p.read_bytes() for p in kernel.rglob("*") if p.is_file() and "__pycache__" not in p.parts})
    parts["start.pyw"] = fu.start_text(kernel).encode("utf-8")
    code = {rel: fu.hashlib.sha256(data).hexdigest() for rel, data in parts.items()}
    sec = fu._fx()._sec()
    parts.update({"settings/" + rel: (fu.ROOT / rel).read_bytes() for rel in (*sec.SETTINGS, *MORE_SETTINGS) if (fu.ROOT / rel).is_file()})
    runs = [list(m.get("bundles") or []), list(m.get("services") or []), str(m.get("seal") or "")]
    ident, have = fu.new_id(), [x for x in listed() if not (read(x) or {}).get("left")]     # (one he left is no way back)
    for rel, data in parts.items():
        fu._write(home() / ident / rel, data)
    fu._save(home() / ident / "anchor.json", {
        "id": ident, "gen": gen, "at": m.get("at"), "files": m["files"], "code": code, "kernel": kernel.name, "bundles": runs[0], "services": runs[1],
        "seal": runs[2], "packages": sorted(fu._dists()), "added": fu.bundle_packages(runs[0]),
        "sums": {rel: fu.hashlib.sha256(data).hexdigest() for rel, data in parts.items()}})
    if not whole(ident):
        shutil.rmtree(home() / ident, ignore_errors=True)
        raise fu.Trouble("the copy did not read back")
    was = read(have[0]) if have else None
    same = was and was.get("code") == code and [was.get("bundles"), was.get("services"), was.get("seal")] == runs
    keep = [ident, *(have[1:] if same else have[:1])]    # the same deploy once more does not push the one before out
    fu._write(home() / "now.txt", ("\n".join(keep) + "\n").encode("ascii"))     # the one step that counts: cut off before it, nothing changed
    fu.Placing.done()                                    # at once: whatever fails from here on, no check puts the old copy back over this
    for d in home().iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
    text = CMD_TEXT.replace("\n", "\r\n").encode("ascii")
    if not (fu.ROOT / CMD).is_file() or (fu.ROOT / CMD).read_bytes() != text:
        fu._write(fu.ROOT / CMD, text)
    fu._log(f"kept {gen} as the way back ({ident})")
    return ident


def as_generation(ident: str, chosen: bool = False) -> str:
    """This copy as a generation of the owner's, so that everything that goes back can put it in place. One that was left with Put
    Fixer Back only when `chosen` by hand: it does not come back by itself."""
    if not whole(ident):
        raise fu.Trouble("that copy is damaged")
    a = read(ident)
    if a.get("left") and not chosen:
        raise fu.Trouble("it was left with Put Fixer Back")
    for m in fu.generations():
        if m.get("anchor") == ident and m["files"] == a["files"] and fu.gen_ok(m["id"]):
            return m["id"]
    there = [b for b in a.get("bundles") or [] if (fu.SITE / b / "bundle.json").is_file()]
    if there != list(a.get("bundles") or []):
        fu._log("packages Fixer had added are no longer there: " + ", ".join(b for b in a["bundles"] if b not in there))
    return fu.snapshot("owner", parent=fu.current(), source=home() / ident / "files", bundles=there, services=list(a.get("services") or []),
                       seal=str(a.get("seal") or ""), anchor=ident)


def _leave(ident: str) -> None:
    """Going to this copy leaves what came after it: those deploys, and what is installed now if it is something else, are no longer
    good, and the newer copies are passed over, or the next start could put one of them back. The caller holds fu.Placing."""
    a, now = read(ident), fu.current()
    for m in fu.generations():
        if m.get("state") == "good" and not m.get("anchor") and m["files"] != a["files"] \
                and (m["id"] == now or (m.get("by") == "owner" and m.get("at", 0) > float(a.get("at") or 0))):
            fu._mark(m["id"], "undone", "Put Fixer Back was used")
    have = listed()
    for other in have[:have.index(ident) + 1]:
        b = read(other)
        if b and bool(b.get("left")) != (other != ident):
            fu._save(home() / other / "anchor.json", {**b, "left": other != ident})


def _settings(ident: str, all_of_them: bool) -> list[str]:
    """The settings of then: only those that can't be opened now, or all. What is replaced is kept beside it."""
    sec, back = fu._fx()._sec(), []
    for rel in (*sec.SETTINGS, *MORE_SETTINGS):
        src, dst = home() / ident / "settings" / rel, fu.ROOT / rel
        if not src.is_file() or (dst.is_file() and dst.read_bytes() == src.read_bytes()):
            continue
        try:
            fine = dst.is_file() and isinstance(json.loads(sec.read_text(dst) or ""), (dict, list))
        except Exception:                                # noqa: BLE001 - damaged, or sealed in a way this version can't open
            fine = False
        if fine and not all_of_them:
            continue
        if dst.is_file():
            os.replace(dst, dst.with_name(f"{dst.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
        fu._write(dst, src.read_bytes())
        back.append(rel)
    return back


def put_back(ident: str, settings: bool = False, start: bool = True, say=print) -> bool:
    """The kept deploy into the install, with its recovery code and start file, and Fixer started. Cut off anywhere, the next start of
    Fixer goes on with it."""
    if not whole(ident):
        say("That copy is damaged.")
        return False
    if fu._vpn_on() and "fixer_tunnel.py" not in read(ident)["files"]:     # 12-27: before anything is stopped
        say("That copy has no VPN, and the VPN is on. Turn it off first: python desktop\\fixerctl.py vpn --off")
        return False
    lock = fu.Lock("Put Fixer Back")
    if not lock.take(wait=2):
        say(f"Waiting: {fu.holder()} is running.")
        if not lock.take(wait=fu._knob("BACK_WAIT_S", 120)):
            pid = fu.journal().get("pid")                # it hangs: nothing else holds this lock for so long
            if pid and any(r["pid"] == pid and "fixer_" in r["cmd"] for r in fu._fx().process_rows(fu.ROOT) or []):
                fu._fx().kill_tree(pid)
            if not lock.take(wait=60):
                say("It does not end. Restart the PC and run this again.")
                return False
    try:
        say("Stopping Fixer.")
        if not fu._stop_all() and (fu._fx().port_open(fu.PORT) or fu._fx().single_held(fu._mutex())):
            say("Fixer could not be stopped. Restart the PC and run this again.")
            return False
        try:
            if fu.managed() and not (fu.current() and fu.gen_ok(fu.current()) and not fu.differs(fu.current())):
                fu.snapshot("found", parent=fu.current())        # what is there now, whatever it is, stays readable
        except Exception as e:                           # noqa: BLE001
            fu._log(f"what was installed was not saved: {type(e).__name__}")
        a = read(ident)
        gen = as_generation(ident, chosen=True)
        new = fu.SELF / "kernels" / str(a["kernel"])
        was = {"tray": start, "server": start}
        try:
            with fu.Placing() as p:                      # as every writer of these places: no check puts them back meanwhile
                _leave(ident)
                for rel in a["sums"]:                    # (nothing uses it before kernel.json names it)
                    if rel.startswith("kernel/"):
                        fu._write(new / rel[7:], (home() / ident / rel).read_bytes())
                shutil.rmtree(new / "__pycache__", ignore_errors=True)
                fu._note("swapping", gen=None, prev=gen, was=was, kernel=new.name)   # cut off from here on, the next start finishes it (recover)
                p.done()                                 # (a check that still runs puts nothing of this back)
                fu._save(fu.SELF / "kernel.json", {"now": new.name, "before": None, "at": time.time()})
                fu._cut("kernel")
                fu._write(fu.SELF / "start.pyw", (home() / ident / "start.pyw").read_bytes())
        except fu.Trouble as e:
            say(f"Not done: {e}. Fixer is off. Run this again.")
            return False
        say("Putting the files back.")
        fu.put(gen)
        fu._set_current(gen)
        if mended := _settings(ident, settings):
            say("Settings put back: " + ", ".join(mended) + ".")
        fu._note("reverted", now=gen)
        fu._outcome("went_back", "Put Fixer Back was used", now=gen, last_resort=True)
        if (fu.outcome() or {}).get("records"):
            say("Some records could not be turned back. A copy of them is in self\\records.")
        if not start:
            say("Done. Fixer is off.")
            return True
        say("Starting Fixer.")
        if fu._start(on=True) and fu._healthy(gen, False, {**was, "pid": None})[0]:
            say("Done. Fixer is running.")
            return True
        say("The files are back, but Fixer did not start.")
        return False
    finally:
        lock.release()


def _own_install() -> bool:
    """Is this the Fixer that is installed here? In a copy of its folder nothing is stopped or started on the port of the real one."""
    here = os.path.normcase(str(fu.ROOT))
    return here in (os.path.normcase(fu.DEFAULT_HOME), os.path.normcase(str(Path(GIVEN["FIXER_HOME"]).resolve())) if GIVEN["FIXER_HOME"] else "")


def main(args: list[str]) -> int:
    act, args = (args[0] if args else "list"), args[1:]
    if act not in ("list", "back"):
        print("commands: list, back [1|2] [--settings] [--off]")
        return SAID
    have = listed()
    names = ["the last deploy", "the deploy before it"]
    rows = [f"  {i + 1}  {names[i]}, {time.strftime('%Y-%m-%d %H:%M', time.localtime(float((read(a) or {}).get('at') or 0)))}"
            + ("" if whole(a) else "  (damaged)") for i, a in enumerate(have)]
    if act == "list" or not have:
        print("\n".join(rows) or "No deploy has been kept yet.")
        return 0 if act == "list" else SAID
    if fu._fx().in_a_job():
        print("Not done: this can't be run from inside a job of Fixer.")
        return SAID
    if not _own_install():
        if not GIVEN["FIXER_PORT"]:
            print("This is a copy of Fixer's folder, not the one in use. Set FIXER_PORT to a free port to run it.")
            return SAID
        if not GIVEN["FIXER_TRAY_MUTEX"]:
            os.environ["FIXER_TRAY_MUTEX"] = rf"Local\FixerCopy{fu.PORT}"
            fu._FX = None
    pick = next((a for a in args if a in ("1", "2")), "")
    asked = not pick
    while True:
        if asked:
            print("Put Fixer back to:\n" + "\n".join(rows) + "\n  0  leave it")
            try:
                pick = input("Number: ").strip()
            except EOFError:
                pick = "0"
        if not pick.isdigit() or not 1 <= int(pick) <= len(have):
            print("Nothing was changed." if pick == "0" or asked else "There is no such copy. Nothing was changed.")
            return SAID
        if not asked and not whole(have[int(pick) - 1]):
            other = [i + 1 for i, a in enumerate(have) if whole(a)]
            print("That copy is damaged." + (f" Using {names[other[0] - 1]}." if other else ""))
            if not other:
                return SAID
            pick = str(other[0])
        settings = "--settings" in args
        if asked:
            settings = input("Settings as they were then too? (y/n): ").strip().lower().startswith("y")
        if put_back(have[int(pick) - 1], settings, "--off" not in args):
            return 0
        if not asked:
            return SAID


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
