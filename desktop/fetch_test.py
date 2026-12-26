"""Checks of fetching anything (fixer_fetch.py), of the yes book (fixer_yes.py) and of what joins them to the chat (fixer_hands.py).
A made-up site stands behind the opener: no network, no model, no card; everything in a throwaway folder.

    python desktop/run_tests.py fetch"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = os.environ.get("FIXER_HOME") or tempfile.mkdtemp(prefix="fixer-fetch-test-")
os.environ.update(FIXER_HOME=TMP, FIXER_COMFY="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_work as fw  # noqa: E402
import fixer_yes as fy  # noqa: E402

checks = failed = 0
ROOT = Path(TMP)
CHAT = "chat:a"
SHA = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
BIG = bytes(range(256)) * 12_000                         # 3 MB


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


class Refused(RuntimeError):
    """As the server's own opener says it."""

    def __init__(self, code):
        super().__init__(f"That link returned an error ({code}).")
        self.code = code


Refused.__name__ = "UserFacing"


class Reply:
    def __init__(self, url, data, status=200, headers=None, cut=None):
        self.url, self.data, self.status, self.headers, self.cut, self.at = url, data, status, headers or {}, cut, 0

    def read(self, n=-1):
        if self.cut is not None and self.at >= self.cut:
            raise ConnectionResetError("cut")
        end = len(self.data) if n < 0 else min(len(self.data), self.at + n)
        end = end if self.cut is None else min(end, self.cut)
        got, self.at = self.data[self.at:end], end
        return got

    def geturl(self):
        return self.url

    def close(self):
        pass


class Site:
    """link -> what is there: {"data", "etag", "cuts" (one per request), "code", "kind", "name", "ranges", "length"}."""

    def __init__(self):
        self.at, self.asked = {}, []

    def put(self, link, data=b"", **more):
        self.at[link] = {"data": data, "etag": '"one"', "cuts": [], "ranges": True, **more}

    def open(self, link, headers):
        self.asked.append((link, dict(headers)))
        x = self.at.get(link)
        if x is None:
            raise Refused(404)
        if x.get("code"):
            raise Refused(x["code"])
        data, h, status = x["data"], {"ETag": x["etag"], "Content-Type": x.get("kind", "application/octet-stream")}, 200
        whole = len(data)
        if x.get("name"):
            h["Content-Disposition"] = f'attachment; filename="{x["name"]}"'
        if x["ranges"] and headers.get("Range") and headers.get("If-Range") == x["etag"]:
            a = int(headers["Range"][6:].split("-")[0])
            data, status = data[a:], 206
            h["Content-Range"] = f"bytes {a}-{whole - 1}/{whole}"
        if x.get("length", True):
            h["Content-Length"] = str(x.get("says") or len(data))
        return Reply(link, data, status, h, x["cuts"].pop(0) if x["cuts"] else None)


class Env:
    def __init__(self, site, **knobs):
        self.site, self.knobs, self.room, self.jobs, self.jobs_on, self.did = site, {"fetch_wait": 0, **knobs}, 500 * 10 ** 9, [], False, []

    def open(self, link, headers):
        return self.site.open(link, headers)

    def tune(self, name, default):
        return self.knobs.get(name, default)

    def free(self):
        return self.room

    def start(self, card):
        if self.jobs_on:
            self.jobs.append(card["id"])
        return self.jobs_on


def fresh():
    ff.forget(None)
    for f in ("yes.json", "chats.json", "ask.json"):
        (fu.SELF / f).unlink(missing_ok=True)
    fw._asks_file().unlink(missing_ok=True)
    fs._MARKED.clear()
    fs._SAW.clear()
    fd.VOICE_ASKED.clear()


def chat(said="get me that", site=None, slot=CHAT, env=None, page="", work=None, **knobs):
    """One answer's hands. `page`: words read from a page before."""
    frames = []
    me = fs.Turn(slot, said, frames.append)
    h = fh.Hands(slot, "default", "me", said, me, frames.append, threading.Event(), env or Env(site or Site(), **knobs), work)
    h.frames, h.links = frames, ba.Links(fy.links_in(said))
    if page:
        h.links.add(page, "page")
        me.used("read_page")
        h.read_outside = True
    return h


def use(h, name, **args):
    return h.call(name, args, h.read_outside, h.links)[0]


def answers(text, slot=CHAT, env=None):
    """His next message, before any model runs, with every source there is."""
    out, real = [], fd._HandsEnv
    if env:
        fd._HandsEnv = lambda p=None, emit=None: env
    try:
        p = {"slot": slot, "mode": "default", "messages": [{"role": "user", "text": text}]}
        got = fy.owner_said(text, out.append, fd._yes_sources(p, out.append, threading.Event()), lambda t: "undone")
    finally:
        fd._HandsEnv = real
    return got, "".join(f["v"] for f in out if f["t"] == "text")


def only():
    got = ff.cards(CHAT)
    return got[-1] if got else None


# ---------------------------------------------------------------- the bytes

def case_a_link_he_typed():
    fresh()
    site = Site()
    site.put("https://site.example/files/tool.zip", BIG)
    h = chat("get https://site.example/files/tool.zip please", site)
    said, outside = h.call("fetch", {"action": "get", "link": "https://site.example/files/tool.zip"}, False, h.links)
    c = only()
    check("Fetched: item " + c["id"] in said and ff.held_file(c).read_bytes() == BIG and c["state"] == "ready", f"his link is fetched at once: {said}")
    check(not outside and fs.is_outside(CHAT) is False, "and brings no words from outside")
    check("published no checksum" in said and "matches" not in said, "no checksum is not called verified")
    check(h.question() == "", "nothing is asked")
    check(sec.is_sealed(ff._dir(c["id"]) / "card.json") and b"tool.zip" not in (ff._dir(c["id"]) / "card.json").read_bytes(), "its card is sealed")
    check(sorted(p.name for p in ff._dir(c["id"]).iterdir()) == ["card.json", "file"] and str(ff._dir(c["id"])).startswith(str(ROOT)),
          "it waits inside the install, without its name")
    check("fetched before" in use(h, "fetch", action="get", link="https://site.example/files/tool.zip") and len(ff.cards(CHAT)) == 1, "not twice")
    check("no such item" in use(chat(slot="chat:b"), "fetch", action="get", item=c["id"]), "another chat does not see it")
    check("thrown away" in use(h, "fetch", action="drop", item=c["id"]) and not ff.cards(CHAT), "drop")
    check("whole https" in use(chat("get http://site.example/x"), "fetch", action="get", link="http://site.example/x"), "https only")


def case_resume():
    fresh()
    link = "https://site.example/big.bin"
    site = Site()
    site.put(link, BIG, cuts=[None, 2 ** 20, 2 ** 20])
    h = chat(f"get {link}", site)
    use(h, "fetch", action="get", link=link)
    got = [x[1].get("Range") for x in site.asked if x[1].get("Range")]
    check(ff.held_file(only()).read_bytes() == BIG and got == ["bytes=1048576-", "bytes=2097152-"], f"goes on where it was cut: {got}")
    check(only()["got"] == SHA(BIG), "and the checksum is of the whole")

    fresh()
    other = BIG[::-1]
    site.put(link, BIG, cuts=[None, 2 ** 20])
    env = Env(site)
    seen = site.open

    def turns(url, headers):                             # the file is replaced while the line is down
        if headers.get("Range"):
            site.at[link].update(data=other, etag='"two"')
        return seen(url, headers)
    site.open = turns
    use(chat(f"get {link}", env=env), "fetch", action="get", link=link)
    check(ff.held_file(only()).read_bytes() == other, "another file under the same link: from the start, never two halves")

    fresh()
    site = Site()
    site.put(link, BIG, etag="", cuts=[None, 2 ** 20])
    use(chat(f"get {link}", site), "fetch", action="get", link=link)
    check(ff.held_file(only()).read_bytes() == BIG and not any(x[1].get("Range") for x in site.asked), "nothing to know it by: from the start")

    fresh()
    site = Site()
    site.put(link, BIG, cuts=[None] + [2 ** 20] * 9, ranges=False)
    said = use(chat(f"get {link}", site, fetch_tries=3), "fetch", action="get", link=link)
    check("cut again and again" in said and only()["state"] == "failed" and ff._part(only()).exists(), f"it gives up in the end, and says so: {said}")
    site.at[link].update(cuts=[], ranges=True)
    check("Fetched" in use(chat("go on", site), "fetch", action="get", item=only()["id"]), "get with its id goes on")

    fresh()
    site = Site()
    site.put(link, BIG, length=False, cuts=[None, 2 ** 20])
    use(chat(f"get {link}", site), "fetch", action="get", link=link)
    check(ff.held_file(only()).read_bytes() == BIG, "a site that never says the length: a cut is not taken for the end")


def tree(repo, rows):
    return json.dumps([{"type": "file", "path": n, "size": len(d), "lfs": {"oid": sha}} for n, d, sha in rows]).encode()


def case_checksums_and_lists():
    fresh()
    site, repo = Site(), "https://huggingface.co/maker/model"
    api = "https://huggingface.co/api/models/maker/model/tree/main?recursive=true"
    site.put(api, tree("", [("a.basalt", BIG, SHA(BIG)), ("sub/b.basalt", BIG, SHA(b"other"))]))
    site.put(f"{repo}/resolve/main/a.basalt", BIG)
    site.put(f"{repo}/resolve/main/sub/b.basalt", BIG)
    h = chat(f"get the model at {repo}", site)
    said, outside = h.call("fetch", {"action": "get", "link": repo}, False, h.links)
    check("2 files" in said and "a.basalt" in said and "sub/b.basalt" in said and outside, f"several files: the names, to choose from: {said}")
    check(not ff.cards(CHAT), "and nothing is fetched yet")
    said = use(h, "fetch", action="get", link=repo, item="a.basalt")
    check("checksum matches" in said and only()["site"] == "huggingface.co/maker", f"the published checksum is compared: {said}")
    said = use(h, "fetch", action="get", link=repo, item="b.basalt")
    check("checksum is not the one" in said and only()["state"] == "failed" and not ff._part(only()).exists() and not ff.held_file(only()).exists(),
          f"a wrong one is deleted: {said}")
    site.put("https://api.github.com/repos/o/tool/releases/latest", json.dumps({"assets": [
        {"name": "tool.zip", "size": 9, "digest": "sha256:" + SHA(b"123456789"), "browser_download_url": "https://github.com/o/tool/releases/download/v1/tool.zip"}]}).encode())
    site.put("https://github.com/o/tool/releases/download/v1/tool.zip", b"123456789")
    h = chat("get https://github.com/o/tool", site)
    said = use(h, "fetch", action="list", link="https://github.com/o/tool")
    check("tool.zip" in said and "tool-source.zip" in said, f"a GitHub release: {said}")
    check("matches" in use(h, "fetch", action="get", link="https://github.com/o/tool", item="tool.zip"), "with GitHub's checksum")


def case_what_a_site_refuses():
    for code, word in ((403, "refused it (403)"), (401, "wants a key"), (429, "too many requests"), (404, "nothing at that link"), (500, "error (500)")):
        fresh()
        site = Site()
        site.put("https://site.example/x.bin", b"x", code=code)
        said = use(chat("get https://site.example/x.bin", site), "fetch", action="get", link="https://site.example/x.bin")
        check(word in said and len(site.asked) == 1 and not ff.cards(CHAT), f"{code} is told as it is, once: {said}")
    fresh()
    site = Site()
    site.put("https://site.example/get", b"<html>", kind="text/html; charset=utf-8")
    check("is a page" in use(chat("get https://site.example/get", site), "fetch", action="get", link="https://site.example/get"), "a page is not a file")
    # the disk
    site.put("https://site.example/y.bin", BIG)
    env = Env(site)
    env.room = 10 ** 6
    check("not enough room" in use(chat("get https://site.example/y.bin", env=env), "fetch", action="get", link="https://site.example/y.bin"), "no room: said before")
    ff.forget(None)
    env.room, real = 500 * 10 ** 9, Reply.read

    def full(self, n=-1):
        if self.data == BIG and self.at:
            raise_ = OSError(errno.ENOSPC, "full")
            raise raise_
        return real(self, n)
    # (the write fails, not the read: the held file's own write is what is broken here)
    import builtins
    was = builtins.open

    class Full:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *e):
            self.f.close()

        def write(self, b):
            raise OSError(errno.ENOSPC, "full")
    ff.open = lambda p, mode="r", *a, **k: Full(was(p, mode, *a, **k)) if "part" in str(p) and mode in ("wb", "ab") else was(p, mode, *a, **k)
    try:
        said = use(chat("get https://site.example/y.bin", env=env), "fetch", action="get", link="https://site.example/y.bin")
    finally:
        del ff.open
    check("disk is full" in said and not ff._part(only()).exists(), f"full while it comes in: said, and deleted again: {said}")


def case_the_real_opener():
    """fixer_desktop._open_checked: every redirect and the connection itself."""
    import urllib.error
    import urllib.request
    seen, depth = [], []

    class Opener:
        def open(self, req, timeout=0):
            seen.append((req.full_url, dict(req.header_items())))
            depth.append(getattr(fd._SONG_NET, "depth", 0))
            raise urllib.error.HTTPError(req.full_url, 302, "moved", {"Location": "https://172.16.0.5/secret"}, None)
    real, urllib.request.build_opener = urllib.request.build_opener, lambda *a: Opener()
    try:
        try:
            fd._open_checked("https://93.184.216.34/x", headers={"Range": "bytes=5-"})
            check(False, "refused")
        except fd.UserFacing as e:
            check("private network" in str(e) and len(seen) == 1, f"a redirect into the house is not followed: {e}")
        check(seen[0][1].get("Range") == "bytes=5-" and depth == [1], "the range goes along, and the connection is watched")
    finally:
        urllib.request.build_opener = real
    import socket
    with fd._SongNetGuard(), socket.socket() as s:
        try:
            s.connect(("127.0.0.1", 9))
            check(False, "a connection to a private address is refused")
        except OSError as e:
            check(isinstance(e, fd._PrivatePeer), "a connection to a private address is refused, whatever the name said before")
    os.environ["HF_TOKEN"] = "k"
    try:
        check("Authorization" in fd._lora_headers("https://huggingface.co/a/b") and "Authorization" not in fd._lora_headers("https://cdn.huggingface.co/a")
              and "Authorization" not in fd._lora_headers("https://huggingface.co.evil.example/a"), "his key goes to its own site only")
    finally:
        del os.environ["HF_TOKEN"]


def case_names():
    for bad, good in (("photo\u202egpj.exe", "photogpj.exe"), ("a/../../b\\evil.lnk", "evil.lnk"), ("CON.txt", "_CON.txt"), ("x.pdf            .exe", "x.pdf.exe"),
                      ("a:b*?.zip ", "ab.zip"), ("\u200b\u0000", "file"), ("n" * 300 + ".safetensors", "n" * 68 + ".safetensors"), ("...", "file"), ("`x`.txt", "x.txt")):
        got = ff.clean_name(bad)
        check(got == good and len(got) <= 80, f"{bad!r} is {good!r}: {got!r}")
    fresh()
    site = Site()
    site.put("https://site.example/d?id=1", BIG, name="cat\u202egnp.exe")
    use(chat("get https://site.example/d?id=1", site), "fetch", action="get", link="https://site.example/d?id=1")
    check(only()["name"] == "catgnp.exe", f"the site's own name for it, made plain: {only()['name']!r}")


# ---------------------------------------------------------------- links

PAGE = """<html><head><base href="https://site.example/dl/"></head><body><nav><a href="/home">Home</a></nav><p>Words</p>
<a href="/about">About</a><a href="tool.zip">Get <b>it</b></a><a href="javascript:x()">no</a><a href="tool.zip#top">again</a>
<a href="https://other.example/page?a=1&amp;b=2">More</a></body></html>"""


def case_links_of_a_page():
    got = ba.page_links(PAGE, "https://site.example/start")
    check(got.startswith("\n\nLinks on this page:\n1. Get it: https://site.example/dl/tool.zip\n"), f"files first, whole addresses: {got}")
    check("https://other.example/page?a=1&b=2" in got and "javascript" not in got and got.count("tool.zip") == 1, "each once, only links")
    check(got.rstrip().endswith("Home: https://site.example/home"), "the page's own menu last")
    many = "".join(f'<a href="/f{i}.zip">x{i}</a>' for i in range(200))
    got = ba.page_links(many, "https://s.example/")
    check(got.count("\n") <= 63 and "60. " in got and "61. " not in got, "sixty at most")
    check(ba.page_links("<p>none</p>", "https://s.example/") == "", "none: nothing is added")
    k = ba.Links(["https://his.example/a"])
    k.add("see (https://en.example/wiki/A_(b)), [x](https://md.example/y). https://plain.example/z?q=1.", "page")
    for link, src in (("https://his.example/a", "him"), ("http://www.HIS.example/a/", "him"), ("https://en.example/wiki/A_(b)", "page"), ("https://md.example/y", "page"),
                      ("https://plain.example/z?q=1", "page"), ("https://plain.example/z", ""), ("https://plain.example/z?q=1&me=secret", ""), ("", "")):
        check(k.source(link) == src, f"{link}: {src!r}, not {k.source(link)!r}")


def talk(script, said, read=None, hands=None, earlier=(), search=None):
    """brain_agent.run with a scripted model."""
    results, frames = [], []
    steps = list(script)

    def turn(msgs, tools, last, quiet=False):
        results[:] = [m["content"] for m in msgs if m["role"] == "tool"]
        step = steps.pop(0) if steps else "done"
        return (step, []) if isinstance(step, str) else ("", [{"id": f"c{len(steps)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)])
    msgs = [{"role": "system", "content": "s"}, *earlier, {"role": "user", "content": said}]
    tools = ba.toolbox(False, False, False) + (fh.tools() if hands else [])
    ba.run(msgs, tools, turn, search or (lambda q: "1. T\nhttps://found.example/a\nx"), read or (lambda u: "page of " + u), None, frames.append, threading.Event(),
           room=60_000, hands=hands, his=fy.links_in(said))
    return "\n".join(results), frames


def case_which_links_open():
    fresh()
    read = []

    def page(url):
        read.append(url)
        return ba.page_text(PAGE) + ba.page_links(PAGE, url)
    talk([[("web_search", {"query": "x"})], [("read_page", {"url": "https://found.example/a"})], [("read_page", {"url": "https://other.example/page?a=1&b=2"})],
          [("read_page", {"url": "https://other.example/page?a=1&b=2&words=his"})], [("read_page", {"url": "https://other.example/page"})]], "look it up", page)
    check(read == ["https://found.example/a", "https://other.example/page?a=1&b=2"], f"a link on the page opens, one that was changed does not: {read}")
    read.clear()
    got, _ = talk([[("web_search", {"query": "x"})], [("read_page", {"url": "https://mine.example/only-i-wrote-this"})]], "open that one", page,
                  earlier=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "See https://mine.example/only-i-wrote-this"}])
    check(not read and "Not opened" in got, "a link that stands only in the model's own answer is unknown")
    # the links stay whole when the page is cut
    long = "word " * 20_000
    got, _ = talk([[("read_page", {"url": "https://found.example/a"})]], "read https://found.example/a", lambda u: long + ba.page_links(PAGE, u))
    check("more characters" in got and "https://site.example/dl/tool.zip" in got, "a long page is cut in its words, not in its links")


def case_a_made_up_link_asks():
    fresh()
    site = Site()
    site.put("https://guess.example/tool.zip", BIG)
    h = chat("find me the tool", site)
    got, _ = talk([[("fetch", {"action": "get", "link": "https://guess.example/tool.zip"})]], "find me the tool", hands=h)
    q = h.question()
    check("waits for my yes" in got and not site.asked, "nothing is opened before his yes")
    check("https://guess.example/tool.zip" in q and "**always**" in q and "**Get this?**" in q, f"he sees the whole link: {q}")
    check(h.question() == "", "once")
    check(answers("yes", "chat:b", h.env)[0] is False and not site.asked, "a yes in another chat does nothing")
    check(answers("what is that?", env=h.env)[0] is False and fy.open_asks(CHAT), "a question of his cancels nothing")
    got, _ = answers("Yes.", env=h.env)
    check(isinstance(got, str) and got.approved is False and "Fetched" in got and only()["state"] == "ready", f"his yes fetches it: {got}")
    check(answers("yes", env=h.env)[0] is False, "a yes is used once")
    h = chat("find me the tool", site)
    use(h, "fetch", action="get", link="https://guess.example/other.zip")
    h.question()
    got, told = answers("no", env=h.env)
    check(got is False and "Dropped" in told and len(ff.cards(CHAT)) == 1, "no throws it away")
    use(h, "fetch", action="get", link="https://guess.example/other.zip")
    h.question()
    site.put("https://guess.example/other.zip", b"1234")
    site.put("https://guess.example/third.zip", b"12345")
    answers("always", env=h.env)
    check(fy.always("site", "guess.example") and "Fetched" in use(chat("and the third", site), "fetch", action="get", link="https://guess.example/third.zip"),
          "always: this site is not asked about again")


def case_large_ones():
    fresh()
    site = Site()
    link = "https://site.example/huge.basalt"
    site.put(link, b"x", says=14_200_000_000)
    h = chat("find a good model", site, page=f"here: {link}")
    said = use(h, "fetch", action="get", link=link)
    q = h.question()
    check("waits for my yes" in said and "14.2 GB" in q and "site.example" in q and "No checksum published" in q and "500.0 GB free" in q, f"over 5 GB from a page: asked: {q}")
    env = Env(site)
    env.jobs_on = True
    h = chat(f"get {link}", env=env)
    ff.forget(None)
    said = use(h, "fetch", action="get", link=link)
    check("comes in by itself" in said and h.question() == "" and env.jobs == [only()["id"]], f"the link he typed is its own yes: {said}")
    fresh()
    h = chat(f"don't get {link} yet", env=env)
    check("waits for my yes" in use(h, "fetch", action="get", link=link), "a don't is not one")


def case_the_side_job():
    fresh()
    site, link = Site(), "https://site.example/m.bin"
    site.put(link, BIG)
    env = Env(site, fetch_inline_bytes=1000)
    env.jobs_on = True
    use(chat(f"get {link}", env=env), "fetch", action="get", link=link)
    c = only()
    site.at[link]["cuts"] = [2 ** 20]
    stop, frames = threading.Event(), []
    seen = site.open

    def dies(url, headers):                              # the server ends in the middle: the card still says it is going
        if headers.get("Range"):
            raise KeyboardInterrupt
        return seen(url, headers)
    site.open = dies
    try:
        ff.go(c["id"], env, frames.append, stop)
    except KeyboardInterrupt:
        pass
    ff.change(c["id"], state="going")
    ff.LIVE.clear()
    site.open = seen
    site.asked.clear()
    check([x["id"] for x in ff.unfinished()] == [c["id"]] and ff._part(c).stat().st_size == 2 ** 20, "after a restart it is known and its part is there")
    ff.go(c["id"], env, frames.append, stop)
    check(site.asked[0][1].get("Range") == "bytes=1048576-" and ff.held_file(c).read_bytes() == BIG, "it goes on from there")
    last = frames[-1]
    check(last["t"] == "info" and last["hunt"].startswith("**Downloaded:** `m.bin`") and last["work"]["kind"] == "report" and last["work"]["id"] == c["job"]
          and [s["state"] for s in last["work"]["steps"]] == ["done", "done"] and last["work"]["steps"][1]["proven"] is False, f"it reports in the chat: {last}")
    check(ff.unfinished()[0]["out"] and not ff.collected(c["job"]) and not ff.unfinished(), "the report waits until the phone has it")
    job = fd._fetch_job(ff.load(c["id"]))
    check(job.kind == "work" and job.id == c["job"] and fd._chat_of(job.slot) == CHAT and job.op in fd.JOBS and job.op in fd.SIDE_OPS, "to the phone it is work, in its chat")
    fresh()
    site.put(link, b"x", code=403)
    env.jobs_on = True
    c = ff.new_card(CHAT, "default", "me", url=link, link=link, name="m.bin", site="site.example", state="going", job="abc123", size=5)
    frames.clear()
    ff.go(c["id"], env, frames.append, stop)
    check("Not downloaded" in frames[-1]["hunt"] and "403" in frames[-1]["hunt"] and frames[-1]["work"]["state"] == "failed", "a failure is reported too")
    check(ff.forget({CHAT}) and not ff.cards(), "a deleted chat's files go with it")


# ---------------------------------------------------------------- the yes

def case_newest_question_wins():
    fresh()
    site = Site()
    site.put("https://guess.example/t.zip", BIG)
    fw._ask_him(kind="folder", slot=CHAT, folder="C:\\x", what="copying C:\\x into a project")
    sec.update_json(fw._asks_file(), lambda d: d["asks"][-1].update(at=time.time() - 50), indent=None)
    fu._save(fu.SELF / "ask.json", {"kind": "undo", "at": time.time() - 40, "slot": CHAT})
    fd.VOICE_ASKED[CHAT] = {"at": time.time() - 30, "links": {"https://v.example/a.pt": set()}, "ok": set()}
    h = chat("find me the tool", site)
    use(h, "fetch", action="get", link="https://guess.example/t.zip")
    h.question()
    got, _ = answers("ok", env=h.env)
    check("Fetched" in str(got) and fw.questions(CHAT) and fu.waiting() and not fd.VOICE_ASKED[CHAT]["ok"], "one yes: the hands' question, the last one shown")
    answers("yes")
    check(fd.VOICE_ASKED[CHAT]["ok"] and fw.questions(CHAT) and fu.waiting(), "then the voice")
    fd.VOICE_ASKED.clear()
    got, told = answers("no")
    check(not fu.waiting() and fw.questions(CHAT) and "last update back" in told, "then the update")
    got, _ = answers("yes")
    check(isinstance(got, fw.Note) and not fw.questions(CHAT), "then the project")
    fw._ask_him(kind="folder", slot=CHAT, folder="C:\\x", what="copying C:\\x into a project")
    fw._ask_him(kind="folder", slot=CHAT, folder="C:\\y", what="copying C:\\y into a project")
    answers("yes")
    check([a["folder"] for a in fw._asks(CHAT) if a["state"] == "open"] == ["C:\\x"], "one yes, one of a project's questions")
    check(answers("undo the last update")[0] == "undone", "undo goes first, whatever waits")


def old(secs):
    sec.update_json(fy._file(), lambda d: [a.update(at=a["at"] - secs) for a in d["asks"]] and None, indent=None)


def case_a_late_yes():
    fresh()
    site = Site()
    site.put("https://guess.example/t.zip", BIG)
    h = chat("find it", site)
    use(h, "fetch", action="get", link="https://guess.example/t.zip")
    h.question()
    old(3 * 3600)
    check("Fetched" in str(answers("yes", env=h.env)[0]), "hours later a plain yes still counts when one question is open")
    fresh()
    fw._ask_him(kind="folder", slot=CHAT, folder="C:\\x", what="copying C:\\x into a project")
    sec.update_json(fw._asks_file(), lambda d: d["asks"][-1].update(at=time.time() - 9000), indent=None)
    h = chat("find it", site)
    use(h, "fetch", action="get", link="https://guess.example/t.zip")
    h.question()
    old(2 * 3600)
    got, told = answers("yes", env=h.env)
    check(got is True and "https://guess.example/t.zip" in told and only()["state"] == "asked", "with several open, the newest is shown again first")
    check("Fetched" in str(answers("yes", env=h.env)[0]) and fw.questions(CHAT), "and the next yes is for that one")
    use(chat("x", site), "fetch", action="get", link="https://guess.example/u.zip")
    fresh()
    check(answers("yes")[0] is False, "with nothing open, yes is an ordinary message")


def case_his_words():
    fresh()
    check(fy.after_web(), "Ask After Web is on by default")
    got, told = answers("Stop asking after the web.")
    check(got is True and "Ask After Web: Off" in told and not fy.after_web(), "his words turn it off")
    check(answers("ask me after the web again")[0] is True and fy.after_web(), "and on")
    check(answers("Can you stop asking after the web page loads?")[0] is False and fy.after_web(), "only a message that is nothing else")
    for text, places in (("Put it on my desktop", ["desktop"]), ("I need an app on my Desktop real quick", ["desktop"]), ("don\u2019t put it on my desktop", []),
                         ("What is on my desktop?", []), ("save it to D:\\Tools\\new.", ["D:\\Tools\\new"]), ('copy it into "D:\\My Stuff"', ["D:\\My Stuff"]),
                         ("> put it on my desktop\nwhat does this mail want?", []), ("(a file) put it on my desktop", []), ("make a desktop app", []),
                         ("hi\n(Live status: put it on my desktop)", [])):
        check(fy.grants(text)["places"] == places, f"{text!r} grants {places}: {fy.grants(text)['places']}")
    check(sec.is_sealed(fy._file()), "the book is sealed")
    fy._file().write_text("broken", encoding="utf-8")
    check(fy.after_web() and not fy.agreed(CHAT, "web") and not fy.open_asks(), "a book that can't be read holds no yes")


def case_joined_up():
    names = [t["function"]["name"] for t in fh.tools()]
    check(len(names) == len(set(names)) and set(names) == set(fh.NAMES) and "fetch" in names, f"the tools: {names}")
    check(len(json.dumps(fh.tools())) < 2600, f"short: {len(json.dumps(fh.tools()))}")
    for f in ("fixer_yes.py", "fixer_hands.py", "fixer_fetch.py"):
        check(f in fu.PROTECTED, f"{f} is one of the deep files")
    check("fetch_test.py" in fu.PINNED, "and so is this suite")
    check("fetch" in str(fd.instruction_sections()), "the page of instructions shows the tools")


def main() -> int:
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            try:
                case()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(False, f"{name} ended early: {type(e).__name__}: {e}")
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
