"""Carries files out of the install: one job, then it ends (12-25).

The server's own Python cannot write outside the install (fixer_secure.confine), and that stays. When the owner said that a file
goes to a folder of his, fixer_place.py starts this program, `python -I -B fixer_courier.py`, with one job on its standard
input (JSON):

  {"do": "put", "root": install, "folder": his folder, "undo": where a replaced file is kept, "mark": from the web?,
   "files": [[source inside root, name below folder, may it take the place of one that is there?], ...]}
  {"do": "back", "root": install, "undo": folder, "files": [[file, its size, its time, the one that was there before or ""], ...]}
  {"do": "mkdir", "root": install, "folder": his folder}        (12-27: a program was given one that is not there yet)
  {"do": "unmkdir", "root": install, "made": [folder, ...]}     (after it: those of them that stayed empty go again)

It answers with one line of JSON: {"done": [[file, size, time, the old one or ""], ...], "why": "" or what went wrong}; for the last two
"done" is the folders made, or taken away.
It checks the job again itself: sources and undo inside the install, names below the folder, never a private or a Windows
folder, nothing through a link, no file written over unless the job says so. A file has its real name only once it is whole.

Standard library only, and nothing of Fixer's own."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PRIVATE = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information", "appdata",
           ".ssh", ".gnupg", ".aws", ".azure", ".kube"}


class No(Exception):
    pass


def real(p) -> Path:
    return Path(os.path.realpath(p))


def runs_by_itself(p: Path) -> bool:
    """Is it, or is it in, a folder whose content starts by itself? Nothing goes there (as fixer_wall._never for these two)."""
    parts = [x.lower() for x in p.parts]
    has = lambda *names: any(tuple(parts[i:i + len(names)]) == names for i in range(len(parts)))  # noqa: E731
    return has("start menu", "programs", "startup") or any(has(d, x) for d in ("documents", "my documents") for x in ("powershell", "windowspowershell"))


def allowed(folder, root) -> Path:
    """A folder of his that files may go to, as it really is on the disk."""
    said, root = str(folder), real(root)
    # by its words first: only looking at a network path already signs in to that server
    if len(said) < 4 or said[1:3] not in (":\\", ":/") or not said[0].isalpha():
        raise No("name a folder on this computer, not a whole drive or a network place")
    p = real(said)
    if str(p).startswith("\\\\") or ":" in str(p)[2:] or len(p.parts) < 2:
        raise No("name a folder on this computer, not a whole drive or a network place")
    if any(x.lower() in PRIVATE for x in p.parts) or p == root or root in p.parents or p in root.parents or p == real(Path.home()):
        raise No("that folder is Windows' own, private, or the server's")
    if runs_by_itself(p):
        raise No("what lies in that folder starts by itself")
    return p


def inside(p, root) -> Path:
    p = real(p)
    if real(root) not in p.parents:
        raise No("that is not a file of the install")
    return p


def put(job: dict) -> list:
    root, folder, keep = job["root"], allowed(job["folder"], job["root"]), inside(job["undo"], job["root"])
    todo = []
    for src, name, over in job["files"]:                 # everything is checked before anything is written
        src, to = inside(src, root), folder / name
        if not src.is_file() or ":" in name or ".." in Path(name).parts or Path(name).is_absolute() or real(to) != Path(os.path.abspath(to)) or folder not in real(to).parents \
                or runs_by_itself(to):
            raise No(f"{name[:80]} can't go there")
        if os.path.lexists(to) and not (over and to.is_file()):
            raise No(f"there is a {name[:80]} already")
        todo.append((src, to, over))
    done = []
    try:
        for src, to, over in todo:
            to.parent.mkdir(parents=True, exist_ok=True)
            part, old = to.with_name(f"{to.name[:60]}.{os.urandom(4).hex()}.part"), ""
            try:
                with open(src, "rb") as a, open(part, "xb") as b:
                    while chunk := a.read(8 << 20):
                        b.write(chunk)
                if job.get("mark"):
                    try:                                 # what a browser does too: Windows then warns before it runs a program
                        with open(f"{part}:Zone.Identifier", "w", encoding="ascii") as z:
                            z.write("[ZoneTransfer]\r\nZoneId=3\r\n")
                    except OSError:
                        pass                             # a disk that can't hold the mark (FAT)
                if over and to.exists():
                    keep.mkdir(parents=True, exist_ok=True)
                    kept = keep / os.urandom(8).hex()
                    copy(to, kept)
                    old = str(kept)
                    os.replace(part, to)
                else:
                    os.rename(part, to)                  # refuses when a file of that name came meanwhile
            finally:
                part.unlink(missing_ok=True)
            st = to.stat()
            done.append([str(to), st.st_size, st.st_mtime_ns, old])
    except BaseException:
        back({"root": root, "undo": str(keep), "files": done})
        raise
    return done


def copy(a, b) -> None:
    with open(a, "rb") as x, open(b, "xb") as y:
        while chunk := x.read(8 << 20):
            y.write(chunk)


def back(job: dict) -> list:
    """Takes files back that were put there, unless he changed them since. The one that was there before returns."""
    keep, done = inside(job["undo"], job["root"]), []
    for name, size, when, old in reversed(job["files"]):
        p = Path(name)
        allowed(p.parent, job["root"])
        try:
            st = p.stat()
        except FileNotFoundError:
            st = None
        if st and (st.st_size, st.st_mtime_ns) != (size, when):
            raise No(f"{p.name[:80]} was changed since, so it stays")
        if st:
            keep.mkdir(parents=True, exist_ok=True)
            copy(p, keep / os.urandom(8).hex())
            if old:
                part = p.with_name(f"{p.name[:60]}.{os.urandom(4).hex()}.part")
                copy(inside(old, job["root"]), part)
                os.replace(part, p)
            else:
                p.unlink()
        done.append([name, size, when, old])
    return done


def mkdir(job: dict) -> list:
    """Makes the levels of a folder that are not there, one by one, none through a link. Says which it made."""
    folder, todo, done = allowed(job["folder"], job["root"]), [], []
    p = folder
    while not os.path.lexists(p) and p.parent != p:
        todo.append(p)
        p = p.parent
    for d in reversed(todo):
        if real(d.parent) != Path(os.path.abspath(d.parent)):
            raise No("a folder on the way is a link to another place")
        os.mkdir(d)
        done.append(str(d))
    if not folder.is_dir():
        raise No(f"{folder.name[:80]} is not a folder")
    return done


def unmkdir(job: dict) -> list:
    done = []
    for name in reversed(job["made"]):
        p = Path(name)
        if allowed(p, job["root"]) != Path(os.path.abspath(p)):
            continue                                     # it is a link now: left alone
        try:
            os.rmdir(p)                                  # only an empty one
            done.append(name)
        except OSError:
            pass
    return done


def main() -> int:
    why, done = "", []
    try:
        job = json.loads(sys.stdin.buffer.read())
        done = {"put": put, "back": back, "mkdir": mkdir, "unmkdir": unmkdir}[job["do"]](job)
    except No as e:
        why = str(e)
    except OSError as e:
        why = "the disk is full" if getattr(e, "winerror", None) in (39, 112) or e.errno == 28 else \
            "Windows does not let it be written there" if isinstance(e, PermissionError) else f"it could not be written ({type(e).__name__})"
    except Exception as e:                               # noqa: BLE001
        why = f"it failed ({type(e).__name__})"
    sys.stdout.write(json.dumps({"done": done, "why": why}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
