"""Drills of what recovery code does once it is in charge, whichever it is (12-26): a good version, a broken one, a power cut; and a new one
that is broken never takes over. And of files that are no Python, and of a fixed check that is changed with the change. On throwaway
installs with real processes, as in recovery_test.py. Run in a check only when what guards Fixer is changed (fixer_update.DEEP_SUITES).

    python desktop/run_tests.py recovery_cuts     (or this file alone, with the install's venv)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_test as ut  # noqa: E402
from anchor_test import guarded, deep, in_charge, install, updater  # noqa: E402
from recovery_test import BROKEN  # noqa: E402
from update_test import Sandbox, check, server  # noqa: E402


def five(sb: Sandbox, version: int, says: str, cuts, whole: bool = True) -> None:
    """The five things recovery code is for, on an install after its recovery code was changed (or was not accepted). (A power cut at
    every state: drill 27 for the code in charge, and the trial itself for new code.)"""
    sb.py("fu._stop_all()")
    start = lambda: sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])  # noqa: E731
    start()
    check(sb.wait_state(version=version).get("version") == version, f"{says}: it starts")
    res = sb.update({"fixer_desktop.py": server(version + 1)})
    check(res.get("result") == "installed" and sb.wait_state(version=version + 1).get("version") == version + 1, f"{says}: a good version goes in: {res}")
    good = sb.json("self/current.json")["gen"]
    if whole:
        res = sb.update({"fixer_desktop.py": server(version + 2, "crash")})
        check(res.get("result") == "went_back", f"{says}: a broken one does not stay: {res}")
        sb.ends(good, version + 1, "reverted", "went_back")
    sb.py("fu.work_clear()")
    for cut in cuts:
        sb.py("fu.work_clear()")
        chk = sb.check({"fixer_desktop.py": server(version + 3, "sick" if cut.startswith("revert") else "good")})
        install(sb, chk, cut)
        sb.py("fu._stop_all()")                          # (the power is gone: nothing runs any more)
        rc, out = start()
        want = version + 3 if cut == "confirmed" else version + 1
        st = sb.wait_state(version=want)
        check(st.get("version") == want, f"{says}: cut off at '{cut}', the next start puts it right: {st} {out[-200:]}")
        sb.whole(sb.json("self/current.json")["gen"])


def drill_31_cuts() -> None:
    """12-26: what another recovery code than the first does once it is in charge (here the owner brought it: the trial is drill 31's)."""
    other_one("other-one", ("swapping",))


def drill_31_cuts_later() -> None:
    """12-26: the same, cut off further on."""
    other_one("other-two", ("probing", "reverting"), whole=False)


def other_one(name: str, cuts, whole: bool = True) -> None:
    sb = guarded(name)
    old = in_charge(sb)
    (sb.root / "fixer_update.py").write_text(updater(), encoding="utf-8")
    sb.py("fu.adopt_owner(); fu.refresh_kernel()")
    check(in_charge(sb) != old, "another one is in charge")
    five(sb, 1, "new recovery code", cuts, whole)


def drill_32() -> None:
    """12-26: recovery code that is broken never takes over; the version runs on with the old, which still does its work."""
    sb = guarded("not-taken")
    old = in_charge(sb)
    what = "calls every version healthy"
    res = deep(sb, {"fixer_update.py": updater(*BROKEN[what][:2]), "fixer_desktop.py": server(2)})
    got = install(sb, res)
    check(got.get("result") == "installed" and "broken-sick" in str(got.get("recovery")) and in_charge(sb) == old, f"it {what}: not put in charge, and he is told: {got}")
    five(sb, 2, "old recovery code", ())


def drill_33() -> None:
    """12-26: a fixed check that no longer fits is changed with the change, and he is told which no longer hold."""
    sb = guarded("pins", suites={"guard_test.py": ut.DOOR})
    opened = {"fixer_desktop.py": server(2) + "# the door is open\n"}
    res = sb.check(opened)
    check([f["gate"] for f in res.get("failed", [])] == ["pinned check"] and not res.get("needs_approval"), f"without changing the check it does not pass: {res}")
    sb.write("checks/guard_test.py", "import sys\nsys.exit('FAIL: always')\n")
    res = sb.kernel("check")[1]
    check([(f["gate"], f["name"]) for f in res.get("failed", [])] == [("check", "guard_test.py")], f"nor with a check that fails itself: {res}")
    sb.write("checks/guard_test.py", "import sys\nprint('ok')\nsys.exit(0)\n")
    res = sb.kernel("check")[1]
    check(res.get("needs_approval") and res.get("no_longer") == ["guard_test.py"] and ["desktop/guard_test.py", "a check that every change has to pass"] in res["deep"],
          f"with it he is asked, and told: {res}")
    sb.py("fu.work_approve()")
    res = sb.kernel("check")[1]
    check(not res.get("ok") and res.get("needs_approval"), f"a yes to a question that did not name it is not enough: {res}")
    sb.py("fu.work_approve(['guard_test.py'])")
    got = install(sb, sb.kernel("check")[1])
    check(got.get("result") == "installed" and "recovery" not in got, f"his yes installs it: {got}")
    in_charge(sb)
    check("always" not in (sb.kernel_dir / "pins" / "guard_test.py").read_text() and "exit(0)" in (sb.kernel_dir / "pins" / "guard_test.py").read_text(), "and that is the fixed check from now on")
    res = sb.check({"fixer_desktop.py": server(3)})
    check(res.get("ok"), f"the next change passes it: {res}")


def drill_34() -> None:
    """12-26: files are deleted and renamed, and others than Python belong to the code; going back brings all of it back."""
    sb = guarded("kinds")
    (sb.root / "phonebook.json").write_text('{"his": 1}', encoding="utf-8")
    sb.py("fu._stop_all()")
    (sb.root / "words.py").write_text("A = 1\n")
    sb.first = sb.py("out = fu.adopt_owner()")
    sb.kernel("launch")
    for rel, text, gate in (("menu.json", "{broken", "parses"), ("tidy.ps1", "function {\n", "parses"), ("phonebook.json", "{}", "mine to change"), ("tray.json", "{}", "mine to change")):
        sb.py("fu.work_clear()")
        res = sb.check({rel: text})
        check([(f["gate"], f["name"]) for f in res.get("failed", [])] == [(gate, rel)], f"{rel}: {gate}: {res}")
    sb.py("fu.work_clear()")
    said = sb.py("""
        out = []
        for rel in ("tray.py", "fixer_desktop.py", "fixer_update.py", "../keys.json"):
            try:
                fu.work_drop(rel); out.append("dropped")
            except fu.Trouble as e:
                out.append(str(e))
        """)
    check(all("not deleted" in x for x in said[:3]) and "no file of" in said[3], f"what nothing works without is not deleted: {said}")
    files = {"menu.json": '{"a": 1}\n', "page.html": "<p>hi</p>\n", "tidy.ps1": "Write-Output 'x'\n", "names.py": "A = 1\n"}
    sb.py("fu.work_drop('words.py')")
    res = sb.update(files)
    check(res.get("result") == "installed" and sorted(res["files"]) == sorted([*files, "words.py"]), f"installed: {res}")
    check(all((sb.root / f).read_text() == t for f, t in files.items()) and not (sb.root / "words.py").exists(), "the new ones are there, the deleted one is not")
    two = sb.json("self/current.json")["gen"]
    pend = sb.py("out = [[p['rel'], p['gone']] for p in fu.pending()]")
    check(["words.py", True] in pend and ["menu.json", False] in pend, f"the repo is told of both: {pend}")
    res = sb.update({"menu.json": '{"a": 2}\n'})
    check(res.get("result") == "installed" and sb.json("menu.json") == {"a": 2}, "a data file is changed like code")
    res = sb.kernel("back")[1]
    check(res.get("gen") == two and sb.json("menu.json") == {"a": 1}, f"and comes back like code: {res}")
    res = sb.kernel("back")[1]
    check(res.get("result") == "installed" and (sb.root / "words.py").is_file() and not any((sb.root / f).exists() for f in files), f"undone: {res}")
    check(sb.json("phonebook.json") == {"his": 1} and sb.json("keys.json") == {"key": "dummy"}, "records that lie beside the code are never touched")
    check(sb.py("out = fu.pending()") == [], "and there is nothing left for the repo to take in")


# longest first, so they overlap
DRILLS = [drill_32, drill_31_cuts, drill_31_cuts_later, drill_34, drill_33]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
