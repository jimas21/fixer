"""Checks of the one move to another disk (move_home.py): a small fake install in a throwaway folder and a target of its own on D: (on C:
where there is no D:), with real links, encryption marks, folders that refuse to be listed, and low and closed marks. Nothing of the real
Fixer is touched, nor the real shortcuts, tasks or firewall: what lies outside is a folder and a registry key made for the test.

    python desktop/run_tests.py move_home"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import winreg
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
CHILD = json.loads(os.environ.get("FIXER_MOVE_TEST") or "null")
TMP = CHILD["tmp"] if CHILD else os.path.realpath(tempfile.mkdtemp(prefix="fixer-move-test-"))
os.environ.setdefault("FIXER_HOME", os.path.join(TMP, "home"))
import _winapi  # noqa: E402

import fixer_secure as sec  # noqa: E402
import fixer_wall as wall  # noqa: E402
import move_home as mv  # noqa: E402

KEY = CHILD["key"] if CHILD else "Software\\fixer-move-test-" + os.urandom(6).hex()
MENU, PORT = os.path.join(TMP, "menu"), 9                 # (nothing listens on 9)
mv.PLACES.update({"folders": [(MENU, True)], "run": [("HKCU", KEY + r"\Run")], "env": [("HKCU", KEY + r"\Env")], "firewall": ("HKCU", KEY + r"\Rules"),
                  "tasks": False, "ubuntu": ""})
real_bitlocker, mv.bitlocker = mv.bitlocker, lambda _p: True
mv.PIECE, mv.WHOLE, mv.ROOM_GB = 64 * 1024, 256 * 1024, 0  # small pieces, so that small files go the way of the large ones
checks = failed = n_made = 0
TOPS: list[str] = []


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what, flush=True)


def run(pair, *args) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = mv.main([*args, "--from", pair[0], "--to", pair[1], "--port", str(PORT)])
    return rc, out.getvalue()


def child(pair, how: str, *args) -> int:
    """The same in a program of its own, that ends itself in the middle (77)."""
    env = {**os.environ, "FIXER_MOVE_TEST": json.dumps({"tmp": TMP, "key": KEY, "how": how})}
    return subprocess.run([sys.executable, "-B", __file__, *args, "--from", pair[0], "--to", pair[1], "--port", str(PORT)], env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, creationflags=0x08000000).returncode


def cut(how: str) -> None:
    what, _, n = how.partition(" ")
    left = [int(n or 0)]

    def after(owner, name, when=lambda *a: True):
        real = getattr(owner, name)

        def f(*a, **k):
            got = real(*a, **k)
            if when(*a):
                left[0] -= 1
                if left[0] <= 0:
                    os._exit(77)
            return got
        setattr(owner, name, f)
    if what == "copy":
        after(mv.Move, "copy_file")
    elif what == "lifted":                               # the moment in which a folder can be listed
        after(mv, "set_rights", lambda *a: len(a) > 1 and a[1] and "\\models" in a[0] and not mv.REFUSAL.search(a[1]))
    elif what == "rewrite":
        after(mv.Move, "turn")
    elif what == "rename":
        after(os, "rename")
    elif what == "clean":
        after(mv, "drop")


def pair() -> tuple[str, str]:
    """Two places with paths of the same length and depth."""
    global n_made
    n_made += 1
    a = os.path.join(TMP, f"i{n_made}", "FixerDesktop")
    disk, deep = "D:\\" if os.path.isdir("D:\\") else "C:\\", a.count("\\") - 2
    top = "fixer-move-test-" + os.urandom(4).hex()
    rest = "\\" + "m\\" * (deep - 0) + "FixerDesktop" if disk == "D:\\" else ""
    if disk == "D:\\":
        top += "x" * (len(a) - len(disk + top + rest))
        b = disk + top + rest
        TOPS.append(disk + top)
    else:
        b = os.path.join(TMP, f"o{n_made}", "FixerDesktop")
    assert len(a) == len(b) and a.count("\\") == b.count("\\"), (a, b)
    os.makedirs(a)
    return a, b


def write(root, rel, data) -> str:
    p = os.path.join(root, rel.replace("/", "\\"))
    os.makedirs(mv.long(os.path.dirname(p)), exist_ok=True)
    Path(mv.long(p)).write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


def seal(data: bytes) -> bytes:
    return sec.MAGIC + sec._protect(data)


def unseal(p) -> bytes:
    return sec._unprotect(Path(p).read_bytes()[len(sec.MAGIC):])


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def under(root, rel) -> str:
    return mv.long(os.path.join(root, rel.replace("/", "\\")))


HUB = "models/fx-ab12/hub/models--zebra--one"
LONG = "Projects/zebra/" + "/".join(["d" * 60] * 5) + "/f.txt"


def forms(r: str) -> list[str]:
    """The root in every way it is written."""
    u = r[0].lower() + r[2:].replace("\\", "/")
    return [r, r.lower(), r.replace("\\", "\\\\"), r.replace("\\", "\\\\\\\\"), r.replace("\\", "/"), "/mnt/" + u, "/" + u, "file:///" + r.replace("\\", "/"),
            r.replace(":", "%3A").replace("\\", "%5C"), "\\\\?\\" + r, r[0].lower() + r[1:]]


def build(r: str) -> None:
    write(r, "fixerctl.py", f"ROOT = r'{r}'\n")
    write(r, "app.py", "print('zebra')\n")
    write(r, "settings.txt", "\n".join(x + "\\zebra" for x in forms(r)))
    write(r, "beside.txt", f"{r}2\\a and {r}-old\\b")
    write(r, "wide.txt", b"\xff\xfe" + f"path = {r}\\zebra\r\n{r.lower()}".encode("utf-16-le"))
    write(r, "odd.txt", b"\x01" + f"{r}\\zebra".encode("utf-16-le"))      # (at an odd place)
    write(r, "sealed.json", seal(json.dumps({"placed": [r + "\\out\\a.png"], "note": "zebra"}).encode()))
    for name in ("keys.json", "local_key", "self/gens/g1/sealed/keys.json"):
        write(r, name, seal(b"zebra-secret"))                            # (not closed there: closed in the new place)
    sec.append_log(os.path.join(r, "server.log"), f"started in {r}\\zebra".encode())
    sec.append_log(os.path.join(r, "server.log"), b"nothing here")
    # sums of files that change
    code = f"HOME = r'{r}'\n".encode()
    write(r, "self/gens/g1/code/a.py", code)
    write(r, "self/gens/g1/manifest.json", json.dumps({"files": {"a.py": sha(code)}, "state": "good", "at": 1}))
    # an earlier state of a project's file, by the sum of what is in it, and the list that names it
    old = f"log = {r}\\zebra\n".encode()
    write(r, f"work/p1/objects/{sha(old)}", seal(base64.b64encode(old)))
    write(r, "work/p1/snap.json", seal(json.dumps({"a.txt": [sha(old), len(old), 5]}).encode()))
    # a handed-over zip in a sealed record
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("in.txt", f"{r}\\zebra")
        f.writestr("b.txt", "other")
    write(r, "self/handover/h.sealed", seal(base64.b64encode(z.getvalue())))
    # a Python with a launcher that carries its path
    exe = b"MZ" + bytes(300) + f"#!{r}\\venv\\Scripts\\python.exe\n".encode() + z.getvalue()
    write(r, "venv/pyvenv.cfg", f"home = {r}\\python\n")
    write(r, "venv/Scripts/tool.exe", exe)
    b64 = base64.urlsafe_b64encode(hashlib.sha256(exe).digest()).rstrip(b"=").decode()
    write(r, "venv/Lib/site-packages/x-1.dist-info/RECORD", f"../../Scripts/tool.exe,sha256={b64},{len(exe)}\n")
    write(r, "venv/Lib/__pycache__/x.pyc", f"{r}\\zebra")
    # large ones: the path over the edge of a piece
    big = bytearray(os.urandom(700_000))
    for at in (100, 65536 - 9, 131072 - 4096 - 5, 400_000):
        big[at:at + len(r) + 1] = r.encode() + b"\0"
    write(r, "voice/large.dat", bytes(big))
    # the model pool
    write(r, HUB + "/blobs/used", os.urandom(200_000) + r.encode())      # (a model is never looked into)
    write(r, HUB + "/blobs/dead", os.urandom(90_000))
    os.makedirs(under(r, HUB + "/snapshots/1"))
    os.symlink("..\\..\\blobs\\used", under(r, HUB + "/snapshots/1/m.safetensors"))
    write(r, "basalt/model/zebra.gguf", os.urandom(300_000))
    write(r, ".fixer-private/k3k3/zebra.safetensors", os.urandom(1000))
    for x in ("comfyui-v0455/a.bin", "browser/b", "run/c", "tmp/d"):
        write(r, x, r)
    os.mkdir(os.path.join(r, "comfy-models"))
    # links: absolute into the install, and a junction
    os.symlink(os.path.join(r, "app.py"), os.path.join(r, "link.py"))
    _winapi.CreateJunction(os.path.join(r, "voice"), os.path.join(r, "voice-too"))
    # one file under two names, a stream beside a file, a read-only one, a long path, an empty file and folder
    write(r, "work/p1/big/one", f"{r}\\zebra")
    os.link(under(r, "work/p1/big/one"), under(r, "work/p1/big/two"))
    write(r, LONG, "deep")
    Path(under(r, "app.py") + ":Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=3")
    write(r, "Projects/zebra/empty.txt", "")
    os.makedirs(os.path.join(r, "Projects", "zebra", "none"))
    os.chmod(write(r, "Projects/zebra/ro.txt", r), 0o444)
    # the marks
    wall._mark(os.path.join(r, "Projects"), wall._LOW)
    wall.close_reading(os.path.join(r, "work"))
    for d in (".fixer-private", "self"):
        for p in (d, *(os.path.relpath(os.path.join(a, x), r) for a, ds, fs in os.walk(os.path.join(r, d)) for x in (*ds, *fs))):
            mv.set_encrypted(under(r, p), True)
    mv._k.SetFileAttributesW(under(r, ".fixer-private"), 0x2 | 0x4)
    for d in ("models", ".fixer-private", "work"):
        assert sec.hide_names(os.path.join(r, d))
    # outside
    shutil.rmtree(MENU, ignore_errors=True)
    os.makedirs(os.path.join(MENU, "sub"))
    mv.fx._ps("$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:P);$l.TargetPath=$env:T;$l.Arguments=$env:A;$l.WorkingDirectory=$env:W;$l.Save()",
              {"P": os.path.join(MENU, "sub", "F.lnk"), "T": r + r"\app.py", "A": f'"{r}\\self\\start.pyw"', "W": r}, strict=True)
    write(MENU, "go.cmd", f'@"{r}\\run.cmd"\r\n')
    write(MENU, "other.cmd", "@echo hello\r\n")
    for sub, v in (("Run", f'"{r}\\venv\\Scripts\\tool.exe" x'), ("Env", r + "\\models"), ("Rules", f"v2.31|Action=Allow|App={r}\\venv\\Scripts\\tool.exe|Name=x|")):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + "\\" + sub) as k:
            winreg.SetValueEx(k, "One", 0, winreg.REG_SZ, v)
            winreg.SetValueEx(k, "Two", 0, winreg.REG_SZ, "C:\\other")


def lists(p) -> bool:
    try:
        os.listdir(p)
        return True
    except PermissionError:
        return False


def quiet(text: str) -> bool:
    return not re.search(r"zebra|models--|snapshots|\.safetensors|tool\.exe|k3k3", text, re.I)


def ready(p) -> None:
    """As far as a rewritten copy."""
    for args in (["preflight"], ["copy", "--rest"], ["rewrite"]):
        rc, out = run(p, *args)
        check(rc == 0, f"{args}: {rc} {out}")


# ---------------------------------------------------------------- the cases

def case_whole_way():
    a, b = p = pair()
    build(a)
    said = ""
    rc, out = run(p, "copy", "--first")
    check(rc == 2 and "no preflight" in out and not os.path.lexists(b), f"no copy before preflight: {out}")
    rc, out = run(p, "preflight")
    said += out
    check(rc == 0 and out.strip().endswith("READY") and "NOT" not in out, f"preflight: {out}")
    for x in ("model files nothing uses: 1 files", "the old picture engine: 1 files", "the second browser: 1 files", "working folders: 2 files", "compiled Python: 1 files",
              "shortcuts: 1", "launchers: 1", "registry Run entries: 1", "firewall rules: 1", "environment variables: 1", "links inside: 3, to nothing: 0"):
        check(x in out, f"preflight says: {x}\n{out}")
    # the first part, while Fixer runs; and a run killed in the middle of it
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        global PORT
        PORT, was = s.getsockname()[1], PORT
        check(child(p, "copy 3", "copy", "--first") == 77, "killed while it copied")
        rc, out = run(p, "copy", "--first")
        said += out
        check(rc == 0 and os.path.isfile(under(b, HUB + "/blobs/used")) and not os.path.lexists(under(b, "settings.txt")), f"the first part: {out}")
        rc, out = run(p, "copy", "--rest")
        check(rc == 2 and "not stopped" in out, f"the rest is refused while the port is open: {out}")
        PORT = was
    prog = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)", os.path.join(a, "app.py")], creationflags=0x08000000)
    try:
        rc, out = run(p, "copy", "--rest")
        check(rc == 2 and "not stopped" in out, f"and while a program of it is alive: {out}")
    finally:
        prog.kill()
        prog.wait()
    # what changed in between, what is new and what went
    write(a, "venv/pyvenv.cfg", f"home = {a}\\python\nversion = 2\n")
    write(a, "voice/new.txt", "new")
    write(a, "voice/large2.dat", b"x" * 1000)
    os.unlink(os.path.join(a, "voice", "large2.dat"))
    os.unlink(under(a, ".fixer-private/k3k3/zebra.safetensors"))
    # killed while a folder that refuses to be listed can be
    check(child(p, "lifted", "copy", "--rest") == 77 and lists(under(a, "models")), "killed while a refusal was lifted")
    rc, out = run(p, "rewrite")
    check(rc == 2 and "closed again: 1" in out and not lists(under(a, "models")), f"the next run closes it first: {out}")
    check(child(p, "copy 4", "copy", "--rest") == 77, "killed in the rest")
    rc, out = run(p, "prove")
    check(rc == 2, f"nothing to prove yet: {out}")
    rc, out = run(p, "copy", "--rest")
    said += out
    check(rc == 0 and Path(b, "voice", "new.txt").read_text() == "new" and "version = 2" in Path(b, "venv", "pyvenv.cfg").read_text()
          and not os.path.lexists(under(b, ".fixer-private/k3k3/zebra.safetensors")), f"the rest: {out}")
    rc, out = run(p, "copy", "--rest")
    check(rc == 0 and "to copy: 0 files" in out, f"a second time there is nothing to copy: {out}")
    for x in ("comfyui-v0455", "browser", "run", "tmp", "comfy-models", HUB + "/blobs/dead", "venv/Lib/__pycache__"):
        check(not os.path.lexists(under(b, x)), f"left behind: {x}")
    before = {x: Path(under(a, x)).read_bytes() for x in ("settings.txt", "sealed.json", "voice/large.dat")}
    # rewrite, killed twice, once right after a file got its new name
    check(child(p, "rewrite 9", "rewrite") == 77 and child(p, "rename", "rewrite") == 77, "killed while it rewrote")
    rc, out = run(p, "rewrite")
    said += out
    check(rc == 0 and "launcher programs: 1" in out and "package records: 1" in out, f"rewrite: {out}")
    again = run(p, "rewrite")
    check(again[0] == 0 and [x for x in again[1].splitlines() if "rewritten in" not in x] == [x for x in out.splitlines() if "rewritten in" not in x], f"and again: {again}")
    t = Path(b, "settings.txt").read_text().splitlines()
    want = [x + "\\zebra" for x in forms(b)]
    check([x.lower() for x in t] == [x.lower() for x in want] and t[0] == want[0] and t[2:6] == want[2:6], f"every way it is written: {t}")
    check(Path(b, "beside.txt").read_text() == Path(a, "beside.txt").read_text(), "a name that only begins like it stays")
    check(b.encode("utf-16-le") in Path(b, "wide.txt").read_bytes() and b.encode("utf-16-le") in Path(b, "odd.txt").read_bytes(), "wide text")
    check(json.loads(unseal(os.path.join(b, "sealed.json")))["placed"] == [b + "\\out\\a.png"], "a sealed record")
    check(sec.read_log(os.path.join(b, "server.log")).count(b) == 1 and "nothing here" in sec.read_log(os.path.join(b, "server.log")), "a sealed log")
    m = json.loads(Path(under(b, "self/gens/g1/manifest.json")).read_text())
    check(m["files"]["a.py"] == sha(Path(under(b, "self/gens/g1/code/a.py")).read_bytes()), "a list of sums names the new sum")
    snap = json.loads(unseal(under(b, "work/p1/snap.json")))["a.txt"][0]
    got = base64.b64decode(unseal(under(b, f"work/p1/objects/{snap}")))
    check(sha(got) == snap and b.encode() in got, "an earlier state of a file goes by its new sum")
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(unseal(under(b, "self/handover/h.sealed"))))) as z:
        check(z.read("in.txt").decode() == b + "\\zebra" and z.read("b.txt") == b"other", "a zip in a sealed record")
    exe = Path(under(b, "venv/Scripts/tool.exe")).read_bytes()
    with zipfile.ZipFile(io.BytesIO(exe)) as z:
        check(f"#!{b}\\venv\\Scripts\\python.exe".encode() in exe and z.testzip() is None, "a launcher")
    row = Path(under(b, "venv/Lib/site-packages/x-1.dist-info/RECORD")).read_text().split("sha256=")[1].split(",")[0]
    check(row == base64.urlsafe_b64encode(hashlib.sha256(exe).digest()).rstrip(b"=").decode(), "a package record")
    new, old = Path(under(b, "voice/large.dat")).read_bytes(), before["voice/large.dat"]
    check(new.count(b.encode()) == 4 and new.replace(b.encode(), a.encode()) == old, "a large file, over the edges of its pieces")
    check(Path(under(b, HUB + "/blobs/used")).read_bytes() == Path(under(a, HUB + "/blobs/used")).read_bytes(), "a model is as it was")
    check(os.readlink(os.path.join(b, "link.py")).removeprefix("\\\\?\\") == os.path.join(b, "app.py") and Path(b, "voice-too", "new.txt").read_text() == "new"
          and b in os.readlink(os.path.join(b, "voice-too")) and Path(under(b, HUB + "/snapshots/1/m.safetensors")).stat().st_size > 200_000, f"links are links: {os.readlink(os.path.join(b, 'link.py'))} {os.readlink(os.path.join(b, 'voice-too'))}")
    check(os.path.samefile(under(b, "work/p1/big/one"), under(b, "work/p1/big/two")) and Path(under(b, LONG)).read_text() == "deep", "two names, and a long path")
    check(Path(b, "app.py:Zone.Identifier").read_text().endswith("3"), "a stream beside a file")
    check(all(Path(under(a, x)).read_bytes() == v for x, v in before.items()), "the old place is as it was")
    # refused before it is proven, by whatever name
    rc, out = run(p, "switch")
    check(rc == 2 and "not been proven" in out, f"no switch before prove: {out}")
    rc, out = run(p, "prove")
    said += out
    check(rc == 0 and out.strip().endswith("ALL YES"), f"prove: {out}")
    for d in ("models", ".fixer-private", "work"):
        check(not lists(under(b, d)) and not lists(under(a, d)), f"{d} refuses to be listed, there and here")
    check(all(wall.closed(under(b, x)) for x in ("keys.json", "local_key", "self/gens/g1/sealed/keys.json", mv.BOOK)), "the key files are closed")
    check(sec.is_encrypted(under(b, ".fixer-private/k3k3")) and wall._low(wall._marked(under(b, "Projects/zebra/ro.txt"))), "encrypted, and the low mark")
    # outside: all that needs no administrator, and one script for the rest
    menu, reg = {f: Path(MENU, f).read_bytes() for f in ("sub/F.lnk", "go.cmd", "other.cmd")}, values()
    rc, out = run(p, "switch")
    script = os.path.join(b, mv.BOOK, "approve.ps1")
    check(rc == 1 and "1 things need administrator" in out and os.path.isfile(script) and quiet(Path(script).read_text("utf-8-sig")), f"switch: {out}")
    text = Path(script).read_text("utf-8-sig")
    check(text.count("Get-FileHash") == 4 and "switch --rights" in text and "-Verb RunAs" in text, "the script")
    parse = mv.fx._ps("$e=$null;$null=[Management.Automation.Language.Parser]::ParseFile($env:P,[ref]$null,[ref]$e);$null=[Management.Automation.Language.Parser]"
                      "::ParseInput($env:R,[ref]$null,[ref]$e);$e.Count", {"P": script, "R": mv.RULES})
    check(parse.strip() == "0", f"both scripts can be read by PowerShell: {parse}")
    real = mv.fx._ps

    def stand_in(cmd, env=None, **k):
        if cmd != mv.RULES:
            return real(cmd, env, **k)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY + r"\Rules", 0, winreg.KEY_ALL_ACCESS) as key:
            winreg.SetValueEx(key, "One", 0, winreg.REG_SZ, winreg.QueryValueEx(key, "One")[0].replace(env["FX_OLD"], env["FX_NEW"]))
        return ""
    mv.fx._ps = stand_in
    try:
        rc, out = run(p, "switch", "--rights")
        said += out
        check(rc == 0 and "names the old place: 0" in out, f"with rights: {out}")
        check(b in text_of(values()) and a not in text_of(values()) and b.encode() in Path(MENU, "go.cmd").read_bytes(), "all outside names the new place")
        for cmd in (["prove"], ["rewrite"], ["copy", "--rest"], ["preflight"]):
            check(run(p, *cmd)[0] == 2, f"not after switch: {cmd}")
        rc, out = run(p, "clean")
        check(rc == 2 and "word" in out, f"no clean without the word: {out}")
        # back, exactly as it was, and there again
        rc, out = run(p, "back", "--rights")
        check(rc == 0 and values() == reg and {f: Path(MENU, f).read_bytes() for f in menu} == menu, f"back: {out}")
        check(run(p, "clean", "--word", mv.WORD)[0] == 2, "no clean after back")
        check(run(p, "switch", "--rights")[0] == 2 and run(p, "prove")[0] == 0, "and it is proven anew before it is switched again")
        rc, out = run(p, "switch", "--rights")
        check(rc == 0 and a not in text_of(values()), f"switched again: {out}")
    finally:
        mv.fx._ps = real
    clean(p)
    log = f"{b}\\{mv.BOOK}"
    check(quiet(said), "no name from inside is said")
    check(not os.path.lexists(log), "the record is gone too")


def clean(p) -> None:
    a, b = p
    word = ("clean", "--word", mv.WORD)
    rc, out = run(p, *word)
    check(rc == 2 and "does not run from the new place" in out, f"Fixer has to run there: {out}")
    keep = mv.fx.state, mv.fx.install_owned, mv.Move.good
    mv.fx.state, mv.fx.install_owned = lambda *_: {"pid": 1}, lambda *_: True
    try:
        write(b, "self/current.json", json.dumps({"gen": "g1"}))
        rc, out = run(p, *word)
        check(rc == 2 and "not marked good" in out, f"a mark from before the move does not count: {out}")
        write(b, "self/gens/g2/manifest.json", json.dumps({"state": "good", "at": time.time() + 1}))
        write(b, "self/current.json", json.dumps({"gen": "g2"}))
        write(MENU, "late.cmd", a)
        rc, out = run(p, *word)
        check(rc == 2 and "1 things outside" in out and os.path.isfile(under(a, "app.py")), f"nor while something names the old place: {out}")
        os.unlink(os.path.join(MENU, "late.cmd"))
        outside = write(os.path.dirname(a), "beside/keep.txt", "keep")
        _winapi.CreateJunction(os.path.dirname(outside), os.path.join(a, "way-out"))
        check(child_clean(p) == 77 and os.path.isdir(a), "killed while it deleted")
        rc, out = run(p, "back")
        check(rc == 2, f"no way back from there: {out}")
        rc, out = run(p, *word)
        check(rc == 0 and "gone: yes" in out and "names the old place: 0" in out and not os.path.lexists(a), f"clean: {out}")
        check(Path(outside).read_text() == "keep", "a link out of the folder is not followed")
        rc, out = run(p, *word)
        check(rc == 0 and "gone: yes" in out, f"and once more: {out}")
    finally:
        mv.fx.state, mv.fx.install_owned, mv.Move.good = keep


def child_clean(p) -> int:
    return child(p, "clean 5", "clean", "--word", mv.WORD)


def values() -> dict:
    out = {}
    for sub in ("Run", "Env", "Rules"):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY + "\\" + sub) as k:
            out[sub] = [winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1])]
    return out


def text_of(got: dict) -> str:
    return str(got).replace("\\\\", "\\")


def case_prove_finds_it():
    a, b = p = pair()
    build(a)
    ready(p)
    st = os.lstat(under(b, HUB + "/blobs/used"))

    def spoil(rel, f) -> None:
        was = os.lstat(under(b, rel))
        data = bytearray(Path(under(b, rel)).read_bytes())
        Path(under(b, rel)).write_bytes(f(data))
        mv.set_times(under(b, rel), was)
    spoil(HUB + "/blobs/used", lambda d: d[:5000] + bytes([d[5000] ^ 1]) + d[5001:])
    spoil("voice/large.dat", lambda d: d[:-1] + bytes([d[-1] ^ 1]))
    spoil("settings.txt", lambda d: bytes(d).replace(b"zebra", b"zebrb", 1))
    check(os.lstat(under(b, HUB + "/blobs/used")).st_mtime_ns == st.st_mtime_ns, "only the bytes differ")
    rc, out = run(p, "prove")
    check(rc == 1 and "bytes: 3" in out and out.strip().endswith("NO") and "old path" not in out, f"a wrong byte is found: {out}")
    check(run(p, "switch")[0] == 2 and run(p, "rewrite")[0] == 2, "no switch, and the copy is not whole")
    rc, out = run(p, "copy", "--rest")
    check(rc == 0 and "to copy: 3 files" in out and run(p, "rewrite")[0] == 0, f"only those are copied again: {out}")
    # a leftover of the old path; marks; too much and too little
    before = os.lstat(under(b, "app.py"))
    Path(under(b, "app.py")).write_text(f"print('{a}')")
    mv.set_times(under(b, "app.py"), before)
    write(b, "voice/extra", "x")
    os.unlink(under(b, "beside.txt"))
    mv.set_encrypted(under(b, "self/gens/g1/code/a.py"), False)
    wall.open_reading(under(b, "local_key"))
    mv.set_rights(under(b, "models"), mv.REFUSAL.sub("", mv.rights(under(b, "models"))[0]))
    rc, out = run(p, "prove")
    for x in ("old path: 1", "not of the old place: 1", "missing: 1", "encryption: 1", "key files that are not closed: 1", "folders that can be listed: 1", "access rights: 1"):
        check(x in out, f"found: {x}\n{out}")
    check(rc == 1 and quiet(out), f"{out}")
    os.unlink(under(b, "voice/extra"))
    check(run(p, "copy", "--rest")[0] == 0 and run(p, "rewrite")[0] == 0, "copied again")
    mv.set_encrypted(under(b, "self/gens/g1/code/a.py"), True)
    mv.set_rights(under(b, "local_key"), mark="(ML;;NWNRNX;;;ME)")
    rc, out = run(p, "rewrite")
    rc, out = run(p, "prove")
    check(rc == 0, f"and right again: {out}")


def case_refused():
    a, b = p = pair()
    build(a)
    os.symlink(os.path.join(TMP, "home"), os.path.join(a, "out"), target_is_directory=True)
    rc, out = run(p, "preflight")
    check(rc == 1 and "pointing outside: 1" in out and "NOT READY" in out, f"a link that points outside: {out}")
    check(run(p, "copy", "--first")[0] == 2 and not os.path.lexists(under(b, "models")), "nothing is copied then")
    os.rmdir(os.path.join(a, "out"))
    os.symlink(os.path.join(a, "browser"), os.path.join(a, "in"), target_is_directory=True)
    rc, out = run(p, "preflight")
    check(rc == 1 and "left behind: 1" in out, f"nor one to what is left behind: {out}")
    os.rmdir(os.path.join(a, "in"))
    check(run(p, "preflight")[0] == 0, "without them it is ready")
    real = mv.Move.names

    def going(self, folder):                             # Fixer runs, and takes a file and a folder away in between
        got = real(self, folder)
        if folder == mv.long(os.path.join(a, "voice")):
            os.unlink(os.path.join(folder, "large.dat"))
        if folder == mv.long(a):
            shutil.rmtree(os.path.join(folder, "venv"), ignore_errors=True)
        return got
    mv.Move.names = going
    try:
        rc, out = run(p, "copy", "--first")
    finally:
        mv.Move.names = real
    check(rc == 0 and not os.path.lexists(under(b, "voice/large.dat")) and os.path.isfile(under(b, "basalt/model/zebra.gguf")), f"what goes in between: {out}")
    write(b, "strange.txt", "x")
    rc, out = run(p, "preflight")
    check(rc == 1 and "no, 1 others" in out, f"something else is in the new place: {out}")
    mv.bitlocker = lambda x: x[0] != "D"
    try:
        os.unlink(under(b, "strange.txt"))
        if b[0] == "D":
            rc, out = run(p, "preflight")
            check(rc == 1 and "both drives: no" in out, f"BitLocker: {out}")
    finally:
        mv.bitlocker = lambda _p: True
    q = pair()
    write(q[0], "a", "a")
    write(q[1], "b", "b")
    rc, out = run(q, "preflight")
    check(rc == 2 and "not empty" in out and os.listdir(q[1]) == ["b"], f"a new place that is in use is left alone: {out}")
    for args in (["preflight", "--from", a, "--to", b + "x"], ["preflight", "--from", a, "--to", a], ["copy"], ["clean", "now"], []):
        with contextlib.redirect_stdout(io.StringIO()):
            check(mv.main(args) == 2, f"refused: {args}")


def case_parts():
    check((mv.FROM, mv.TO) == (r"C:\FixerDesktop", r"D:\FixerDesktop"), "the two places")
    x = mv.Path_(mv.FROM, mv.TO)
    for was, new in ((r"C:\FixerDesktop\a", r"D:\FixerDesktop\a"), (r"c:\fixerdesktop", r"d:\fixerdesktop"), ("/mnt/c/FixerDesktop/a", "/mnt/d/FixerDesktop/a"),
                     ("/c/FixerDesktop", "/d/FixerDesktop"), ("C:/FixerDesktop.", "D:/FixerDesktop."), ("C%3A%5CFixerDesktop", "D%3A%5CFixerDesktop"),
                     (r"C:\\FixerDesktop", r"D:\\FixerDesktop"), (r"\\?\C:\FixerDesktop", r"\\?\D:\FixerDesktop")):
        check(x.text(was) == new and x.held(was.encode()) and x.held(was.encode("utf-16-le")) and not x.held(new.encode()), f"{was}: {x.text(was)}")
    for same in (r"C:\FixerDesktop2", r"C:\FixerDesktop-old", r"E:\FixerDesktop", "a/c/FixerDesktop", "FixerDesktop"):
        check(x.text(same) == same and not x.held(same.encode()), f"stays: {same}")
    check(isinstance(real_bitlocker(TMP), bool), "BitLocker can be asked")
    listed = "\r\n".join(["<Tasks>", "<!-- \\One -->", '<?xml version="1.0"?>', rf"<Task a='1'><Command>{mv.FROM}\x.exe</Command></Task>", "<!-- \\Two -->",
                          "<Task><Command>c.exe</Command></Task>", "</Tasks>"]).encode()

    class Done:
        returncode, stdout = 0, listed
    m, real = mv.Move(), mv.subprocess.run
    mv.PLACES["tasks"], mv.subprocess.run = True, lambda *_a, **_k: Done
    try:
        got = mv.Outside(m).tasks()
    finally:
        mv.PLACES["tasks"], mv.subprocess.run = False, real
    check([n for n, _ in got] == ["\\One"] and got[0][1].startswith("<Task a"), f"scheduled tasks: {got}")
    import fixer_update as up
    names = Path(up.__file__).read_text("utf-8") + (Path(up.__file__).parent / "install.ps1").read_text("utf-8")
    check("move_home" not in names, "it is not part of the install")


def main() -> int:
    try:
        for name, f in list(globals().items()):
            if name.startswith("case_"):
                try:
                    f()
                except Exception as e:                   # noqa: BLE001 - one case is one failure, not the end
                    import traceback
                    check(False, f"{name}: {type(e).__name__}: {e} {traceback.format_exc()[-600:]}")
    finally:
        for sub in ("\\Run", "\\Env", "\\Rules", ""):
            with contextlib.suppress(OSError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY + sub)
        for d in (*TOPS, TMP):
            check(not os.path.lexists(d) or sec.remove_tree(mv.long(d)), "nothing of the test is left")
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    if CHILD:
        if CHILD["how"].startswith("clean"):
            mv.fx.state, mv.fx.install_owned = lambda *_: {"pid": 1}, lambda *_: True
        cut(CHILD["how"])
        sys.exit(mv.main(sys.argv[1:]))
    sys.exit(main())
