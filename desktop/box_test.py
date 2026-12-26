"""Checks of the place where a project's code runs (fixer_box.py), with real processes in a throwaway folder: what must not be
possible from inside is tried from inside. No card, no live Fixer, nothing registered in Windows.

    python desktop/run_tests.py box"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-box-test-")
os.environ["FIXER_HOME"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_box as box  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_update as fu  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def go(code: str, pid: str = "one", **k) -> box.Ran:
    home = fu.ROOT / "work" / pid
    (home / "files" / "x.py").write_text(code, encoding="utf-8")
    return box.run(pid, home, ["x.py"], **k)


def case_nothing_without_it():
    """No box, no run, and no other way to run."""
    home = fu.ROOT / "work" / "one"
    for got, why in ((["the box did not hold: from inside it could reach the internet"], "reach the internet"), (["no Windows"], "no Windows")):
        box._PROVED[:] = got
        try:
            box.run("one", home, ["x.py"])
            check(False, "a run without a box")
        except box.Off as e:
            check(why in str(e), f"it says why: {e}")
    box._PROVED.clear()
    real, box.prove = box.prove, lambda: {"works": True, "reach the internet": True, "read the clipboard": False}
    try:
        check(box.ready() == "the box did not hold: from inside it could reach the internet", "one gap switches it off, by name")
    finally:
        box.prove = real
        box._PROVED.clear()


def case_it_holds():
    got = box.prove()
    check(got.get("works") is True, f"it does its own work: {got}")
    check(len(got) >= 11, "every row is tried")
    for what, could in got.items():
        check(what == "works" or could is False, f"from inside it could {what}")
    check(box.ready() is None, f"ready: {box.ready()}")
    check(not (fu.ROOT / "work" / "probe").exists(), "the try is cleared away")
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Packages"
    check(not local.is_dir() or not any(n.lower().startswith("fixer.box") for n in os.listdir(local)), "nothing is registered in Windows")


def case_runs():
    r = go("import os, sys\nopen('made.txt', 'w').write('x')\nprint(sorted(os.environ)); print(input()); sys.exit(3)", feed=b"typed\n")
    check(r.ended == "exit" and r.code == 3 and "typed" in r.out and r.first().startswith("Exit code 3"), f"exit code, input, output: {r}")
    names = {"SYSTEMROOT", "PATH", "TEMP", "TMP", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONIOENCODING", "PYTHONUTF8", "PYTHONUNBUFFERED",
             "PIP_NO_INDEX", "FIXER_BOX_REPORT"}
    check(set(eval(r.out.splitlines()[0])) <= names, f"only these names in its environment: {r.out.splitlines()[0]}")
    home = fu.ROOT / "work" / "one"
    check((home / "files" / "made.txt").read_text() == "x", "what it makes stays, and Fixer can read it")
    check(not list((home / "tmp").iterdir()), "nothing stays in tmp")
    secret = fu.ROOT / "work" / "two" / "files" / "s.txt"
    secret.write_text("private", encoding="utf-8")
    r = go(f"open({str(secret)!r}).read()")
    check(r.code == 1 and "PermissionError" in r.out, "another project's file is refused")
    r = go(f"open({str(fu.ROOT / 'box' / 'py' / 'fxtest.py')!r}, 'a')")
    check(r.code == 1 and "PermissionError" in r.out, "its Python and test runner can't be changed from inside")
    r = go("import ssl, sqlite3, ctypes, uuid, asyncio, zoneinfo, subprocess, sys\n"
           "print(subprocess.run([sys.executable, '-c', 'print(6*7)'], capture_output=True, text=True).stdout)")
    check(r.code == 0 and "42" in r.out, f"Python's own parts and a child work: {r.out[-300:]}")
    r = go("print('a' * 5000); print('m' * 3_000_000); print('the end')")
    check("the end" in r.out and "characters left out" in r.out and len(r.out) < 9000 and r.cut > 2_900_000, "a flood is cut, and said")


def case_packages():
    """Added packages: its code can import and not change them, and they don't count as what a run wrote."""
    home = fu.ROOT / "work" / "one"
    new = home / "pkgs" / "new-1"
    box.open_read("one", home / "pkgs")
    new.mkdir()
    (new / "addedpkg.py").write_text("V = 7\n", encoding="utf-8")
    (new / "big.bin").write_bytes(bytes(120 * 2 ** 20))
    os.replace(new, home / "pkgs" / "on")
    r = go("import addedpkg, time; print('V is', addedpkg.V); time.sleep(3)", disk_mb=100)
    check(r.code == 0 and "V is 7" in r.out, f"imported, and not counted against its disk: {r}")
    r = go(f"open({str(home / 'pkgs' / 'on' / 'addedpkg.py')!r}, 'a')")
    check(r.code == 1 and "PermissionError" in r.out, "not changed from inside")
    r = go(f"open({str(home / 'pkgs' / 'on' / 'new.py')!r}, 'w')")
    check(r.code == 1 and "PermissionError" in r.out, "and nothing is added to them")
    (fu.ROOT / "work" / "two" / "files" / "x.py").write_text(f"open({str(home / 'pkgs' / 'on' / 'addedpkg.py')!r}).read()", encoding="utf-8")
    r = box.run("two", fu.ROOT / "work" / "two", ["x.py"])
    check(r.code == 1 and "PermissionError" in r.out, "another project doesn't see them")


def case_limits():
    r = go("import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', 'import time\\nwhile 1: time.sleep(.2); open(\"beat\", \"a\").write(\"x\")'])\nwhile 1: pass",
           minutes=0.1)
    beat = fu.ROOT / "work" / "one" / "files" / "beat"
    at = beat.stat().st_size if beat.exists() else 0
    time.sleep(1)
    check(r.ended == "time" and "still running" in r.first(), f"the time limit: {r.first()}")
    check((beat.stat().st_size if beat.exists() else 0) == at, "what it started ended with it")
    r = go("x = []\nwhile 1: x.append(bytearray(50_000_000))", memory_gb=0.5)
    check(r.code != 0 and "MemoryError" in r.out, f"the memory limit: {r.out[-200:]}")
    r = go("import subprocess, sys\np = []\ntry:\n    for _ in range(60): p.append(subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE))\n"
           "except OSError: print('stopped at', len(p))")
    check("stopped at 31" in r.out, f"the number of processes: {r.out[-200:]}")
    r = go("with open('big', 'wb') as f:\n    while 1: f.write(bytes(5_000_000)); f.flush()", disk_mb=100)
    check(r.ended == "disk" and "too much" in r.first(), f"the disk watch: {r.first()}")
    (fu.ROOT / "work" / "one" / "files" / "big").unlink(missing_ok=True)
    stop = threading.Event()
    threading.Timer(1.5, stop.set).start()
    t = time.monotonic()
    r = go("while 1: pass", cancel=stop)
    check(r.ended == "stopped" and time.monotonic() - t < 30, "Stop ends it")


def case_tests():
    """What counts as passed is counted, not believed."""
    home = fu.ROOT / "work" / "two"
    f = home / "files"

    def tests(**now):
        for p in f.iterdir():
            p.unlink()
        for n, text in now.items():
            (f / (n + ".py")).write_text(text, encoding="utf-8")
        r = box.run("two", home, [box.tester()])
        return r, r.report or {}
    r, got = tests(test_a="import unittest, tool\nclass T(unittest.TestCase):\n    def test_x(self): self.assertEqual(tool.two(), 2)\n"
                          "    @unittest.skip('later')\n    def test_y(self): pass\ndef test_plain(): assert tool.two() == 2\n",
                   b_test="print('a script'); assert 1", tool="def two(): return 2")
    check(r.code == 0 and (got.get("ran"), got.get("failed"), got.get("skipped"), got.get("scripts")) == (2, 0, 1, 1),
          f"classes, plain functions, a script counted apart: {got} {r.out[-300:]}")
    r, got = tests(test_math="class TestMath:\n    def test_add(self): assert 1 + 1 == 3\n")
    check(r.code == 1 and (got.get("ran"), got.get("failed"), got.get("names")) == (1, 1, ["TestMath.test_add"]), f"a plain class is run: {got}")
    r, got = tests(test_a="class TestA:\n    def setup_method(self): self.n = 2\n    def test_x(self): assert self.n == 2\n"
                          "async def test_later(): pass\n")
    check(r.code == 0 and (got.get("ran"), got.get("failed"), got.get("scripts")) == (2, 0, 0), f"its setup, and an async test: {got} {r.out[-300:]}")
    r, got = tests(test_a="async def test_x(): assert 0\ndef test_y(): yield 1\n")
    check(r.code == 1 and got.get("failed") == 2, f"async and generator tests are no empty pass: {got}")
    r, got = tests(test_a="class MathTests:\n    def test_add(self): assert 0\n")
    check(r.code == 1 and got.get("unrun") == ["MathTests.test_add"] and not got.get("scripts") and not got.get("ran"), f"not run is said: {got}")
    r, got = tests(test_a="def test_good(): pass\nclass TestB:\n    def __init__(self): pass\n    def test_b(self): assert 0\n")
    check(r.code == 1 and got.get("unrun") == ["TestB.test_b"] and got.get("ran") == 1, f"not run beside one that was: {got}")
    r, got = tests(test_a="class Fake:\n    def test_connection(self): pass\ndef test_good(): pass\n")
    check(r.code == 0 and got.get("unrun") == [], f"a helper's method is no test: {got}")
    r, got = tests(test_a="def test_good(): pass\ndef test_bad(): assert 0")
    check(r.code == 1 and got.get("failed") == 1 and got.get("names") == ["test_bad"], f"a failure by name: {got}")
    r, got = tests(test_a="import sys\ndef test_good(): pass\nsys.exit(0)")
    check(r.code == 1 and got.get("failed") == 1, f"sys.exit(0) is no pass: {got}")
    r, got = tests(test_a="import os\ndef test_good(): os._exit(0)")
    check(r.code == 1 and got.get("failed") == 1, f"os._exit(0) is no pass: {got}")
    r, got = tests(tool="x = 1")
    check(r.code == 1 and got.get("ran") == 0, f"no tests is no pass: {got}")


def main() -> int:
    if sys.platform != "win32":
        print("ok (Windows only)")
        return 0
    try:
        box.place()
        for pid in ("one", "two"):
            box.open_to(pid, fu.ROOT / "work" / pid)
        try:
            os.listdir(fu.ROOT / "work")
            check(False, "the projects' folder can't be listed")
        except PermissionError:
            check(True, "")
        for case in (case_nothing_without_it, case_it_holds, case_runs, case_limits, case_tests):
            t = time.monotonic()
            case()
            print(f"{case.__name__}: {time.monotonic() - t:.1f} s")
    finally:
        sec.show_names(fu.ROOT / "work")
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
