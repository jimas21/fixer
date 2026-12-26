"""Drills of recovery code that is itself changed (12-26; fixer_drill.py, fixer_update._promote) on throwaway installs with real processes:
the old one judges the new, and hands over to it. recovery_cuts_test.py has what the one in charge then does, anchor_test.py the kept copy. Run in a check only when what guards Fixer is changed (fixer_update.DEEP_SUITES).

    python desktop/run_tests.py recovery          (or this file alone, with the install's venv)
    python desktop/recovery_test.py 31            only the drills whose number is named
"""
from __future__ import annotations

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_test as ut  # noqa: E402
from anchor_test import WAY_BACK, anchor, deep, guarded, in_charge, install, updater  # noqa: E402
from update_test import HERE, TMP, Sandbox, _numbers, check, fu, server  # noqa: E402


# recovery code that is broken in ways a check of its text does not see: the drill that must catch each
BROKEN = {
    "does not parse": ("def _log(msg", "def _log(msg:", "start"),
    "says installed and does nothing": ("def apply(cand", "def apply(cand=None, **_):\n    return _outcome('installed', '')\n\n\ndef _apply(cand", "good"),
    "calls every version healthy": ("def _healthy(gen: str, deep: bool, was: dict) -> tuple[bool, str]:\n",
                                    "def _healthy(gen: str, deep: bool, was: dict) -> tuple[bool, str]:\n    return True, ''\n", "broken-sick"),
    "sends no test message": ("def _probe() -> tuple[bool, str]:\n", "def _probe() -> tuple[bool, str]:\n    return True, ''\n", "broken-mute"),
    "undoes nothing": ("def back(", "def back(*_, **__):\n    return _outcome('nothing', '')\n\n\ndef _back(", "back"),
    "recovers nothing": ("def recover() -> dict | None:\n", "def recover() -> dict | None:\n    return None\n", "cut-put"),
}


def new_code() -> dict[str, bytes]:
    return {n: (HERE / n).read_bytes() for n in fu.KERNEL_FILES}


def changed(old: str, new: str) -> dict[str, bytes]:
    code = new_code()
    text = code["fixer_update.py"].decode()
    assert text.count(old) == 1, old
    code["fixer_update.py"] = text.replace(old, new).encode()
    return code


def judge(sb: Sandbox, code: dict[str, bytes], units=None) -> dict:
    """The recovery code in charge of this install tries `code`."""
    src = TMP / f"judge-{next(_numbers)}"
    for n, data in code.items():
        (src / n).parent.mkdir(parents=True, exist_ok=True)
        (src / n).write_bytes(data)
    return sb.py(f"""
        from pathlib import Path
        dr = fu._drill()
        out = dr.prove({{p.name: p.read_bytes() for p in Path({str(src)!r}).iterdir()}}, {tuple(units) if units else 'dr.UNITS'})
        """)


def drill_29() -> None:
    """12-26: new recovery code is tried by the old: this version passes every drill, each broken one is caught."""
    sb = Sandbox("judged")
    for f in WAY_BACK + ("fixer_probe.py", "pair.py"):
        shutil.copyfile(HERE / f, sb.root / f)
    sb.kernel_dir = sb.root
    sb.py("fu.refresh_kernel(); fu.adopt_owner()")
    sb.kernel_dir = sb.root / "self" / "kernels" / sb.json("self/kernel.json")["now"]
    before = (sb.hashes(), sb.json("self/kernel.json"), sb.json("self/current.json"))
    got = judge(sb, new_code())
    check(got.get("ok") is True and len(got["drills"]) == 14 and not any(got["drills"].values()), f"this version's recovery code passes: {got}")
    with ThreadPoolExecutor(6) as ex:
        tried = list(ex.map(lambda b: judge(sb, changed(b[0], b[1]), [b[2]]), BROKEN.values()))
    for (what, (_, _, unit)), got in zip(BROKEN.items(), tried):
        check(got.get("ok") is False and got["drills"].get(unit), f"recovery code that {what} is caught by '{unit}': {got}")
    code = new_code()
    code["fixer_probe.py"] = b"print('{\"ok\": true}')\n"
    got = judge(sb, code, ["probe"])
    check(got.get("ok") is False, f"a test message that calls everything good is caught: {got}")
    check(before == (sb.hashes(), sb.json("self/kernel.json"), sb.json("self/current.json")) and not sb.journal(), "the install itself was not touched")
    check(not list((sb.root / "tmp").glob("drill-*")), "and nothing of the drills is left")
    said = sb.py("""
        from pathlib import Path
        dr = fu._drill()
        lab = fu.ROOT / "tmp" / "drill-x" / "good"
        out = [dr._safe(Path(fu.DEFAULT_HOME), 1, "Local\\\\FixerDrill1"), dr._safe(fu.ROOT, 1, "Local\\\\FixerDrill1"), dr._safe(lab, 8765, "Local\\\\FixerDrill1"),
               dr._safe(lab, 1, "Global\\\\FixerDesktopTray"), dr._safe(lab, 1, "Local\\\\FixerDrill1")]
        """)
    check(all(said[:4]) and said[4] == "", f"a drill is refused on the real folder, port or mutex: {said}")


def drill_31() -> None:
    """12-26: new recovery code takes over only after the old one tried it, and goes back with the update that brought it."""
    sb = guarded("recovery")
    old = in_charge(sb)
    was, stub = anchor(sb), (sb.root / "self" / "start.pyw").read_bytes()
    res = deep(sb, {"fixer_update.py": updater("# Fixer's start (written by", "# Fixer's own start (written by"), "fixer_desktop.py": server(2)})
    check(res["asked"]["deep"] == [["desktop/fixer_update.py", "installing changes and going back"]], f"the part and what it guards: {res['asked']['deep']}")
    got = install(sb, res)
    now = sb.json("self/kernel.json")
    check(got.get("result") == "installed" and got.get("recovery") == "new" and now["now"] != old and now["before"] == old, f"in charge, the old one behind it: {got} {now}")
    check(b"Fixer's own start" in (sb.root / "self" / "start.pyw").read_bytes(), "with its own start file")
    check(anchor(sb) == was, "the kept deploy is as it was")
    in_charge(sb)
    for _ in range(9):
        if in_charge(sb) == old:
            break
        res = sb.kernel("back")[1]
        check(res.get("result") == "installed", f"undone: {res}")
    check(in_charge(sb) == old and (sb.root / "self" / "start.pyw").read_bytes() == stub, "undone, the recovery code and start file of before are back too")
    sb.ends(sb.first, 1, "confirmed", "installed")
    sb.py("fu.work_clear()")


def drill_31_late() -> None:
    """12-26: the power goes right after an install, before the trial of the recovery code it brought: the next check makes up for it."""
    sb = guarded("late")
    old = in_charge(sb)
    res = deep(sb, {"fixer_update.py": updater()})
    install(sb, res, "confirmed")
    check(in_charge(sb) == old, "cut off before the trial: the old one is in charge")
    sb.kernel("launch")
    sb.kernel("check")
    check(in_charge(sb) != old, "and the trial is made up for")


# longest first, so they overlap
DRILLS = [drill_29, drill_31, drill_31_late]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
