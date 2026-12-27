"""What the chat can hand over and take in (12-23: saying a thing is handed over must come with the thing itself; a
found image is the actual image, not a recreation; results are analysed and reviewed to pick the appropriate ones,
not just the first 10).

A Desk serves one chat answer. Its tools find real pictures online, take real frames or a clip out of a video, show what the
last video scan found, read files I attach and write files in the format I ask for. Whatever is handed over goes to the phone
as the file itself (frame "file" with a "kind"), never as words about it.

Pictures are chosen by looking: a search brings up to POOL candidates as numbered sheets, and the ones picked are fetched in
full and shown to the model once more, larger, before any of them can be sent.

The Shelf keeps what an answer may refer to later ("the second one", "that PDF") in memory only: per chat, limited in size
and age, gone with "clear everything" and with the server. Downloads for a video live in one private folder and are deleted
at once. Every web address goes through the server's guard against addresses inside this network.
"""
from __future__ import annotations

import base64
import bz2
import csv
import functools
import gzip
import io
import json
import lzma
import re
import shutil
import tarfile
import threading
import time
import urllib.parse
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, wait
from html.parser import HTMLParser
from pathlib import Path

import fixer_tunnel

POOL = 36                       # candidates looked at per search
SEND_MAX = 30                   # files per call
FILE_MAX = 25 * 1024 * 1024     # one download, or one file made here
PAGE_MAX = 5_000_000            # of a web page's HTML
ANSWER_MAX = 150 * 1024 * 1024   # everything one answer sends
SHELF_MAX = 400 * 1024 * 1024
SHELF_S = 24 * 3600
CLIP_MAX_S = 180
FRAMES_MAX = 30
TEXT_KINDS = {".txt", ".md", ".csv", ".tsv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml", ".svg", ".py", ".js", ".ts",
              ".css", ".swift", ".sh", ".ps1", ".sql", ".ini", ".toml", ".log", ".srt", ".vtt", ".ics", ".vcf", ".tex", ".rtf"}
PICTURE_KINDS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif"}
VIDEO_KINDS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
SOUND_KINDS = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".caf", ".aiff", ".aif"}


class Trouble(Exception):
    """Something to tell the model in plain words."""


def _fn(name, description, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


def _s(d):
    return {"type": "string", "description": d}


def _strings(d):
    return {"type": "array", "items": {"type": "string"}, "description": d}


FIND = _fn("find_pictures", "Find real pictures that already exist online (photos, products, places, people, diagrams, memes). You "
           "get up to 36 numbered candidates to look at. Judge them by what you see, not by their titles or order.", {
               "queries": _strings("one to three different searches for the same thing, each with the details that matter"),
               "page": _s("instead of searching: a link, to get the pictures on that page")})
SEND = _fn("send_to_me", "Hand me the actual files: they appear in our chat. Takes numbers of pictures you were shown, or direct "
           "links to a picture, PDF, sound or other file. Pictures from the web come back to you once, larger, for a last look; "
           "call it again with the ones that really fit.", {
               "items": _strings("picture numbers such as '4', or links"),
               "format": {"type": "string", "enum": ["original", "jpg", "png", "webp", "gif", "pdf", "zip"],
                          "description": "only when I asked for a format; pdf and zip put everything in one file"},
               "beside_open_photo": {"type": "boolean", "description": "true when this is to be combined with the photo that is "
                                     "already open"}}, ["items"])
VIDEO = _fn("get_from_video", "Real frames or a clip from a video. With times or a clip range they are sent to me at once; with "
            "count you first see frames spread over the video and then pick with send_to_me.", {
                "url": _s("the video's link; empty = the video file I attached"),
                "times": _strings("moments such as '1:23' or '83.5'"),
                "count": {"type": "integer", "description": "how many frames spread over the video"},
                "clip_from": _s("start of the clip"), "clip_to": _s("end of the clip, 3 minutes later at most")})
MAKE = _fn("make_file", "Write a file and hand it to me, in the format I ask for: txt, md, csv, json, html, svg, code, xlsx, docx, "
           "pdf and more.", {
               "name": _s("file name with its extension"),
               "content": _s("the whole content. For docx and pdf: markdown (headings, lists, tables, **bold**). For xlsx: CSV; "
                             "start each sheet with a line '# sheet: Name' when there are several"),
               "pictures": _strings("docx and pdf: numbers of pictures you were shown, added at the end")}, ["name", "content"])
SCANNED = _fn("scan_pictures", "The frames the last video scan in this chat found, numbered, with their times. Look, pick, and hand them "
              "over with send_to_me. For the same moment without drawn boxes, use get_from_video with its link and time.")
READ = _fn("read_file", "Read a file I attached: PDF, Word, Excel, CSV, text, code, a zip's list or a picture.", {
    "name": _s("the file's name; 'archive.zip/inner.txt' for a file inside a zip"),
    "part": {"type": "integer", "description": "1 = the beginning; higher parts continue"}}, ["name"])
_NUMBERS = _strings("numbers of pictures from this chat")
HUNT = _fn("hunt_pictures", "The deep search. It reads forums, galleries and sites itself, follows their threads and pages, looks at every "
           "picture, and hands me each one that fits as it finds it, for minutes. Use it for a kind of picture, for many, for "
           "'keep them coming', for anything rare, and for 'more', 'different' or 'more like that' after pictures: it goes on "
           "where it stopped and never repeats one.", {
               "looking_for": _s("everything a picture must show to count, in full sentences, with what you learned from my reactions"),
               "avoid": _s("what must not be in it, with what I turned down"),
               "queries": _strings("four to eight searches from different angles: the words experts, collectors and forum members use, "
                                   "other names, other languages. New ones when I want something different"),
               "sites": _strings("sites or forums to search in as well, such as 'badmintoncentral.com', or links to start from"),
               "count": {"type": "integer", "description": "how many to find: 12 unless I say; 0 = keep going until I stop it"},
               "like": _NUMBERS, "unlike": _NUMBERS}, ["looking_for", "queries"])
LOOK = _fn("look_again", "See pictures large, by number: those listed on a web page you read, one or several at once, or pictures from "
           "this chat again, for example to work out what I liked or disliked about them.",
           {"items": _strings("numbers of pictures from this chat or a page's list, or a picture's own link")}, ["items"])
OPEN = _fn("work_on_picture", "Make a picture from this chat, by its number, the photo to work on. Do this before editing one that came "
           "from a hunt.", {"item": _s("its number")}, ["item"])
TOOLS = [FIND, HUNT, SEND, VIDEO, MAKE, SCANNED, READ, LOOK, OPEN]
NAMES = {t["function"]["name"] for t in TOOLS}

HOW = (
    "Things that already exist, you find and hand over; you draw only when I want something new made. For a real picture use "
    "find_pictures, look at the candidates, and check each against everything I said: the thing itself, its colour, kind, "
    "setting, number, what must not be there. Choose the ones that fit best, never simply the first ones: the single best one when I "
    "ask for a picture, three or four when I ask for pictures, and rather fewer than wrong ones. When none fits, search again in other words before "
    "you give up, and tell me what you couldn't match. Give the page each one came from. For a kind of picture, for many or for "
    "something rare use hunt_pictures, which goes far beyond a search engine.\n"
    "When I react (good, no, this one, more, fewer, different, not like that, change this) it is about what you just showed me. Work "
    "out what I mean from the pictures themselves: look_again when you need to, see what the ones I liked share and what the others "
    "have, and act on it at once. Carry that along, never show me one I've already had, and don't ask me what you can work out.\n"
    "Nothing reaches me unless send_to_me, get_from_video or make_file answered that it was delivered. Never write 'here it "
    "is' or describe an attachment without that; if it failed, say so and why.")


JUDGE = (
    "You judge pictures strictly against a description. For each numbered picture first say in a few words what it really "
    "shows (the exact kind of thing, its material, age, colour, setting; whole or only a part), then score it: 10 = everything "
    "described is plainly visible, 8 = it fits, one unimportant detail can't be seen, 5 = related, but something named is "
    "missing, wrong or can't be told, 2 = a similar thing of another kind, 0 = something else, a drawing or icon when a photo "
    "is wanted, only a small part of the thing, or anything to avoid. When in doubt, score lower. "
    "Always 0: anyone who is or could be under 18 in a nude, sexual or suggestive picture, and sexual pictures that look "
    "secretly taken, leaked or forced.")
JUDGE_SAFE = " Always 0: nudity."
JUDGE_SAMPLES = (" Pictures marked YES are ones the person liked and NO ones they turned down: prefer what the YES ones share. "
                 "Don't score those.")
JUDGE_FORM = ' Answer only with JSON: {"1": {"shows": "...", "score": 0}, "2": ...}'


class Shelf:
    def __init__(self):
        self.lock = threading.RLock()
        self.chats: dict[str, dict] = {}

    def chat(self, slot: str) -> dict:
        with self.lock:
            now = time.time()
            for k in [k for k, c in self.chats.items() if now - c["t"] > SHELF_S and k != slot]:
                del self.chats[k]
            c = self.chats.setdefault(slot, {"t": now, "items": {}, "n": 0, "files": {}, "scan": [], "sent": [], "had": set(),
                                             "looks": [], "hunt": None, "lock": threading.Lock(),
                                             "words": {}, "fresh": set()})      # of recordings: what is said in them; made just now
            c["t"] = now
            while self._size() > SHELF_MAX and len(self.chats) > 1:
                del self.chats[min((k for k in self.chats if k != slot), key=lambda k: self.chats[k]["t"])]
            if self._size() > SHELF_MAX:                 # one chat alone: the oldest pictures lose their full size first
                for it in list(c["items"].values()):
                    it["data"] = None if it.get("url") else it["data"]
                    if self._size() <= SHELF_MAX * 0.8:
                        break
            return c

    def _size(self) -> int:
        return sum(len(i.get("data") or b"") + len(i.get("thumb") or b"") for c in self.chats.values() for i in c["items"].values()) \
            + sum(len(f) for c in self.chats.values() for f in c["files"].values())

    def add(self, slot: str, **item) -> int:
        with self.lock:
            c = self.chat(slot)
            c["n"] += 1
            c["items"][c["n"]] = {"title": "", "page": "", "url": "", "data": None, "thumb": None, "name": "", "seen": False, **item}
            return c["n"]

    def keep_scan(self, slot: str, found: list[dict]) -> None:
        """What a finished scan found: [{title, page, t, data}]. The scan's slot is the chat's plus ':scan'."""
        slot = re.sub(r":scan$", "", slot or "")
        if not slot or not found:
            return
        with self.lock:
            self.chat(slot)["scan"] = [self.add(slot, title=f["title"], page=f["page"], data=f["data"], seen=True,
                                                name=f"frame-{i:03}.jpg") for i, f in enumerate(found[:400], 1)]

    def clear(self) -> None:
        with self.lock:
            self.chats.clear()

    def drop(self, gone) -> None:
        """Deleted chats: `gone(slot)` says which."""
        with self.lock:
            for k in [k for k in self.chats if gone(k)]:
                del self.chats[k]

    def prune(self) -> None:
        """What a chat left here goes after a day, whether or not anyone chats."""
        with self.lock:
            now = time.time()
            self.drop(lambda k: now - self.chats[k]["t"] > SHELF_S)


# ------------------------------------------------------------------------------------------------ small helpers
def seconds(x) -> float:
    parts = str(x).strip().lower().rstrip("s").split(":")
    try:
        out = 0.0
        for p in parts:
            out = out * 60 + float(p)
    except ValueError:
        raise Trouble(f"'{x}' isn't a time. Use 1:23 or 83.5.")
    if not 0 <= out < 1e6:
        raise Trouble(f"'{x}' isn't a time in a video.")
    return out


def clock(t: float) -> str:
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return (f"{h}:{m:02}:" if h else f"{m}:") + (f"{int(s):02}" if s == int(s) else f"{s:04.1f}")


def safe_name(name: str, fallback: str = "file") -> str:
    name = re.sub(r"[^\w .()\-]", "_", str(name or "").replace("\\", "/").split("/")[-1]).strip(" .")
    stem, dot, ext = name.rpartition(".")
    name = f"{stem[:80]}.{ext[:8]}" if dot and stem else name[:80]
    return name or fallback


def open_picture(data: bytes):
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        return im
    except Exception:                                    # noqa: BLE001
        raise Trouble("that isn't a picture that can be opened")


def look(im) -> int:
    """64 bits of what a picture looks like: nearly the same number for the same picture in another size."""
    g = _flat(im).convert("L").resize((9, 8))
    px = list(g.tobytes())
    return sum(1 << (y * 8 + x) for y in range(8) for x in range(8) if px[y * 9 + x] > px[y * 9 + x + 1])


def _flat(im):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        back = Image.new("RGB", im.size, "white")
        back.paste(im, mask=im.getchannel("A"))
        return back
    return im.convert("RGB")


def sheets(pics: list[tuple[int, bytes]], cols: int, rows: int, cell: int) -> list[str]:
    """Numbered sheets for the model to look at, as base64 JPEGs."""
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.truetype("arialbd.ttf", max(18, cell // 11))
    except OSError:
        font = ImageFont.load_default()
    out = []
    for i in range(0, len(pics), cols * rows):
        chunk = pics[i:i + cols * rows]
        used = (len(chunk) + cols - 1) // cols
        wide = cols if len(chunk) >= cols else len(chunk)
        page = Image.new("RGB", (wide * cell, used * cell), (24, 24, 24))
        d = ImageDraw.Draw(page)
        for k, (n, data) in enumerate(chunk):
            x, y = k % cols * cell, k // cols * cell
            try:
                im = _flat(open_picture(data))
                im.thumbnail((cell - 6, cell - 6))
                page.paste(im, (x + (cell - im.width) // 2, y + (cell - im.height) // 2))
            except Trouble:
                pass
            box = d.textbbox((0, 0), str(n), font=font)
            d.rectangle((x + 2, y + 2, x + box[2] + 14, y + box[3] + 10), fill=(0, 0, 0))
            d.text((x + 8, y + 4), str(n), fill=(255, 230, 0), font=font)
        buf = io.BytesIO()
        page.save(buf, "JPEG", quality=85)
        out.append(base64.b64encode(buf.getvalue()).decode())
    return out


def large(data: bytes, px: int = 1024) -> str:
    """One picture for the model to look at, as a base64 JPEG."""
    im = _flat(open_picture(data))
    im.thumbnail((px, px))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


_JUNK = re.compile(r"(avatar|logo|sprite|icon|smil(ey|ie)|emoji|spacer|pixel|badge|banner|button|captcha|gravatar|tracking|\.svg)", re.I)
_ONWARD = re.compile(r"(next|page[-=/]?\d|[?&](p|page|start|offset)=\d|/p\d+|thread|topic|gallery|album|showthread|viewtopic|/t/|photos)", re.I)


class Enough(Exception):
    """A page has given all that is taken from one."""


PARSE_S = 4.0                        # of this thread's own work on one page


def feed(parser: HTMLParser, raw: str) -> bool:
    """Gives a page to a parser, piece by piece: False = it ended before all was read (too much on it, or too much work)."""
    parser.until, i = time.thread_time() + PARSE_S, 0
    try:
        while i < len(raw):
            if time.thread_time() > parser.until:
                return False
            cut = raw.rfind("<", i + 1, i + 65536) if len(raw) > i + 65536 else len(raw)      # (no word is cut in two)
            cut = cut if cut > i else i + 65536
            parser.feed(raw[i:cut])
            i = cut
    except Enough:
        return False
    except Exception:                                    # noqa: BLE001 - what was read so far counts
        pass
    return True


class _Pictures(HTMLParser):
    """The pictures of a page: the one it shows when shared, then its <img> and <source> tags."""
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.found, self.title, self._in = base, [], "", False
        self.links: list[list] = []                      # [address, its words]
        self.had: set[str] = set()
        self.until = float("inf")

    def add(self, src, alt=""):
        src = (src or "").strip()
        if src and not src.startswith("data:") and len(src) <= 3000 and len(self.found) < 2000:
            url = urllib.parse.urljoin(self.base, src)
            if url.startswith(("http://", "https://")) and url not in self.had:
                self.had.add(url)
                self.found.append((url, (alt or "")[:300]))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if time.thread_time() > self.until:
            raise Enough
        if tag == "a" and a.get("href") and len(self.links) < 1500 and len(a["href"]) <= 3000:
            self.links.append([urllib.parse.urljoin(self.base, a["href"].strip()), a.get("title") or ""])
            if re.search(r"\.(jpe?g|png|webp)([?#]|$)", a["href"], re.I):    # a small picture that links to the large one
                self.add(a["href"])
        if tag == "title":
            self._in = True
        elif tag == "base" and a.get("href") and len(a["href"]) <= 1500:
            self.base = urllib.parse.urljoin(self.base, a["href"])
        elif tag == "meta" and (a.get("property") or a.get("name") or "").lower() in ("og:image", "twitter:image", "og:image:url"):
            self.add(a.get("content"))
        elif tag in ("img", "source"):
            best = ""
            sets = a.get("srcset") or a.get("data-srcset") or ""
            if sets:
                sized = [(float(m.group(2) or 0), m.group(1)) for m in re.finditer(r"(\S+)(?:\s+([\d.]+)[wx])?\s*(?:,\s|$)", sets)]
                best = max(sized)[1].rstrip(",") if sized else ""
            if tag == "img" or best:
                self.add(best or a.get("data-src") or a.get("data-original") or a.get("src"), a.get("alt"))

    def handle_endtag(self, tag):
        self._in = self._in and tag != "title"

    def handle_data(self, data):
        if self._in:
            self.title += data[:400] if len(self.title) < 400 else ""
        elif self.links and len(self.links[-1][1]) < 200:
            self.links[-1][1] += " " + data.strip()[:300]

    def onward(self, here: str, words: set, depth: int) -> list[tuple]:
        """The links worth reading next, on the same site: they name what is looked for, or are a thread's or gallery's next page."""
        host, out = urllib.parse.urlsplit(here).hostname, {}
        for url, text in self.links:
            url = url.split("#")[0]
            if urllib.parse.urlsplit(url).hostname != host or url == here or re.search(
                    r"(login|signin|register|signup|privacy|terms|cart|share|mailto:|/user|/member|\.(jpe?g|png|webp|gif|pdf|zip)$)", url, re.I):
                continue
            low = (text + " " + urllib.parse.unquote(url)).lower()
            score = min(4, 2 * sum(w in low for w in words)) + (2 if _ONWARD.search(url) or re.search(r"\bnext\b", low) else 0)
            if score >= 2:
                out[url] = max(out.get(url, (0,))[0], score - depth * 0.5), url, depth
        return sorted(out.values(), key=lambda x: -x[0])[:25]


# ------------------------------------------------------------------------------------------------ the desk
class Desk:
    """`env` holds the server's own helpers: guard (context manager class), check_url(url) -> url, image_search(q, safe, page=1) ->
    [{title, page, url, thumb, size}], page_search(q, page) -> [url], judge(system, text, picture, cancel) -> text, hunt_s, ydl() -> (class, options), fetch_video(url, folder, cls, opts, height, max_s, max_b),
    read_frames(path, times, fps, cancel), tmp (Path), Plain (the server's plain-words error)."""

    def __init__(self, shelf: Shelf, slot: str, env, emit, cancel, photos: int = 0, attached: bool = False, safe: bool = False,
                 quiet: bool = False):
        self.shelf, self.slot, self.env, self.emit, self.cancel, self.safe = shelf, slot, env, emit, cancel, safe
        self.photos = photos                             # how many photos are open in the chat, as the model counts them
        self.attached = attached                         # they came with this very message
        self.moved = False                               # a picture handed over in this answer is photo 1 now
        self.fresh = False                               # a picture was handed over in this answer
        self.quiet = quiet                               # a hunt beside the chat: its finds don't replace the photo in use
        self.elsewhere = None                            # starts a hunt as a job of its own; None = hunt within this answer
        self.sent = 0
        self.kept_made = None                            # records the addresses of a file made here (None: fixer_self.mark_made)
        self.on_made = None                              # told them as well: the answer under way (brain_agent.run)
        self.lock = threading.Lock()

    def tools(self, every: bool = False) -> list[dict]:
        """`every`: all of them, in one order (a chat with a record: what can't work yet says so)."""
        if every:
            return list(TOOLS)
        c = self.shelf.chat(self.slot)
        return [FIND, HUNT, SEND, VIDEO, MAKE, LOOK] + ([OPEN] if c["items"] else []) + ([SCANNED] if c["scan"] else []) + ([READ] if c["files"] else [])

    def take(self, files: list) -> str:
        """Files that came with the message go on the shelf; returns what to tell the model about them."""
        c, said = self.shelf.chat(self.slot), []
        for f in files[:10]:
            try:
                name, data = safe_name(f.get("name")), base64.b64decode(f.get("v") or "")
            except (ValueError, AttributeError):
                continue
            c["files"][name] = data
            said.append(name)
            c["words"].pop(name, None)
            c["fresh"].discard(name)
            if Path(name).suffix.lower() in SOUND_KINDS:
                if isinstance(f.get("words"), str) and f["words"].strip():
                    c["words"][name] = " ".join(f["words"].split())
                if f.get("fresh") is True:
                    c["fresh"].add(name)
        if not said:
            return ""
        out = "\n\n(Added automatically: these files came with this message: " + ", ".join(said) + ".)"
        room = 24_000
        for name in said:
            if Path(name).suffix.lower() in VIDEO_KINDS:
                out += f"\n({name} is a video: get_from_video with an empty url reads it.)"
                continue
            if Path(name).suffix.lower() in SOUND_KINDS:
                out += (f"\n({name} is a sound recording" + (" I made just now on my phone" if name in c["fresh"] else "")
                        + ". You can't listen to it." + (f' The words in it: "{c["words"][name]}"' if name in c["words"] else "") + ")")
                continue
            try:
                text, pics = self._contents(name, c["files"][name])
            except Trouble as e:
                out += f"\n({name}: {e}.)"
                continue
            if text and len(text) <= room:
                room -= len(text)
                out += f"\n\n--- {name} ---\n{text}\n--- end of {name} ---"
            else:
                out += f"\n({name}: {len(text)} characters; use read_file.)" if text else f"\n({name}: use read_file to see its pages.)"
        return out

    def note(self) -> str:
        """What this chat already holds, for the end of my message."""
        c = self.shelf.chat(self.slot)
        out = "files from earlier you can still read: " + ", ".join(list(c["files"])[-10:]) + ". " if c["files"] else ""
        sent = [n for n in c["sent"] if n in c["items"]][-40:]
        if sent:
            out += ("pictures you handed me, oldest first: " + "; ".join(
                f"{n} {c['items'][n]['title'][:50]} ({urllib.parse.urlsplit(c['items'][n]['page']).hostname or ''})" for n in sent) + ". ")
        if c["hunt"]:
            out += f"The last hunt was for: {c['hunt']['want'][:300]} It can go on from where it stopped. "
        return f"\n\n(Added automatically: {out.strip()})" if out else ""

    def call(self, name: str, args: dict) -> tuple[str, list[str]]:
        """(what the model is told, pictures it is shown)."""
        run = {"find_pictures": self._find, "send_to_me": self._send, "get_from_video": self._video, "make_file": self._make,
               "scan_pictures": self._scan, "read_file": self._read, "hunt_pictures": self._hunt,
               "look_again": self._again, "work_on_picture": self._open}[name]
        with self.lock:                                  # one after another: numbers and photo places must not race
            try:
                got = run(args)
            except Trouble as e:
                return f"That didn't work: {str(e).rstrip('.')}. Nothing was sent.", []
            return got if isinstance(got, tuple) else (got, [])

    # ---- the web
    def _get(self, url: str, limit: int, seconds_: float = 20) -> tuple[bytes, str, str]:
        """(content, type, final address) of a public link."""
        import urllib.request
        if not re.match(r"https?://", url or "", re.I):
            raise Trouble("that isn't a web link")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
        try:
            with self.env.guard():
                with opener.open(urllib.request.Request(url, headers={
                        "User-Agent": "Mozilla/5.0 (compatible; FixerDesktop/1)", "Accept": "*/*"}), timeout=10) as r:
                    data, end = bytearray(), time.monotonic() + seconds_
                    if "html" in (r.headers.get_content_type() or "").lower():
                        limit = min(limit, PAGE_MAX)
                    while more := r.read1(262144):
                        data += more
                        if len(data) > limit:
                            raise Trouble(f"it is larger than {limit // 2 ** 20} MB")
                        if time.monotonic() > end:
                            raise Trouble("it took too long to download")
                        if self.cancel.is_set():
                            raise Trouble("stopped")
                    return bytes(data), (r.headers.get_content_type() or "").lower(), r.geturl()
        except Trouble:
            raise
        except Exception as e:                           # noqa: BLE001
            code = getattr(e, "code", None)
            if said := fixer_tunnel.why(e):
                raise Trouble(said.rstrip("."))
            raise Trouble(f"the site answered with error {code}" if code else "the site didn't answer")

    def _each(self, work: list, do, limit_s: float) -> list:
        """do(x) for all at once; None for what failed or wasn't ready in time."""
        def one(x):
            try:
                return do(x)
            except Exception:                            # noqa: BLE001
                return None
        ex = ThreadPoolExecutor(12)
        futures = [ex.submit(one, x) for x in work]
        end = time.monotonic() + limit_s
        while time.monotonic() < end and not self.cancel.is_set() and wait(futures, timeout=0.2).not_done:
            pass
        ex.shutdown(wait=False, cancel_futures=True)
        return [f.result() if f.done() and not f.cancelled() else None for f in futures]

    def _small(self, f: dict, least: int) -> bytes | None:
        """A small copy to look at; None for icons, spacers and what can't be opened."""
        for u, cap in ((f["thumb"], 3_000_000), (f["url"], 10_000_000)):
            if u:
                try:
                    im = _flat(open_picture(self._get(u, cap, 8)[0]))
                    if min(im.size) < (50 if u == f["thumb"] else least) or max(im.size) > 6 * min(im.size):
                        return None
                    im.thumbnail((400, 400))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=85)
                    return buf.getvalue()
                except Trouble:
                    continue
        return None

    def _find(self, args: dict):
        page = str(args.get("page") or "").strip()
        if page:
            raw, kind, final = self._get(page, FILE_MAX)
            if kind.startswith("image/"):
                return self._again({"items": [page]})
            if "html" not in kind:
                raise Trouble("that link is a file, not a page: hand it over with send_to_me")
            p = _Pictures(final)
            feed(p, raw.decode("utf-8", "replace"))
            found = [{"title": alt or p.title.strip(), "page": final, "url": u, "thumb": "", "size": ""} for u, alt in p.found[:80]]
        else:
            queries = args.get("queries") or args.get("query") or []
            queries = [q.strip() for q in ([queries] if isinstance(queries, str) else queries) if str(q).strip()][:3]
            if not queries:
                raise Trouble("say what to look for in queries")
            lists = [x or [] for x in self._each(queries, lambda q: self.env.image_search(q, self.safe), 25)]
            found = [x[i] for i in range(max(map(len, lists), default=0)) for x in lists if i < len(x)]
        seen, pool = set(), []
        for f in found:
            key = re.sub(r"[?#].*", "", f["url"])
            if f["url"] and key not in seen and key not in self.shelf.chat(self.slot)["had"]:
                seen.add(key)
                pool.append(f)
        pool = pool[:POOL + 12]
        if not pool:
            raise Trouble("no pictures were found; try other words" if not page else "no pictures are on that page")

        thumbs = self._each(pool, lambda f: self._small(f, 90 if page else 50), 14)
        lines, pics, held = [], [], self.shelf.chat(self.slot)["items"]
        have = {it["url"]: n for n, it in reversed(held.items()) if it["url"]} if page else {}      # listed before: it keeps its number
        for f, t in zip(pool, thumbs):
            if t and len(pics) < POOL:
                n = have.get(f["url"]) or self.shelf.add(self.slot, title=f["title"][:160], page=f["page"], url=f["url"], thumb=t)
                held[n]["thumb"] = held[n]["thumb"] or t
                pics.append((n, t))
                lines.append(f"{n}. {f['title'][:110]} | {f['size']} | {f['page']}")
        if not pics:
            raise Trouble("pictures were found, but none could be opened; try other words")
        return ("The numbers are on the pictures below. Compare what you see with everything I asked for, pick the best, and hand them "
                "over with send_to_me. If none fits, search again.\n" + "\n".join(lines), sheets(pics, 4, 3, 256))

    def _items(self, wanted) -> tuple[list[int], list[str]]:
        """Numbers on the shelf for what the model named, and what went wrong with the rest."""
        c, out, bad = self.shelf.chat(self.slot), [], []
        for w in ([wanted] if isinstance(wanted, (str, int)) else wanted or [])[:SEND_MAX]:
            w = str(w).strip()
            m = re.fullmatch(r"(?:#|no\.?|picture|photo|frame)?\s*(\d+)", w, re.I)
            if m:
                if int(m.group(1)) in c["items"]:
                    out.append(int(m.group(1)))
                else:
                    bad.append(f"{w}: there is no picture with that number any more")
                continue
            old = next((n for n, i in c["items"].items() if w in (i["url"],) and w), None)
            if old:
                out.append(old)
            elif re.match(r"https?://", w, re.I):
                out.append(self.shelf.add(self.slot, url=w, title=""))
            elif w in c["files"]:
                out.append(self.shelf.add(self.slot, title=w, name=w, data=c["files"][w], seen=True))
            else:
                bad.append(f"{w[:80]}: not a number I gave or a link")
        return list(dict.fromkeys(out)), bad

    def on_page(self, rows: list, page: str) -> list[int]:
        """Numbers for the pictures a page lists: [(address, what the page says about it, size)]. One that has a number keeps it."""
        have = {it["url"]: n for n, it in reversed(self.shelf.chat(self.slot)["items"].items()) if it["url"]}
        return [have.get(url) or self.shelf.add(self.slot, url=url, title=words[:160], page=page) for url, words, _ in rows]

    def _load(self, n: int) -> str:
        """Gets the item's file itself. Returns '' or what to say about it."""
        it = self.shelf.chat(self.slot)["items"][n]
        if it["data"] is not None:
            return ""
        try:
            data, kind, final = self._get(it["url"], FILE_MAX)
            if "html" in kind and data.lstrip()[:200].lower().find(b"<") >= 0:
                raise Trouble("that link is a web page, not a file; get its pictures with find_pictures and page")
            name = safe_name(urllib.parse.unquote(urllib.parse.urlsplit(final).path), "file")
            try:
                im = open_picture(data)
                ext = {"JPEG": ".jpg", "MPO": ".jpg", "TIFF": ".tif"}.get(im.format, "." + (im.format or "jpg").lower())
                name = (safe_name(it["title"], "") or name).rsplit(".", 1)[0][:60] + ext
                it["size"] = im.size
            except Trouble:
                if it["thumb"]:
                    raise
                if "." not in name:
                    import mimetypes
                    name += mimetypes.guess_extension(kind) or ".bin"
                it["seen"] = True                        # not a picture: nothing to look at
            it.update(data=data, name=name)
            return ""
        except Trouble as e:
            if it["thumb"]:                              # better the small one, and said so, than nothing
                it.update(data=it["thumb"], name=(safe_name(it["title"], "picture"))[:60] + ".jpg", small=True)
                return f"{n}: only the small preview could be fetched ({e})"
            return f"{n}: {e}"

    def _send(self, args: dict):
        numbers, notes = self._items(args.get("items"))
        c = self.shelf.chat(self.slot)
        self.emit({"t": "status", "v": "Getting the files…" if len(numbers) > 1 else "Getting the file…"})
        notes += [x for x in self._each(numbers, self._load, 40) if x]
        ready = [n for n in numbers if c["items"][n]["data"] is not None]
        if not ready:
            raise Trouble("; ".join(notes) or "none of it could be downloaded in time")
        late = [n for n in numbers if c["items"][n]["data"] is None and not any(x.startswith(f"{n}:") for x in notes)]
        notes += [f"{n}: too slow to download" for n in late]
        new = [n for n in ready if not c["items"][n]["seen"]]
        if new:
            for n in new:
                c["items"][n]["seen"] = True
            sizes = "; ".join(f"{n}: {'x'.join(map(str, c['items'][n].get('size') or ())) or 'small preview'}" for n in new)
            return ("Not sent yet. Here they are larger, for a last look. Check each against everything I asked for and call send_to_me "
                    f"again with only the ones that really fit; replace the others or search again. Sizes: {sizes}."
                    + ("\n" + "\n".join(notes) if notes else ""), sheets([(n, c["items"][n]["data"]) for n in new], 3, 2, 448))
        return self._deliver(ready, str(args.get("format") or "original").lower(), bool(args.get("beside_open_photo")), notes)

    def _deliver(self, numbers: list[int], form: str, beside: bool, notes: list[str]) -> str:
        items = [self.shelf.chat(self.slot)["items"][n] for n in numbers]
        if form == "zip":
            buf, used = io.BytesIO(), set()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                for n, it in zip(numbers, items):
                    name = it["name"] if it["name"] not in used else f"{n}-{it['name']}"
                    used.add(name)
                    z.writestr(name, it["data"])
            self._out(f"files-{time.strftime('%Y%m%d-%H%M')}.zip", buf.getvalue(), "file")
            return f"Delivered: one zip with {len(items)} files." + "".join("\n" + x for x in notes)
        if form == "pdf":
            pages = [_flat(open_picture(it["data"])) for it in items]
            buf = io.BytesIO()
            pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=150)
            self._out(f"pictures-{time.strftime('%Y%m%d-%H%M')}.pdf", buf.getvalue(), "file")
            return f"Delivered: one PDF with {len(items)} pages." + "".join("\n" + x for x in notes)
        done = []
        for n, it in zip(numbers, items):
            name, data = it["name"], it["data"]
            try:
                picture = open_picture(data)
            except Trouble:
                picture = None
            if picture is not None and form in ("jpg", "png", "webp", "gif"):
                buf = io.BytesIO()
                (_flat(picture) if form == "jpg" else picture.convert("RGBA") if form != "gif" else picture).save(
                    buf, {"jpg": "JPEG"}.get(form, form.upper()), **({"quality": 95} if form in ("jpg", "webp") else {}))
                name, data = name.rsplit(".", 1)[0] + "." + form, buf.getvalue()
            if picture is None:
                self._out(name, data, "clip" if Path(name).suffix.lower() in (".mp4", ".mov", ".m4v") else "file", it)
                done.append(f"{n}: the file {name}")
                continue
            place = self._place(beside)
            self._had(n, it, picture)
            self._out(name, data, "picture", it, place)
            done.append(f"{n}: {name}" + (f", now photo {self.photos} in this chat" if place != "none" else ""))
        return "Delivered, they are in the chat now:\n" + "\n".join(done + notes)

    def _had(self, n: int, it: dict, picture) -> None:
        c = self.shelf.chat(self.slot)
        c["sent"].append(n)
        c["had"].add(re.sub(r"[?#].*", "", it["url"]) or f"#{n}")
        c["looks"].append(look(picture))

    def _open(self, args: dict):
        numbers, notes = self._items(args.get("item"))
        notes += [x for x in map(self._load, numbers[:1]) if x]
        it = self.shelf.chat(self.slot)["items"][numbers[0]] if numbers else None
        if not it or it["data"] is None:
            raise Trouble("; ".join(notes) or "that picture isn't held any more")
        open_picture(it["data"])
        self.photos, self.fresh, self.moved = 1, True, True
        self._out(it["name"], it["data"], "open", it, "first")
        return f"Picture {numbers[0]} is photo 1 now and can be edited."

    def _again(self, args: dict):
        numbers, notes = self._items(args.get("items"))
        c = self.shelf.chat(self.slot)
        # what only an address is known of is fetched now; one or two are shown larger, so the small copy of those won't do
        get = [n for n in numbers if c["items"][n]["data"] is None and c["items"][n]["url"] and (len(numbers) < 3 or not c["items"][n]["thumb"])]
        said = self._each(get, self._load, 40)
        have = []
        for n in numbers:
            it = c["items"][n]
            why = said[get.index(n)] if n in get else ""
            data = it["data"] or it["thumb"]
            try:
                if data is None:
                    raise Trouble((why or "too slow to download").removeprefix(f"{n}: "))
                size = open_picture(data).size
            except Trouble as e:
                notes.append(f"{n}: {e}" + ("; page_screenshot shows its link" if it["name"].endswith(".svg") else ""))
                continue
            it["seen"] = it["seen"] or it["data"] is not None
            have.append((n, data, " | ".join(x for x in (it["title"], "small copy" if it["data"] is None or it.get("small") else f"{size[0]}x{size[1]}",
                                                         it["page"]) if x)))
        if not have:
            raise Trouble("; ".join(notes) or "none of those is held any more")
        shown = [(n, data) for n, data, _ in have]
        return "\n".join([f"{n}. {words}" for n, _, words in have] + notes), (
            [large(shown[0][1])] if len(shown) == 1 else sheets(shown, 2, 1, 768) if len(shown) == 2 else sheets(shown, 3, 2, 448))

    # ---- the deep search
    def _allowed(self, hunt: dict, url: str) -> bool:
        """The site's own robots.txt, asked once per site."""
        import urllib.robotparser
        host = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
        if host not in hunt["robots"]:
            rules = urllib.robotparser.RobotFileParser()
            try:
                rules.parse(self._get(host + "/robots.txt", 500_000, 5)[0].decode("utf-8", "replace").splitlines())
            except Trouble as e:
                rules.parse([] if "404" in str(e) or "410" in str(e) or "answer" in str(e) else ["User-agent: *", "Disallow: /"])
            hunt["robots"][host] = rules
        return hunt["robots"][host].can_fetch("FixerDesktop", url)

    def _hunt(self, args: dict):
        if self.elsewhere is None:
            return self.hunt(args)
        if not str(args.get("looking_for") or "").strip() or not [q for q in args.get("queries") or [] if str(q).strip()]:
            raise Trouble("say what to look for and give some searches")
        self.elsewhere(args)
        return ("The hunt has started on my computer and runs by itself, also when I close the app: each picture appears in the chat as it is "
                "found. Nothing is found yet, so describe none. Tell me in one sentence what you are after. To change it, call "
                "hunt_pictures again (it replaces this one and repeats nothing); to stop it, cancel its job.")

    def hunt(self, args: dict, most: int = 60) -> str:
        lock = self.shelf.chat(self.slot)["lock"]        # a changed hunt waits until the one it replaces has let go
        while not lock.acquire(timeout=0.3):
            if self.cancel.is_set():
                raise Trouble("stopped")
        try:
            return self._hunting(args, most)
        finally:
            lock.release()

    def _hunting(self, args: dict, most: int) -> str:
        c = self.shelf.chat(self.slot)
        want, avoid = str(args.get("looking_for") or "").strip(), str(args.get("avoid") or "").strip()
        queries = [str(q).strip() for q in (args.get("queries") or []) if str(q).strip()][:8]
        if not want or not queries:
            raise Trouble("say what to look for and give some searches")
        count = args.get("count")
        goal = most if count == 0 else max(1, min(most, int(count or 12)))
        old = c["hunt"]
        words = {w for w in re.findall(r"\w{4,}", " ".join(queries).lower())}
        # A hunt goes on with its unread pages and unseen pictures when the searches overlap; otherwise it starts anew.
        hunt = old if old and len(words & old["words"]) >= max(1, len(words) // 3) else {
            "pages": [], "visited": set(), "pool": [], "asked": {}, "robots": {}, "words": set(), "hot": {}, "from": {}, "own": [], "per": {}}
        hunt.update(want=want, words=hunt["words"] | words)
        c["hunt"] = hunt
        for s in (args.get("sites") or [])[:8]:
            s = str(s).strip()
            if re.match(r"https?://", s, re.I):
                hunt["pages"].append((9, s, 0))
            elif re.fullmatch(r"[\w.-]+\.\w{2,}(/\S*)?", s):
                queries += [f"site:{s} {q}" for q in queries[:2] if not q.startswith("site:")]
        samples = [(tag, c["items"][n]["thumb"] or c["items"][n]["data"]) for tag, key in (("YES", "like"), ("NO", "unlike"))
                   for n in self._items(args.get(key) or [])[0][:3] if c["items"][n]["thumb"] or c["items"][n]["data"]]
        end = time.monotonic() + self.env.hunt_s
        looked = pages = judged_out = idle = 0
        found: list[int] = []
        close: list[tuple[int, dict]] = []
        full = False

        def tell(what):
            self.emit({"t": "status", "v": f"{what} {looked} pictures seen on {pages} pages, {len(found)} sent"})
        while len(found) < goal and time.monotonic() < end and not self.cancel.is_set() and not full and idle < 3:
            before = len(hunt["pool"]) + len(hunt["pages"]) + len(hunt["own"])
            if len(hunt["pool"]) < 24 and (len(hunt["pages"]) < 8 or not looked):
                tell("Searching…")
                # each search again gives the next page of its results, so a hunt never runs out at the first ones
                todo = sorted(queries, key=lambda q: hunt["asked"].get(q, 0))[:4]
                jobs = [(q, hunt["asked"].get(q, 0) + 1, how) for q in todo for how in ("pictures", "pages", "forums")]
                for q in todo:
                    hunt["asked"][q] = hunt["asked"].get(q, 0) + 1

                def ask(j):
                    q, n, how = j
                    return self.env.image_search(q, self.safe, n) if how == "pictures" else self.env.page_search(
                        q + (" forum" if how == "forums" and "forum" not in q and not q.startswith("site:") else ""), n)
                for (q, n, how), got in zip(jobs, self._each(jobs, ask, 25)):
                    if how == "pictures":
                        hunt["pool"] += (got or [])[:40]
                        hunt["pages"] += [(2, f["page"], 1) for f in (got or [])[:12] if f["page"]]
                    else:
                        hunt["pages"] += [(6 if how == "forums" else 5, u, 0) for u in got or []]
            # ---- read the most promising pages, two per site at once
            hunt["pages"] = sorted({u: (s, u, d) for s, u, d in sorted(hunt["pages"], key=lambda x: x[0]) if u not in hunt["visited"]}
                                   .values(), key=lambda x: -x[0] - min(5, hunt["hot"].get(urllib.parse.urlsplit(x[1]).hostname, 0))
                                   - (6 if hunt["from"].get(x[1]) in hunt["hot"] else 0))[:1500]
            batch, per = [], {}
            for x in hunt["pages"]:
                host = urllib.parse.urlsplit(x[1]).hostname
                if per.get(host, 0) < 2 and len(batch) < 10:
                    per[host] = per.get(host, 0) + 1
                    batch.append(x)
            if len(hunt["own"]) >= 60:
                batch = []
            hunt["visited"].update(u for _, u, _ in batch)

            def read(x):
                _, url, depth = x
                if not self._allowed(hunt, url):
                    return None
                raw, kind, final = self._get(url, 4_000_000, 10)
                if "html" not in kind:
                    return None
                p = _Pictures(final)
                feed(p, raw.decode("utf-8", "replace"))
                return p, final, depth
            if batch and len(hunt["own"]) < 60:       # whatever the picture search has: the sites are the point
                tell("Reading forums and sites…")
                for got in self._each(batch, read, 18):
                    if not got:
                        continue
                    p, final, depth = got
                    pages += 1
                    title = " ".join(p.title.split())
                    hunt["own"] += [{"title": alt or title, "page": final, "url": u, "thumb": "", "size": ""}
                                     for u, alt in p.found if not _JUNK.search(u)][:60]
                    if depth < 4:
                        more = p.onward(final, hunt["words"], depth + 1)
                        hunt["from"].update((u, final) for _, u, _ in more)
                        hunt["pages"] += more
            # ---- look at the pictures
            work = []
            while (hunt["pool"] or hunt["own"]) and len(work) < 48:
                # in turns: one a site showed, one from the picture search
                f = (hunt["own"] if hunt["own"] and (len(work) % 2 == 0 or not hunt["pool"]) else hunt["pool"]).pop(0)
                key = re.sub(r"[?#].*", "", f["url"])
                if f["url"] and key not in c["had"]:
                    c["had"].add(key)
                    work.append(f)
            idle = idle + 1 if not work and len(hunt["pool"]) + len(hunt["pages"]) + len(hunt["own"]) <= before else 0
            seen = []
            for f, got in zip(work, self._each(work, lambda f: self._small(f, 180), 14)):
                if got:
                    mark = look(open_picture(got))
                    if not any(bin(mark ^ m).count("1") <= 5 for m in c["looks"]):    # the same picture from another site
                        c["looks"].append(mark)
                        seen.append((f, got))
            c["looks"] = c["looks"][-4000:]
            for i in range(0, len(seen), 6):
                if len(found) >= goal or time.monotonic() > end or self.cancel.is_set() or full:
                    hunt["pool"] = [f for f, _ in seen[i:]] + hunt["pool"]        # not judged yet: first in line next time
                    c["had"] -= {re.sub(r"[?#].*", "", f["url"]) for f, _ in seen[i:]}
                    c["looks"] = c["looks"][:len(c["looks"]) - len(seen[i:])]
                    break
                tell("Looking closely…")
                group = seen[i:i + 6]
                marks = self._judge(group, want, avoid, samples)
                while marks is None and time.monotonic() < end and not self.cancel.wait(5):     # the brain is lent out: wait for it
                    tell("Waiting for the chat model…")
                    marks = self._judge(group, want, avoid, samples)
                if marks is None:
                    continue
                looked += len(group)
                good = []
                for k, (f, small) in enumerate(group, 1):
                    score = marks.get(k, 0)
                    if score >= 8 and hunt["per"].get(f["page"], 0) >= 3:
                        continue                         # three views of one thing are enough
                    if score >= 8:
                        hunt["per"][f["page"]] = hunt["per"].get(f["page"], 0) + 1
                        host = urllib.parse.urlsplit(f["page"]).hostname        # where one was found, more are likely: read on there
                        hunt["hot"][host] = hunt["hot"].get(host, 0) + 1
                        hunt["hot"][f["page"]] = 1       # and most of all on that thread's next pages
                        good.append(self.shelf.add(self.slot, title=f["title"][:160], page=f["page"], url=f["url"], thumb=small, seen=True))
                    elif score >= 5:
                        close.append((score, f))
                    judged_out += score < 8
                good = good[:goal - len(found)]
                self._each(good, self._load, 20)
                for n in good:
                    if c["items"][n]["data"] is None:
                        c["items"][n].update(data=c["items"][n]["thumb"], name="picture.jpg", small=True)
                    try:
                        self._deliver([n], "original", False, [])
                        found.append(n)
                    except Trouble:
                        full = True                      # this answer carries no more
                        break
        listed = "\n".join(f"{n}. {c['items'][n]['title'][:90]} | {c['items'][n]['page']}" for n in found)
        why = ("I stopped it" if self.cancel.is_set() else "this answer can't carry more pictures; I can say 'more'" if full
               else "time was up; I can say 'more' to go on" if len(found) < goal and idle < 3 else "nothing new turned up any more"
               if len(found) < goal else "as many as asked")
        if not found:
            raise Trouble(f"{looked} pictures on {pages} pages were looked at and none fits ({why})."
                          + (" Closest: " + "; ".join(f"{f['title'][:60]} {f['page']}" for _, f in sorted(close, key=lambda x: -x[0])[:4]) if close else "")
                          + " Try other searches or sites, or tell me what is missing")
        return (f"Delivered {len(found)} pictures, all in the chat now ({looked} looked at on {pages} pages, {judged_out} turned down; {why}). "
                "Say in a line or two what they are and where the best came from; don't list them all.\n" + listed)

    def _judge(self, group: list, want: str, avoid: str, samples: list) -> dict[int, int] | None:
        """0 to 10 for each picture, from the picture itself; None when nobody could look."""
        cells = [(k, s) for k, (_, s) in enumerate(group, 1)] + samples
        system = JUDGE + (JUDGE_SAFE if self.safe else "") + (JUDGE_SAMPLES if samples else "") + JUDGE_FORM
        text = f"Description: {want}" + (f"\nTo avoid: {avoid}" if avoid else "")
        raw = self.env.judge(system, text, sheets(cells, 3, max(2, (len(cells) + 2) // 3), 400)[0], self.cancel) or ""
        if not raw.strip():
            return None
        full = re.findall(r'"(\d+)"\s*:\s*\{[^{}]*?"score"\s*:\s*"?(\d+(?:\.\d+)?)', raw)
        if full:
            return {int(k): min(10, int(float(v))) for k, v in full}
        return {int(k): min(10, int(float(v))) for k, v in re.findall(r'"?(\d+)"?\s*:\s*"?(\d+(?:\.\d+)?)', raw)}

    def _place(self, beside: bool) -> str:
        """Where a picture handed over goes among the photos an edit can use. The phone does what this says."""
        if self.quiet:
            return "none"
        if not self.fresh and not (self.photos and (beside or self.attached)):
            self.photos = 0
        self.fresh = True
        if self.photos >= 10:
            return "none"
        self.photos += 1
        self.moved = self.moved or self.photos == 1
        return "first" if self.photos == 1 else "next"

    def _out(self, name: str, data: bytes, kind: str, item: dict | None = None, place: str = "none") -> None:
        if len(data) > FILE_MAX * 2 or self.sent + len(data) > ANSWER_MAX:
            raise Trouble("that is more than one answer can carry; send fewer or smaller files")
        self.sent += len(data)
        self.emit({"t": "file", "name": name, "kind": kind, "place": place, "title": (item or {}).get("title") or "",
                   "url": (item or {}).get("page") or (item or {}).get("url") or "", "v": base64.b64encode(data).decode()})

    # ---- videos
    def _video(self, args: dict):
        import cv2
        url = str(args.get("url") or "").strip()
        times = [seconds(t) for t in (args.get("times") or [])][:FRAMES_MAX]
        clip = None
        if args.get("clip_from") not in (None, "") or args.get("clip_to") not in (None, ""):
            a = seconds(args.get("clip_from") or 0)
            b = seconds(args["clip_to"]) if args.get("clip_to") else a + 15
            if b <= a:
                raise Trouble("the clip's end is before its start")
            clip = (a, min(b, a + CLIP_MAX_S))
        folder = self.env.tmp / uuid.uuid4().hex
        folder.mkdir(parents=True, exist_ok=True)
        try:
            title, sound = "", None
            if url:
                self.emit({"t": "status", "v": "Fetching the video…"})
                self.env.check_url(url)
                cls, opts = self.env.ydl(self.cancel)
                try:
                    with self.env.guard():
                        path, info = self.env.fetch_video(url, folder, cls, opts, 720 if clip else 1080, 4 * 3600, 3 * 2 ** 30)
                        title = str(info.get("title") or "")
                        if clip and (info.get("acodec") in (None, "none")):
                            stem = "sound_" + uuid.uuid4().hex
                            try:
                                with cls(dict(opts, format="ba[ext=m4a]/ba", outtmpl=str(folder / (stem + ".%(ext)s")), noplaylist=True)) as y:
                                    y.extract_info(url, download=True)
                                sound = next(iter(folder.glob(stem + ".*")), None)
                            except Exception:            # noqa: BLE001
                                sound = None             # a video without sound still has its clip
                except Exception as e:                   # noqa: BLE001
                    raise Trouble("stopped" if self.cancel.is_set() else str(e) if type(e).__name__ in ("UserFacing", "ScanError")
                                  else "the video couldn't be fetched; it may be private, live or on a site that isn't supported")
            else:
                files = self.shelf.chat(self.slot)["files"]
                name = next((f for f in reversed(files) if Path(f).suffix.lower() in VIDEO_KINDS), None)
                if not name:
                    raise Trouble("give the video's link; no video file is attached")
                title, path = name, folder / ("video" + Path(name).suffix.lower())
                path.write_bytes(files[name])
            cap = cv2.VideoCapture(str(path))
            fps, count = cap.get(cv2.CAP_PROP_FPS) or 25, cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            cap.release()
            length = count / fps if count > 0 else 0
            if clip:
                if length and clip[0] >= length:
                    raise Trouble(f"the video is only {clock(length)} long")
                self.emit({"t": "status", "v": "Cutting the clip…"})
                data = cut_clip(path, sound, *clip, self.cancel)
                self._out(safe_name(f"{title[:50]} {clock(clip[0]).replace(':', '.')}.mp4", "clip.mp4"), data, "clip",
                          {"title": f"{title}, {clock(clip[0])} to {clock(min(clip[1], length or clip[1]))}", "page": url})
                if not times:
                    return "Delivered: the clip is in the chat now."
            pick = not times
            if pick:
                n = max(1, min(FRAMES_MAX, int(args.get("count") or 12)))
                times = [length * (i + 0.5) / n for i in range(n)] if length else [0.0]
            elif length:
                late = [t for t in times if t > length]
                times = [t for t in times if t <= length]
                if not times:
                    raise Trouble(f"the video is only {clock(length)} long, so {clock(late[0])} doesn't exist")
            self.emit({"t": "status", "v": "Taking the frames…"})
            got = []
            from PIL import Image
            for t, frame in self.env.read_frames(path, times, fps, self.cancel):
                buf = io.BytesIO()
                Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).save(buf, "JPEG", quality=95, subsampling=0)
                link = url + (("&" if "?" in url else "?") + f"t={int(t)}s" if re.search(r"youtu\.?be", url) else "")
                got.append((self.shelf.add(self.slot, title=f"{title} at {clock(t)}", page=link, data=buf.getvalue(), seen=True,
                                           name=safe_name(f"{title[:50]} {clock(t).replace(':', '.')}.jpg", "frame.jpg")), buf.getvalue(), t))
            if not got:
                raise Trouble("no frame could be read from that video")
            if not pick:
                return self._deliver([n for n, _, _ in got], "original", False, [])
            return ("Not sent yet: pick the ones that fit and hand them over with send_to_me.\n"
                    + "\n".join(f"{n}. {clock(t)}" for n, _, t in got), sheets([(n, d) for n, d, _ in got], 3, 3, 340))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _scan(self, args: dict):
        c = self.shelf.chat(self.slot)
        have = [n for n in c["scan"] if n in c["items"]]
        if not have:
            raise Trouble("no scan's frames are held any more; take them from the video again with get_from_video and its times")
        shown = have[:48]
        return (f"{len(have)} frames, already checked by the scan. Hand over the ones I want with send_to_me"
                + (f" ({SEND_MAX} at a time, or format zip)." if len(have) > SEND_MAX else ".") + "\n"
                + "\n".join(f"{n}. {c['items'][n]['title'][:140]} | {c['items'][n]['page']}" for n in have[:150]),
                sheets([(n, c["items"][n]["data"]) for n in shown], 4, 3, 256))

    # ---- files
    def _keep_made(self, name: str, data: bytes, content: str) -> None:
        """The addresses in a file the model wrote are kept (fixer_self.keep_delivered); a file that can't be noted is not sent."""
        try:
            import fixer_self
            forms = fixer_self.keep_delivered(name, data, content, keep=self.kept_made)
        except Exception:                                # noqa: BLE001
            raise Trouble("the computer couldn't note what is in it")
        if self.on_made:
            self.on_made(forms)

    @staticmethod
    def _contents(name: str, data: bytes) -> tuple[str, list[str]]:
        """(the words of a file, page pictures when it has no words)."""
        ext = Path(name).suffix.lower()
        try:
            if ext == ".pdf":
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(data)
                try:
                    pages = [doc[i].get_textpage().get_text_bounded() for i in range(min(len(doc), 400))]
                    if sum(len(p.strip()) for p in pages) > 20 * len(pages):
                        return "\n\n".join(f"[page {i}]\n{p.strip()}" for i, p in enumerate(pages, 1)), []
                    shots = []
                    for i in range(min(len(doc), 6)):    # a scan: its pages as pictures
                        buf = io.BytesIO()
                        im = doc[i].render(scale=1.6).to_pil().convert("RGB")
                        im.thumbnail((1280, 1280))
                        im.save(buf, "JPEG", quality=85)
                        shots.append(base64.b64encode(buf.getvalue()).decode())
                    return "", shots
                finally:
                    doc.close()
            if ext == ".docx":
                import docx
                d = docx.Document(io.BytesIO(data))
                out = [p.text for p in d.paragraphs]
                for t in d.tables:
                    out += [""] + [" | ".join(c.text.strip() for c in r.cells) for r in t.rows]
                return "\n".join(out).strip(), []
            if ext in (".xlsx", ".xlsm"):
                import openpyxl
                wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
                out = []
                for ws in wb.worksheets:
                    buf = io.StringIO()
                    w = csv.writer(buf, lineterminator="\n")
                    for r in ws.iter_rows(values_only=True, max_row=20_000):
                        w.writerow(["" if x is None else x for x in r])
                    out.append(f"# sheet: {ws.title}\n{buf.getvalue()}")
                return "\n".join(out), []
            if ext == ".zip":
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    return "In this zip:\n" + "\n".join(f"{i.filename} ({i.file_size // 1024 + 1} KB)" for i in z.infolist()[:500]), []
            if ext in PICTURE_KINDS:
                im = _flat(open_picture(data))
                im.thumbnail((1280, 1280))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
                return "", [base64.b64encode(buf.getvalue()).decode()]
            if ext in TEXT_KINDS or b"\0" not in data[:4096]:
                return data.decode("utf-8-sig", "replace"), []
        except Trouble:
            raise
        except ImportError:
            raise Trouble(f"the computer is missing the part that reads {ext} files")
        except Exception:                                # noqa: BLE001
            raise Trouble("it couldn't be opened; it may be damaged or locked with a password")
        raise Trouble(f"{ext or 'this kind of'} files can't be read yet")

    def _read(self, args: dict):
        files, want = self.shelf.chat(self.slot)["files"], str(args.get("name") or "").strip()
        name = want if want in files else next((f for f in files if f.lower() == want.lower()), None)
        if name:
            data = files[name]
        else:
            box = next((f for f in files if f.lower().endswith(".zip") and want.lower().startswith(f.lower() + "/")), None)
            if not box:
                raise Trouble("no file with that name is held" + (": there are " + ", ".join(files) if files else "; ask me to attach it again"))
            with zipfile.ZipFile(io.BytesIO(files[box])) as z:
                inner = want[len(box) + 1:]
                try:
                    if z.getinfo(inner).file_size > FILE_MAX:
                        raise Trouble("that file is too large to open")
                    name, data = inner, z.read(inner)
                except (KeyError, RuntimeError):
                    raise Trouble("that file isn't in the zip, or it is locked")
        text, pics = self._contents(name, data)
        size, part = 14_000, max(1, int(args.get("part") or 1))
        parts = max(1, (len(text) + size - 1) // size)
        if text and part > parts:
            raise Trouble(f"it has {parts} parts")
        return f"{name}, part {part} of {parts}:\n{text[(part - 1) * size:part * size]}" if text else f"{name}: shown below.", pics

    def _make(self, args: dict):
        name, content = safe_name(args.get("name"), "file.txt"), str(args.get("content") or "")
        ext = Path(name).suffix.lower()
        numbers, notes = self._items(args.get("pictures")) if args.get("pictures") else ([], [])
        notes += [x for x in self._each(numbers, self._load, 40) if x]
        held = self.shelf.chat(self.slot)["items"]
        pics = [held[n]["data"] for n in numbers if held[n]["data"]]
        try:
            if ext == ".xlsx":
                data = make_xlsx(content)
            elif ext == ".docx":
                data = make_docx(content, pics)
            elif ext == ".pdf":
                data = make_pdf(content, pics)
            elif ext in TEXT_KINDS or (ext and ext not in PICTURE_KINDS | VIDEO_KINDS and re.fullmatch(r"\.\w{1,8}", ext)
                                       and ext not in (".xls", ".doc", ".ppt", ".pptx", ".exe", ".zip", ".mp3", ".wav", ".dll")):
                data = content.encode("utf-8-sig" if ext == ".csv" else "utf-8")
            else:
                raise Trouble(f"{ext or 'a file without an extension'} can't be written; use another format")
        except Trouble:
            raise
        except ImportError:
            raise Trouble(f"the computer is missing the part that writes {ext} files")
        except Exception as e:                           # noqa: BLE001
            raise Trouble(f"the {ext} file couldn't be built ({type(e).__name__})")
        self._keep_made(name, data, content)             # first: once it has left, nothing may stop the record (a Stop, a crash)
        self._out(name, data, "file")
        self.shelf.chat(self.slot)["files"][name] = data
        return f"Delivered: {name} ({len(data) // 1024 + 1} KB) is in the chat now." + "".join("\n" + x for x in notes)


DEEP_MAX, UNPACK_MAX = 8, 400 * 1024 * 1024               # archives inside each other; bytes unpacked of one delivered file in all
_PRESSED = ((b"\x1f\x8b\x08", gzip.open), (b"BZh", bz2.open), (b"\xfd7zXZ\0", lzma.open))
_SHUT = (b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"\x28\xb5\x2f\xfd", b"MSCF\0\0\0\0")       # 7z, rar, zstd, cab: not read here


def _unpacked(data: bytes, room: list[int]):
    """(name, bytes) of each file in an archive, told by what it is and not by a name: zip (a Word or Excel file is one), tar, gz, bz2 and
    xz. Of a file that is none: nothing. Raises when it is one that can't be read, or when more comes out than `room`, [bytes], has left."""
    def take(f) -> bytes:                                # never what the archive says about itself
        got = f.read(max(0, room[0]) + 1)
        room[0] -= len(got)
        if room[0] < 0:
            raise Trouble("more in it than is read here")
        return got
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():
                with z.open(i) as f:
                    yield i.filename, take(f)
    elif data.startswith(b"PK\3\4"):
        raise Trouble("a zip that is not whole")
    if data.startswith(_SHUT):
        raise Trouble("an archive that can't be read here")
    for magic, opened in _PRESSED:
        if data.startswith(magic) and (magic != b"BZh" or data[4:10] in (b"1AY&SY", b"\x17rE8P\x90")):     # (a text may begin with "BZh")
            with opened(io.BytesIO(data)) as f:
                yield "", take(f)
    if b"\0" in data[:512]:                              # (a tar's first block always holds one; its last file may be a zip, so both are asked)
        try:
            t = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
        except tarfile.TarError:
            return
        with t:
            for i in t:
                yield i.name + ("\n" + i.linkname if i.linkname else ""), take(t.extractfile(i)) if i.isreg() else b""


def delivered_words(name: str, data: bytes, same: dict | None = None, room: list[int] | None = None) -> tuple[list[str], bool]:
    """What a file gives when it comes back: its name, for an archive the name of each file in it, and the words of each, read in both
    ways there are. With no zero byte at its start a file is taken as the text it is, whatever its name says, as a project reads it
    (fixer_work._text); and it is read as a chat reads an attached one (Desk._contents). An archive inside an archive is read the same
    way, as he can take it out and attach it by itself: DEEP_MAX of them, and `room`, [bytes], in all (UNPACK_MAX). A file in it that
    is byte for byte the one of that name in `same` is named only. False = it is not known all that it holds: more than those limits,
    an archive that can't be read, or a file with a zero byte at its start that can have words and could not be read here."""
    words, whole = [str(name)], True
    room = [UNPACK_MAX] if room is None else room

    def read(n: str, d: bytes, fits: bool) -> None:
        nonlocal whole
        ext, plain = Path(n).suffix.lower(), b"\0" not in d[:4096]
        if plain:
            words.append(d.decode("utf-8", "replace"))
        if ext in PICTURE_KINDS or not fits:             # as a picture it has no words; a Word file that unpacks to too much is not opened
            return
        try:
            words.append(Desk._contents(n, d)[0])
        except Exception:                                # noqa: BLE001
            if not plain and ext in TEXT_KINDS | {".pdf", ".docx", ".xlsx", ".xlsm", ".zip"}:
                whole = False

    def go_in(n: str, d: bytes, deep: int) -> None:
        nonlocal whole
        fits = True
        try:
            for inner, got in _unpacked(d, room):
                if deep >= DEEP_MAX:
                    raise Trouble("too many archives inside each other")
                words.append(inner)
                if got and (deep or got != (same or {}).get(inner)):
                    go_in(inner, got, deep + 1)
        except Exception:                                # noqa: BLE001
            fits = whole = False
        read(n, d, fits)
    go_in(name, data, 0)
    return words, whole


@functools.lru_cache(1)
def blank_words() -> tuple[str, ...]:
    """What stands in every Word and Excel file made here, whatever is written in it: the names of their formats are addresses."""
    return tuple(w for n, d in (("a.docx", make_docx("", [])), ("a.xlsx", make_xlsx(""))) for w in delivered_words(n, d)[0])


# ------------------------------------------------------------------------------------------------ making things
def cut_clip(path: Path, sound: Path | None, a: float, b: float, cancel) -> bytes:
    """a..b of a video as an MP4 every iPhone plays (H.264 + AAC), with the sound from `sound` or the video itself.
    Decoded and encoded on the card when it can (video_scan's gpu_video knob); any failure there runs the processor's
    way again from the start."""
    import video_scan
    if video_scan.gpu_on():
        try:
            return _cut(path, sound, a, b, cancel, True)
        except Exception as e:                           # noqa: BLE001
            if cancel.is_set():
                raise Trouble("stopped")
            video_scan.fell_back("clip", type(e).__name__)
    return _cut(path, sound, a, b, cancel, False)


class _ShortDecode(Exception):
    """The card's decoder ended before the video did."""


def _cut(path: Path, sound: Path | None, a: float, b: float, cancel, card: bool) -> bytes:
    import av
    import video_scan
    made = path.parent / f"clip_{uuid.uuid4().hex}.mp4"       # "faststart" rewrites the file, so it must be a real one
    rate = int(min(5_000_000, 150_000_000 / max(1.0, b - a)))
    source = {}
    if card:
        from av.codec.hwaccel import HWAccel
        source = {"hwaccel": HWAccel("cuda", allow_software_fallback=True)}
    try:
        with av.open(str(path), **source) as v, av.open(str(made), "w", format="mp4", options={"movflags": "faststart"}) as out:
            vs = v.streams.video[0]
            on_card = card and vs.codec_context.is_hwaccel
            if not on_card:
                vs.thread_type = "AUTO"
                if card:
                    video_scan.fell_back("video decoding", "not offered for this file")
            fps = vs.average_rate or 25
            w, h = vs.codec_context.width // 2 * 2, vs.codec_context.height // 2 * 2
            if card:                                              # a size budget: by bit rate, not by quality
                options = {k: x for k, x in video_scan.NVENC.items() if k != "cq"}
                o = out.add_stream("h264_nvenc", rate=fps, options={**options, "maxrate": str(rate), "bufsize": str(2 * rate)})
            else:
                o = out.add_stream("libx264", rate=fps, options={"preset": "veryfast"})
            o.width, o.height, o.pix_fmt, o.bit_rate = w, h, "yuv420p", rate
            heard = av.open(str(sound)) if sound else (av.open(str(path)) if v.streams.audio else None)
            try:
                oa = out.add_stream("aac", rate=48000, layout="stereo") if heard and heard.streams.audio else None
                v.seek(int(a / vs.time_base), stream=vs, backward=True)
                n, last = 0, a
                for f in v.decode(vs):
                    if cancel.is_set():
                        raise Trouble("stopped")
                    if f.time is None or f.time < a:
                        continue
                    if f.time > b:
                        break
                    last = f.time
                    f = f.reformat(width=w, height=h, format="yuv420p")
                    f.pts = int(round((f.time - a) / vs.time_base))
                    f.time_base = vs.time_base
                    f.pict_type = 0
                    for p in o.encode(f):
                        out.mux(p)
                    n += 1
                else:                                             # the frames ran out before the clip did
                    if card and vs.duration and last < min(b, float(((vs.start_time or 0) + vs.duration) * vs.time_base)) - 1.0:
                        raise _ShortDecode()
                if not n:
                    raise Trouble("there is no picture in that part of the video")
                for p in o.encode(None):
                    out.mux(p)
                if oa:
                    ast = heard.streams.audio[0]
                    again = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
                    heard.seek(int(a / ast.time_base), stream=ast, backward=True)
                    at = 0
                    for f in heard.decode(ast):
                        if f.time is None or f.time < a:
                            continue
                        if f.time > b or cancel.is_set():
                            break
                        for r in again.resample(f):
                            r.pts, r.time_base = at, _fraction(1, 48000)
                            at += r.samples
                            for p in oa.encode(r):
                                out.mux(p)
                    for p in oa.encode(None):
                        out.mux(p)
            finally:
                if heard:
                    heard.close()
        return made.read_bytes()
    finally:
        made.unlink(missing_ok=True)                          # a cut that failed or was stopped leaves nothing


def _fraction(a, b):
    from fractions import Fraction
    return Fraction(a, b)


def make_xlsx(content: str) -> bytes:
    import openpyxl
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    parts = re.split(r"^# sheet:[ \t]*(.*)$", content, flags=re.M | re.I)
    pairs = list(zip(parts[1::2], parts[2::2])) if len(parts) > 1 else [("Sheet1", content)]
    for i, (title, body) in enumerate(pairs, 1):
        ws = wb.create_sheet((re.sub(r"[\[\]:*?/\\]", " ", title).strip() or f"Sheet{i}")[:31])
        widths: dict[int, int] = {}
        for r, row in enumerate(csv.reader(io.StringIO(body.strip("\n"))), 1):
            for k, x in enumerate(row, 1):
                x = x.strip()
                num = re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", x)
                cell = ws.cell(r, k, float(x) if num and num.group(2) else int(x) if num else x)
                if r == 1:
                    cell.font = Font(bold=True)
                widths[k] = min(60, max(widths.get(k, 8), len(x) + 2))
        for k, w in widths.items():
            ws.column_dimensions[openpyxl.utils.get_column_letter(k)].width = w
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blocks(md: str) -> list[tuple]:
    """Markdown as ("h", level, text) | ("li", ordered, text) | ("table", rows) | ("code", text) | ("p", text)."""
    out, lines, i = [], md.replace("\r\n", "\n").split("\n"), 0
    while i < len(lines):
        s = lines[i].rstrip()
        if s.strip().startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            out.append(("code", "\n".join(lines[i + 1:j])))
            i = j + 1
            continue
        if s.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            wide = max((len(r) for r in rows), default=0)
            if wide:
                out.append(("table", [r + [""] * (wide - len(r)) for r in rows]))
            continue
        if m := re.match(r"(#{1,6})\s+(.*)", s):
            out.append(("h", len(m.group(1)), m.group(2)))
        elif m := re.match(r"\s*(?:([-*+•])|(\d+)[.)])\s+(.*)", s):
            out.append(("li", bool(m.group(2)), m.group(3)))
        elif s.strip() and not re.fullmatch(r"\s*([-*_]\s*){3,}", s):
            if out and out[-1][0] == "p" and i and lines[i - 1].strip():
                out[-1] = ("p", out[-1][1] + " " + s.strip())
            else:
                out.append(("p", s.strip()))
        i += 1
    return out


_RUNS = re.compile(r"\*\*(.+?)\*\*|(?<!\w)\*(.+?)\*(?!\w)|`(.+?)`")


def make_docx(md: str, pics: list[bytes]) -> bytes:
    import docx
    from docx.shared import Inches, Pt
    d = docx.Document()

    def fill(p, text):
        at = 0
        for m in _RUNS.finditer(text):
            p.add_run(text[at:m.start()])
            r = p.add_run(m.group(1) or m.group(2) or m.group(3))
            r.bold, r.italic = bool(m.group(1)) or None, bool(m.group(2)) or None
            if m.group(3):
                r.font.name = "Consolas"
            at = m.end()
        p.add_run(text[at:])
    for b in blocks(md):
        if b[0] == "h":
            fill(d.add_heading(level=min(b[1], 4)), b[2])
        elif b[0] == "li":
            fill(d.add_paragraph(style="List Number" if b[1] else "List Bullet"), b[2])
        elif b[0] == "code":
            r = d.add_paragraph().add_run(b[1])
            r.font.name, r.font.size = "Consolas", Pt(9)
        elif b[0] == "table":
            t = d.add_table(len(b[1]), len(b[1][0]), style="Light Grid Accent 1")
            for y, row in enumerate(b[1]):
                for x, text in enumerate(row):
                    fill(t.cell(y, x).paragraphs[0], text)
        else:
            fill(d.add_paragraph(), b[1])
    for data in pics:
        im = _flat(open_picture(data))
        im.thumbnail((2000, 2000))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        d.add_picture(io.BytesIO(buf.getvalue()), width=Inches(min(6.0, 7.5 * im.width / im.height)))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_pdf(md: str, pics: list[bytes]) -> bytes:
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image as Picture, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle
    font, bold, italic = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
    fonts = Path("C:/Windows/Fonts")
    if all((fonts / f).is_file() for f in ("arial.ttf", "arialbd.ttf", "ariali.ttf")):   # has the accents and symbols
        for name, f in (("FxArial", "arial.ttf"), ("FxArial-B", "arialbd.ttf"), ("FxArial-I", "ariali.ttf")):
            pdfmetrics.registerFont(TTFont(name, str(fonts / f)))
        pdfmetrics.registerFontFamily("FxArial", normal="FxArial", bold="FxArial-B", italic="FxArial-I", boldItalic="FxArial-B")
        font, bold, italic = "FxArial", "FxArial-B", "FxArial-I"
    base = ParagraphStyle("b", fontName=font, fontSize=10.5, leading=15, spaceAfter=7)
    cell = ParagraphStyle("c", parent=base, fontSize=9, leading=12, spaceAfter=0)

    def rich(text):
        return _RUNS.sub(lambda m: f'<font name="{bold}">{m.group(1)}</font>' if m.group(1) else f'<font name="{italic}">{m.group(2)}</font>'
                         if m.group(2) else f'<font name="Courier">{m.group(3)}</font>', escape(text))
    story, number = [], 0
    for b in blocks(md):
        number = number + 1 if b[0] == "li" and b[1] else 0
        if b[0] == "h":
            size = {1: 20, 2: 15, 3: 12.5}.get(b[1], 11)
            story.append(Paragraph(rich(b[2]), ParagraphStyle(f"h{b[1]}", parent=base, fontName=bold, fontSize=size, leading=size * 1.3,
                                                              spaceBefore=10, keepWithNext=1)))
        elif b[0] == "li":
            story.append(Paragraph(rich(b[2]), ParagraphStyle("li", parent=base, leftIndent=18, bulletIndent=4, spaceAfter=3),
                                   bulletText=f"{number}." if b[1] else "•"))
        elif b[0] == "code":
            story.append(Preformatted(b[1], ParagraphStyle("k", parent=base, fontName="Courier", fontSize=8.5, leading=11),
                                      maxLineLength=95))
        elif b[0] == "table":
            t = Table([[Paragraph(rich(c), cell) for c in r] for r in b[1]], colWidths=[504 / len(b[1][0])] * len(b[1][0]), repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            story += [t, Spacer(1, 10)]
        else:
            story.append(Paragraph(rich(b[1]), base))
    for data in pics:
        im = _flat(open_picture(data))
        im.thumbnail((2000, 2000))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        k = min(504 / im.width, 640 / im.height)
        story += [Picture(io.BytesIO(buf.getvalue()), im.width * k, im.height * k), Spacer(1, 10)]
    if not story:
        raise Trouble("there is nothing to write")
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54).build(story)
    return buf.getvalue()
