"""Stand-ins for the web and the chat model, shared by hands_test.py and background_test.py."""
from __future__ import annotations

import io
import json
import random
import re
import threading
from pathlib import Path

from PIL import Image

import brain_files as bf
import fixer_desktop as fd


def picture(seed: int, size=(400, 300)) -> bytes:
    r = random.Random(seed)
    im = Image.frombytes("L", (9, 8), bytes(r.randrange(256) for _ in range(72))).resize(size).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Env:
    """A small web: every search gives 10 pictures and 3 threads; every thread has 5 pictures and a next page."""
    tmp, hunt_s, Plain = fd.ROOT / "hand", 20, fd.UserFacing
    guard = fd._SongNetGuard

    def __init__(self):
        self.searches, self.judged, self.pick = [], [], lambda n: 9

    def image_search(self, q, safe, page=1):
        self.searches.append((q, page))
        k = (abs(hash(q)) % 50 + page * 50) * 100
        return [{"title": f"pic {k + i}", "page": f"https://shop.example/{k + i}", "url": f"https://img.example/{k + i}.png", "thumb": "", "size": ""}
                for i in range(10)]

    def page_search(self, q, page=1):
        self.searches.append((q, page))
        return [f"https://forum.example/thread/{abs(hash(q)) % 1000}-{page}-{i}" for i in range(3)]

    def judge(self, system, text, sheet, cancel):
        self.judged.append((system, text))
        return json.dumps({str(i): self.pick(i) for i in range(1, 7)})


def desk(env=None, web=None, **kw):
    env, out = env or Env(), []
    d = bf.Desk(kw.pop("shelf", None) or bf.Shelf(), "chat:t", env, out.append, kw.pop("cancel", threading.Event()), **kw)
    d.asked = []

    def get(url, limit, seconds_=20):
        d.asked.append(url)
        if web and url in web:
            return web[url]
        if url.endswith("/robots.txt"):
            return b"User-agent: *\nDisallow: /private", "text/plain", url
        if m := re.search(r"/(\d+)\.png$", url):
            return picture(int(m.group(1))), "image/png", url
        if "forum.example" in url:
            n = abs(hash(url)) % 10 ** 7 + 10 ** 6
            return (f"<title>Rackets thread</title><img src='/logo.png'>" + "".join(f"<img src='https://img.example/{n + i}.png' alt='racket'>" for i in range(5))
                    + f"<a href='{url}/page2'>next</a><a href='/login'>racket login</a><a href='/private/racket'>racket</a>").encode(), "text/html", url
        raise bf.Trouble("the site answered with error 404")
    d._get = get
    return d, env, out
