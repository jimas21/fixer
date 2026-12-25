"""Runs every test suite of Fixer Desktop, several at a time, and says what failed.

    python desktop/run_tests.py                 all of them
    python desktop/run_tests.py agent queue     only the ones whose names contain these

The suites are plain scripts (exit code 0 = passed). Each gets its own throwaway Fixer folder, so none can touch the live
install. Not run here, because they need the live server: client_test.py and trace_test.py (tools, not suites).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIVE = {"client_test.py", "trace_test.py"}
VENV = Path(r"C:\FixerDesktop\venv\Scripts\python.exe")
AT_ONCE, LIMIT_S = 5, 240


def run(suite: Path) -> tuple[str, bool, float, str]:
    home = tempfile.mkdtemp(prefix="fixer-tests-")
    env = {**os.environ, "FIXER_HOME": home, "TEMP": home, "TMP": home, "FIXER_COMFY": "0", "FIXER_GPU_VIDEO": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    t = time.time()
    try:
        r = subprocess.run([str(VENV if VENV.is_file() else sys.executable), str(suite)], cwd=HERE, env=env, timeout=LIMIT_S,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok, out = r.returncode == 0, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        ok, out = False, f"{e.stdout or ''}\nstill running after {LIMIT_S} s: stopped"
    except Exception as e:                               # noqa: BLE001 - one suite that can't be started is one failure,
        ok, out = False, f"FAIL: could not be run: {type(e).__name__}: {e}"   # not the end of the whole run
    finally:
        shutil.rmtree(home, ignore_errors=True)          # (a suite that hid a folder shows it again itself)
    return suite.name, ok, time.time() - t, out


def main() -> int:
    want = [a.lower() for a in sys.argv[1:]]
    suites = sorted({*HERE.glob("*_test.py"), *HERE.glob("test_*.py")})
    suites = [s for s in suites if s.name not in LIVE and (not want or any(w in s.name for w in want))]
    if not suites:
        print("no such suite")
        return 2
    bad = 0
    with ThreadPoolExecutor(AT_ONCE) as ex:
        for name, ok, took, out in ex.map(run, suites):
            lines = [x for x in out.splitlines() if x.strip()]
            print(f"{'ok  ' if ok else 'FAIL'} {name:24} {took:5.1f} s  {next((x for x in reversed(lines) if re.search(r'\d+ failed|passed|^ok$', x)), '')[:90]}", flush=True)
            if not ok:
                bad += 1
                for x in ([x for x in lines if re.search(r"FAIL|Error|stopped", x)] or lines[-6:])[:12]:
                    print("       ", x[:220])
    print(f"\n{len(suites)} suites, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
