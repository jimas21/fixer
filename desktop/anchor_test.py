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
    if p.is_file() and p.name != "update.lock" and not {"gens", "kernels", "anchor", "records", "converters"} & set(p.relative_to(root).parts):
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


def five(sb: Sandbox, version: int, says: str, cuts) -> None:
    """The five things recovery code is for, on an install after its recovery code was changed (or was not accepted). (A power cut at
    every state: drill 27 for the code in charge, and the trial itself for new code.)"""
    sb.py("fu._stop_all()")
    start = lambda: sb.run([sys.executable, "-I", str(sb.root / "self" / "start.pyw"), "launch"])  # noqa: E731
    start()
    check(sb.wait_state(version=version).get("version") == version, f"{says}: it starts")
    res = sb.update({"fixer_desktop.py": server(version + 1)})
    check(res.get("result") == "installed" and sb.wait_state(version=version + 1).get("version") == version + 1, f"{says}: a good version goes in: {res}")
    good = sb.json("self/current.json")["gen"]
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
    five(sb, 2, "new recovery code", ("swapping", "probing", "reverting"))
    for _ in range(9):
        if in_charge(sb) == old:
            break
        res = sb.kernel("back")[1]
        check(res.get("result") == "installed", f"undone: {res}")
    check(in_charge(sb) == old and (sb.root / "self" / "start.pyw").read_bytes() == stub, "undone, the recovery code and start file of before are back too")
    sb.ends(sb.first, 1, "confirmed", "installed")
    sb.py("fu.work_clear()")
    # the power goes right after the install: what is left is done at the next check
    res = deep(sb, {"fixer_update.py": updater()})
    install(sb, res, "confirmed")
    check(in_charge(sb) == old, "cut off before the trial: the old one is in charge")
    sb.kernel("launch")
    sb.kernel("check")
    check(in_charge(sb) != old, "and the trial is made up for")


def drill_32() -> None:
    """12-26: recovery code that is broken never takes over; the version runs on with the old, which still does its work."""
    sb = guarded("not-taken")
    old = in_charge(sb)
    what = "calls every version healthy"
    res = deep(sb, {"fixer_update.py": updater(*BROKEN[what][:2]), "fixer_desktop.py": server(2)})
    got = install(sb, res)
    check(got.get("result") == "installed" and "broken-sick" in str(got.get("recovery")) and in_charge(sb) == old, f"it {what}: not put in charge, and he is told: {got}")
    five(sb, 2, "old recovery code", ("put", "reverted"))


def drill_33() -> None:
    """12-26: a fixed check that no longer fits is changed with the change, and he is told which no longer hold."""
    sb = guarded("pins", suites={"guard_test.py": ut.DOOR})
    opened = {"fixer_desktop.py": server(2) + "# the door is open\n"}
    res = sb.check(opened)
    check([f["gate"] for f in res.get("failed", [])] == ["pinned check"] and not res.get("needs_approval"), f"without changing the check it does not pass: {res}")
    sb.write("checks/guard_test.py", "import sys\nsys.exit('FAIL: always')\n")
    res = sb.kernel("check")[1]
    check([(f["gate"], f["name"]) for f in res.get("failed", [])] == [("check", "guard_test.py")], f"nor with a check that fails itself: {res}")
    sb.write("checks/guard_test.py", "import sys\nsys.exit(0)\n")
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


def drill_35() -> None:
    """12-26: how records are sealed is changed, days go by, and it is undone with the records of today readable."""
    sb = guarded("resealed")
    first = in_charge(sb)
    shutil.copyfile(HERE / "brain_memory.py", sb.root / "brain_memory.py")
    records = """
        import subprocess
        d = fu.SELF / "tmp" / "recs"
        d.mkdir(parents=True, exist_ok=True)
        (d / "it.py").write_text(fu._drill().RECORDS, encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(d / "it.py"), @ACT@, str(fu.ROOT)], capture_output=True, text=True, env={**__import__("os").environ, "PYTHONPATH": str(fu.ROOT)})
        out = r.stderr[-600:]
        """
    act = lambda what: sb.py(records.replace("@ACT@", repr(what)))  # noqa: E731
    sb.py("fu._stop_all()")
    (sb.root / "recs").mkdir()
    sb.first = sb.py("out = fu.adopt_owner()")
    sb.kernel("launch")
    said = sb.py(records.replace("@ACT@", "'write'").replace("import subprocess", "import subprocess\n        import fixer_secure as sec\n        "
                 "real = fu._drill().RECORDS.replace('(home / \"self\").mkdir(parents=True)', 'pass')").replace("fu._drill().RECORDS, enc", "real, enc"))
    check(said == "", f"records are written with the code of today: {said}")
    res = sb.check({"fixer_secure.py": other_seal()})
    check([f["gate"] for f in res.get("failed", [])] == ["sealing"] and not res.get("needs_approval"), f"no way back for the records: not even asked: {res}")
    sb.py("fu.work_clear()")
    was = anchor(sb)
    res = deep(sb, {"fixer_secure.py": other_seal(), "seal_back.py": SEAL_BACK, "fixer_desktop.py": server(2)})
    got = install(sb, res)
    check(got.get("result") == "installed" and got.get("recovery") == "new" and sb.json("self/seal.json"), f"with one it goes in: {got}")
    log = (sb.root / "self" / "update.log").read_text(encoding="utf-8")
    check(log.index("recovery code tried") < log.rindex("swapping"), "its recovery code was tried before anything was changed")
    in_charge(sb)
    check(act("more") == "", "the new version reads the records and writes them its own way")
    raw = (sb.root / "keys.json").read_bytes()
    check(raw.startswith(b"FXDP9"), "in the new form")
    res = sb.update({"fixer_desktop.py": server(3)})
    check(res.get("result") == "installed", f"another update in between: {res}")
    for version in (2, 1):
        res = sb.kernel("back")[1]
        check(res.get("result") == "installed" and sb.wait_state(version=version).get("version") == version, f"back to version {version}: {res}")
        in_charge(sb)
    check(in_charge(sb) == first and sb.json("self/seal.json") == {"now": ""}, f"the recovery code and the way of sealing are those of before: {first} {in_charge(sb)} {sb.json('self/seal.json')}")
    said = act("read")
    check((sb.root / "keys.json").read_bytes().startswith(b"FXDP1") and said == "", f"and the records of today are all readable: {(sb.root / 'keys.json').read_bytes()[:9]} {said}")
    check(any((sb.root / "self" / "records").glob("*/keys.json")), "a copy of them as they were is kept")
    # the same with Put Fixer Back
    res = deep(sb, {"fixer_secure.py": other_seal(), "seal_back.py": SEAL_BACK, "fixer_desktop.py": server(2)})
    install(sb, res)
    rc, out = put_fixer_back(sb, "1")
    check(rc == 0 and sb.wait_state(version=1).get("version") == 1 and act("read") == "", f"Put Fixer Back brings them back as well: {out[-300:]}")
    check(anchor(sb) == was, "nothing of all this touched the kept deploy")
    import fixer_secure as sec
    for rel in sec.HIDDEN:
        sec.show_names(sb.root / rel)


# longest first, so they overlap
DRILLS = [drill_31, drill_32, drill_35, drill_29, drill_27, drill_26, drill_33, drill_34, drill_28, drill_30, drill_26_terminal]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
