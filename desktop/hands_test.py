"""Checks of what the chat hands over and takes in (brain_files.py, 12-23): pictures chosen by looking, the deep search, frames
and files. Fakes only: no network, no model, no GPU; everything in a throwaway folder.

    python desktop/run_tests.py hands
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-hands-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import brain_files as bf  # noqa: E402
import fixer_desktop as fd  # noqa: E402
from hands_test_fakes import Env, desk, picture  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def files(out):
    return [f for f in out if f["t"] == "file"]


def case_look_before_sending():
    d, env, out = desk()
    text, pics = d.call("find_pictures", {"queries": ["wooden racket"]})
    check(len(pics) == 1 and "1. pic" in text and not files(out), "candidates are shown to the model, not to me")
    text, pics = d.call("send_to_me", {"items": ["2", "3"]})
    check("Not sent yet" in text and len(pics) == 1 and not files(out), "the chosen ones come back larger first")
    text, _ = d.call("send_to_me", {"items": ["3"]})
    f = files(out)
    check(len(f) == 1 and f[0]["kind"] == "picture" and f[0]["place"] == "first" and f[0]["url"].startswith("https://shop.example"), "then it is sent, with its page")
    it = d.shelf.chat("chat:t")["items"][3]
    check(base64.b64decode(f[0]["v"]) == picture(int(re.search(r"(\d+)\.png", it["url"]).group(1))), "the original file, byte for byte")
    text, _ = d.call("find_pictures", {"queries": ["wooden racket"]})
    check(it["title"] not in text, "one I have had isn't offered again")
    check("3 pic" in d.note(), "the next message knows what it handed me")
    d.call("send_to_me", {"items": ["4", "5"]})
    for form, ext in (("pdf", ".pdf"), ("zip", ".zip")):
        d.call("send_to_me", {"items": ["4", "5"], "format": form})
        check(files(out)[-1]["name"].endswith(ext), form)
    d.call("send_to_me", {"items": ["4"], "format": "jpg"})
    check(base64.b64decode(files(out)[-1]["v"])[:2] == b"\xff\xd8", "another picture format")
    text, _ = d.call("send_to_me", {"items": ["999", "https://x.example/none", "rubbish"]})
    check("Nothing was sent" in text and "999" in text and "rubbish" in text, "what can't be sent is said, never skipped")


def case_places():
    for photos, attached, beside, want in ((0, False, False, "first"), (1, True, False, "next"), (1, False, False, "first"), (3, False, True, "next"),
                                           (10, True, False, "none")):
        d, _, out = desk(photos=photos, attached=attached)
        n = d.shelf.add("chat:t", url="https://img.example/7.png", data=picture(7), name="a.png", seen=True)
        d.call("send_to_me", {"items": [str(n)], "beside_open_photo": beside})
        check(files(out)[0]["place"] == want, f"{photos} open, attached {attached}, beside {beside}: {want}")


def case_hunt():
    d, env, out = desk()
    env.pick = lambda n: 9 if n % 2 else 3
    ask = {"looking_for": "an old wooden racket", "avoid": "plastic", "queries": ["wooden racket", "antique racket"], "count": 14}
    text, _ = d.call("hunt_pictures", ask)
    first = [f["title"] + f["url"] for f in files(out)]
    check(len(first) == 14 and "Delivered 14" in text, "it goes on until it has as many as asked")
    check("an old wooden racket" in env.judged[0][1] and "plastic" in env.judged[0][1], "each picture is judged against my words")
    check(any(q.endswith("forum") for q, _ in env.searches), "forums are searched")
    check(any("forum.example" in u and "thread" in u for u in d.asked) and not any("login" in u or "logo" in u for u in d.asked), "threads are read, junk isn't")
    check(not any("/private/" in u for u in d.asked), "a site's robots.txt is kept")
    env.judged.clear()
    text, _ = d.call("hunt_pictures", {**ask, "like": ["1"], "unlike": ["2"]})
    data = [f["v"] for f in files(out)]
    check(len(data) == 28 and len(set(data)) == 28, "'more' goes on and repeats nothing")
    check("YES" in env.judged[0][0], "what I liked and didn't is shown to the judge")
    check(any(u.endswith("/page2") for u in d.asked), "it follows a thread to its next page")
    env.pick = lambda n: 2
    env.hunt_s = 3
    text, _ = d.call("hunt_pictures", ask)
    check("none fits" in text and len(files(out)) == 28, "it sends nothing rather than something wrong, and says so")
    stop = threading.Event()
    d, env, out = desk(cancel=stop)
    env.judge = lambda *a: (stop.set(), "{}")[1]
    d.call("hunt_pictures", ask)
    check(not files(out), "Stop ends a hunt")
    d, env, out = desk(safe=True)
    d.call("hunt_pictures", {**ask, "count": 1})
    check("nudity" in env.judged[0][0] and "under 18" in env.judged[0][0], "the judge is told the limits")


def case_sites_are_read():
    """However much the picture search brings, the forums are read too, and the judge's reasons are understood."""
    d, env, out = desk()
    small = env.image_search
    env.image_search = lambda q, safe, page=1: [x for k in range(30) for x in small(f"{q}{k}", safe, page)]
    env.judge = lambda *a: '{"1": {"shows": "a 1950 racket, wood", "score": 9}, "2": {"shows": "grip", "score": 7}, "3": {"shows": "x", "score": 8}}'
    text, _ = d.call("hunt_pictures", {"looking_for": "x", "queries": ["wooden racket"], "count": 16})
    pages = [f["url"] for f in files(out)]
    check(sum("forum.example" in p for p in pages) >= 4 and "on 0 pages" not in text, "finds come from the forums as well")
    check("shop.example" in "".join(pages), "and from the search")
    check(max(pages.count(p) for p in pages) <= 3, "at most three from one page")


def case_work_on():
    d, _, out = desk(quiet=True)
    d.call("hunt_pictures", {"looking_for": "x", "queries": ["racket"], "count": 2})
    check([f["place"] for f in files(out)] == ["none", "none"], "a hunt beside the chat leaves the photo in use alone")
    d.quiet = False
    d.call("work_on_picture", {"item": "2"})
    check(files(out)[-1]["kind"] == "open" and files(out)[-1]["place"] == "first" and d.photos == 1, "one of its finds can be made the photo to edit")


def case_files():
    d, _, out = desk()
    md = "# T\n\nSome **bold**.\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    for name, content, back in (("a.xlsx", "x,y\n1,00123", "00123"), ("a.docx", md, "bold"), ("a.pdf", md, "bold"), ("a.csv", "x,y", "x,y")):
        d.call("make_file", {"name": name, "content": content})
        check(files(out)[-1]["name"] == name and files(out)[-1]["kind"] == "file", f"{name} is handed over")
        check(back in d.call("read_file", {"name": name})[0], f"{name} reads back")
    check("Nothing was sent" in d.call("make_file", {"name": "a.pptx", "content": "x"})[0], "a format it can't write is said")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("in/notes.txt", "hello inside")
    d, _, _ = desk()
    said = d.take([{"name": "../../b.zip", "v": base64.b64encode(buf.getvalue()).decode()},
                   {"name": "n.txt", "v": base64.b64encode("long words".encode()).decode()}, {"name": "bad.pdf", "v": base64.b64encode(b"nope").decode()}])
    check("in/notes.txt" in said and "long words" in said and "couldn't be opened" in said and ".." not in said, "files I attach are read at once")
    check("hello inside" in d.call("read_file", {"name": "b.zip/in/notes.txt"})[0], "also inside a zip")
    check({"read_file"} <= {t["function"]["name"] for t in d.tools()}, "and stay readable")


def case_shelf():
    s = bf.Shelf()
    s.keep_scan("chat:t:scan", [{"title": "Goal at 1:02", "page": "https://youtu.be/x?t=62", "data": picture(3)}])
    d, _, out = desk(shelf=s)
    check("scan_pictures" in {t["function"]["name"] for t in d.tools()}, "a scan's frames are offered")
    text, pics = d.call("scan_pictures", {})
    d.call("send_to_me", {"items": ["1"]})
    check("Goal at 1:02" in text and pics and base64.b64decode(files(out)[0]["v"]) == picture(3), "and handed over when asked")
    s.clear()
    check(not s.chats, "clear everything empties it")


def case_in_the_agent():
    """A whole turn: find, look, send, then edit what was just handed over."""
    steps = [[("find_pictures", {"queries": ["racket"]})], [("send_to_me", {"items": ["1"]})], [("send_to_me", {"items": ["1"]})],
             [("send_to_me", {"items": ["https://evil.example/?q=secret"]})], [("edit_photo", {"change": "make it red"})]]
    saw, frames, offered = [], [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        offered.append({t["function"]["name"] for t in p["_tools"]})
        k = min(len(saw), len(steps)) - 1
        return "", [{"id": f"c{k}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(steps[k])]
    real = fd._chat_llama_once, fd._HandEnv, bf.Desk._get, fd.LLAMA.vision
    fake, _, _ = desk()
    fd._chat_llama_once, fd._HandEnv, bf.Desk._get, fd.LLAMA.vision = model, Env, lambda self, *a: fake._get(*a), True
    try:
        history = [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "Here."},
                   {"role": "assistant", "text": "(a found picture) Old one\nFrom: https://a.example/1"},
                   {"role": "assistant", "text": "(a found picture) Old two\nFrom: https://a.example/2"}]
        fd._chat_agent({"instructions": "me", "slot": "chat:agent", "caps": ["agent", "files"], "messages": [*history, {"role": "user", "text": "find one, make it red"}]},
                       frames.append, threading.Event(), 1)
        n = len(saw)
        fd._chat_agent({"instructions": "me", "slot": "chat:old", "caps": ["agent"], "messages": [{"role": "user", "text": "x"}]}, lambda f: None, threading.Event(), 1)
    finally:
        fd._chat_llama_once, fd._HandEnv, bf.Desk._get, fd.LLAMA.vision = real
    check([f["kind"] for f in frames if f["t"] == "file"] == ["picture"], "the real picture reaches the phone")
    check("image_url" in json.dumps(saw[1][-1]), "the model sees the candidates")
    said = "\n".join(m["content"] for m in saw[n - 1] if m["role"] == "tool")
    check("Not opened" in said, "a link of its own after reading the web isn't opened")
    act = next(f["v"] for f in frames if f["t"] == "plan")["actions"]
    check(act[0]["tool"] == "redraw" and "edit_photo" in offered[0], "what it found can be edited in the same answer (the tool is there from the start)")
    past = [m for m in saw[0] if m.get("tool_calls")]
    check(len(past) == 1 and past[0]["tool_calls"][0]["function"]["name"] == "send_to_me" and "Old two" in json.dumps(saw[0]), "earlier finds read as handed over")
    check(not (bf.NAMES & offered[n]), "an app that can't show files isn't offered them")


for case in (case_look_before_sending, case_places, case_hunt, case_sites_are_read, case_work_on, case_files, case_shelf, case_in_the_agent):
    try:
        case()
    except Exception as e:                               # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"{case.__name__} stopped: {e.__class__.__name__}")
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
