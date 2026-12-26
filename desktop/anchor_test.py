"""Drills of the way back (12-26; fixer_anchor.py, fixer_drill.py) on throwaway installs with real processes: the copy of the
owner's last deploy that nothing in a chat can write, "Put Fixer Back.cmd", new recovery code judged by the old, and a change to how
records are sealed. The stand-ins and the throwaway installs are update_test.py's; the live Fixer is only looked at.

    python desktop/run_tests.py anchor            (or this file alone, with the install's venv)
    python desktop/anchor_test.py 27              only the drills whose number is named
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_test as ut  # noqa: E402
from update_test import HERE, TMP, Sandbox, _numbers, check, fu, server  # noqa: E402


# ------------------------------------------------------------------ the copy of the owner's last deploy (12-26)

WAY_BACK = ("fixer_anchor.py", "fixer_drill.py", "fixer_wall.py")


def with_way_back(name: str, **knobs) -> Sandbox:
    """A throwaway install whose recovery code has the way back, and which runs."""
    sb = Sandbox(name, **knobs)
    for f in WAY_BACK:
        shutil.copyfile(HERE / f, sb.root / f)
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
        check([f["gate"] for f in got.get("failed", [])][-1:] == ["left alone"], f"a change whose checks rewrite {what} is refused: {got}")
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
    # it asks when no number is given: without an answer nothing happens
    was = sb.hashes()
    rc, out = put_fixer_back(sb)
    check("1  the last deploy" in out and "2  the deploy before it" in out and sb.hashes() == was, f"without a number it asks: {out[-400:]}")
    # the power goes in the middle of it: the next start goes on with it
    for cut in ("swapping", "put"):
        sb.py("fu._stop_all()")
        (sb.root / "fixer_desktop.py").write_text("def broken(:\n")
        (sb.root / "words.py").write_text("A = 0\n")
        rc, out = put_fixer_back(sb, "1", FIXER_UPDATE_CUT=cut)
        check("Done" not in out and sb.journal() == "swapping", f"cut off at {cut}: {rc} {out[-300:]}")
        rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
        check(sb.wait_state(version=3).get("version") == 3 and sb.hashes() == hashes[two], f"the next start finishes it: {rc} {out[-300:]}")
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
    check(now != gen and sb.gens()[now].get("anchor") and sb.gens()[now]["by"] == "owner", "as a version of the owner's")
    sb.ends(now, 1, "reverted", "went_back")
    # both recovery codes gone as well: the start file knows the copy's
    sb.py("fu._stop_all()")
    for k in (sb.root / "self" / "kernels").glob("*/fixer_update.py"):
        k.unlink()
    rc, out = sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])
    check(sb.wait_state(version=1).get("version") == 1, f"without any other recovery code Fixer starts on the copy's: {out[-400:]}")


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
    with ThreadPoolExecutor(3) as ex:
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


OTHER_MARK = (b'MAGIC = b"FXDP1', b'MAGIC = b"FXDP9')
SEAL_BACK = '''# records sealed the way this version does, back into what the version before reads
import sys
from pathlib import Path
import fixer_secure as sec
root = Path(sys.argv[1])
for p in [p for d in (root, *(sec.at(root, x) for x in sec.HIDDEN)) for p in d.rglob("*")]:      # (the outer folder of those lists nothing)
    if p.is_file() and not {"gens", "kernels", "anchor", "records", "converters"} & set(p.relative_to(root).parts):
        data = p.read_bytes()
        if data.startswith(b"FXDP9"):
            new = p.with_name(p.name + ".back")
            new.write_bytes(b"FXDP1" + data[5:])
            new.replace(p)
'''


def other_seal() -> str:
    """fixer_secure.py with another mark on what it seals, which still reads the old one."""
    data = (HERE / "fixer_secure.py").read_bytes()
    assert data.count(OTHER_MARK[0]) == 1
    text = data.replace(*OTHER_MARK).decode()
    a = "    if raw.startswith(MAGIC):\n        return _unprotect(raw[len(MAGIC):]).decode(\"utf-8\")\n    return raw.decode(\"utf-8-sig\")"
    b = "            return f.read(len(MAGIC)) == MAGIC\n"
    assert text.count(a) == 1 and text.count(b) == 1
    return text.replace(a, "    if raw[:5] in (b\"FXDP1\", b\"FXDP9\"):\n        return _unprotect(raw[len(MAGIC):]).decode(\"utf-8\")\n    return raw.decode(\"utf-8-sig\")") \
        .replace(b, "            return f.read(5) in (b\"FXDP1\", b\"FXDP9\")\n")


def drill_30() -> None:
    """12-26: how records are sealed only changes with a way back that was tried on made-up ones."""
    sb = Sandbox("seals")
    shutil.copyfile(HERE / "brain_memory.py", sb.root / "brain_memory.py")
    shutil.copyfile(HERE / "fixer_drill.py", sb.kernel_dir / "fixer_drill.py")

    def trial(files: dict) -> dict:
        src = TMP / f"seal-{next(_numbers)}"
        src.mkdir()
        for k, v in files.items():
            (src / k).write_bytes(v.encode())
        return sb.py(f"""
            from pathlib import Path
            old = {{rel: (fu.ROOT / rel).read_bytes() for rel in fu.managed()}}
            out = fu._drill().sealing({{**old, **{{p.name: p.read_bytes() for p in Path({str(src)!r}).iterdir()}}}}, old)
            """)

    check(trial({}) == {}, "no change: records go on opening")
    text = (HERE / "fixer_secure.py").read_text(encoding="utf-8")
    check(trial({"fixer_secure.py": text + "\n# only a word\n"}) == {}, "nor does one that seals the same way need a way back")
    got = trial({"fixer_secure.py": text.replace(OTHER_MARK[0].decode(), OTHER_MARK[1].decode())})
    check("don't open" in got.get("why", ""), f"a version that can't open the records of today: {got}")
    got = trial({"fixer_secure.py": other_seal()})
    check("seal_back.py" in got.get("why", ""), f"one without a way back: {got}")
    got = trial({"fixer_secure.py": other_seal(), "seal_back.py": "print('done')\n"})
    check("does not bring all records back" in got.get("why", ""), f"one whose way back does nothing: {got}")
    got = trial({"fixer_secure.py": other_seal(), "seal_back.py": SEAL_BACK + "assert not (root / 'done').exists()\n(root / 'done').write_text('')\n"})
    check("second time" in got.get("why", ""), f"one whose way back can't go on after a power cut: {got}")
    check(trial({"fixer_secure.py": other_seal(), "seal_back.py": SEAL_BACK}) == {"converter": True}, "one that works")
    chat = (HERE / "brain_memory.py").read_text(encoding="utf-8")
    assert chat.count('MARK = b"FXPK1\\n"') == 1
    got = trial({"brain_memory.py": chat.replace('MARK = b"FXPK1\\n"', 'MARK = b"FXPK2\\n"')})
    check("don't open" in got.get("why", ""), f"the same for how chats are sealed: {got}")
    check(not list((sb.root / "tmp").glob("*seal*")) and not (sb.root / "self" / "seal.json").exists(), "nothing real was touched")


# longest first, so they overlap
DRILLS = [drill_29, drill_27, drill_26, drill_28, drill_30, drill_26_terminal]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
