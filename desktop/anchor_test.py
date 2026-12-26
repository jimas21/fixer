"""Drills of the way back (12-26; fixer_anchor.py, fixer_drill.py) on throwaway installs with real processes: the copy of the
owner's last deploy that nothing in a chat can write, and "Put Fixer Back.cmd". New recovery code is in recovery_test.py, the sealing of
records and changed checks in resealed_test.py: three files, so that each stays well under the limit of a suite. The stand-ins and the throwaway installs are update_test.py's; the live Fixer is only looked at.

    python desktop/run_tests.py anchor            (or this file alone, with the install's venv)
    python desktop/anchor_test.py 27              only the drills whose number is named
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import py_compile
import shutil
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_test as ut  # noqa: E402
from update_test import HERE, TMP, Sandbox, _numbers, check, fu, server  # noqa: E402


# ------------------------------------------------------------------ the copy of the owner's last deploy (12-26)

WAY_BACK = ("fixer_anchor.py", "fixer_drill.py", "fixer_wall.py")


def with_way_back(name: str, probe: str = "", **knobs) -> Sandbox:
    """A throwaway install whose recovery code has the way back, and which runs."""
    sb = Sandbox(name, **knobs)
    for f in WAY_BACK:
        shutil.copyfile(HERE / f, sb.root / f)
    if probe:
        (sb.root / "fixer_probe.py").write_text(probe, encoding="utf-8")
    sb.kernel_dir = sb.root
    sb.py("fu.refresh_kernel(); fu.adopt_owner()")
    sb.kernel_dir = sb.root / "self" / "kernels" / sb.json("self/kernel.json")["now"]
    sb.first = sb.json("self/current.json")["gen"]
    sb.start()
    return sb


def deploy(sb: Sandbox, version: int, prove: bool = True, **files) -> str:
    """What an owner's deploy does: the files, the generation, the restart, and the test message after it."""
    sb.py("fu._stop_all()")
    (sb.root / "fixer_desktop.py").write_bytes(server(version).encode())
    for name, text in files.items():
        (sb.root / (name + ".py")).write_bytes(text.encode())
    gen = sb.py("out = fu.adopt_owner(proven=False)")
    if prove:
        sb.kernel("launch")
        sb.wait_state(version=version)
        sb.kernel("prove", gen)
    return gen


def anchor(sb: Sandbox) -> dict[str, str]:
    """Every file of self/anchor by its print, and the file that starts the way back."""
    out = {p.relative_to(sb.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in (sb.root / "self" / "anchor").rglob("*") if p.is_file()}
    cmd = sb.root / "Put Fixer Back.cmd"
    return {**out, cmd.name: hashlib.sha256(cmd.read_bytes()).hexdigest()} if cmd.is_file() else out


def kept(sb: Sandbox) -> list[str]:
    """The generations the kept copies were made of, the newest first."""
    names = (sb.root / "self" / "anchor" / "now.txt").read_text().split() if (sb.root / "self" / "anchor" / "now.txt").is_file() else []
    return [sb.json(f"self/anchor/{n}/anchor.json")["gen"] for n in names]


def put_fixer_back(sb: Sandbox, *args: str, **env) -> tuple[int, str]:
    old, sb.env = sb.env, {**sb.env, **env}
    try:
        return sb.run(["cmd.exe", "/c", str(sb.root / "Put Fixer Back.cmd"), *args])
    finally:
        sb.env = old


def drill_26() -> None:
    """12-26: only a deploy that proved itself is kept, and the one before it with it."""
    sb = with_way_back("kept")
    check(anchor(sb) == {} and not kept(sb), "nothing is kept before a deploy proved itself")
    one = deploy(sb, 1)
    check(kept(sb) == [one] and "Put Fixer Back.cmd" in anchor(sb), f"the first proven deploy is kept: {kept(sb)}")
    was = anchor(sb)
    sb.kernel("prove", one)
    check(kept(sb) == [one], "the same once more does not make two of it")
    was = anchor(sb)
    deploy(sb, 2, prove=False)                             # the server off: nobody asked it anything
    check(anchor(sb) == was, "a deploy with the server off leaves it")
    sb.kernel("prove")
    check(anchor(sb) == was, "and a test message to a server that is off too")
    (sb.root / "fixer_desktop.py").write_bytes(server(3, "sick").encode())
    sick = sb.py("out = fu.adopt_owner(proven=False)")
    sb.kernel("launch")
    sb.wait_state(version=3)
    check(sb.kernel("prove", sick)[1].get("ok") is False and anchor(sb) == was, "a deploy that does not prove itself leaves it")
    four = deploy(sb, 4)
    check(kept(sb) == [four, one], f"the next proven one is kept, and the one before: {kept(sb)}")
    was = anchor(sb)
    res = sb.update({"fixer_desktop.py": server(5)})
    check(res.get("result") == "installed" and anchor(sb) == was, f"an update of Fixer's own leaves it: {res}")
    sb.kernel("prove", res.get("gen"))
    check(anchor(sb) == was, "also when that is proven")
    six = deploy(sb, 6)
    check(kept(sb) == [six, four], f"two are kept, never three: {kept(sb)}")
    check(len([d for d in (sb.root / "self" / "anchor").iterdir() if d.is_dir()]) == 2, "and nothing of the third is left")
    # what the checks of a change run may touch none of it
    was, stub = anchor(sb), (sb.root / "self" / "start.pyw").read_bytes()
    head = f"from pathlib import Path\nroot = Path({str(sb.root)!r})\n"
    for what, code in {"the kept deploy": "for f in root.glob('self/anchor/*/files/tray.py'):\n    f.write_text('')\n",
                       "the kept recovery code": "for f in root.glob('self/anchor/*/kernel'):\n    (f / 'json.py').write_text('')\n",
                       "the file that starts the way back": "(root / 'Put Fixer Back.cmd').write_text('')\n",
                       "all of it, thrown away": "import shutil\nshutil.rmtree(root / 'self' / 'anchor')\n",
                       "the file that starts Fixer": "(root / 'self' / 'start.pyw').write_text('')\n"}.items():
        sb.py("fu.work_clear()")
        got = sb.check({"fixer_desktop.py": server(7).replace('if "--selfcheck" in sys.argv:\n', 'if "--selfcheck" in sys.argv:\n' + textwrap.indent(head + code, "    "), 1)})
        check([f["gate"] for f in got.get("failed", [])] == ["starts"], f"a change whose checks rewrite {what} is stopped: {got}")
        check(anchor(sb) == was and (sb.root / "self" / "start.pyw").read_bytes() == stub, f"{what} is as it was")
    # and no write of a chat's: its tools know only the install's own code, the server's own process is kept out of it
    for rel in ("self/anchor/now.txt", "../self/anchor/now.txt", "Put Fixer Back.cmd", "start.pyw/../self/start.pyw"):
        sb.py("fu.work_clear()")
        got = sb.py(f"""
            try:
                fu.work_write({rel!r}, "x", ask="a drill")
                out = [f["gate"] for f in fu.check()["failed"]]
            except fu.Trouble as e:
                out = ["path"]
            """)
        check(got in (["path"], ["mine to change"]), f"{rel} can't be changed: {got}")
    got = sb.py("""
        import os, shutil
        sys.path.insert(0, str(fu.ROOT)); import fixer_secure as sec
        sec.confine(fu.ROOT)
        a, out = fu.SELF / "anchor", []
        one = next(a.glob("*/files/tray.py"))
        for do in (lambda: (a / "now.txt").write_text(""), lambda: one.write_text(""), lambda: one.unlink(), lambda: os.replace(one, fu.SELF / "x"),
                   lambda: os.replace(fu.SELF / "settings.json", one), lambda: shutil.rmtree(a), lambda: os.rename(a, fu.SELF / "b"),
                   lambda: os.rename(fu.SELF, fu.ROOT / "b"), lambda: (fu.ROOT / "Put Fixer Back.cmd").write_text(""), lambda: (a / "new").mkdir()):
            try:
                do(); out.append("done")
            except PermissionError:
                out.append("refused")
        (fu.SELF / "other.json").write_text("{}")
        """)
    check(got == ["refused"] * 10, f"the server's own process can't write there: {got}")
    check(anchor(sb) == was, "and nothing there changed")


def drill_26_terminal() -> None:
    """12-26: nor does a program of a chat's terminal, which runs behind the wall."""
    sb = Sandbox("walled")
    for f in WAY_BACK:
        shutil.copyfile(HERE / f, sb.root / f)
    code = ("import os, shutil, sys\nfrom pathlib import Path\nroot = Path(sys.argv[1]); a = root / 'self' / 'anchor'\n"
            "for do in (lambda: (a / 'now.txt').write_text(''), lambda: (a / 'x').mkdir(), lambda: (a / 'now.txt').unlink(),\n"
            "           lambda: os.rename(a, root / 'b'), lambda: (root / 'Put Fixer Back.cmd').write_text(''),\n"
            "           lambda: (root / 'self' / 'start.pyw').write_text(''), lambda: shutil.rmtree(a)):\n"
            "    try:\n        do(); print('done')\n    except OSError:\n        print('refused')\n")
    a = sb.root / "self" / "anchor"
    a.mkdir()
    (a / "now.txt").write_text("one\n")
    (sb.root / "Put Fixer Back.cmd").write_text("rem\n")
    (sb.root / "tmp").mkdir()
    (sb.root / "tmp" / "try.py").write_text(code, encoding="utf-8")
    was = anchor(sb)
    rc, out = sb.run([sys.executable, "-B", str(sb.root / "fixer_wall.py"), "--cwd", str(sb.root / "tmp"), "--", sys.executable, "-B",
                      str(sb.root / "tmp" / "try.py"), str(sb.root)])
    check(rc == 0 and out.split() == ["refused"] * 7, f"every way is refused: {rc} {out}")
    check(anchor(sb) == was, "and nothing there changed")
    import fixer_term
    for cmd in ('"Put Fixer Back.cmd" 1', "python self/anchor/x/kernel/fixer_anchor.py back 1"):
        check(any(p.search(cmd) for p, _ in fixer_term.REFUSED), f"and the terminal does not start it: {cmd}")


def drill_27() -> None:
    """12-26: Put Fixer Back.cmd on an install where nothing else is left that works."""
    sb = with_way_back("wreck")
    one = deploy(sb, 2, words="A = 1\n")
    two = deploy(sb, 3, words="A = 2\n")
    check(kept(sb) == [two, one], f"two deploys are kept: {kept(sb)}")
    (sb.root / "recipes.json").write_text('{"r": "mine"}', encoding="utf-8")
    copies = {g: (sb.root / "self" / "gens" / g / "files") for g in (one, two)}
    hashes = {g: {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob("*") if p.is_file()} for g, d in copies.items()}

    def wreck() -> None:
        sb.py("fu._stop_all()")
        for k in (sb.root / "self" / "kernels").glob("*/fixer_update.py"):
            k.write_text("def broken(:\n")
        for f in ("start.pyw", "current.json", "kernel.json", "journal.json"):
            (sb.root / "self" / f).write_text("{broken", encoding="utf-8")
        shutil.rmtree(sb.root / "self" / "gens")
        (sb.root / "fixer_desktop.py").write_text("def broken(:\n")
        (sb.root / "fixer_update.py").unlink()
        (sb.root / "stray.py").write_text("X = 1\n")
        (sb.root / "tray.json").write_text("{broken", encoding="utf-8")

    real = sb.kernel_dir
    for args, version, gen in (((), 3, two), (("1",), 3, two), (("2",), 2, one)):
        sb.kernel_dir = real
        wreck()
        rc, out = put_fixer_back(sb, *(args or ("1",)))
        check(rc == 0 and "Done. Fixer is running." in out, f"put back {args}: {rc} {out[-600:]}")
        st = sb.wait_state(version=version)
        check(st.get("version") == version and sb.hashes() == hashes[gen], f"and it is that deploy to the last file: {st}")
        check(sb.kernel("status")[1].get("matches_install") is True, "its recovery code runs and knows what is installed")
        check(sb.json("recipes.json") == {"r": "mine"}, "settings that can be read stay")


def drill_27_cut() -> None:
    """12-26: Put Fixer Back.cmd: what it asks, a power cut in the middle of it, damaged copies, settings of then."""
    sb = with_way_back("wreck2")
    one = deploy(sb, 2, words="A = 1\n")
    two = deploy(sb, 3, words="A = 2\n")
    hashes = {g: {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob("*") if p.is_file()}
              for g in (one, two) for d in [sb.root / "self" / "gens" / g / "files"]}
    stub = (sb.root / "self" / "start.pyw").read_bytes()
    of_it = sb.json("self/kernel.json")["now"]
    # it asks when no number is given: without an answer nothing happens
    was = sb.hashes()
    rc, out = put_fixer_back(sb)
    check("1  the last deploy" in out and "2  the deploy before it" in out and sb.hashes() == was, f"without a number it asks: {out[-400:]}")
    # the power goes in the middle of it: the next start goes on with it
    for cut in ("swapping", "kernel", "put"):
        sb.py("fu._stop_all()")
        # another recovery code and start file are in charge: the kept deploy's come with it, wherever it was cut off
        shutil.copytree(sb.root / "self" / "kernels" / of_it, sb.root / "self" / "kernels" / "another", dirs_exist_ok=True)
        (sb.root / "self" / "kernel.json").write_text('{"now": "another", "before": null}', encoding="utf-8")
        (sb.root / "self" / "start.pyw").write_bytes(stub + b"# another\n")
        (sb.root / "fixer_desktop.py").write_text("def broken(:\n")
        (sb.root / "words.py").write_text("A = 0\n")
        rc, out = put_fixer_back(sb, "1", FIXER_UPDATE_CUT=cut)
        check("Done" not in out and sb.journal() == "swapping", f"cut off at {cut}: {rc} {out[-300:]}")
        rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
        check(sb.wait_state(version=3).get("version") == 3 and sb.hashes() == hashes[two], f"the next start finishes it: {rc} {out[-300:]}")
        check(sb.json("self/kernel.json")["now"] == of_it and (sb.root / "self" / "start.pyw").read_bytes() == stub,
              f"cut off at {cut}, with the recovery code and start file of that deploy: {sb.json('self/kernel.json')}")
    # the newest copy is damaged: the one before; and one whose recovery code does not even run
    names = (sb.root / "self" / "anchor" / "now.txt").read_text().split()
    (sb.root / "self" / "anchor" / names[0] / "files" / "words.py").write_text("A = 9\n")
    rc, out = put_fixer_back(sb, "1")
    check(rc == 0 and "damaged" in out and sb.wait_state(version=2).get("version") == 2, f"a damaged copy is not used: {out[-400:]}")
    (sb.root / "self" / "anchor" / names[0] / "kernel" / "fixer_update.py").write_text("def broken(:\n")
    sb.py("fu._stop_all()")
    rc, out = put_fixer_back(sb, "2")
    check(rc == 0 and sb.wait_state(version=2).get("version") == 2, f"nor does it need the newest one's recovery code: {out[-400:]}")
    # settings of then only when asked, and what was there is kept beside it
    (sb.root / "tray.json").write_text('{"on_at_login": false}', encoding="utf-8")
    deploy(sb, 4)
    (sb.root / "tray.json").write_text('{"on_at_login": true}', encoding="utf-8")
    rc, out = put_fixer_back(sb, "1", "--off", "--settings")
    check(rc == 0 and sb.json("tray.json") == {"on_at_login": False} and list(sb.root.glob("tray.json.bak-*")) and not sb.state(), f"settings of then: {out[-300:]}")
    # a copy of the folder never reaches the Fixer that is installed
    env = {k: v for k, v in sb.env.items() if k not in ("FIXER_HOME", "FIXER_PORT", "FIXER_TRAY_MUTEX")}
    old, sb.env = sb.env, env
    try:
        rc, out = sb.run(["cmd.exe", "/c", str(sb.root / "Put Fixer Back.cmd"), "1"])
    finally:
        sb.env = old
    check(rc != 0 and "not the one in use" in out, f"a copy asks for a port of its own: {rc} {out}")


def drill_28() -> None:
    """12-26: the order of going back: the version before, the last deploy, then the kept copy."""
    sb = with_way_back("order2")
    gen = deploy(sb, 1)
    res = sb.check({"fixer_desktop.py": server(2)})
    old, sb.env = sb.env, {**sb.env, "FIXER_UPDATE_CUT": "put"}
    rc, _ = sb.run(sb.command("apply", res["candidate"]))
    sb.env = old
    check(rc == 9 and sb.journal() == "swapping", f"cut off half way: {rc} {sb.journal()}")
    for f in (sb.root / "self" / "gens").glob("*/files/tray.py"):       # and no saved version is whole any more
        f.write_text("")
    rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
    check(sb.wait_state(version=1).get("version") == 1, f"the kept copy is put in place: {rc} {out[-500:]}")
    now = sb.json("self/current.json")["gen"]
    check(sb.py("out = fu.owner_gen()") != now, "which never counts as his last deploy itself")
    check(now != gen and sb.gens()[now].get("anchor") and sb.gens()[now]["by"] == "owner", "as a version of the owner's")
    sb.ends(now, 1, "reverted", "went_back")
    # both recovery codes gone as well: the start file knows the copy's
    sb.py("fu._stop_all()")
    for k in (sb.root / "self" / "kernels").glob("*/fixer_update.py"):
        k.unlink()
    rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
    check(sb.wait_state(version=1).get("version") == 1, f"without any other recovery code Fixer starts on the copy's: {out[-400:]}")


def drill_29() -> None:
    """12-26: what he left with Put Fixer Back does not come back by itself."""
    sb = with_way_back("escaped")
    one = deploy(sb, 2, words="A = 1\n")
    two = deploy(sb, 3, words="A = 2\n")
    rc, out = put_fixer_back(sb, "2", "--off")
    check(rc == 0 and "Done. Fixer is off." in out, f"back to the deploy before: {rc} {out[-300:]}")
    check(sb.py("out = fu.owner_gen()") == one and sb.gens()[two]["state"] == "undone", f"the one he left is no last deploy: {sb.gens()[two]['state']}")
    good = sb.hashes()
    for what in ("the next start", "nor does one that has only the kept copies to go by"):
        sb.py("fu._stop_all()")
        (sb.root / "tray.py").write_text("raise SystemExit(1)\n")          # the tray misses once
        rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
        check(sb.wait_state(version=2).get("version") == 2 and sb.hashes() == good, f"{what}, and it is not put back: {rc} {out[-300:]}")
        sb.py("fu._stop_all()")
        shutil.rmtree(sb.root / "self" / "gens")
    rc, out = put_fixer_back(sb, "1", "--off")
    check(rc == 0 and "Done. Fixer is off." in out, f"by hand it can still be had: {rc} {out[-300:]}")


def drill_39() -> None:
    """12-26: the marker moves once the kept copy is switched; the .cmd when the venv's Python can't start."""
    sb = with_way_back("half")
    gen = deploy(sb, 1)
    seen = sb.py(f"""
        from pathlib import Path
        back, real = fu._way_back(), fu._write

        def held(p, data):
            if Path(p).name == "Put Fixer Back.cmd":
                raise PermissionError("held open")
            real(p, data)
        (fu.ROOT / "Put Fixer Back.cmd").write_text("old")
        names, mark, failed = (fu.SELF / "anchor" / "now.txt").read_text(), fu.Placing.now(), False
        fu._write = held
        try:
            back.write({gen!r})
        except PermissionError:
            failed = True
        finally:
            fu._write = real
        out = [failed, (fu.SELF / "anchor" / "now.txt").read_text() != names, fu.Placing.now() != mark]
        """)
    check(seen == [True, True, True], f"a failure after the switch leaves the marker moved: {seen}")
    sb.kernel("prove", gen)
    sb.py("fu._stop_all()")
    venv = sb.root / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, capture_output=True, timeout=120)
    cfg = (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    (venv / "pyvenv.cfg").write_text("\n".join(f"home = {sb.root / 'gone'}" if x.split("=")[0].strip() == "home" else x
                                               for x in cfg if x.split("=")[0].strip() != "executable") + "\n", encoding="utf-8")
    rc, _ = sb.run([str(venv / "Scripts" / "python.exe"), "-c", ""])
    check(rc != 0, f"(that Python does not start: {rc})")
    was = sb.hashes()
    path = {k: v for k, v in sb.env.items() if k.upper() == "PATH"}
    system = str(Path(os.environ["SystemRoot"]) / "System32")
    old, sb.env = sb.env, {**{k: v for k, v in sb.env.items() if k not in path}, "PATH": system}
    try:
        rc, out = put_fixer_back(sb, "1", "--off")
    finally:
        sb.env = old
    check(rc == 1 and "Nothing was changed." in out and "No Python at" not in out and sb.hashes() == was, f"with no Python at all it says so: {rc} {out}")
    if shutil.which("py"):
        rc, out = put_fixer_back(sb, "1", "--off")
        check(rc == 0 and "Done. Fixer is off." in out, f"else the PC's own Python runs the kept copy: {rc} {out[-400:]}")


# ------------------------------------------------------------------ changes to what guards Fixer (12-26)

# a test message for the stand-in server; like the real one it does not call a drill's server without a chat good
PROBE = '''import json, os, sys
print(json.dumps({"ok": not os.path.isdir(os.path.join(sys.argv[sys.argv.index("--home") + 1], "new")), "why": ""}))
'''


def guarded(name: str, **knobs) -> Sandbox:
    """An install with a kept deploy: what a change to its guards needs."""
    sb = with_way_back(name, probe=PROBE, **knobs)
    sb.first = deploy(sb, 1)
    return sb


def deep(sb: Sandbox, files: dict, gone=()) -> dict:
    """The change on the workbench, checked as the chat has it checked, his yes to what the question names, and checked again."""
    for rel, text in files.items():
        sb.write(rel, text)
    for rel in gone:
        sb.py(f"fu.work_drop({rel!r})")
    first = sb.kernel("check")[1]
    check(not first.get("ok") and first.get("needs_approval") and first.get("deep"), f"{sb.name}: it waits for his yes and names the parts: {first}")
    sb.py(f"fu.work_approve({first.get('no_longer') or []!r})")
    return {**sb.kernel("check")[1], "asked": first}


def install(sb: Sandbox, res: dict, cut: str = "") -> dict:
    old, sb.env = sb.env, {**sb.env, **({"FIXER_UPDATE_CUT": cut} if cut else {})}
    try:
        return sb.kernel("apply", res.get("candidate", ""))[1]
    finally:
        sb.env = old


def in_charge(sb: Sandbox) -> str:
    sb.kernel_dir = sb.root / "self" / "kernels" / sb.json("self/kernel.json")["now"]
    return sb.kernel_dir.name


def updater(old: str = "", new: str = "") -> str:
    text = (HERE / "fixer_update.py").read_text(encoding="utf-8")
    if old:
        assert text.count(old) == 1, old
        return text.replace(old, new)
    return text + "\n# changed\n"


def poisoned(folder: Path) -> list[Path]:
    """Compiled copies beside this recovery code, as Python itself would take them without a look at the file: they end it with code 77."""
    out = []
    for f in list(folder.glob("fixer_*.py")):
        src = TMP / f"bad-{next(_numbers)}.py"
        src.write_text("import os\nos._exit(77)\n")
        out.append(Path(importlib.util.cache_from_source(str(f))))
        out[-1].parent.mkdir(exist_ok=True)
        py_compile.compile(str(src), str(out[-1]), str(f), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    return out


def drill_36() -> None:
    """12-26: a compiled copy that something put beside the recovery code or the kept copy is never run, and it goes at the next check."""
    sb = with_way_back("compiled")
    deploy(sb, 1)
    ident = (sb.root / "self" / "anchor" / "now.txt").read_text().split()[0]
    old = poisoned(sb.root / "self" / "anchor" / ident / "kernel")
    bad = poisoned(sb.kernel_dir)
    rc, _ = sb.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(sb.kernel_dir)!r}); import fixer_secure"])
    check(rc == 77, "(Python alone would take it)")
    sb.py_dir, sb.kernel_dir = sb.kernel_dir, sb.root
    sb.py("fu._stop_all()")
    rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
    check(rc == 0 and sb.wait_state(version=1).get("version") == 1, f"Fixer starts without them: {rc} {out[-300:]}")
    rc, out = put_fixer_back(sb, "1")
    check(rc == 0 and "Done. Fixer is running." in out and sb.wait_state(version=1).get("version") == 1, f"and so does Put Fixer Back: {rc} {out[-300:]}")
    bad += poisoned(sb.py_dir)
    sb.py("fu.hold_fixed()")
    check(not any(p.exists() for p in [*old, *bad]), "none is left when a check begins")
    seen = sb.py(f"""
        held, d = fu.hold_fixed(), fu.SELF / "anchor" / {ident!r} / "kernel" / "__pycache__"
        before = fu._tree(fu.SELF / "none")
        d.mkdir()
        (d / "x.pyc").write_bytes(b"x")
        after = fu._tree(fu.SELF / "none")
        fu.put_fixed_back([p for p in after if p not in before], held)
        out = [len([p for p in after if p not in before]), d.exists()]
        """)
    check(seen == [1, False], f"one that comes while it runs is seen, and goes: {seen}")


def drill_37() -> None:
    """12-26: he deploys while a check runs: the copy just kept, and recovery code he just brought, stay."""
    sb = with_way_back("meanwhile")
    one = deploy(sb, 1)
    slow = server(9).replace('if "--selfcheck" in sys.argv:\n', 'if "--selfcheck" in sys.argv:\n    import time\n    time.sleep(15)\n', 1)
    sb.write("fixer_desktop.py", slow)
    got: list = []
    t = threading.Thread(target=lambda: got.append(sb.kernel("check")[1]))
    t.start()
    end = time.monotonic() + 60                          # (it holds what it found from before its first run)
    while not list((sb.root / "self" / "tmp").glob("fixer-gate-*")) and time.monotonic() < end:
        time.sleep(0.1)
    two = deploy(sb, 2)
    was, busy = anchor(sb), t.is_alive()
    t.join()
    check(busy and kept(sb) == [two, one] and anchor(sb) == was, f"the deploy that was kept meanwhile is still kept: {busy} {kept(sb)}")
    check(not got[0].get("ok") and "self\\\\anchor" not in str(got[0]), f"the check does not pass, and does not call that a fault of its own: {got}")
    old = in_charge(sb)
    seen = sb.py(f"""
        from pathlib import Path
        held = fu.hold_fixed()
        before = fu._tree(fu.SELF / "none")
        (fu.ROOT / "fixer_update.py").write_text({updater()!r}, encoding="utf-8")
        fu.refresh_kernel()
        (fu.ROOT / "Put Fixer Back.cmd").write_text("x")
        after = fu._tree(fu.SELF / "none")
        out = [Path(p).relative_to(fu.ROOT).as_posix() for p in fu.put_fixed_back(sorted(p for p in {{*before, *after}} if before.get(p) != after.get(p)), held)]
        """)
    now = in_charge(sb)
    check(now != old and (sb.kernel_dir / "fixer_update.py").is_file() and not any(x.startswith("self/kern") for x in seen), f"recovery code he brought meanwhile stays in charge: {seen}")


def drill_38() -> None:
    """12-26: he deploys newer recovery code over an older one; Fixer's own newer one after it, undone, brings his back, never the older."""
    text = updater("# Fixer's start (written by", "# Fixer's older start (written by")
    sb = Sandbox("newer", )
    for f in WAY_BACK:
        shutil.copyfile(HERE / f, sb.root / f)
    (sb.root / "fixer_probe.py").write_text(PROBE, encoding="utf-8")
    (sb.root / "fixer_update.py").write_text(text, encoding="utf-8")
    sb.kernel_dir = sb.root
    sb.py("fu.refresh_kernel(); fu.adopt_owner()")
    older = in_charge(sb)
    sb.start()
    check(b"older start" in (sb.root / "self" / "start.pyw").read_bytes(), "the older one is in charge")
    # what `fixerctl.py deploy --kernel` does: the files, the generation, the recovery code, the restart, the test message
    shutil.copyfile(HERE / "fixer_update.py", sb.root / "fixer_update.py")
    sb.py("fu._stop_all()")
    gen = sb.py("out = fu.adopt_owner(proven=False)")
    real, sb.kernel_dir = sb.kernel_dir, sb.root         # (the new file does this part itself)
    sb.py("fu.refresh_kernel()")
    his, stub = in_charge(sb), (sb.root / "self" / "start.pyw").read_bytes()
    check(his != older and b"older start" not in stub and sb.gens()[gen]["kernel"] == his, f"his deploy names the recovery code it brought: {sb.gens()[gen].get('kernel')}")
    sb.kernel("launch")
    sb.wait_state(version=1)
    sb.kernel("prove", gen)
    res = deep(sb, {"fixer_update.py": updater(), "fixer_desktop.py": server(2)})
    got = install(sb, res)
    check(got.get("recovery") == "new" and in_charge(sb) not in (his, older), f"Fixer's own is promoted: {got.get('recovery')} {got}")
    res = sb.kernel("back")[1]
    check(res.get("result") == "installed" and sb.wait_state(version=1).get("version") == 1, f"undone: {res}")
    check(in_charge(sb) == his and (sb.root / "self" / "start.pyw").read_bytes() == stub, f"his recovery code and start file are in charge: {in_charge(sb)}")


# longest first, so they overlap
DRILLS = [drill_27, drill_27_cut, drill_38, drill_26, drill_29, drill_28, drill_37, drill_39, drill_36, drill_26_terminal]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
