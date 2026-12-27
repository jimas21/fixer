"""Tools and chat engines from the web (12-25): unpacked safely, tried, and kept version by version.

  tools/<name>/<version>/       a tool, with a tool.json that says what it is, where it is from and what goes on PATH
  self/tools.json               which version of each is in use, and those before it (sealed; no program can write there)
  basalt/engine/<version>/      a chat engine (its kinds: fixer_engines.py); fixer_desktop._engine takes the newest that starts

tools/ is an open folder of the wall (fixer_wall.py): every tool runs behind it, however it is started, and may write in its own
folder. So nothing in tool.json is trusted: `path_dirs` gives only folders inside the tool. An archive is unpacked in a closed
folder of the job (run/) and moved in whole, so nobody can slip something in between.

Whoever calls has his yes already (fixer_place.py): trying a tool runs it. The known tools (tool_starters.py) need none, as long as
they come from an address in OFFICIAL.

Standard library only."""
from __future__ import annotations

import http.client
import json
import os
import posixpath
import re
import shutil
import socket
import stat
import subprocess
import tarfile
import threading
import time
import tomllib
import urllib.parse
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

import fixer_engines as fe
import fixer_fetch as ff
import fixer_secure as sec
import fixer_tunnel
import fixer_update as fu
import fixer_wall as wall
import tool_starters

Trouble = ff.Trouble
MOST_BYTES, MOST_FILES, MOST_TIMES = 10 * 10 ** 9, 250_000, 100       # one archive, unpacked: bytes, files, times its own size
ANSWER_S = 60                                            # how long a program may take to say its version
RUNS = (".exe", ".cmd", ".bat")
# The makers' own addresses. What comes from one needs no yes, also after web reading. A change to this file always asks the owner.
OFFICIAL = {
    "git": ("https://github.com/git-for-windows/git/releases/download/",),
    "node": ("https://nodejs.org/dist/",),
    "uv": ("https://github.com/astral-sh/uv/releases/download/",),
    "python": ("https://github.com/astral-sh/python-build-standalone/releases/download/",),
    "ffmpeg": ("https://github.com/GyanD/codexffmpeg/releases/download/",),      # ffmpeg.org gives only the source, and names this maker
    "gcc": ("https://github.com/brechtsanders/winlibs_mingw/releases/download/",),
    "rust": ("https://static.rust-lang.org/dist/",),
    "llama.cpp": ("https://github.com/ggml-org/llama.cpp/releases/download/",),       # a chat engine: putting it in place always asks
}
ENGINES = fe.ENGINES
_LOCK = threading.RLock()


# ---------------------------------------------------------------- the known tools

def starter_name(said: str) -> str:
    """The known tool he or the model means, or ""."""
    said = str(said or "").strip().casefold()
    return next((n for n, s in tool_starters.STARTERS.items() if n in OFFICIAL and said in (n, *s.get("names", ()))), "")


def official(url: str) -> str:
    """Which known tool this address belongs to, "" = none: the maker's own place, and a plain address without tricks in it."""
    url = str(url or "")
    if not re.fullmatch(r"https://[\w./+~-]+(?:%2B[\w./+~-]+)*", url) or "/../" in url or "/./" in url or "//" in url[8:]:
        return ""
    return next((n for n, tops in OFFICIAL.items() if url.startswith(tops)), "")


def goes_ahead(card: dict) -> str:
    """The known tool a fetched item is, when it needs no yes: from its maker's address, and nothing that sets itself up."""
    return official(card.get("url")) if not is_program(card) else ""


def is_program(card: dict) -> bool:
    """One program, not an archive (an archive that unpacks itself is one: it is not run)."""
    return bool(re.search(r"(?<!\.7z)\.(?:exe|msi)$", card.get("name") or "", re.I))


def _text(env, link: str, most: int = 16 * 2 ** 20) -> str:
    r = ff._open(env, link)
    try:
        return r.read(most).decode("utf-8", "replace")
    finally:
        r.close()


def starter_thing(name: str, row: dict) -> dict:
    """What identifies the file of a known tool as it is listed now: every link that would be fetched, with the sum the list gives for it."""
    import fixer_self
    links = [[fixer_self.plain_link(r["url"]), r["sha"]] for r in (row, *row.get("more", ()))]
    return {"starter": name, "link": links[0][0], "links": links}


def find(name: str, env) -> dict:
    """The file of a known tool, as its maker lists it now: {"name", "url", "size", "sha"}."""
    row = listed(name, env)
    if any(official(r["url"]) != name for r in (row, *row.get("more", ()))):
        e = ff.ruled(Trouble(f"{name} is listed at an address that is not its maker's"))
        e.thing = starter_thing(name, row)              # what it would have fetched: what he is shown, and all that a repeat may fetch
        raise e
    return row if row["sha"] else {**row, "sha": published_sum(row["url"], env)}


def listed(name: str, env) -> dict:
    """The file of a known tool as its list names it now, at whatever address. find() takes it only from its maker's."""
    s = tool_starters.STARTERS[name]
    want = str(s.get("version") or "")
    try:
        if s["from"] == "github":
            if s.get("nightly") and not want:
                row = _nightly(s, env)
            else:
                row = _fits(s, ff.look_up(f"https://github.com/{s['repo']}/releases/" + (f"tag/{want}" if want else "latest"), env)[1])
        elif s["from"] == "node":
            got = [x for x in ff._json(env, "https://nodejs.org/dist/index.json") if x.get("version") == want or not want and x.get("lts")]
            at = re.fullmatch(r"v[\d.]+", got[0]["version"])[0] if got else ""
            row = ff._row(f"node-{at}-win-x64.zip", f"https://nodejs.org/dist/{at}/node-{at}-win-x64.zip") if at else None
        else:
            got = tomllib.loads(_text(env, f"https://static.rust-lang.org/dist/channel-rust-{want or 'stable'}.toml"))
            x = got["pkg"]["rust"]["target"][s["target"]]
            row = ff._row(x["url"].rsplit("/", 1)[-1], x["url"], 0, x["hash"])
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        row = None
    if not row:
        raise Trouble(f"the list of {name} versions doesn't look as expected; a link to its portable archive works too")
    return row


def _fits(s: dict, rows: list[dict]) -> dict | None:
    """The starter's file among those of a release, with the others it needs: it is of no use without them."""
    newest = lambda like: max((r for r in rows if re.fullmatch(like, r["name"])), key=lambda r: [int(x) for x in re.findall(r"\d+", r["name"])], default=None)  # noqa: E731
    row, more = newest(s["file"]), [newest(x) for x in s.get("with") or ()]
    return row and ({**row, "more": more} if all(more) else None) if more else row


def _nightly(s: dict, env) -> dict | None:
    """12-26: the builds are in prereleases named b<number>, and the newest release only names its own in a small file. That one, else
    the newest with every file it needs."""
    top = f"https://github.com/{s['repo']}/releases/"
    try:
        rows = ff.look_up(top + "latest", env)[1]
        if row := _fits(s, rows):                        # (as it was before)
            return row
        note = next((r["url"] for r in rows if r["name"] == s["nightly"]), "")
        if note and official(note) and (tag := re.search(r"(?<![\w.-])b\d+(?![\w.-])", _text(env, note, 4096))):
            if row := _fits(s, ff.look_up(top + "tag/" + tag[0], env)[1]):
                return row
    except Trouble:
        pass                                             # the list of all of them is asked then
    got = ff._json(env, f"https://api.github.com/repos/{s['repo']}/releases?per_page=30")
    for x in sorted((x for x in got if re.fullmatch(r"b\d+", str(x.get("tag_name") or "")) and not x.get("draft")), key=lambda x: -int(x["tag_name"][1:])):
        rows = [ff._row(a["name"], a["browser_download_url"], a.get("size"), a.get("digest")) for a in x.get("assets") or []]
        if row := _fits(s, rows):
            return row
    return None


def published_sum(url: str, env) -> str:
    """The checksum a maker keeps in a file beside it, "" = none. (GitHub's come with its list.)"""
    try:
        if url.startswith(OFFICIAL["node"]):
            top, _, file = url.rpartition("/")
            m = re.search(rf"^([0-9a-f]{{64}})\s+\*?{re.escape(file)}$", _text(env, top + "/SHASUMS256.txt"), re.M)
        elif url.startswith(OFFICIAL["rust"]):
            m = re.match(r"([0-9a-f]{64})\b", _text(env, url + ".sha256"))
        else:
            m = None
    except Trouble:
        m = None
    return m[1] if m else ""


# ---------------------------------------------------------------- what is there

def _top() -> Path:
    return fu.ROOT / "tools"


def _book() -> dict:
    """{name: {"now": version or "", "at": when, "before": [versions, the last one last]}}. Not readable: no tool is in use."""
    try:
        f = fu.SELF / "tools.json"
        d = sec.load_json_object(f) if f.exists() else {}
    except Exception as e:                               # noqa: BLE001
        fu._log("the list of tools can't be opened: " + type(e).__name__)
        d = {}
    return {k: v for k, v in (d.get("tools") or {}).items() if isinstance(v, dict)}


def _set(name: str, entry: dict | None) -> None:
    def put(d):
        t = d.setdefault("tools", {})
        t.pop(name, None)
        if entry:
            t[name] = entry
    fu.SELF.mkdir(parents=True, exist_ok=True)
    sec.update_json(fu.SELF / "tools.json", put, indent=None)


def _said(d: Path) -> dict:
    try:
        got = json.loads((d / "tool.json").read_text(encoding="utf-8")[:20000])
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _dirs(d: Path, rels) -> list[str]:
    """Those of its folders that are there and really inside it."""
    top, out = os.path.realpath(d), []
    for rel in rels if isinstance(rels, list) else []:
        p = os.path.realpath(os.path.join(top, str(rel)))
        if (p == top or p.startswith(top + os.sep)) and os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def in_use() -> list[dict]:
    """The tools in use, the newest first: {"name", "version", "dir"}."""
    got = sorted(_book().items(), key=lambda x: -float(x[1].get("at") or 0))
    return [{"name": n, "version": e["now"], "dir": _top() / n / e["now"]} for n, e in got if e.get("now") and (_top() / n / e["now"]).is_dir()]


def path_dirs() -> list[str]:
    """What the tools in use put on PATH, the newest tool first."""
    return list(dict.fromkeys(p for t in in_use() for p in _dirs(t["dir"], _said(t["dir"]).get("path"))))


def program(name: str) -> str:
    """The program of a tool in use, or of this PC, "" = not there."""
    return shutil.which(name, path=os.pathsep.join(path_dirs()) or os.devnull) or shutil.which(name) or ""


def listing() -> str:
    """For the model: what is there, and what can be had by its name."""
    here = in_use()
    return ((f"Tools here: {', '.join(t['name'] + ' ' + t['version'] for t in here)}.\n" if here else "") +
            "Known tools (fetch get with the name in item, no link): " + ", ".join(n for n in tool_starters.STARTERS if n in OFFICIAL and not is_engine(n)) +
            ". A second chat engine, for GGUF models, the same way: " + ", ".join(n for n in tool_starters.STARTERS if n in OFFICIAL and is_engine(n)) + " (place it as engine).")


def is_engine(name: str) -> bool:
    """Is this known one a chat engine, not a tool?"""
    return (tool_starters.STARTERS.get(name) or {}).get("is") == "engine"


# ---------------------------------------------------------------- unpacking

@contextmanager
def _room():
    """An empty closed folder for one job, in run/ (wiped at every start of the server)."""
    d = fu.ROOT / "run" / ("tool-" + os.urandom(6).hex())
    d.mkdir(parents=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _parts(name: str) -> list[str]:
    """A name inside an archive, as folders and a file below the archive's own; Trouble when it would go anywhere else."""
    name = name.replace("\\", "/")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if name.startswith("/") or ".." in parts or ":" in name:
        raise Trouble("the archive holds a path that leads out of its folder, so nothing of it is kept")
    for p in parts:
        if re.search(r'[<>"|?*\x00-\x1f]', p) or p != p.rstrip(". ") or re.fullmatch(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", p):
            raise Trouble("the archive holds a file name Windows can't keep")
    return parts


class _Out:
    """The folder an archive goes to, and how much may still go there. It makes files and folders, never a link."""

    def __init__(self, top: Path, size: int, free: int, skip: str = ""):
        self.top, self.files, self.links, self.skip = top, 0, [], re.compile(skip) if skip else None
        self.most = min(MOST_BYTES, max(3 * 10 ** 8, MOST_TIMES * size))
        self.room = free - ff.SPARE
        self.left = min(self.most, self.room)

    def wants(self, name: str) -> bool:
        return not (self.skip and self.skip.match(name.replace("\\", "/")))

    def one(self) -> None:
        self.files += 1
        if self.files > MOST_FILES:
            raise ff.ruled(Trouble("the archive holds too many files to be a tool, so nothing of it is kept"))

    def took(self, n: int) -> None:
        self.left -= n
        if self.left < 0:
            if self.room < self.most:
                raise Trouble("there is not enough room to unpack it")
            raise ff.ruled(Trouble("the archive unpacks to far more than its size allows for, so nothing of it is kept"))

    def folder(self, parts: list[str]) -> None:
        self.one()
        self.top.joinpath(*parts).mkdir(parents=True, exist_ok=True)

    def file(self, parts: list[str], src) -> None:
        if not parts:
            raise Trouble("the archive holds a file without a name")
        self.one()
        to = self.top.joinpath(*parts)
        to.parent.mkdir(parents=True, exist_ok=True)
        with open(to, "wb") as f:
            while b := src.read(2 ** 20):
                self.took(len(b))
                f.write(b)

    def link(self, parts: list[str], target: str, beside: bool) -> None:
        """A link in the archive: a copy of what it points at, once all is here. `beside`: from its own folder, not the archive's."""
        target = target.replace("\\", "/")
        whole = posixpath.normpath(posixpath.join(*parts[:-1], target) if beside and len(parts) > 1 else target)
        if target.startswith("/") or ":" in target or whole == ".." or whole.startswith("../"):
            raise Trouble("the archive holds a link that leads out of its folder, so nothing of it is kept")
        self.links.append((parts, _parts(whole)))

    def finish(self) -> None:
        while self.links:
            wait = []
            for parts, target in self.links:
                src, to = self.top.joinpath(*target), self.top.joinpath(*parts)
                if src.is_file() and src != to:
                    with open(src, "rb") as f:
                        self.file(parts, f)
                elif src.is_dir() and src != to and src not in to.parents:
                    for p in [p for p in src.rglob("*") if p.is_file()]:
                        with open(p, "rb") as f:
                            self.file([*parts, *p.relative_to(src).parts], f)
                else:
                    wait.append((parts, target))
            if len(wait) == len(self.links):
                break                                    # they point at nothing that is here
            self.links = wait


def unpack(src: Path, to: Path, free: int, skip: str = "") -> Path:
    """An archive into an empty closed folder; returns the folder its content begins in (a single folder around it all is left
    out). By what is in the file, not by its name."""
    out = _Out(to, src.stat().st_size, free, skip)
    with open(src, "rb") as f:
        head = f.read(6)
    try:
        if head[:2] == b"PK":
            try:
                _zip(src, out)
            except NotImplementedError:                  # packed in a way Python does not know
                shutil.rmtree(to)
                to.mkdir()
                _other(src, to, out)
        elif head == b"7z\xbc\xaf\x27\x1c" or head[:2] == b"MZ" or head == b"\xd0\xcf\x11\xe0\xa1\xb1":      # (the last: an .msi)
            _other(src, to, out)
        else:
            _tar(src, out)
        out.finish()
    except (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, RuntimeError) as e:
        raise Trouble("it is packed with a password" if "encrypted" in str(e) or "password" in str(e) else
                      "it is not an archive that can be unpacked here (zip, tar.gz, tar.bz2, tar.xz, 7z), or it is damaged") from None
    except OSError as e:
        raise Trouble(f"it could not be unpacked ({type(e).__name__})") from None
    inside = list(to.iterdir())
    if not inside:
        raise Trouble("the archive is empty")
    return inside[0] if len(inside) == 1 and inside[0].is_dir() and inside[0].name.lower() not in ("bin", "cmd", "scripts") else to


def _zip(src: Path, out: _Out) -> None:
    with zipfile.ZipFile(src) as z:
        for i in z.infolist():
            if not out.wants(i.filename):
                continue
            parts, mode = _parts(i.filename), i.external_attr >> 16
            if i.is_dir():
                out.folder(parts)
            elif i.create_system == 3 and stat.S_ISLNK(mode):
                with z.open(i) as f:
                    out.link(parts, f.read(4096).decode("utf-8", "replace"), True)
            else:
                with z.open(i) as f:
                    out.file(parts, f)


def _tar(src: Path, out: _Out) -> None:
    with tarfile.open(src, "r:*") as t:
        for i in t:
            if not out.wants(i.name):
                continue
            parts = _parts(i.name)
            if i.isdir():
                out.folder(parts)
            elif i.issym() or i.islnk():
                out.link(parts, i.linkname, i.issym())
            elif i.isfile():
                out.file(parts, t.extractfile(i))
            else:
                raise Trouble("the archive holds something that is neither a file nor a folder, so nothing of it is kept")


def _other(src: Path, to: Path, out: _Out) -> None:
    """7z and the like: another program unpacks it, behind the wall, where it can write only this folder. Then it is looked through."""
    seven = program("7z") or next((p for v in ("ProgramFiles", "ProgramW6432") if os.path.isfile(p := os.path.join(os.environ.get(v, ""), "7-Zip", "7z.exe"))), "")
    tar = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe")
    argv = [seven, "x", "-y", "-bd", f"-o{to}", str(src)] if seven else [tar, "-xf", str(src), "-C", str(to)]
    if not os.path.isfile(argv[0]):
        raise Trouble("nothing on this PC can unpack that kind of archive; a zip or tar.gz of it works")

    def much() -> tuple[int, int]:
        files = size = 0
        for d, dirs, names in os.walk(to):
            dirs[:] = [x for x in dirs if not _is_link(os.path.join(d, x))]
            files += len(names) + len(dirs)
            for n in names:
                try:
                    size += os.lstat(os.path.join(d, n)).st_size
                except OSError:                          # just renamed by it
                    pass
        return files, size
    left = out.left

    def look() -> None:
        out.files, size = much()
        out.files -= 1
        out.one()
        out.left = left
        out.took(size)
    code, _ = behind(argv, to, grant=to, seconds=1800, look=look)
    look()
    if code != 0:
        raise Trouble("it is not an archive that can be unpacked here, or it is damaged")
    for d, dirs, names in os.walk(to):
        if any(_is_link(os.path.join(d, n)) for n in (*dirs, *names)):
            raise Trouble("the archive holds a link, so nothing of it is kept")


def _is_link(p: str) -> bool:
    try:
        return bool(os.lstat(p).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def _rust(root: Path) -> None:
    """Rust's archive holds its parts side by side, each with a list for its installer: put together as that would, without running it."""
    if not (root / "components").is_file() or not (root / "rust-installer-version").is_file():
        return
    for part in (root / "components").read_text(encoding="utf-8").split():
        d = root.joinpath(*_parts(part))
        if d == root or not d.is_dir():
            continue
        for p in [p for p in d.rglob("*") if p.is_file() and p != d / "manifest.in"]:
            to = root / p.relative_to(d)
            to.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, to)
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- trying it

def behind(argv: list[str], cwd: Path, path=(), grant: Path | None = None, seconds: float = ANSWER_S, look=None, shown: bool = False,
           **env: str) -> tuple[int | None, str]:
    """Runs a program behind the wall and waits: (its exit code, None = it did not end; the first of its words). `grant`: the one
    folder more it may write in. `look` is called every second and may raise. `shown`: its windows open on his screen."""
    base = wall.environment()
    full = {**base, "PATH": os.pathsep.join([*path, base["PATH"]]), **env}
    said, held, r = bytearray(), None, None
    try:
        who = "tool:" + os.urandom(4).hex()              # (a folder of his is open to one run at a time)
        held = wall.Grant(grant, run=who) if grant else None
        r, w = os.pipe()
        try:
            run = wall.start(argv, cwd, full, stdout=w, shown=shown, run=who if held else None)
        finally:
            os.close(w)

        def hear():
            while b := os.read(r, 65536):
                said.extend(b[:max(0, 65536 - len(said))])
        with run:
            ear = threading.Thread(target=hear, daemon=True)
            ear.start()
            end = time.monotonic() + seconds
            while (code := run.wait(1)) is None and time.monotonic() < end:
                if look:
                    look()
        ear.join(5)
        return code, said.decode("utf-8", "replace").strip()
    except wall.Off as e:
        if "740" in str(e):
            raise Trouble("it needs administrator rights, which a tool here can't have; look for a portable version") from None
        raise Trouble(f"it could not be tried: {e}") from None
    finally:
        if r is not None:
            os.close(r)
        if held:
            try:
                held.end()
            except wall.Off as e:
                raise Trouble(str(e)) from None


def _version(words: str) -> str:
    m = re.search(r"(?<![\w.])v?(\d+(?:\.\d+)+[\w.+-]*)", words) or re.search(r"\bv?(\d[\w.+-]*)", words)
    return re.sub(r"[^\w.+-]", "-", m[1])[:40].strip(".-+") if m else ""


def _tries(root: Path, name: str) -> tuple[list[str], list[tuple[str, str]]]:
    """For a tool nobody described: (its folders for PATH, [(program, how to ask), ...] in the order to try)."""
    def runs(d: Path) -> list[Path]:
        return sorted(p for p in d.iterdir() if p.suffix.lower() in RUNS and p.is_file())
    dirs = [d for d in (root, *(root / x for x in ("bin", "cmd", "Scripts"))) if d.is_dir() and runs(d)]
    if not dirs:                                         # the shallowest folder with a program in it
        dirs = [d for d in (Path(x[0]) for x in os.walk(root)) if len(d.relative_to(root).parts) <= 4 and runs(d)]
        dirs = sorted(dirs, key=lambda d: (len(d.parts), str(d)))[:1]
    if not dirs:
        raise Trouble("there is no program for Windows in it")
    all_ = [p for d in dirs for p in runs(d)]
    first = sorted(all_, key=lambda p: (p.stem.casefold() != name, not p.stem.casefold().startswith(name), p.suffix.lower() != ".exe"))[:3]
    return [d.relative_to(root).as_posix() for d in dirs], [(p.relative_to(root).as_posix(), a) for p in first for a in ("--version", "-version", "version")]


def _answers(root: Path, tries: list[tuple[str, str]], path: list[str]) -> tuple[str, str, str]:
    """(program, how it was asked, the first line it said), or Trouble: it goes nowhere."""
    dead, ran = set(), False
    (fu.ROOT / "tmp").mkdir(parents=True, exist_ok=True)
    for rel, ask in tries:
        exe = root.joinpath(*_parts(rel))
        if rel in dead or not exe.is_file():
            continue
        code, words = behind([str(exe), ask], fu.ROOT / "tmp", _dirs(root, path))
        if code is None:
            dead.add(rel)
        if code == 0 and _version(words):
            return rel, ask, next(x.strip() for x in words.splitlines() if x.strip())[:200]
        ran = ran or code == 0
    no = Trouble(f"{Path(tries[0][0]).name} does not answer when it is asked for its version, so it is not put in use")
    raise ff.ruled(no) if ran else no                    # it ran and named no version: a judgement; it did not run: it is broken


# ---------------------------------------------------------------- a tool

def tool_name(said: str, file: str) -> str:
    """The name a tool is kept under: said, or what its file is called without the version and the system."""
    name = str(said or "").strip().casefold()
    if not name:
        name = re.sub(r"(?:\.(?:zip|7z|exe|msi|tgz|tar|gz|bz2|xz))+$", "", file.casefold())
        name = re.split(r"[-_. ]+(?:v?\d|win|windows|x64|x86|amd64|portable|setup|installer|pc|msvc)", name)[0]
    name = re.sub(r"[^a-z0-9_+-]+", "-", name)[:40].strip("-_+")
    if not name or name == "cache" or re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", name):
        raise Trouble("give the tool a name of its own")
    return name


def _move(src: Path, to: Path) -> None:
    """One rename, into a folder that is what it says it is (a program behind the wall could have put a link there)."""
    to.parent.mkdir(parents=True, exist_ok=True)
    if os.path.normcase(os.path.realpath(to.parent)) != os.path.normcase(os.path.join(os.path.realpath(fu.ROOT), to.parent.relative_to(fu.ROOT))):
        raise Trouble(f"{to.parent.name} is a link to another place")
    for left in range(20, -1, -1):
        try:
            return os.rename(src, to)
        except OSError:                                  # (a virus scanner looks at new files for a moment)
            if not left:
                raise Trouble("it is held by another program; try again in a moment") from None
            time.sleep(0.25)


def _away(d: Path) -> None:
    """A folder of a tool or an engine, gone at once or not at all."""
    if d.exists():
        with _room() as room:
            _move(d, room / "gone")


def install(src: Path, part: dict, card: dict, free: int, packed: bool = False) -> tuple[str, dict]:
    """A fetched tool: unpacked, tried, put beside its other versions and in use. (what to say, how it is taken back)
    `packed`: it is an installer, so it is only unpacked, never copied as the program itself."""
    known = goes_ahead(card)
    s = tool_starters.STARTERS.get(known) or {}
    name = known or tool_name(part.get("tool") or "", card["name"])
    with _room() as room:
        (room / "in").mkdir()
        if is_program(card) and not packed:
            if card["name"].lower().endswith(".msi"):
                raise Trouble("that is an installer")
            root = room / "in"
            shutil.copyfile(src, root / (name + ".exe"))
        else:
            root = unpack(src, room / "in", free, s.get("skip") or "")
            _rust(root)
        path, tries = (list(s["path"]), [(s["program"], s["ask"])]) if s else _tries(root, name)
        rel, ask, words = _answers(root, tries, path)
        version = _version(words)
        (root / "tool.json").write_text(json.dumps({
            "name": name, "version": version, "from": card["url"] or card["link"], "file": card["name"], "sha256": card.get("got") or "",
            "checksum": "published" if card.get("sha") else "none", "path": path, "program": rel, "ask": ask, "answer": words,
            "at": time.strftime("%Y-%m-%d %H:%M")}, indent=1), encoding="utf-8")
        with _LOCK:
            to = _top() / name / version
            try:
                wall.open_places()
            except wall.Off as e:
                raise Trouble(str(e)) from None
            _away(to)                                    # the same version once more: the new copy counts
            _move(root, to)
            try:
                wall.open_moved(to)
            except wall.Off as e:
                shutil.rmtree(to, ignore_errors=True)
                raise Trouble(str(e)) from None
            was = _book().get(name) or {}
            before = [v for v in [*(was.get("before") or []), was.get("now")] if v and v != version and (_top() / name / v).is_dir()]
            _set(name, {"now": version, "at": time.time(), "before": before})
    return (f"**{name} {version}** is in the tools and in use." + (f" {before[-1]} stays beside it." if before else "")), {"tool": [name, version]}


def back(name: str, version: str) -> str:
    """That version goes, and the one before it is in use again."""
    with _LOCK:
        e = _book().get(name) or {}
        if e.get("now") != version:
            raise Trouble(f"{name} {version} is not in use any more")
        before = [v for v in e.get("before") or [] if (_top() / name / v).is_dir()]
        _away(_top() / name / version)
        _set(name, {"now": before[-1], "at": time.time(), "before": before[:-1]} if before else None)
    return f"{name} {version} is taken back." + (f" {before[-1]} is in use again." if before else "")


# ---------------------------------------------------------------- an installer

def wants_admin(src: Path) -> bool:
    """Does this program say that Windows must ask for administrator rights?"""
    kept = b""
    with open(src, "rb") as f:
        while b := f.read(2 ** 20):
            if re.search(rb"requireAdministrator|highestAvailable", kept + b):
                return True
            kept = b[-32:]
    return False


def installer(card: dict, src: Path) -> bool:
    """Is it one that installs, not one that is used as it is: an .msi, one called so, or one that asks for administrator rights."""
    if not is_program(card):
        return False
    return bool(card["name"].lower().endswith(".msi") or re.search(r"setup|install", card["name"], re.I)) or (src.is_file() and wants_admin(src))


def needs_admin(card: dict, src: Path) -> bool:
    """Is it known that it needs administrator rights: it says so itself, or it was found out when it was tried inside."""
    return bool(card.get("admin")) or (is_program(card) and src.is_file() and wants_admin(src))


INSIDE_FAILED = "The installer could not finish inside Fixer's folder. Nothing outside was changed."


def run_installer(src: Path, card: dict, name: str, folder: Path | None = None) -> str:
    """After his yes: an installer without administrator rights, run behind the wall with its windows on his screen. It writes in
    the tools under `name` (its user's folders are there) and in `folder` if he said yes to one; anywhere else it is refused."""
    top = _top() / name / "installed"
    for d in (top.parent.parent, top.parent, top):
        d.mkdir(parents=True, exist_ok=True)
        sec.encrypt(d)
    program = top / ff.clean_name(card["name"])
    shutil.copyfile(src, program)
    env = wall.environment(home=top)
    made = lambda d: {os.path.join(x, n) for x, _, names in os.walk(d) for n in names}  # noqa: E731
    before = made(top) | (made(folder) if folder else set())
    try:
        code, _ = behind([str(program)], top, grant=folder, seconds=1800, shown=True, **env)
        after = made(top) | (made(folder) if folder else set())
    finally:
        program.unlink(missing_ok=True)
    wrote = {x for x in after - before if not x.startswith(str(top / "tmp"))}
    if code != 0 or not wrote:
        raise Trouble(INSIDE_FAILED)
    where = f"`{top}`" + (f" and `{folder}`" if folder and after - before - made(top) else "")
    return f"The installer ran inside Fixer's folder. What it wrote is in {where}."


def portable_words(card: dict) -> str:
    words = set(re.findall(r"[a-z+]+", card["name"].casefold()))
    name = next((n for n in words if n in OFFICIAL and n in tool_starters.STARTERS), "") or \
        next((n for w in sorted(words) if (n := starter_name(w))), "")
    return f"The portable {name} needs none: ask for {name} by its name." if name else "No portable version of it is known here."


def open_installer(src: Path, card: dict) -> str:
    """Only for one that needs administrator rights, after a yes to a question that says it can change anything on this PC: starts it
    as a double click would, held to no folder. Windows' own question comes on the PC's screen, and only he can answer it."""
    if sec.vpn_on(fu.ROOT):                              # 12-27: Windows starts it: nothing holds it to the VPN
        return fixer_tunnel.INSTALLERS
    to = src.with_name(ff.clean_name(card["name"]))
    shutil.copyfile(src, to)
    try:
        with open(f"{to}:Zone.Identifier", "w") as f:    # as a browser marks it, so Windows looks at who made it
            f.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pass
    threading.Thread(target=_start_it, args=(str(to),), daemon=True).start()       # (it waits for that click)
    return f"`{card['name']}` is started. Windows asks on the PC's screen: it needs a click there."


def _start_it(path: str) -> None:
    try:
        os.startfile(path)
    except OSError as e:
        fu._log("an installer was not started: " + type(e).__name__)


# ---------------------------------------------------------------- a chat engine

def engine_in(src: Path, card: dict, env) -> tuple[str, dict]:
    """A fetched chat engine: unpacked, completed, tried, put beside the others. Which one runs is decided at the next load."""
    home = env.engine_home()
    with _room() as room:
        (room / "in").mkdir()
        root = unpack(src, room / "in", env.free())
        kind = next((k for k in ENGINES if root.joinpath(*k["program"].split("/")).is_file() or k["lies"] and (root / Path(k["program"]).name).is_file()), None)
        if not kind:
            raise Trouble("there is no chat engine for Windows in it (bin\\basalt.exe or llama-server.exe)")
        if not root.joinpath(*kind["program"].split("/")).is_file():
            (room / "laid").mkdir()
            _move(root, room / "laid" / "bin")
            root = room / "laid"
        _more(root, kind, card, room, env.free())
        packs = fe.KINDS[kind["name"]]["packs"]
        was = env.engine_now(packs[0])
        others = [d for d in ([was] if was else []) + sorted((p for p in home.glob("*") if p.is_dir()), reverse=True)]
        for rel in kind["beside"]:                       # NVIDIA's libraries are not in the maker's download
            if not (root / rel).is_file():
                have = next((d / rel for d in others if (d / rel).is_file()), None)
                if not have:
                    raise Trouble(f"{Path(rel).name} from NVIDIA is not in it, and no engine here has it" +
                                  ("" if kind["name"] == "basalt" else "; fetched by its name, llama.cpp, it comes with it"))
                shutil.copyfile(have, root / rel)
        code, words = behind([str(root.joinpath(*kind["program"].split("/"))), kind["ask"]], root)
        version = (m[m.lastindex] if (m := re.search(kind["version"], words, re.M)) else "") if kind["version"] else _version(words)
        if code != 0 or not version:
            no = Trouble("the engine does not answer when it is asked for its version, so it is not put in place")
            raise no                                     # (no rule to offer: an engine is only put in place after his yes, where nothing is offered)
        _libraries(root, others, room)
        if kind.get("serves") and not _serves(root, kind):
            raise Trouble("the engine does not start here, or a library is missing, so it is not put in place" +
                          ("" if card.get("more") else "; fetched by its name, llama.cpp, it comes with NVIDIA's libraries"))
        fe.write(root)
        if wall.left_open(root):
            raise Trouble("a part of it could still be changed by other programs, so it is not put in place")
        name, n = kind["folder"].format(version), 1
        while (home / (name if n == 1 else f"{name}-{n}")).exists():
            n += 1
        to = home / (name if n == 1 else f"{name}-{n}")
        _move(root, to)
    now = env.engine_now(packs[0])
    said = f"**{kind['said'].format(version)}** is with the chat engines."
    if kind["name"] != "basalt" and now == to and not was:
        said += f" It runs only models that need it ({', '.join(packs)}), when you pick one; the others stay with Basalt."
    elif now == to:
        said += " The chat uses it from the next time its model loads." + (f" `{was.name}` stays, and is used again if the new one does not start." if was else "")
    elif now:
        said += f" `{now.name}` stays in use: it is not older."
    return said, {"engine": str(to)}


def _more(root: Path, kind: dict, card: dict, room: Path, free: int) -> None:
    """What the maker keeps in an archive of its own beside it, fetched with it: the libraries the engine needs, no other file."""
    for i, _ in enumerate(card.get("more") or []):
        src = ff.held_file(card, i + 1)
        if not src.is_file():
            continue
        (room / f"more-{i}").mkdir()
        got = [p for p in unpack(src, room / f"more-{i}", free).rglob("*") if p.is_file() and p.suffix.lower() == ".dll"]
        if not got:
            raise Trouble("the archive that comes with it holds no libraries, so it is not put in place")
        for p in got:                                    # whatever they are called this time
            if not (to := (root / kind["program"]).with_name(p.name)).exists():
                shutil.move(p, to)


def _serves(root: Path, kind: dict, seconds: float = 90) -> bool:
    """Is it complete? Started behind the wall without a model and with the graphics card hidden (a chat may be using it), it has to answer
    its health path; it is ended at once then."""
    class Up(Exception):
        pass
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    health = fe.KINDS[kind["name"]]

    def look() -> None:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            c.request("GET", health["health"]["path"])
            r = c.getresponse()
            up = fe.is_ready(health, r.status, r.read(65536))
        except (OSError, http.client.HTTPException):
            return
        finally:
            c.close()
        if up:
            raise Up
    try:
        behind([str(root.joinpath(*kind["program"].split("/"))), *(x.format(port=port) for x in kind["serves"])], root, seconds=seconds, look=look,
               CUDA_VISIBLE_DEVICES="-1")
    except Up:
        return True
    return False


def _libraries(root: Path, others: list[Path], room: Path) -> None:
    """The engine's own Python side (.venv), at the versions its uv.lock names: from an engine here with the same list, else by uv,
    ready-made packages only, behind the wall."""
    lock = root / "uv.lock"
    if not lock.is_file() or (root / ".venv" / "Scripts" / "python.exe").is_file():
        return
    for d in others:
        if (d / "uv.lock").is_file() and (d / "uv.lock").read_bytes() == lock.read_bytes() and (d / ".venv" / "Scripts" / "python.exe").is_file():
            shutil.copytree(d / ".venv", root / ".venv")
            return
    uv = program("uv")
    if not uv:
        raise Trouble("its Python libraries need uv: fetch and place the known tool uv, then place this again")
    work = room / "libraries"
    work.mkdir()
    for f in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(root / f, work / f)
    argv = [uv, "sync", "--frozen", "--no-build", "--no-config", "--no-python-downloads", "--link-mode", "copy"]
    for d in others:                                     # the Python the engine before it runs with
        try:
            m = re.search(r"^home\s*=\s*(.+)$", (d / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8"), re.M)
        except OSError:
            continue
        if m and (Path(m[1].strip()) / "python.exe").is_file():
            argv += ["--python", str(Path(m[1].strip()) / "python.exe")]
            break
    code, words = behind(argv, work, grant=work, seconds=900)
    if code != 0 or not (work / ".venv" / "Scripts" / "python.exe").is_file():
        fu._log("the libraries of an engine could not be made ready: " + " | ".join(words.splitlines()[-5:])[:600])
        raise Trouble("its Python libraries could not be made ready, so it is not put in place")
    _move(work / ".venv", root / ".venv")


def engine_back(folder: Path, env) -> str:
    """An engine goes; the one before it is used again."""
    home = env.engine_home()
    if folder.parent != home:
        raise Trouble("that is not one of the chat engines")
    if not folder.exists():
        raise Trouble("that engine is gone already")
    if env.engine_runs(folder):
        raise Trouble("that engine is running now; stop the chat model first, then take it back")
    packs = (fe.spec(folder) or fe.KINDS["basalt"])["packs"]
    if not any(p.parents[1] != folder and set(packs) <= set(s["packs"]) for p, s in fe.programs(home)):
        if ".basalt" in packs:
            raise Trouble("it is the only chat engine here")
        if used := env.engine_needed(packs):
            raise Trouble(f"it is the only engine for {used}, which a mode of the chat uses; pick another model there first")
    _away(folder)
    now = env.engine_now(packs[0])
    return f"`{folder.name}` is taken back." + (f" `{now.name}` is in use." if now else "")


def tidy() -> None:
    """At the start of the server: a version that is neither in use nor one to go back to is a leftover."""
    with _LOCK:
        book = _book()
        for d in _top().glob("*/*"):
            e = book.get(d.parent.name)
            if e and d.is_dir() and (d / "tool.json").is_file() and d.name not in (e.get("now"), *(e.get("before") or [])):
                shutil.rmtree(d, ignore_errors=True)
