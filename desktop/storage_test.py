"""Checks of Storage (12-27): one kind of content is counted and deleted for one phone and mode, and nothing else is touched or
told of. Real files in a throwaway place; the engines are stand-ins. No live Fixer, no internet.

    python desktop/run_tests.py storage"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

LAB = os.path.realpath(tempfile.mkdtemp(prefix="fixer-storage-test-"))
os.environ.update(FIXER_HOME=os.path.join(LAB, "install"), FIXER_COMFY="0", FIXER_GPU_VIDEO="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_memory as bm  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_work as fw  # noqa: E402
import fixer_yes  # noqa: E402

ROOT = Path(os.environ["FIXER_HOME"])
# never the real ones: they would end the engines of the Fixer that runs on this PC
fd.LLAMA.stop, fd.MEMORY.empty = lambda: None, lambda why=None: True
fd.ENGINE.unload, fd.COMFY.stop, fd.SPEAKER.stop = lambda: None, lambda: None, lambda: None
for folder in (bm.RECORDS.disk.folder, fw.box.place(), ff._top(), fd.VOICES, fd.BLIND.folder, fw._book().parent):
    if not os.path.realpath(folder).startswith(LAB + os.sep):
        sys.exit(f"FAIL: a folder that is deleted from is not the lab's: {folder}")

checks = failed = 0
KEYS = {"default": b"d" * 32, "private": b"p" * 32}


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", str(what)[:1500])


class swapped:
    def __init__(self, *what):
        self.what = what

    def __enter__(self):
        self.old = [(o, n, getattr(o, n)) for o, n, _ in self.what]
        for o, n, v in self.what:
            setattr(o, n, v)

    def __exit__(self, *_):
        for o, n, v in reversed(self.old):
            setattr(o, n, v)


def request(action: str, mode: str, kind: str = "", key: bool = True) -> dict:
    p = {"action": action, "mode": mode, "mode_level": 0 if mode == "default" else 2}
    if kind:
        p["kind"] = kind
    if key:
        p["vault"] = {mode: base64.b64encode(KEYS[mode]).decode()}
    return p


async def ask(p: dict, phone: str = "p1") -> dict:
    sent = []

    async def send(o):
        sent.append(o)
    await fd._op_storage(p, send, phone)
    return sent[-1]["storage"]


def count(mode: str) -> dict:
    return asyncio.run(ask(request("count", mode)))


def rows(mode: str) -> dict:
    return {r["kind"]: r["count"] for r in count(mode)["kinds"]}


def delete(kind: str, mode: str) -> dict:
    return asyncio.run(ask(request("delete", mode, kind)))


def files() -> dict:
    """Every file that can be listed, with what is in it."""
    out = {}
    for top, _, names in os.walk(ROOT):
        for n in names:
            f = Path(top) / n
            try:
                out[f.relative_to(ROOT).as_posix()] = f.read_bytes()
            except OSError:
                pass
    return out


def changed(before: dict, after: dict) -> set:
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}


# ---------------------------------------------------------------- what there is, in one mode
def chat_id(n: int) -> str:
    return f"{n:08d}-0000-0000-0000-000000000000"


def a_chat(n: int, mode: str) -> str:
    """A chat with a sealed record, holding a line the casebook has not been given yet."""
    chat = "chat:" + chat_id(n)
    rec = bm.RECORDS.enter(chat, mode, "p1", mode != "default", {mode: KEYS[mode]})
    rec.msgs = [{"n": 1, "role": "user", "text": "x", "sent": None}]
    rec.lines = [{"l": 1, "n": 1, "kind": "fact", "text": "x", "me": True, "out": False, "old": 0, "short": False}]
    rec.work = {1: [{"r": 1, "tool": bm.BOOK, "args": json.dumps({"text": "OLD WORDS"}), "result": "OLD WORDS", "out": False}]}
    rec.front = {"index": {"text": "old index", "gone": 0, "next": 1}}
    bm.RECORDS.save(rec)
    fd.ROOMS[chat] = {"phone": "p1", "mode": mode, "at": time.time()}
    bm.RECORDS.disk.note(chat, "p1", mode, 0 if mode == "default" else 2, KEYS[mode])
    return chat


def a_book(mode: str) -> None:
    line = {"l": 1, "date": "2026-12-27", "kind": "fact", "me": True, "out": False, "text": "t", "chat": "chat:gone", "m": "", "old": 0}
    book = {"v": 1, "mode": mode, "rev": 0, "wiped": 0, "gone": 0, "next": 2, "change": 1, "undo": [], "tidied": True,
            "entries": {"1": {"name": "n", "about": "a", "out": False, "old": [], "lines": [line]}}}
    bm.RECORDS.put_book(KEYS[mode], book, "")


def books(mode: str) -> list:
    return [f for f in (bm.RECORDS.disk.folder / bm.Disk.room(KEYS[mode])).glob("book-*")]


def a_project(pid: str, mode: str, slots=()) -> Path:
    home = fw._home(pid)
    (home / "files").mkdir(parents=True)
    (home / "files" / "a.txt").write_bytes(b"12345")
    d = fw._load()
    d["projects"][pid] = {"name": pid, "mode": mode, "slots": list(slots), "at": time.time()}
    fw._store(d)
    return home / "files" / "a.txt"


def a_download(mode: str, state: str = "ready", phone: str = "p1") -> dict:
    card = ff.new_card("chat:" + chat_id(90), mode, phone, state=state, size=5, url="https://f.example/a")
    (ff._dir(card["id"]) / "file").write_bytes(b"12345")
    return card


def history(mode: str) -> None:
    job = fd.Job("image", {"mode": mode, "slot": "make"}, "p1")
    job.state, job.finished = "failed", time.monotonic()
    fd.QUEUE.jobs.append(job)
    fd.TIMINGS.append({"room": ("p1", mode), "kind": "picture", "at": time.monotonic()})


def a_compare(mode: str) -> None:
    fd.BLIND._save({"phone": "p1", "mode": mode, "level": 0 if mode == "default" else 2, "touched": time.time()})


# ---------------------------------------------------------------- shape, and refusals
empty = count("default")
check([r["kind"] for r in empty["kinds"]] == list(fd.STORAGE_KINDS) and not any(r["count"] for r in empty["kinds"]), f"empty: {empty}")
check(fd._phone_config_for_send().get("storage") == 1 and "storage" in fd.ASYNC_OPS and "storage" not in fd.IMMEDIATE, "the op")

# ---- Default, then the other mode: Default's answer does not change by a byte
a_chat(1, "default")
a_book("default")
keep_default = a_project("aaaa0001", "default")
a_download("default")
history("default")
before = json.dumps(count("default"))
a_chat(2, "private")
loaded, unloaded = a_chat(3, "private"), a_chat(4, "private")
bm.RECORDS.chats.pop(unloaded)
a_book("private")
a_project("bbbb0001", "private")
a_download("private")
a_download("private", state="placed")
history("private")
a_compare("private")
check(json.dumps(count("default")) == before, f"the other mode shows in Default: {count('default')} / {before}")
got = count("private")
check({r["kind"]: r["count"] for r in got["kinds"]} == {"casebook": 1, "projects": 1, "downloads": 1, "queue": 2, "compare": 1,
                                                        "voices": 0}, f"its own counts: {got}")
check(got["chats"] == [chat_id(2), chat_id(3), chat_id(4)], f"its own chats: {got['chats']}")

# ---- refused: nothing said about the mode, an unknown kind or action
was = files()
for p in ({"action": "delete", "kind": "projects"}, request("delete", "private", "chats"), request("empty", "private")):
    try:
        asyncio.run(ask(p))
        check(False, f"not refused: {p}")
    except fd.UserFacing:
        pass
check(files() == was, "a refused request changed something")

# ---------------------------------------------------------------- running work is left, and said
entry = fd._answer_begins(loaded, threading.Event(), "p1")
a_project("bbbb0002", "private", [loaded])
going = a_download("private", state="going")
got = delete("casebook", "private")
check(got["deleted"] == 0 and got["working"] == 1 and books("private"), f"an answer under way: {got}")
got = delete("projects", "private")
check(got["deleted"] == 1 and got["working"] == 1 and fw._home("bbbb0002").is_dir() and not fw._home("bbbb0001").exists(),
      f"a project whose chat is answering: {got}")
got = delete("downloads", "private")
check(got["working"] == 1 and got["deleted"] == 1 and ff.load(going["id"]) is not None, f"a download that is coming in: {got}")
fd._answer_ends(loaded, entry)
ff.change(going["id"], state="stopped")

# ---------------------------------------------------------------- each kind goes, only it, only in its mode
a_compare("private")
fd.VOICES.mkdir(parents=True, exist_ok=True)
sec.write_text(fd.VOICES / "abc.voice", "{}")
ALLOWED = {"casebook": ("self/memory/",), "projects": ("Projects/", "self/projects", "self/gone.json", "work/"),
           "downloads": ("fetched",),
           "queue": (), "compare": ("self/blind/",), "voices": ("voice/voices/",)}
chats_before = count("private")["chats"]
for kind in fd.STORAGE_KINDS:
    was = files()
    got = delete(kind, "private")
    check(got["left"] == 0 and got["working"] == 0 and got["now"]["count"] == 0 and got["deleted"] >= 1, f"{kind}: {got}")
    wrong = {k for k in changed(was, files()) if not any(k.lstrip(".").startswith(a) or f"/{a}" in k for a in ALLOWED[kind])}
    check(not wrong, f"{kind} touched {wrong}")
    again = delete(kind, "private")
    check(again["deleted"] == 0 and again["now"] == got["now"], f"{kind} twice: {again}")
check(not books("private") and books("default"), "the casebook's two copies, and only that mode's")
check(not list(ff._top().glob("*/card.json")) or all(c["mode"] == "default" for c in ff.cards()), "its downloads, placed cards too")
check(not fd.BLIND.folder.exists() or not list(fd.BLIND.folder.iterdir()), "the blind test")
check(not list(fd.VOICES.glob("*.voice")), "the voices")
check(count("private")["chats"] == chats_before, "the chats are not one of these")

# ---- no line of an older chat is filed into a new casebook, in memory or on disk, and the index in front is dropped
rec = bm.RECORDS.chats[loaded]
check(rec.lines[0]["book"] is False and "index" not in rec.front, f"the open chat: {rec.lines} {rec.front}")
check(bm.RECORDS.disk._open(unloaded, KEYS["private"])["lines"][0]["book"] is False, "the one on disk")
check("OLD WORDS" not in json.dumps([rec.work, bm.RECORDS.disk._open(loaded, KEYS["private"]), bm.RECORDS.disk._open(unloaded, KEYS["private"])]),
      "what the casebook's calls said and got is shown to no later turn")

# ---- Default stands whole, and its own Delete All reaches nothing else
check(json.dumps(count("default")) == before and keep_default.read_bytes() == b"12345", f"Default: {count('default')}")
a_download("private")
private_project = a_project("bbbb0003", "private")
history("private")
a_book("private")
private_books, private_rows = {f: f.read_bytes() for f in books("private")}, rows("private")
for kind in fd.STORAGE_KINDS:
    delete(kind, "default")
check(private_project.read_bytes() == b"12345" and {f: f.read_bytes() for f in books("private")} == private_books
      and rows("private") == private_rows == {"casebook": 1, "projects": 1, "downloads": 1, "queue": 2, "compare": 0, "voices": 0},
      f"after Default: {rows('private')} {private_rows}")
check(not any(rows("default").values()), f"Default is empty: {rows('default')}")


# ---------------------------------------------------------------- the chat model in use; a phone that leaves
class Engine:
    key, repo, starting = "start-1", None, False
    stops = 0

    def stop(self):
        self.stops += 1

    def alive(self):
        return False

    running = alive


a_chat(5, "private")
engine = Engine()
with swapped((fd, "LLAMA", engine), (fd, "CHATS_ACTIVE", 1)):
    fd._served("chat:" + chat_id(5))
    delete("casebook", "private")
    check(engine.stops == 0 and "chat:" + chat_id(5) in fd.BOOK_LATER, "in use: it waits")
with swapped((fd, "LLAMA", engine)):
    fd._sweep()
    check(engine.stops == 1 and not fd.BOOK_LATER, f"idle: the model lets go ({engine.stops}, {fd.BOOK_LATER})")


async def leaves() -> None:
    async def send(_):
        raise ConnectionResetError
    slow = fd._storage_delete

    def slowly(*a):
        time.sleep(0.3)
        return slow(*a)
    with swapped((fd, "_storage_delete", slowly), (fd, "STORAGE_PING_S", 0.05)):
        check(await fd._op_storage(request("delete", "private", "projects"), send, "p1") is True, "the phone is gone")


asyncio.run(leaves())
check(rows("private")["projects"] == 0 and not private_project.exists(), "it finished without the phone")
check(not fixer_yes.open_asks(), "no question is left")

print(f"{checks} checks, {failed} failed")
sys.exit(1 if failed else 0)
