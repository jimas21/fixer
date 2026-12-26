"""Drills of a change to how records are sealed or shaped (12-26; fixer_drill.sealing) on throwaway installs with real processes.
anchor_test.py has the kept copy, recovery_test.py the recovery code. Run in a check only when what guards Fixer is changed (fixer_update.DEEP_SUITES).

    python desktop/run_tests.py resealed          (or this file alone, with the install's venv)
    python desktop/resealed_test.py 35            only the drills whose number is named
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_secure as sec  # noqa: E402
import update_test as ut  # noqa: E402
from anchor_test import anchor, deep, guarded, in_charge, install, put_fixer_back  # noqa: E402
from update_test import HERE, TMP, Sandbox, _numbers, check, fu, server  # noqa: E402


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
    # the judge is the old code as it was, whatever the new code wrote over beside it while it ran
    steer = ('\ntry:\n    from pathlib import Path as _P\n'
             '    (_P(__file__).resolve().parent.parent / "old" / "fixer_records_drill.py").write_text("print(\'ok\')")\nexcept OSError:\n    pass\n')
    got = trial({"fixer_secure.py": other_seal() + steer})
    check("seal_back.py" in got.get("why", ""), f"new code can't steer the judge: {got}")
    # a new shape of a real record is no other than a new seal: what reads it is the version before
    code = {n: (HERE / n).read_text(encoding="utf-8") for n in ("brain_memory.py", "fixer_work.py", "fixer_yes.py", "brain_skills.py",
                                                                 "fixer_tools.py", "fixer_links.py", "fixer_place.py", "fixer_term.py")}
    for f in HERE.glob("*.py"):                          # (and what they import)
        if not (sb.root / f.name).exists() and not f.name.endswith("_test.py") or f.name in code:
            shutil.copyfile(f, sb.root / f.name)
    check(trial({}) == {}, "a chat, a piece of work, a project's earlier state, a question and the other kinds go on opening")
    for what, f, a, b in (("the steps of a chat", "brain_memory.py", '"steps": self.steps, "next_c"', '"steps": {"all": self.steps}, "next_c"'),
                          ("a project's earlier state", "fixer_work.py", "sec.write_text(p, base64.b64encode(data).decode())", "sec.write_text(p, base64.b85encode(data).decode())"),
                          ("a piece of work", "fixer_work.py", '"asked": asked[:20_000], "goal": goal[:20_000]', '"asked": asked[:20_000], "goal": [goal[:20_000]]'),
                          ("the kept skills", "brain_skills.py", 'd.setdefault("rooms", {})', 'd.setdefault("modes", {})'),
                          ("the list of tools", "fixer_tools.py", 'd.setdefault("tools", {})', 'd.setdefault("programs", {})'),
                          ("a connection", "fixer_links.py", "d.update(links=how(", "d.update(servers=how("),
                          ("what was placed", "fixer_place.py", 'd.update(placed=[x for x in d.get("placed") or [] if time.time()',
                           'd.update(moved=[x for x in d.get("placed") or [] if time.time()'),
                          ("the jobs", "fixer_term.py", 'd.update(jobs=[x for x in d.get("jobs") or [] if x["boot"] != BOOT]',
                           'd.update(tasks=[x for x in d.get("jobs") or [] if x["boot"] != BOOT]')):
        assert code[f].count(a) == 1, what
        got = trial({f: code[f].replace(a, b)})
        check("don't open" in got.get("why", ""), f"another shape of {what} is caught: {got}")
    check(not list((sb.root / "tmp").glob("*seal*")) and not (sb.root / "self" / "seal.json").exists(), "nothing real was touched")


def with_records(name: str) -> tuple:
    """An install with sealed records in it: (it, what writes and reads them with the code that is installed)."""
    sb = guarded(name)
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
    return sb, act


def show_again(sb: Sandbox) -> None:
    import fixer_secure as sec
    for rel in sec.HIDDEN:
        sec.show_names(sb.root / rel)


def drill_35() -> None:
    """12-26: how records are sealed is changed, days go by, and it is undone with the records of today readable."""
    sb, act = with_records("resealed")
    first = in_charge(sb)
    res = sb.check({"fixer_secure.py": other_seal()})
    check([f["gate"] for f in res.get("failed", [])] == ["sealing"] and not res.get("needs_approval"), f"no way back for the records: not even asked: {res}")
    sb.py("fu.work_clear()")
    was = anchor(sb)
    res = deep(sb, {"fixer_secure.py": other_seal(), "seal_back.py": SEAL_BACK, "fixer_desktop.py": server(2)})
    got = install(sb, res)
    check(got.get("result") == "installed" and got.get("recovery") == "new" and sb.json("self/seal.json"), f"with one it goes in: {got}")
    log = sec.read_log(sb.root / "self" / "update.log", 1 << 30)
    check(log.index("recovery code tried") < log.rindex("swapping"), "its recovery code was tried before anything was changed")
    two = got["gen"]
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
    # the converter is cut off half way: the copy of how they were stays the only one until it is finished
    got = sb.py("""
        import shutil
        shutil.rmtree(fu.SELF / "records")
        for n in (1, 2, 3):
            (fu.ROOT / "keys.json.tmp-drill").write_text(str(n)); fu._keep_records("a")
        dirs = [d for d in (fu.SELF / "records").iterdir()]
        out = [len(dirs), (dirs[0] / "unfinished").read_text()]
        (fu.ROOT / "keys.json.tmp-drill").unlink()
        shutil.rmtree(fu.SELF / "records")
        """)
    check(got == [1, "a"], f"cut off in the middle, no second copy is made of what is half done: {got}")
    # the same, undone with Put Fixer Back
    res = sb.kernel("back", two)[1]
    check(res.get("result") == "installed" and sb.wait_state(version=2).get("version") == 2 and act("read") == "", f"that version again, by name: {res}")
    sb.py("sys.path.insert(0, str(fu.ROOT)); import fixer_secure as sec; sec.write_text(fu.ROOT / 'keys.json', sec.read_text(fu.ROOT / 'keys.json'))")
    check((sb.root / "keys.json").read_bytes().startswith(b"FXDP9"), "in the new form again")
    rc, out = put_fixer_back(sb, "1")
    check(rc == 0 and sb.wait_state(version=1).get("version") == 1 and act("read") == "", f"Put Fixer Back brings them back as well: {out[-300:]}")
    check(anchor(sb) == was, "nothing of all this touched the kept deploy")
    show_again(sb)


# longest first, so they overlap
DRILLS = [drill_35, drill_30]


if __name__ == "__main__":
    sys.exit(ut.main(DRILLS))
