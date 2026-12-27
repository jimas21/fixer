"""Runs every test suite of Fixer Desktop, several at a time, and says what failed.

    python desktop/run_tests.py                 all of them
    python desktop/run_tests.py agent queue     only the ones whose names contain these

The suites are plain scripts (exit code 0 = passed). Each gets its own throwaway Fixer folder, so none can touch the live
install. Not run here, because they need the live server: client_test.py and trace_test.py (tools, not suites).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "fixer_secure.py").is_file() else HERE.parent))      # (in the install the suites are in checks/)
import fixer_secure as sec  # noqa: E402
from fixerctl import Job  # noqa: E402  # reuse the KILL_ON_JOB_CLOSE job helper (its handle closing tears the tree down)

# what suites leave in Windows Temp when they are run by themselves or cut off
LEFT = re.compile(r"fixer-tests-.+|fixer_deploy_test_.+|fixer_session_test_.+|fixer_tray_test_.+|fixer-speech-test-.+|fixer-store-test-.+|"
                  r"fixer-self-test-.+|fixer_measure_.+")
LEFT_H, SWEEP_S = 6, 120                                 # younger ones may be in use; a sweep takes no longer than this
STAYED: list[str] = []                                   # this run's own folders that could not be removed
LIVE = {"client_test.py", "trace_test.py"}
VENV = Path(r"D:\FixerDesktop\venv\Scripts\python.exe")
AT_ONCE, LIMIT_S, MANY_S = 5, 240, 480                  # (MANY_S: for those of MANY, which take 160 to 230 s beside the others)
# these start whole throwaway installs, many at a time: never more than two beside each other, or their waits run out (as fixer_update.MANY)
MANY = {"update_test.py", "anchor_test.py", "recovery_test.py", "recovery_cuts_test.py", "resealed_test.py"}


def run(suite: Path, job: Job) -> tuple[str, bool, float, str]:
    home = tempfile.mkdtemp(prefix="fixer-tests-")
    env = {**os.environ, "FIXER_HOME": home, "TEMP": home, "TMP": home, "FIXER_COMFY": "0", "FIXER_GPU_VIDEO": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    t, limit = time.time(), MANY_S if suite.name in MANY else LIMIT_S
    try:
        # Popen (not subprocess.run) so the suite can be put in the job BEFORE it spawns any fake servers / stand-ins;
        # the job has no breakaway flag, so a child's CREATE_BREAKAWAY_FROM_JOB cannot escape it. When run_tests exits
        # for any reason the job's handle closes and Windows tears down the whole tree (see fixerctl.Job).
        p = subprocess.Popen([str(VENV if VENV.is_file() else sys.executable), str(suite)], cwd=HERE, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace")
        job.add(p)                                       # contain it (and its descendants) immediately, before it works
        try:
            so, se = p.communicate(timeout=limit)
            ok, out = p.returncode == 0, so + se
        except subprocess.TimeoutExpired:
            p.kill()                                     # the suite; its descendants go when the job's handle closes
            so, se = p.communicate()
            ok, out = False, f"{so or ''}\nstill running after {limit} s: stopped"
    except Exception as e:                               # noqa: BLE001 - one suite that can't be started is one failure,
        ok, out = False, f"FAIL: could not be run: {type(e).__name__}: {e}"   # not the end of the whole run
    finally:
        for wait in (0, 1, 2, 4):                        # (a program of it that is just ending may hold a file)
            time.sleep(wait)
            if gone := sec.remove_tree(home):
                break
        if not gone:
            STAYED.append(home)
    return suite.name, ok, time.time() - t, out


def sweep(temp: Path) -> tuple[int, int]:
    """Folders of earlier runs: (removed, still there). Only those named as in LEFT and not touched for LEFT_H hours."""
    gone = left = 0
    end = time.monotonic() + SWEEP_S
    for d in sorted(temp.iterdir()) if temp.is_dir() else []:
        try:
            old = LEFT.fullmatch(d.name) and d.is_dir() and time.time() - d.stat().st_mtime > LEFT_H * 3600
        except OSError:
            continue
        if old:
            ok = time.monotonic() < end and sec.remove_tree(d)
            gone, left = gone + ok, left + (not ok)
    return gone, left


def main() -> int:
    want = [a.lower() for a in sys.argv[1:]]
    suites = sorted({*HERE.glob("*_test.py"), *HERE.glob("test_*.py")})
    suites = [s for s in suites if s.name not in LIVE and (not want or any(w in s.name for w in want))]
    if not suites:
        print("no such suite")
        return 2
    bad = 0
    many, rest, busy, lock = [s for s in suites if s.name in MANY], [s for s in suites if s.name not in MANY], [0], threading.Lock()
    got = {s: Future() for s in suites}
    job = Job()                                          # one job for the whole run; closing it reaps every suite's tree

    def work() -> None:
        while True:
            with lock:
                heavy = bool(many) and busy[0] < 2
                if not heavy and not rest:
                    return                               # (what is left of MANY is taken by those that run one)
                s = (many if heavy else rest).pop(0)
                busy[0] += heavy
            got[s].set_result(run(s, job))
            with lock:
                busy[0] -= heavy
    try:
        with ThreadPoolExecutor(AT_ONCE) as ex:
            for _ in range(AT_ONCE):
                ex.submit(work)
            for name, ok, took, out in (got[s].result() for s in suites):
                lines = [x for x in out.splitlines() if x.strip()]
                print(f"{'ok  ' if ok else 'FAIL'} {name:24} {took:5.1f} s  {next((x for x in reversed(lines) if re.search(r'\d+ failed|passed|^ok$', x)), '')[:90]}", flush=True)
                if not ok:
                    bad += 1
                    for x in ([x for x in lines if re.search(r"FAIL|Error|stopped", x)] or lines[-6:])[:12]:
                        print("       ", x[:220])
    finally:
        job.close()                                      # tears down any descendant a timed-out suite left behind
    gone, left = sweep(Path(tempfile.gettempdir()))
    if gone or left or STAYED:
        print(f"\ntest folders in Temp: {gone} of earlier runs removed, {left + len(STAYED)} could not be removed")
    print(f"\n{len(suites)} suites, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
