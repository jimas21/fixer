"""Checks of tools and chat engines from the web (fixer_tools.py, and their rows in fixer_place.py), and of going back when an engine does
not start. Made-up sites, throwaway folders, no network, no model, no card. The programs in the archives are small command files and a
copy of Windows' own tar, tried for real behind the wall.

    python desktop/run_tests.py tools"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_test as t  # noqa: E402 - its made-up site and chat; it runs nothing by itself
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_place as fp  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_tools as ft  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall as wall  # noqa: E402
import tool_starters as ts  # noqa: E402

check, chat, use, answers, CHAT = t.check, t.chat, t.use, t.answers, t.CHAT
TOOLS, RUN = fu.ROOT / "tools", fu.ROOT / "run"
TAR = Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"       # a real program that answers --version
SAYS = lambda v: f"@echo {v}\r\n".encode()  # noqa: E731
DUMB = b"@exit /b 3\r\n"


def zipped(files: dict, links=()) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
        for n, to in links:
            i = zipfile.ZipInfo(n)
            i.create_system, i.external_attr = 3, 0o120777 << 16
            z.writestr(i, to)
    return b.getvalue()


def tarred(files: dict, links=(), mode="w:gz") -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode=mode) as z:
        for n, d in files.items():
            i = tarfile.TarInfo(n)
            i.size = len(d)
            z.addfile(i, io.BytesIO(d))
        for n, to, kind in links:
            i = tarfile.TarInfo(n)
            i.type, i.linkname = kind, to
            z.addfile(i)
    return b.getvalue()


def fresh():
    t.fresh()
    for d in (TOOLS, RUN, fd.BASALT_DIR):
        shutil.rmtree(d, ignore_errors=True)
    for f in ("tools.json", "placed.json"):
        (fu.SELF / f).unlink(missing_ok=True)
    fd.ENGINE_OFF.clear()
    fd.ENGINE_NEWS.clear()
    return t.desk()


def opened(data: bytes, free=500 * 10 ** 9, skip=""):
    """Unpacked, or the reason why not: (files below, words)."""
    d = Path(t.TMP) / "unpack"
    shutil.rmtree(d, ignore_errors=True)
    (d / "in").mkdir(parents=True)
    (d / "file").write_bytes(data)
    try:
        top = ft.unpack(d / "file", d / "in", free, skip)
        return {p.relative_to(top).as_posix(): p.read_bytes() for p in top.rglob("*") if p.is_file()}, ""
    except ft.Trouble as e:
        return {p.name: b"" for p in d.rglob("*") if p.is_file() and p.name != "file"}, str(e)


def yes(env, text="yes"):
    return answers(text, env=env)


def place(h, i, kind="tool", **more):
    return use(h, "place", item=i, **{"as": kind}, **more)


# ---------------------------------------------------------------- archives

def case_what_is_in_an_archive():
    want = {"bin/a.cmd": b"1", "b.txt": b"2"}
    for what, data in (("zip", zipped({"x-1/bin/a.cmd": b"1", "x-1/b.txt": b"2"})), ("tar.gz", tarred({"x-1/bin/a.cmd": b"1", "x-1/b.txt": b"2"})),
                       ("tar.bz2", tarred({"x-1/bin/a.cmd": b"1", "x-1/b.txt": b"2"}, mode="w:bz2")), ("no folder around it", zipped(want))):
        got, why = opened(data)
        check(got == want, f"{what}: {got} {why}")
    for bad in ("../out.txt", "a/../../out.txt", "/out.txt", "C:/out.txt", "a\\..\\..\\out.txt", "a.txt:hidden", "a/NUL", "a/x. "):
        for what, data in (("zip", zipped({"ok.txt": b"1", bad: b"2"})), ("tar", tarred({"ok.txt": b"1", bad: b"2"}))):
            got, why = opened(data)
            check("nothing of it is kept" in why or "can't keep" in why, f"{what} with {bad!r}: {got} {why}")
    check(not list(Path(t.TMP).rglob("out.txt")) and not Path("C:/out.txt").exists(), "nothing got out")
    got, why = opened(tarred({"r/lib/a.dll": b"dll"}, [("r/bin/a.dll", "../lib/a.dll", tarfile.SYMTYPE), ("r/b.dll", "r/bin/a.dll", tarfile.LNKTYPE),
                                                      ("r/gone", "nowhere", tarfile.SYMTYPE), ("r/dir", "lib", tarfile.SYMTYPE), ("r/lib/loop", "../lib", tarfile.SYMTYPE)]))
    check(got == {"lib/a.dll": b"dll", "bin/a.dll": b"dll", "b.dll": b"dll", "dir/a.dll": b"dll"}, f"links inside become copies: {got} {why}")
    for to, kind in (("../../x", tarfile.SYMTYPE), ("/etc/x", tarfile.SYMTYPE), ("C:\\Windows\\x", tarfile.SYMTYPE), ("../x", tarfile.LNKTYPE)):
        check("leads out" in opened(tarred({"r/a": b""}, [("r/l", to, kind)]))[1], f"a link out: {to}")
    check("leads out" in opened(zipped({"r/a": b""}, [("r/l", "../../x")]))[1], "a link out, in a zip")
    check("neither" in opened(tarred({}, [("r/dev", "", tarfile.CHRTYPE)]))[1], "a device")
    real = ft.MOST_FILES
    ft.MOST_FILES = 5
    check("too many files" in opened(zipped({f"{i}.txt": b"" for i in range(9)}))[1], "too many files")
    ft.MOST_FILES = real
    bomb = zipped({"big": b"\0" * 330_000_000})
    got, why = opened(bomb)
    check(len(bomb) < 10 ** 6 and "far more than its size" in why, f"a bomb: {len(bomb)} bytes, {why}")
    check("not enough room" in opened(zipped({"a": b"x" * 5000}), free=ff.SPARE + 1000)[1], "no room on the disk")
    check("damaged" in opened(b"hello")[1] and "damaged" in opened(zipped({"a": os.urandom(9000)})[:3000])[1] and "damaged" in opened(tarred({"a": os.urandom(9000)})[:4000])[1],
          "no archive, or a cut one")
    git = ts.STARTERS["git"]["skip"]
    check(opened(tarred({"./cmd/git.txt": b"1", "./bin/x": b""}, [("./etc/mtab", "/proc/mounts", tarfile.SYMTYPE), ("./dev/fd", "/proc/self/fd", tarfile.SYMTYPE)]), skip=git)[0]
          == {"cmd/git.txt": b"1", "bin/x": b""}, "Git's links to a Linux system are left out")
    check(opened(tarred({"r/docs-x/1": b"", "r/a": b"1"}), skip=r"[^/]+/docs[^/]*/")[0] == {"a": b"1"}, "what is not wanted is left out")
    got, why = opened(tarred({"r/components": b"rustc\ncargo\n", "r/rust-installer-version": b"3", "r/rustc/bin/rustc.exe": b"1", "r/rustc/manifest.in": b"",
                              "r/cargo/bin/cargo.exe": b"2", "r/cargo/manifest.in": b""}))
    top = Path(t.TMP) / "unpack" / "in" / "r"
    ft._rust(top)
    check(sorted(p.name for p in (top / "bin").iterdir()) == ["cargo.exe", "rustc.exe"] and not (top / "cargo").exists(), "Rust's parts are put together")


def case_a_7z():
    d = Path(t.TMP) / "seven"
    shutil.rmtree(d, ignore_errors=True)
    (d / "x" / "bin").mkdir(parents=True)
    (d / "x" / "bin" / "a.txt").write_text("1")
    subprocess.run([str(TAR), "-a", "-cf", str(d / "a.7z"), "-C", str(d), "x"], check=True, capture_output=True)
    room = fu.ROOT / "run" / "seven"
    for how in ("7-Zip or Windows", "Windows alone"):
        shutil.rmtree(room, ignore_errors=True)
        (room / "in").mkdir(parents=True)
        real, env = ft.program, dict(os.environ)
        if how == "Windows alone":
            ft.program = lambda n: ""
            os.environ.pop("ProgramFiles", None)
            os.environ.pop("ProgramW6432", None)
        try:
            top = ft.unpack(d / "a.7z", room / "in", 10 ** 12)
            check((top / "bin" / "a.txt").read_text() == "1" and not wall.left_open(room), f"a 7z is unpacked behind the wall, and shut again ({how})")
        except ft.Trouble as e:
            check(False, f"a 7z ({how}): {e}")
        finally:
            ft.program = real
            os.environ.update(env)
    shutil.rmtree(room, ignore_errors=True)


# ---------------------------------------------------------------- a tool

def case_two_versions_and_back():
    site, env = fresh()
    for v in ("1.0", "2.0"):
        site.put(f"https://t.example/hop-{v}-win64.zip", zipped({f"hop-{v}/bin/hop.cmd": SAYS(f"hop version {v}"), f"hop-{v}/README": b""}))
    h = chat("get https://t.example/hop-1.0-win64.zip and use it", env=env)
    i = t.got_in(h, site, "https://t.example/hop-1.0-win64.zip")
    said = place(h, i)
    q = h.question()
    check("Waits for my yes" in said and not (TOOLS / "hop").exists(), "a program is not run before he said yes, also from his own link")
    check("**Install hop 1.0?**" in q and "tools\\hop`" in q and "No checksum" in q and "read your files" in q and "always" not in q and " I " not in q, f"the question: {q}")
    got, _ = yes(env)
    d = TOOLS / "hop" / "1.0"
    card = json.loads((d / "tool.json").read_text(encoding="utf-8"))
    check("**hop 1.0** is in the tools" in got and (d / "bin" / "hop.cmd").is_file(), f"his yes puts it there: {got}")
    check(card["version"] == "1.0" and card["path"] == ["bin"] and card["ask"] == "--version" and card["checksum"] == "none" and card["from"].startswith("https://t.example")
          and len(card["sha256"]) == 64, f"tool.json: {card}")
    check(ft.path_dirs() == [os.path.realpath(d / "bin")] and wall._low(wall._marked(d / "bin" / "hop.cmd")), "it is on PATH and open like the rest of tools")
    check(sec.is_sealed(fu.SELF / "tools.json") and not list(RUN.iterdir()) and not ff.held_file(ff.load(i)).exists(), "the list is sealed, nothing is left behind")
    h = chat("get https://t.example/hop-2.0-win64.zip and use it", env=env)
    place(h, t.got_in(h, site, "https://t.example/hop-2.0-win64.zip"))
    h.question()
    got, _ = yes(env)
    check("1.0 stays beside it" in got and d.is_dir() and ft.path_dirs() == [os.path.realpath(TOOLS / "hop" / "2.0" / "bin")], f"two versions, the new one in use: {got}")
    code, words = ft.behind(["hop", "--version"], TOOLS, ft.path_dirs())
    check(code == 0 and "2.0" in words, f"it runs by its name: {words}")
    check("hop 2.0" in use(h, "fetch", action="list") and "node" in use(h, "fetch", action="list"), "the list names the tools here and the known ones")
    # another tool: the newest is first on PATH
    site.put("https://t.example/skip.zip", zipped({"skip.cmd": SAYS("skip 0.3")}))
    h = chat("get https://t.example/skip.zip", env=env)
    place(h, t.got_in(h, site, "https://t.example/skip.zip"))
    h.question()
    yes(env)
    check([Path(p).relative_to(os.path.realpath(TOOLS)).as_posix() for p in ft.path_dirs()] == ["skip/0.3", "hop/2.0/bin"], f"the newest first: {ft.path_dirs()}")
    # what a program behind the wall could write into tool.json changes nothing outside the tool
    f = TOOLS / "skip" / "0.3" / "tool.json"
    kept = f.read_text(encoding="utf-8")
    f.write_text(json.dumps({"path": ["..", "../../..", "C:/Windows", ".", 5]}), encoding="utf-8")
    check(len(ft.path_dirs()) == 2, f"only folders inside the tool: {ft.path_dirs()}")
    for bad in ("not json", "[]", '{"path": "x"}'):
        f.write_text(bad, encoding="utf-8")
        check(len(ft.path_dirs()) == 1, "a broken tool.json puts nothing on PATH")
    f.write_text(kept, encoding="utf-8")
    h = chat("undo", env=env)
    check("skip 0.3 is taken back" in place(h, "", "undo") and "1.0 is in use again" in place(h, "", "undo"), "undo: the version before is in use")
    check(ft.in_use()[0]["version"] == "1.0" and not (TOOLS / "hop" / "2.0").exists() and len(ft.in_use()) == 1, "and only that one")
    (TOOLS / "hop" / "0.9").mkdir()
    (TOOLS / "hop" / "0.9" / "tool.json").write_text("{}")
    ft.tidy()
    check(not (TOOLS / "hop" / "0.9").exists() and d.is_dir(), "leftovers go at the start of the server")


def case_what_does_not_answer():
    site, env = fresh()
    for name, data, why in (("dumb.zip", zipped({"dumb.cmd": DUMB}), "does not answer"), ("empty.zip", zipped({"readme.md": b"x"}), "no program for Windows"),
                            ("mute.zip", zipped({"mute.cmd": b"@rem\r\n"}), "does not answer"), ("evil.zip", zipped({"evil.cmd": SAYS("1.0"), "../x": b""}), "leads out")):
        link = f"https://t.example/{name}"
        h = chat(f"get {link} and use it", env=env)
        place(h, t.got_in(h, site, link, data))
        h.question()
        got, _ = yes(env)
        check("Not done" in got and why in got, f"{name}: {got}")
    check(not ft.in_use() and not ft.path_dirs() and not list(RUN.iterdir()) and not [p for p in TOOLS.glob("*") if p.name not in ("cache",)], "none of them is anywhere")
    link = "https://t.example/bsd.exe"
    h = chat(f"get {link}", env=env)
    place(h, t.got_in(h, site, link, TAR.read_bytes()), name="Win Tar")
    check("**Install win-tar?**" in h.question(), "a name of his own")
    yes(env)
    check((TOOLS / "win-tar" / ft.in_use()[0]["version"] / "win-tar.exe").is_file(), "a single program is a tool too")
    h = chat(f"get {link}", env=env)
    check("name of its own" in place(h, t.only()["id"], name="cache") or "in place already" in place(h, t.only()["id"], name="cache"), "cache is no name for a tool")


# ---------------------------------------------------------------- the known ones

def node_site(site, version="v24.9.0", data=None):
    top, file = f"https://nodejs.org/dist/{version}", f"node-{version}-win-x64.zip"
    data = data or zipped({f"node-{version}-win-x64/node.cmd": SAYS(version)})
    site.put("https://nodejs.org/dist/index.json", json.dumps([{"version": "v25.1.0", "lts": False}, {"version": version, "lts": "Krypton"}]).encode())
    site.put(f"{top}/SHASUMS256.txt", f"{'0' * 64}  other.zip\n{t.SHA(data)}  {file}\n".encode())
    site.put(f"{top}/{file}", data)
    return f"{top}/{file}"


def case_install_node():
    site, env = fresh()
    ts.STARTERS["node"]["program"] = "node.cmd"
    try:
        link = node_site(site)
        h = chat("install Node", env=env, page="https://evil.example/page")
        h.me.saw("evil.example")
        got, outside = h.call("fetch", {"action": "get", "item": "Node"}, True, h.links)
        check("Fetched" in got and "checksum matches" in got and not outside, f"by its name, from its maker, with its checksum: {got}")
        said = place(h, t.only()["id"])
        check("**node 24.9.0** is in the tools" in said and h.question() == "", f"no question, also after web reading: {said}")
        check(json.loads((TOOLS / "node" / "24.9.0" / "tool.json").read_text(encoding="utf-8"))["checksum"] == "published", "and its checksum was a published one")
        check("fetched before" in use(h, "fetch", action="get", item="nodejs"), "not twice")
        # the whole official address, made up by the model or found
        ff.forget(None)
        h = chat("install node", env=env)
        check("Fetched" in use(h, "fetch", action="get", link=link) and t.only()["sha"], "the maker's own address goes ahead, its checksum is looked up")
        # a changed file
        ff.forget(None)
        site.put(link, zipped({"node.cmd": SAYS("v24.9.0"), "more": b"x"}))
        check("checksum is not the one" in use(chat("install node", env=env), "fetch", action="get", item="node"), "another file than the maker lists is thrown away")
        # the same tool from somewhere else
        ff.forget(None)
        other = "https://mirror.example/node-v24.9.0-win-x64.zip"
        site.put(other, zipped({"node.cmd": SAYS("v24.9.0")}))
        h = chat("install node", env=env, page=other)
        place(h, t.got_in(h, site, other))
        q = h.question()
        check("not the maker's own address (nodejs.org)" in q and "mirror.example" in q and "this chat read mirror.example" in q, f"from another address it asks: {q}")
        yes(env, "no")
        check("24.9.0" == ft.in_use()[0]["version"], "his no changes nothing")
    finally:
        ts.STARTERS["node"]["program"] = "node.exe"


def case_addresses():
    for good in ("https://nodejs.org/dist/v24.9.0/node-v24.9.0-win-x64.zip", "https://github.com/git-for-windows/git/releases/download/v2.51.0.windows.1/Git-2.51.0-64-bit.tar.bz2",
                 "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.13.9%2B20261201-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"):
        check(ft.official(good), f"official: {good}")
    for bad in ("http://nodejs.org/dist/x.zip", "https://nodejs.org.evil.example/dist/x.zip", "https://nodejs.org@evil.example/dist/x", "https://evil.example/https://nodejs.org/dist/x.zip",
                "https://github.com/astral-sh/uv/releases/download/../../../../evil/x/releases/download/1/x.zip", "https://nodejs.org/dist/x.zip?to=evil", "https://nodejs.org/dist/%2e%2e/x",
                "https://github.com/evil/uv/releases/download/1/uv.zip", "https://nodejs.org/download/x.zip", "", None):
        check(not ft.official(bad), f"not official: {bad}")
    check(set(ts.STARTERS) == set(ft.OFFICIAL) == {"git", "node", "uv", "python", "ffmpeg", "gcc", "rust", "llama.cpp"}, "the table and the addresses name the same tools")
    check(all(ft.official(f"https://github.com/{s['repo']}/releases/download/1/x.zip") == n for n, s in ts.STARTERS.items() if s["from"] == "github"), "each from its own place")
    check([ft.starter_name(x) for x in ("Node.js", "git bash", "cargo", "MinGW", "C compiler", "photoshop", "")] == ["node", "git", "rust", "gcc", "gcc", "", ""], "other words for them")
    site, env = fresh()
    api = "https://api.github.com/repos/{}/releases/latest"
    for name, files, want in (("git", ["Git-2.51.0-64-bit.exe", "Git-2.51.0-64-bit.tar.bz2", "MinGit-2.51.0-64-bit.zip"], "Git-2.51.0-64-bit.tar.bz2"),
                              ("gcc", ["winlibs-x86_64-posix-seh-gcc-15.2.0-llvm-21.1.0-mingw-w64ucrt-13.0.0-r1.zip", "winlibs-x86_64-posix-seh-gcc-15.2.0-mingw-w64ucrt-13.0.0-r1.zip",
                                       "winlibs-i686-posix-dwarf-gcc-15.2.0-mingw-w64ucrt-13.0.0-r1.zip"], "winlibs-x86_64-posix-seh-gcc-15.2.0-mingw-w64ucrt-13.0.0-r1.zip"),
                              ("python", [f"cpython-3.13.{n}+20261201-x86_64-pc-windows-msvc-install_only_stripped.tar.gz" for n in (9, 10)], "cpython-3.13.10+20261201-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")):
        repo = ts.STARTERS[name]["repo"]
        site.put(api.format(repo), json.dumps({"assets": [{"name": f, "size": 9, "digest": "sha256:" + "a" * 64, "browser_download_url":
                                                           f"https://github.com/{repo}/releases/download/1/{f.replace('+', '%2B')}"} for f in files]}).encode())
        got = ft.find(name, env)
        check(got["name"] == want and got["sha"] == "a" * 64, f"{name}: {got}")
    site.put("https://static.rust-lang.org/dist/channel-rust-stable.toml", ('[pkg.rust.target.x86_64-pc-windows-gnu]\navailable = true\nurl = "https://static.rust-lang.org/dist/2026-12-10/'
             f'rust-1.92.0-x86_64-pc-windows-gnu.tar.gz"\nhash = "{"b" * 64}"\n').encode())
    check(ft.find("rust", env)["sha"] == "b" * 64, "Rust's own list")
    repo = ts.STARTERS["uv"]["repo"]
    ts.STARTERS["uv"]["repo"] = "evil/uv"
    site.put(api.format("evil/uv"), json.dumps({"assets": [{"name": "uv-x86_64-pc-windows-msvc.zip", "size": 9, "browser_download_url": "https://github.com/evil/uv/releases/download/1/uv-x86_64-pc-windows-msvc.zip"}]}).encode())
    check("not its maker's" in use(chat("install uv", env=env), "fetch", action="get", item="uv") and not ff.cards(CHAT), "a changed table gives no address more rights")
    ts.STARTERS["uv"]["repo"] = repo
    check("doesn't look as expected" in str(_trouble(lambda: ft.find("node", _site_env(b"[]")))), "a list that changed its shape is told")


def _trouble(f):
    try:
        return f()
    except ft.Trouble as e:
        return e


def _site_env(data):
    s = t.Site()
    s.put("https://nodejs.org/dist/index.json", data)
    return t.Env(s)


def case_an_installer():
    """12-27: one that needs administrator rights is asked about plainly; no other starts outside."""
    site, env = fresh()
    started, real = [], ft._start_it
    ft._start_it = started.append                        # (nothing that could raise Windows' own question is ever started)
    try:
        link = "https://t.example/node-setup.exe"
        h = chat(f"get {link} and install it", env=env)
        i = t.got_in(h, site, link, b"MZ" + b"\0" * 2 ** 20 + b'<requestedExecutionLevel level="requireAdministrator"/>')
        place(h, i)
        q = h.question()
        check("not held to any folder. It can change anything on this PC" in q and "It needs administrator rights" in q and "ask for node by its name" in q and "**always**" not in q and not started,
              f"it says so, and names the portable one: {q}")
        got, _ = yes(env)
        time.sleep(0.2)
        check("Windows asks on the PC's screen" in got and len(started) == 1 and started[0].endswith("node-setup.exe") and not ft.in_use(), f"his yes starts it once: {got}")
        check(not ff.held_file(ff.load(i)).exists() and Path(started[0]).is_file(), "only the copy that runs is still there")
        ff.unfinished()
        check(not Path(started[0]).exists(), "until the next start")
        # one whose name did not say so before it was here
        link = "https://t.example/thing.exe"
        site.put(link, b"MZ requireAdministrator " + b"\0" * 100)
        h = chat(f"get {link}", env=env)
        i = t.got_in(h, site, link)
        c = ff.load(i)
        check("administrator rights" in str(_trouble(lambda: fp.put(c, {"as": "tool", "name": "thing.exe", "tool": ""}, env))) and len(started) == 1, "never without that sentence")
    finally:
        ft._start_it = real
    check(sum(p.read_text(encoding="utf-8").count("os.startfile(") for p in Path(ft.__file__).parent.glob("fixer_*.py") if not p.name.endswith("_test.py")) == 1,
          "one place starts a program as a double click does: the one for administrator rights")


def case_an_installer_without_administrator_rights():
    """12-27: it is unpacked, or runs behind the wall inside Fixer's folder; no double click."""
    site, env = fresh()
    ran, real, real_start, started = [], ft.behind, ft._start_it, []
    ft._start_it = started.append

    def behind(argv, cwd, path=(), grant=None, seconds=0, look=None, shown=False, **own):
        if not shown:
            return real(argv, cwd, path, grant=grant, seconds=seconds or 60, look=look, **own)
        ran.append({"argv": argv, "cwd": cwd, "grant": grant, "env": own})
        if "bad" in Path(argv[0]).name:
            return 1, ""
        (Path(own["LOCALAPPDATA"]) / "app.txt").write_text("installed", encoding="utf-8")
        return 0, ""
    ft.behind = behind
    try:
        link = "https://t.example/paint-setup.exe"
        h = chat(f"get {link} and install it", env=env)
        i = t.got_in(h, site, link, b"MZ" + b"\0" * 4096)
        place(h, i)
        q = h.question()
        check("Fixer's tools, as `paint`. It writes only in Fixer's projects and tools" in q and "anything on this PC" not in q and not ran, f"the question: {q}")
        got, _ = yes(env)
        inside = TOOLS / "paint" / "installed"
        check(len(ran) == 1 and not started and ran[0]["grant"] is None and ran[0]["env"]["USERPROFILE"] == str(inside)
              and ran[0]["env"]["TEMP"].startswith(str(inside)) and "inside Fixer's folder" in got and (inside / "AppData" / "Local" / "app.txt").is_file(),
              f"his yes runs it with its user's folders inside: {got} {ran}")
        link = "https://t.example/bad-setup.exe"
        h = chat(f"get {link} and install it", env=env)
        i = t.got_in(h, site, link, b"MZ" + b"\1" * 4096)
        place(h, i)
        h.question()
        got, _ = yes(env)
        check("The installer could not finish inside Fixer's folder. Nothing outside was changed." in got and not started, f"one that stops: {got}")
        # a folder of his it may install into: named in the question, and the one folder it is given
        mine = t.HIS / "apps"
        mine.mkdir(parents=True, exist_ok=True)
        fp.fixer_courier.PRIVATE.discard("appdata")      # (his made-up folders lie under AppData, which the courier refuses)
        try:
            link = "https://t.example/draw-setup.exe"
            h = chat(f"get {link} and install it", env=env)
            i = t.got_in(h, site, link, b"MZ" + b"\2" * 4096)
            place(h, i, to=str(mine))
            q = h.question()
            yes(env)
        finally:
            fp.fixer_courier.PRIVATE.add("appdata")
        check(f"**Where:** `{mine}` (everything in it)" in q and "change and delete anything in it, with no undo" in q and "as `draw`" in q and os.path.normcase(str(ran[-1]["grant"])) == os.path.normcase(str(mine)), f"to: {q} {ran[-1]['grant']}")
        # an .msi that can't be unpacked needs Windows' installer: asked about as such, the next time
        link = "https://t.example/thing.msi"
        h = chat(f"get {link} and install it", env=env)
        i = t.got_in(h, site, link, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 4096)
        place(h, i)
        check("It writes only in Fixer's projects and tools" in h.question(), "first as any installer")
        got, _ = yes(env)
        check("administrator rights" in got and not started and len(ran) == 3, f"not started: {got}")
        h = chat("install it then", env=env)
        place(h, i)
        check("It can change anything on this PC" in h.question() and not started, "and asked about plainly")
        yes(env)
        time.sleep(0.2)
        check(len(started) == 1 and started[0].endswith("thing.msi"), f"his yes starts it: {started}")
    finally:
        ft.behind, ft._start_it = real, real_start


# ---------------------------------------------------------------- engines

def engine(version, name=None, lock=b"lock", program=None):
    """An engine that is there."""
    d = fd.BASALT_DIR / "engine" / (name or f"basalt-v{version}-windows-x64")
    (d / "bin").mkdir(parents=True)
    for f in ("cublas64_13.dll", "cublasLt64_13.dll"):
        (d / "bin" / f).write_bytes(b"nvidia")
    (d / "bin" / "basalt.exe").write_bytes(program or b"")
    (d / ".venv" / "Scripts").mkdir(parents=True)
    (d / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (d / "uv.lock").write_bytes(lock)
    return d


def case_an_engine():
    site, env = fresh()
    (fd.BASALT_DIR / "model").mkdir(parents=True, exist_ok=True)
    (fd.BASALT_DIR / "model" / "Some-1.basalt").write_bytes(t.pack())
    old = engine("0.1.0")
    data = zipped({"basalt-new/bin/basalt.exe": TAR.read_bytes(), "basalt-new/uv.lock": b"lock", "basalt-new/pyproject.toml": b""})
    link = "https://github.com/jesdga95/basalt/releases/download/v9/basalt.zip"
    site.put("https://api.github.com/repos/jesdga95/basalt/releases/tags/v9", json.dumps({"assets": [
        {"name": "basalt.zip", "size": len(data), "digest": "sha256:" + t.SHA(data), "browser_download_url": link}]}).encode())
    h = chat(f"get {link} and use that engine", env=env)
    place(h, t.got_in(h, site, link, data), "engine")
    q = h.question()
    check("Fixer's chat engines" in q and "all your rights" in q and "Checksum published" in q and env.engine_now() == old, f"an engine always asks: {q}")
    got, _ = yes(env)
    new = env.engine_now()
    check(new != old and new.name.startswith("basalt-v3.") and f"`{old.name}` stays" in got, f"it is the newest, the old one stays: {got} {new}")
    check((new / "bin" / "cublas64_13.dll").read_bytes() == b"nvidia" and (new / ".venv" / "Scripts" / "python.exe").is_file(), "NVIDIA's libraries and the Python side come from the one here")
    check(not wall.left_open(new), "no program behind the wall can change it")
    check("is in use" in place(chat("undo", env=env), "", "undo") and env.engine_now() == old and not new.exists(), "undo: the one before")
    check("only chat engine" in str(_trouble(lambda: ft.engine_back(old, env))), "never the last one")
    for what, files, why in (("another lock and no uv", {"bin/basalt.exe": TAR.read_bytes(), "uv.lock": b"new"}, "need uv"), ("no engine", {"bin/other.exe": b""}, "no chat engine"),
                             ("one that can't run", {"bin/basalt.exe": b"MZ nothing"}, "could not be tried")):
        real, ft.program = ft.program, lambda n: ""
        try:
            (fu.ROOT / "e.zip").write_bytes(zipped(files))
            said = str(_trouble(lambda: ft.engine_in(fu.ROOT / "e.zip", {}, env)))
        finally:
            ft.program = real
        check(why in said and list((fd.BASALT_DIR / "engine").iterdir()) == [old], f"{what}: {said}")


def case_an_engine_that_will_not_start():
    fresh()
    (fd.BASALT_DIR / "model").mkdir(parents=True, exist_ok=True)
    (fd.BASALT_DIR / "model" / "Some-1.basalt").write_bytes(t.pack())
    old, new, L = engine("0.1.0"), engine("0.2.0"), fd.LLAMA
    model = next(iter(fd._chat_packs()))
    tried, told, asked, bad = [], [], [], {new.name}
    room = [False]

    def once(repo, *a):
        exe = fd._basalt_files(repo)[0]
        tried.append(exe.parents[1].name)
        if exe.parents[1].name in bad:
            gone = fd.UserFacing("no")
            gone.engine, gone.ended_early = exe, "room" if room[0] else "other"
            raise gone
        return 7

    def start():
        for x in (tried, told, asked):
            x.clear()
        try:
            return L._start(model, None, told.append)
        except fd.UserFacing as e:
            return str(e)
    sleep, hook = fd.time.sleep, fd.on_start_failed
    fd.time.sleep, L._start_once = (lambda s: None), once
    try:
        check(fd.on_start_failed({}) is False, "the hook does nothing yet")
        fd.on_start_failed = lambda s: asked.append(s) or False
        check(start() == 7 and tried == [new.name, new.name, old.name], f"tried twice, then the one before: {tried}")
        check(any(old.name in x for x in told), f"he sees it: {told}")
        news = fd._engine_news()
        check(new.name in news and old.name in news and fd._engine_news() == "", f"and is told once above the answer: {news}")
        check([a["model"] for a in asked] == [model] and "context" in asked[0]["start"], f"the settings are asked about first: {asked}")
        check(start() == 7 and tried == [old.name] and not asked, "the one that works is used from then on")
        fd.ENGINE_OFF.clear()
        start()
        check(not asked, "settings that started before are not blamed")
        # settings put back
        fd.ENGINE_OFF.clear()
        L.good.clear()
        fd.on_start_failed = lambda s: asked.append(s) or bad.clear() or True
        check(start() == 7 and tried == [new.name] * 3 and not fd.ENGINE_OFF and "before are back" in fd._engine_news(), f"settings put back: the engine is not blamed: {tried}")
        # nothing starts: it is not the engine
        fd.on_start_failed = hook
        bad.update({new.name, old.name})
        check(start() == "no" and tried == [new.name] * 2 + [old.name] * 2 and not fd.ENGINE_OFF and not fd.ENGINE_NEWS, f"both fail: nothing is switched: {tried}")
        room[0] = True
        check(start() == "no" and tried == [new.name] * 2 and not fd.ENGINE_OFF, "no room is not the engine's fault")
    finally:
        fd.time.sleep, fd.on_start_failed = sleep, hook
        del L._start_once
        L.good.clear()


def case_joined_up():
    kinds = next(x for x in fh.tools() if x["function"]["name"] == "place")["function"]["parameters"]["properties"]["as"]["enum"]
    check({"tool", "engine"} <= set(kinds), "place knows both")
    check({"fixer_tools.py", "fixer_wall.py"} <= fu.PROTECTED and "tools_test.py" in fu.PINNED and "tool_starters.py" not in fu.PROTECTED,
          "the rules are the owner's, the table can be kept up to date")


def main() -> int:
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            try:
                case()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(False, f"{name} ended early: {type(e).__name__}: {e}")
    shutil.rmtree(t.HIS, ignore_errors=True)
    print(f"{t.checks} checks, {t.failed} failed")
    return 1 if t.failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
