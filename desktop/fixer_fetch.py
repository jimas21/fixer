"""Fetching anything from the web (12-25: one downloader for every kind of file, not one per kind).

What is fetched goes into a holding place in the install, a folder that refuses to be listed (fixer_secure.HIDDEN), <random id>/: `part`
while it comes in, `file` when it is whole, and a sealed card.json that says what it is and where it is from. Nothing in it is ever run
from there; fixer_place.py puts it where it belongs, and then only the card stays (let_go). Up to 50 MB comes inside the answer, more as a side job with the work card, which goes on after a cut
connection and after a restart from where it was.

What asks him first (fixer_yes.py; the computer writes the question): a link the model put together itself, before anything is
opened, and a download over 5 GB he did not link himself. A link he typed is its own yes, and a known tool (fixer_tools.py) from its
maker's address needs none. A site's refusal (401, 403, 429, a human check) is told as it is; nothing here tries to get around one.
A checksum is only ever said to match when the site published one.

The network is `env.open` (fixer_desktop._HandsEnv): https only, public addresses only, every redirect checked. Standard library only
(brain_agent for the shape of a tool and what counts as one link)."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path

import brain_agent
import fixer_ask
import brain_files
import fixer_secure as sec
import fixer_tunnel
import fixer_update as fu
import fixer_yes

NAMES, DOES = ("fetch",), ("get",)
INLINE, ASK_FROM, SPARE = 50 * 2 ** 20, 5 * 10 ** 9, 2 * 10 ** 9     # comes inside the answer; asks him; stays free on the disk
CHUNK, KEEP_DAYS, ROWS = 2 ** 20, 30, 200
GOING = ("going",)
MEDIA = brain_files.PICTURE_KINDS | brain_files.VIDEO_KINDS | brain_files.SOUND_KINDS
ID = re.compile(r"[0-9a-f]{12}")
LIVE: dict[str, "Live"] = {}                             # downloads that run in this process
_LOCK = threading.RLock()
ENDING = threading.Event()                               # the server is quitting: a large download it cuts off goes on at the next start


class Trouble(Exception):
    """Something he or the model can be told in plain words."""


class Stopped(Exception):
    pass


class Several(Exception):
    """A link to more than one file: the names to pick from."""

    def __init__(self, title: str, rows: list[dict]):
        super().__init__(title)
        self.title, self.rows = title, rows


# ---------------------------------------------------------------- words

def ruled(e: Exception) -> Exception:
    """Marks a refusal, where it is made, as a rule of Fixer's own: a judgement that he may want changed (fixer_self.py offers that). Without the
    mark it is an ordinary refusal: a slip in the call, how things are just now, what a site said, what guards Fixer."""
    e.own_rule = True
    return e


def clean_name(name: str) -> str:
    """A file name from a site, as Windows can keep it and as he can trust it: no control or direction characters (they can make
    an .exe read as a .jpg), 80 characters at most, the real ending always there."""
    name = unicodedata.normalize("NFC", str(name or "")).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(" " if unicodedata.category(c)[0] == "Z" else c for c in name if unicodedata.category(c)[0] != "C")
    name = re.sub(r"\s+", " ", re.sub(r'[<>:"|?*`]', "", name)).strip().rstrip(". ")
    stem, dot, end = name.rpartition(".")
    if not dot or not stem or len(end) > 15:
        stem, end = name, ""
    stem = stem.strip() or "file"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem.split(".")[0]):
        stem = "_" + stem
    return (stem[:80 - len(end) - 1].rstrip(". ") or "file") + ("." + end if end else "")


_PROGRAMS = frozenset(".exe .msi .msix .appx .bat .cmd .ps1 .vbs .jar .dll".split())        # (of these a question says when no checksum is published)


def size_words(n) -> str:
    if not n:
        return "size not known"
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3)):,} KB"


def site_of(link: str) -> str:
    try:
        u = urllib.parse.urlsplit(link)
    except ValueError:
        return "an unreadable address"
    host = re.sub(r"^www\.", "", (u.hostname or "").lower())
    if host in ("huggingface.co", "github.com"):         # whose it is matters there
        parts = [p for p in u.path.split("/") if p and p not in ("datasets", "spaces")][:1]
        host += "".join("/" + re.sub(r"[^\w.-]", "", p)[:60] for p in parts)
    return host[:120]


def link_words(link: str, most: int = 1500) -> str:
    """A link as he is shown it: all of it, so that nothing it carries is hidden."""
    link = "".join(c for c in link if c.isprintable() and unicodedata.category(c)[0] != "C").replace("`", "%60")
    return f"`{link[:most]}`" + (f" (and {len(link) - most:,} more characters)" if len(link) > most else "")


def link_line(link: str) -> str:
    """A link the model put together, in one line of a question: all of it when it fits, else both its ends and how long it is."""
    link = "".join(c for c in link if c.isprintable() and unicodedata.category(c)[0] != "C").replace("`", "%60")
    return f"`{link}`" if len(link) <= 100 else f"a link of {len(link):,} characters: `{fixer_ask.middle(link, 70)}`"


def checksum_words(card: dict) -> str:
    return "Checksum published." if card.get("sha") else "No checksum published."


# ---------------------------------------------------------------- the holding place

def _top() -> Path:
    return sec.at(fu.ROOT, "fetched")


def _dir(ident: str) -> Path:
    if not ID.fullmatch(str(ident or "")):
        raise Trouble("there is no such item")
    return _top() / ident


def held_file(card: dict, more: int = 0) -> Path:
    """The whole file; `more`: that one of the files that came with it (card["more"])."""
    more = more or card.get("nth", 0)
    return _dir(card["id"]) / (f"file-{more}" if more else "file")


def whole_size(card: dict) -> int:
    """With what comes with it."""
    return card["size"] + sum(r["size"] for r in card.get("more") or []) if card["size"] else 0


def load(ident: str) -> dict | None:
    try:
        d = sec.load_json_object(_dir(ident) / "card.json")
        return d if d.get("id") == ident else None
    except Exception:                                    # noqa: BLE001 - gone, or not readable: not there
        return None


def save(card: dict) -> None:
    with _LOCK:
        d = _dir(card["id"])
        if card.get("gone") or (not d.is_dir() and card.get("kept")):      # dropped meanwhile: it does not come back
            return
        d.mkdir(parents=True, exist_ok=True)
        sec.encrypt(d.parent)
        sec.encrypt(d)
        card["kept"] = True
        sec.write_text(d / "card.json", json.dumps(card))


def change(ident: str, **new) -> dict | None:
    """Changes a card on disk, and the one a running download holds."""
    with _LOCK:
        live = LIVE.get(ident)
        card = live.card if live else load(ident)
        if card:
            card.update(new)
            save(card)
        return card


def cards(slot=None) -> list[dict]:
    if not _top().is_dir():
        return []
    got = [c for p in _top().iterdir() if ID.fullmatch(p.name) and (c := load(p.name))]
    return sorted((c for c in got if slot is None or c["slot"] == str(slot)), key=lambda c: c["at"])


def new_card(slot, mode, phone, **more) -> dict:
    card = {"id": os.urandom(6).hex(), "slot": str(slot or "chat"), "mode": mode, "phone": phone, "at": time.time(), "state": "asked",
            "name": "file", "link": "", "url": "", "site": "", "size": 0, "sha": "", "got": "", "etag": "", "changed": "", "source": "",
            "why": "", "then": None, "grant": {}, "job": "", "n": 0, "out": [], **more}
    save(card)
    return card


def remove(ident: str) -> bool:
    """An item, for good. A running one ends first."""
    live = LIVE.get(ident)
    if live:
        live.card["gone"] = True
        live.cancel.set()
        end = time.monotonic() + 10
        while ident in LIVE and time.monotonic() < end:
            time.sleep(0.05)
    d = _dir(ident)
    shutil.rmtree(d, ignore_errors=True)
    return not d.exists()


_BYTES = re.compile(r"(?:file|part)(?:-\d+)?")


def let_go(ident: str, only: re.Pattern = _BYTES) -> None:
    """The bytes of an item go, its card stays (for undo, and to know it was fetched). Nothing needs them once it is in place: undo
    takes a file back from where it was put. What is still held by another program goes at the next start (unfinished)."""
    d = _dir(ident)
    for p in list(d.iterdir()) if d.is_dir() else []:
        if p.name != "card.json" and only.fullmatch(p.name):
            try:
                p.unlink()
            except OSError:
                pass


def forget(slots: set[str] | None) -> bool:
    """Deleted chats (lower case; None: all): what they fetched and did not put anywhere, and its cards."""
    fine = True
    if not _top().is_dir():
        return True
    for p in list(_top().iterdir()):
        c = load(p.name) if ID.fullmatch(p.name) else None
        if slots is None or c is None or c["slot"].casefold() in slots:
            fine = (remove(p.name) if ID.fullmatch(p.name) else True) and fine
    return fine


def moved(chat: str, mode: str) -> None:
    for c in cards():
        if c["slot"].casefold() == chat:
            change(c["id"], mode=mode)


# ---------------------------------------------------------------- what a link is

def _say(e: Exception, link: str) -> Trouble:
    """The site's or the line's own refusal, in plain words."""
    code, host = getattr(e, "code", None), urllib.parse.urlsplit(link).hostname or "The site"
    if said := fixer_tunnel.why(e):                      # 12-27: the VPN's own reason
        return Trouble(said.rstrip("."))
    if code in (401, 403):
        return Trouble(f"{host} refused it ({code}): it wants a key, an account, or its terms accepted on its own page")
    if code == 429:
        return Trouble(f"{host} says there were too many requests (429); it can be tried again later")
    if code == 404:
        return Trouble(f"{host} has nothing at that link (404)")
    if code:
        return Trouble(f"{host} answered with an error ({code})")
    if type(e).__name__ == "UserFacing":
        return Trouble(str(e).rstrip("."))
    return Trouble(f"{host} could not be reached ({type(e).__name__})")


def _open(env, link: str, headers: dict | None = None):
    try:
        return env.open(link, headers or {})
    except (Trouble, Stopped):
        raise
    except Exception as e:                               # noqa: BLE001
        raise _say(e, link) from None


def _json(env, link: str):
    r = _open(env, link, {"Accept": "application/json"})
    try:
        return json.loads(r.read(16 * 2 ** 20) or b"null")
    except ValueError:
        raise Trouble("the site's list of files could not be read") from None
    finally:
        r.close()


def _row(name: str, url: str, size=0, sha="") -> dict:
    sha = str(sha or "").lower().removeprefix("sha256:")
    return {"name": name, "url": url, "size": int(size or 0), "sha": sha if re.fullmatch(r"[0-9a-f]{64}", sha) else ""}


def _hugging_face(u, env) -> tuple[str, list[dict], str]:
    m = re.match(r"/((?:datasets/|spaces/)?)([\w.-]+/[\w.-]+)(?:/(tree|blob|resolve|raw)/([^/]+)(?:/(.*?))?)?/?$", u.path)
    if not m or m[2].startswith(("api/", "docs/", "blog/", "papers/")):
        return "", [], ""
    kind, repo, how, rev, path = m[1], m[2], m[3], m[4] or "main", urllib.parse.unquote(m[5] or "")
    q = urllib.parse.quote
    api = f"https://huggingface.co/api/{(kind or 'models/')}{repo}/tree/{q(urllib.parse.unquote(rev), safe='')}"
    folder = path.rpartition("/")[0] if how in ("blob", "resolve", "raw") else path
    try:
        got = _json(env, api + ("/" + q(folder) if folder else "") + ("" if how in ("blob", "resolve", "raw") else "?recursive=true"))
    except Trouble:
        if how not in ("blob", "resolve", "raw"):
            raise
        got = []                                         # the file itself may still come, only without its checksum
    rows = [_row(x["path"], f"https://huggingface.co/{kind}{repo}/resolve/{rev}/{q(x['path'])}", x.get("size"), (x.get("lfs") or {}).get("oid"))
            for x in got or [] if isinstance(x, dict) and x.get("type") == "file" and isinstance(x.get("path"), str)]
    if how in ("blob", "resolve", "raw"):
        rows = [r for r in rows if r["name"] == path] or [_row(path, f"https://huggingface.co/{kind}{repo}/resolve/{rev}/{q(path)}")]
        return repo, rows, "file"
    return repo, rows, ""


def _github(u, env) -> tuple[str, list[dict], str]:
    m = re.match(r"/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(.*?))?/?$", u.path)
    if not m or m[1] in ("features", "topics", "search", "orgs", "settings", "marketplace"):
        return "", [], ""
    repo, rest = f"{m[1]}/{m[2]}", m[3] or ""
    if b := re.match(r"(?:blob|raw)/(.+)", rest):
        return repo, [_row(b[1].rsplit("/", 1)[-1], f"https://raw.githubusercontent.com/{repo}/{b[1]}")], "file"
    one = re.match(r"releases/download/([^/]+)/(.+)", rest)
    tag = one[1] if one else t[1] if (t := re.match(r"releases/tag/([^/]+)", rest)) else ""
    if rest and not one and not tag and rest not in ("releases", "releases/latest"):
        return "", [], ""
    source = _row(f"{m[2]}-source.zip", f"https://github.com/{repo}/archive/{tag or 'HEAD'}.zip")
    try:
        got = _json(env, f"https://api.github.com/repos/{repo}/releases/" + (f"tags/{tag}" if tag else "latest"))
    except Trouble as e:
        if one:
            return repo, [_row(one[2], urllib.parse.urlunsplit(u))], "file"
        if "404" not in str(e):
            raise
        got = {}                                         # no releases: its code can still be had
    rows = [_row(x.get("name") or "", x.get("browser_download_url") or "", x.get("size"), x.get("digest")) for x in (got or {}).get("assets") or []]
    if one:
        return repo, [r for r in rows if r["name"] == urllib.parse.unquote(one[2])] or [_row(one[2], urllib.parse.urlunsplit(u))], "file"
    return repo, [*rows, source], ""


def _civitai(u, env) -> tuple[str, list[dict], str]:
    v = re.search(r"/api/download/models/(\d+)|/model-versions/(\d+)", u.path)
    version = (v[1] or v[2]) if v else (urllib.parse.parse_qs(u.query).get("modelVersionId") or [""])[0]
    model = re.search(r"/models/(\d+)", u.path)
    if not version and not model:
        return "", [], ""
    if not version:
        got = _json(env, f"https://civitai.com/api/v1/models/{model[1]}")
        version = ((got or {}).get("modelVersions") or [{}])[0].get("id")
    got = _json(env, f"https://civitai.com/api/v1/model-versions/{version}") or {}
    rows, bad = [], []
    for x in got.get("files") or []:
        if x.get("pickleScanResult") not in (None, "Success") or x.get("virusScanResult") not in (None, "Success"):
            bad.append(_row(x.get("name") or "", x.get("downloadUrl") or "", 0, (x.get("hashes") or {}).get("SHA256")))
            continue
        rows.append({**_row(x.get("name") or "", x.get("downloadUrl") or "", 0, (x.get("hashes") or {}).get("SHA256")),
                     "nsfw": bool((got.get("model") or {}).get("nsfw"))})      # (its size is only roughly known: the file's own answer says it)
    if bad and not rows:
        e = ruled(Trouble("Civitai's own safety scan has not passed that file"))
        e.refused = bad                                  # the files of that version: what was stopped (known)
        raise e
    return (got.get("model") or {}).get("name") or "Civitai", rows, "file" if v and len(rows) == 1 else ""


def file_link(link: str) -> str:
    """The address of the one file a link means, where that is known without asking the site: a link to a file itself, as look_up would fetch it.
    "" = a page or a list, where another file can stand by the time it is fetched."""
    try:
        u = urllib.parse.urlsplit(link)
        host = re.sub(r"^www\.", "", (u.hostname or "").lower())
    except ValueError:
        return ""
    if u.scheme.lower() != "https" or not host:
        return ""
    if host == "huggingface.co":
        m = re.match(r"/((?:datasets/|spaces/)?)([\w.-]+/[\w.-]+)(?:/(tree|blob|resolve|raw)/([^/]+)(?:/(.*?))?)?/?$", u.path)
        if not m or m[2].startswith(("api/", "docs/", "blog/", "papers/")):
            return link
        if m[3] not in ("blob", "resolve", "raw") or not m[5]:
            return ""
        return f"https://huggingface.co/{m[1]}{m[2]}/resolve/{m[4]}/{urllib.parse.quote(urllib.parse.unquote(m[5]))}"
    if host == "github.com":
        m = re.match(r"/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(.*?))?/?$", u.path)
        if not m or m[1] in ("features", "topics", "search", "orgs", "settings", "marketplace"):
            return link
        rest = m[3] or ""
        if b := re.match(r"(?:blob|raw)/(.+)", rest):
            return f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{b[1]}"
        return "" if not rest or re.match(r"releases(?:/latest|/tag/[^/]+)?$", rest) else link
    if host in ("civitai.com", "civitai.red"):
        return link if re.fullmatch(r"/api/download/models/\d+", u.path) else ""
    return link


def look_up(link: str, env) -> tuple[str, list[dict], bool]:
    """(what it is called, its files, is it the link of one file). Three sites tell more than the link does: names, sizes and
    checksums. Any other link is one file."""
    try:
        u = urllib.parse.urlsplit(link)
        host = re.sub(r"^www\.", "", (u.hostname or "").lower())
    except ValueError:
        raise Trouble("that is not a link") from None
    if u.scheme.lower() != "https" or not host:
        raise Trouble("only whole https links can be fetched")
    ask = {"huggingface.co": _hugging_face, "github.com": _github, "civitai.com": _civitai, "civitai.red": _civitai}.get(host)
    title, rows, one = ask(u, env) if ask else ("", [], "")
    rows = [r for r in rows if r["name"] and r["url"].startswith("https://")]
    if not rows:
        if title:
            raise Trouble(f"there are no files at {title}")
        return host, [_row(urllib.parse.unquote(u.path.rstrip("/").rsplit("/", 1)[-1]) or host, link)], True
    return title, rows, bool(one)


def pick(title: str, rows: list[dict], one: bool, want: str) -> dict:
    """The one file that is meant, or Several."""
    if want:
        low = want.casefold().strip()
        hits = [r for r in rows if r["name"].casefold() == low] or [r for r in rows if r["name"].casefold().rsplit("/", 1)[-1] == low]
        if len(hits) == 1:
            return hits[0]
        raise Several(title, hits or rows)
    if one or len(rows) == 1:
        return rows[0]
    raise Several(title, rows)


def listing(title: str, rows: list[dict], want: str = "") -> str:
    """Files to choose from. Names as the site gives them, cleaned part by part, so the model can name one again."""
    if want and (some := [r for r in rows if want.casefold() in r["name"].casefold()]):
        rows = some
    out = [f"{title}: {len(rows)} files. To get one: fetch get with the same link and its name in item."]
    for r in rows[:ROWS]:
        name = "/".join(clean_name(x) for x in r["name"].split("/"))[-160:]
        out.append(f"{name}  {size_words(r['size'])}" + ("" if r["sha"] else "  (no checksum)"))
    if len(rows) > ROWS:
        out.append(f"({len(rows) - ROWS:,} more; list with part of a name in item)")
    return "\n".join(out)


# ---------------------------------------------------------------- the bytes

class Live:
    """One download that runs."""

    def __init__(self, card: dict, cancel):
        self.card, self.cancel, self.have, self.paused, self.since = card, cancel, 0, False, time.monotonic()


def _facts(r) -> dict:
    h = r.headers
    disp = h.get("Content-Disposition") or ""
    name = ""
    if m := re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", disp):
        name = urllib.parse.unquote(m[1])
    elif m := re.search(r'filename\s*=\s*"?([^";]+)', disp):
        name = m[1]
    size = h.get("Content-Length") or ""
    span = re.match(r"bytes (\d+)-\d+/(\d+)", h.get("Content-Range") or "")
    return {"name": name, "size": int(span[2]) if span else int(size) if size.isdigit() else 0, "from": int(span[1]) if span else 0,
            "etag": h.get("ETag") or "", "changed": h.get("Last-Modified") or "", "kind": (h.get("Content-Type") or "").split(";")[0].strip().lower(),
            "status": getattr(r, "status", 200)}


def _not_a_page(f: dict, link: str) -> None:
    if f["kind"] in ("text/html", "application/xhtml+xml") and not f["name"] and not re.search(r"\.x?html?$", urllib.parse.urlsplit(link).path, re.I):
        raise Trouble("that link is a page, not a file: read_page shows the links on it")


def probe(card: dict, env) -> None:
    """Name and size as the site says them, before anything is fetched."""
    r = _open(env, card["url"])
    try:
        f = _facts(r)
        final = r.geturl() if hasattr(r, "geturl") else card["url"]
    finally:
        r.close()
    _not_a_page(f, card["url"])
    if f["name"] and not card.get("listed"):
        card["named"] = True                             # by the site, not by the link
        card["name"] = clean_name(f["name"])
    card.update(size=f["size"] or card["size"], kind=f["kind"], final=urllib.parse.urlsplit(final).hostname or "")
    save(card)


def room_for(card: dict, env) -> None:
    have = _part(card).stat().st_size if _part(card).exists() else 0
    free = env.free()
    if card["size"] and free < whole_size(card) - have + SPARE:
        raise Trouble(f"there is not enough room: it is {size_words(whole_size(card))} and {size_words(free)} is free")


def _part(card: dict) -> Path:
    return _dir(card["id"]) / (f"part-{card['nth']}" if card.get("nth") else "part")


def download(card: dict, env, cancel, tell=lambda have, size: None) -> None:
    """Brings the whole file in, from where it was. Raises Trouble or Stopped; the part stays, unless it is of no use."""
    part, sha, quiet = _part(card), hashlib.sha256(), 0
    if part.exists():
        with open(part, "rb") as f:
            while b := f.read(8 * CHUNK):
                if cancel.is_set():
                    raise Stopped
                sha.update(b)
    while True:
        have = part.stat().st_size if part.exists() else 0
        if card["size"] and have == card["size"]:
            break
        before = have
        mark = card["etag"] if card["etag"].startswith('"') else card["changed"]
        if have and (not mark or (card["size"] and have > card["size"])):          # nothing to know it by: from the start
            have, sha = 0, hashlib.sha256()
        try:
            r = _open(env, card["url"], {"Range": f"bytes={have}-", "If-Range": mark} if have else {})
        except Trouble as e:
            if have and "(416)" in str(e):               # nothing after what is here: another file than the one begun
                part.unlink(missing_ok=True)
                sha = hashlib.sha256()
                card.update(etag="", changed="", size=0)
                continue
            if (quiet or before) and re.search(r"could not be reached|Couldn't re(?:ach|solve)|\(50\d\)|VPN did not connect", str(e)) and quiet < env.tune("fetch_tries", 30):
                quiet += 1
                _wait(cancel, min(60, 2 ** min(quiet, 6)) * env.tune("fetch_wait", 1))
                continue
            raise
        try:
            f = _facts(r)
            _not_a_page(f, card["url"])
            same = f["status"] == 206 and f["from"] == have and (not card["size"] or f["size"] == card["size"]) \
                and (not card["etag"] or not f["etag"] or f["etag"] == card["etag"])
            if have and f["status"] == 206 and not same:                           # another file than the one begun
                r.close()
                part.unlink(missing_ok=True)
                sha = hashlib.sha256()
                card.update(etag="", changed="", size=0)
                quiet += 1
                if quiet > 5:
                    raise Trouble("the file kept changing while it was fetched")
                continue
            if not same:
                have, sha = 0, hashlib.sha256()
                card.update(etag=f["etag"], changed=f["changed"], size=f["size"] or card["size"], kind=f["kind"])
                save(card)
                room_for(card, env)
            cut = False
            with open(part, "ab" if have else "wb") as out:
                while True:
                    live = LIVE.get(card["id"])
                    while live and live.paused and not cancel.is_set():
                        time.sleep(0.2)
                    if cancel.is_set():
                        raise Stopped
                    try:
                        b = r.read(CHUNK)
                    except Exception:                    # noqa: BLE001 - the line was cut: on from here
                        b, cut = b"", True
                    if not b:
                        break
                    have += len(b)
                    if card["size"] and have > card["size"]:
                        raise Trouble("the site sent more than it said the file holds")
                    if not card["size"] and env.free() < SPARE:
                        raise OSError(errno.ENOSPC, "no room")
                    out.write(b)
                    sha.update(b)
                    tell(have, card["size"])
        except OSError as e:
            if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
                part.unlink(missing_ok=True)
                raise Trouble("the disk is full, so what was fetched of it is deleted again") from None
            raise Trouble(f"it could not be written ({type(e).__name__})") from None
        finally:
            r.close()
        if not card["size"] and not cut:                 # it never said how long it is: this is all there is
            card["size"] = have
            break
        if cut or have < card["size"]:                   # cut off
            quiet = 1 if have > before else quiet + 1
            if quiet > env.tune("fetch_tries", 30):
                raise Trouble("the connection was cut again and again; fetch get with this item goes on from where it is")
            _wait(cancel, min(60, 2 ** min(quiet, 6)) * env.tune("fetch_wait", 1))
    card["got"] = sha.hexdigest()
    if not card["size"]:
        part.unlink(missing_ok=True)
        raise Trouble("the file is empty")
    if card["sha"] and card["sha"] != card["got"]:
        part.unlink(missing_ok=True)
        card.update(etag="", changed="")
        raise Trouble("the checksum is not the one its page gives, so it is deleted again")
    os.replace(part, held_file(card))


def _wait(cancel, secs: float) -> None:
    if cancel.wait(secs):
        raise Stopped


def _together(card: dict, env, cancel, on) -> None:
    """A file and those it needs. The others have no card of their own ("gone": nothing is kept for them but what is on the disk)."""
    total, before = whole_size(card), 0
    for i, one in enumerate([card, *({**card, **r, "nth": i + 1, "etag": "", "changed": "", "got": "", "gone": True} for i, r in enumerate(card["more"]))]):
        if not held_file(one).is_file():
            download(one, env, cancel, lambda have, size, b=before: on(b + have, total))
        elif not i:
            card["got"] = card["got"] or card["sha"]
        before += one["size"]


def bring(card: dict, env, cancel, tell=lambda have, size: None) -> None:
    """download, with what became of it on the card."""
    with _LOCK:
        if card["id"] in LIVE:
            raise Trouble("it is being fetched already")
        LIVE[card["id"]] = live = Live(card, cancel)
    card.update(state="going", why="")
    save(card)

    def on(have, size):
        live.have = have
        tell(have, size)
    try:
        if card.get("more"):
            _together(card, env, cancel, on)
        else:
            download(card, env, cancel, on)
        card["state"] = "ready"
    except Stopped:
        card["state"] = "going" if ENDING.is_set() and card.get("job") else "stopped"      # (his own Stop lets the part go)
        raise
    except Trouble as e:
        card.update(state="failed", why=str(e))
        raise
    finally:
        with _LOCK:
            save(card)
            LIVE.pop(card["id"], None)


# ---------------------------------------------------------------- the side job of a large one

def frame_card(card: dict, kind: str) -> dict:
    """What the phone's work card shows."""
    live, state = LIVE.get(card["id"]), card["state"]
    at = "paused" if live and live.paused else {"going": "running", "ready": "finished", "placed": "finished", "stopped": "stopped"}.get(state, "failed")
    if card.get("convert"):
        return _convert_card(card, kind, live)
    whole = state in ("ready", "placed")
    steps = [{"n": 1, "title": "Download", "state": "done" if whole else "now" if state == "going" else "failed", "proven": True, "note": ""},
             {"n": 2, "title": "Check", "state": "done" if whole else "open" if state == "going" else "left", "proven": bool(card["sha"]),
              "note": "" if card["sha"] else "No checksum published"}]
    if card.get("then"):
        steps.append({"n": 3, "title": "Put in Place", "state": "done" if state == "placed" else "open" if state == "going" else "left", "proven": True, "note": ""})
    return {"id": card["job"], "kind": kind, "title": card["name"], "state": at, "minutes": round((time.monotonic() - live.since) / 60) if live else 0,
            "steps": steps, "changes": [], "cut": 0}


def _convert_card(card: dict, kind: str, live) -> dict:
    """The same for weights that are being made into Basalt's own format."""
    state = "running" if card["state"] == "going" else "failed" if card["why"] else "finished" if card["state"] == "placed" else "stopped"
    done = {"running": ("now", "open", "open"), "finished": ("done",) * 3, "failed": ("failed", "left", "left"), "stopped": ("left",) * 3}[state]
    return {"id": card["job"], "kind": kind, "title": card["name"], "state": state, "minutes": round((time.time() - card["began"]) / 60) if card.get("began") else 0,
            "steps": [{"n": i + 1, "title": t, "state": s, "proven": True, "note": ""} for i, (t, s) in enumerate(zip(("Convert", "Check", "Put in Place"), done))],
            "changes": [], "cut": 0}


def _convert(card: dict, env, emit, cancel) -> str:
    """Weights that are here, through the converter and into place (fixer_place._converted): the report, "" = stopped."""
    env.emit, env.cancel = emit, cancel
    card.update(change(card["id"], state="going", convert=True, began=time.time(), why="") or {})
    emit({"t": "status", "v": "Converting"})
    emit({"t": "work", "v": frame_card(card, "now")})
    try:
        said = env.put(card, card["then"])
        return ("" if said.startswith("It was not") else "**Converted:** ") + said
    except Stopped:
        change(card["id"], state="ready", convert=False)
        return ""
    except Exception as e:                               # noqa: BLE001 - what was fetched stays
        change(card["id"], state="ready", why=_words(e))
        return f"**Not converted:** `{card['name']}`. {_words(e)[:1].upper()}{_words(e)[1:]}."


def go(ident: str, env, emit, cancel) -> None:
    """The job of a large download: fetches, checks, puts it where he said, and reports in the chat."""
    card = load(ident)
    if not card or card["state"] not in ("going",):
        return
    said = [0.0]

    def tell(have, size):
        now = time.monotonic()
        if now - said[0] > 1:
            said[0] = now
            if size:
                emit({"t": "progress", "v": round(min(0.99, have / size), 4)})
            emit({"t": "status", "v": f"{size_words(have)} of {size_words(size)}" if size else size_words(have)})
    emit({"t": "status", "v": "Starting…"})
    if not card.get("convert"):
        emit({"t": "work", "v": frame_card(card, "now")})
    try:
        if card.get("convert"):
            if not (text := _convert(card, env, emit, cancel)):
                return
            return _report(ident, card, text, emit)
        bring(card, env, cancel, tell)
        text = f"**Downloaded:** `{card['name']}`, {size_words(card['size'])}, from {card['site']}. " + \
            ("The checksum matches." if card["sha"] else "No checksum was published.")
        if card.get("then"):
            emit({"t": "status", "v": "Putting it in place"})
            try:
                if _turns(card, env):
                    if not (more := _convert(card, env, emit, cancel)):
                        return
                    text += "\n\n" + more
                else:
                    text += "\n\n" + env.put(card, card["then"])
            except Exception as e:                       # noqa: BLE001 - fetched all the same
                import fixer_self
                text += f"\n\nNot put in place: {_words(e)}." + fixer_self.rule_named(e)
    except Stopped:
        return
    except Trouble as e:
        text = f"**Not downloaded:** `{card['name']}`. {str(e)[:1].upper()}{str(e)[1:]}."
    _report(ident, card, text, emit)


def _turns(card: dict, env) -> bool:
    """Does putting it in place mean converting it first?"""
    import fixer_place                                   # it leans on this module: so not at the top
    return card["then"].get("as") == "chat_model" and fixer_place.converts(card, env)


def _report(ident: str, card: dict, text: str, emit) -> None:
    card = load(ident) or card
    if card.get("gone"):
        return
    card["n"] += 1
    f = {"t": "info", "hunt": text, "work": frame_card(card, "report")}
    card["out"] = [{**f, "n": card["n"]}]
    save(card)                                           # kept until the phone has it, also over a restart
    emit(f)


def _words(e: Exception) -> str:
    return str(e).rstrip(".") if isinstance(e, Trouble) or type(e).__name__ in ("UserFacing", "Trouble") else f"it failed ({type(e).__name__})"


def unfinished(days: float = KEEP_DAYS) -> list[dict]:
    """At the start of the server: downloads that were going on, and reports the phone does not have yet. A part that no job goes on
    with goes at once, and so does all that is left of what was put in place (an installer needed its file while it ran). What
    nobody put anywhere for `days` goes."""
    out = []
    for p in list(_top().iterdir()) if _top().is_dir() else []:
        if ID.fullmatch(p.name) and not (p / "card.json").exists():      # its card is gone: nobody can ask for it any more
            shutil.rmtree(p, ignore_errors=True)
    for c in cards():
        if c["state"] == "placed":
            let_go(c["id"], re.compile(".*", re.S))
        elif c["state"] != "going" or not c["job"]:
            let_go(c["id"], re.compile(r"part(?:-\d+)?"))
        if c["state"] == "going" or c["out"]:
            out.append(c)
    age(days=days)
    return out


# How pictures, videos and sounds begin. The file is from the web: a fixed piece of it is compared at fixed places, no pattern runs over it.
_HEAD = 4096
_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\0\0\0\x0cJXL ", b"\0\0\0\x0cjP  ", b"\x1aE\xdf\xa3", b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", b"\0\0\x01\xba",
          b"\0\0\x01\xb3", b"OggS\0", b"fLaC\0\0\0\x22", b"fLaC\x80\0\0\x22", b"ID3\x02", b"ID3\x03", b"ID3\x04", b"FLV\x01", b"caff\0\x01", b"MThd\0\0\0\x06", b"#!AMR\n", b"#!AMR-WB\n")
_RATES = ((8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160), (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320))      # MP3: the lower sampling rates, the others


def _frames(b: bytes) -> bool:
    """Two frames of MP3 or AAC, the second where the first one ends."""
    if len(b) < 8 or b[0] != 0xff:
        return False
    if b[1] & 0xf6 == 0xf0:
        n = (b[3] & 3) << 11 | b[4] << 3 | b[5] >> 5
    elif b[1] & 0xe6 == 0xe2 and b[1] & 0x18 != 8 and 0 < b[2] >> 4 < 15 and b[2] >> 2 & 3 < 3:
        full = b[1] & 0x18 == 0x18
        rate = (44100, 48000, 32000)[b[2] >> 2 & 3] >> (0 if full else 1 if b[1] & 0x10 else 2)
        n = (144000 if full else 72000) * _RATES[full][(b[2] >> 4) - 1] // rate + (b[2] >> 1 & 1)
    else:
        return False
    return n > 7 and b[n:n + 2] == b[:2]


def _svg(b: bytes) -> bool:
    """An SVG drawing: what may stand before its first tag is skipped, a few pieces at most."""
    at = 3 if b.startswith(b"\xef\xbb\xbf") else 0
    for _ in range(16):
        while b[at:at + 1].isspace():
            at += 1
        end = next((e for x, e in ((b"<?", b"?>"), (b"<!--", b"-->"), (b"<!DOCTYPE svg", b">")) if b.startswith(x, at)), None)
        if end is None:
            return b.startswith(b"<svg", at) and b[at + 4:at + 5] in (b" ", b"\t", b"\r", b"\n", b">") and b"xmlns" in b
        if (at := b.find(end, at + 2) + len(end)) < len(end):
            return False
    return False


def _media_head(b: bytes) -> bool:
    """Is this the beginning of a picture, a video or a sound? Letters that a text can begin with too are not enough by themselves."""
    b = b[:_HEAD]
    size, box = int.from_bytes(b[:4], "big"), b[4:8]
    return (b.startswith(_MAGIC) or b[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+") and b[4:8] > b"\0\0\0\0" or b[:3] == b"\xff\xd8\xff" and b[3:4] >= b"\xc0" or
            b[:6] in (b"GIF87a", b"GIF89a") and b"\0" in b[6:13] or
            b[:2] == b"BM" and b[6:10] == b"\0\0\0\0" or b[:4] == b"RIFF" and b[8:12] in (b"WEBP", b"WAVE", b"AVI ") or b[:4] == b"FORM" and b[8:12] in (b"AIFF", b"AIFC") or
            box == b"ftyp" and 8 <= size <= 4096 or box == b"wide" and size == 8 or box in (b"moov", b"mdat") and (size == 1 or 8 <= size < 2 ** 27) or
            len(b) > 376 and b[0] == b[188] == b[376] == 0x47 and b"\0" in b[:188] or _frames(b) or _svg(b))


# what a site calls a file whose kind it doesn't know (and .ts code: "video/mp2t")
_NO_KIND = ("", "application/octet-stream", "binary/octet-stream", "application/x-download", "application/force-download", "text/plain", "video/mp2t")


def is_media(card: dict) -> bool:
    """Is it a picture, a video or a sound? Its first bytes say so, else what its site called it; its name only when neither does."""
    for p in (held_file(card), _part(card)):
        try:
            with open(p, "rb") as f:
                if _media_head(f.read(_HEAD)):
                    return True
        except OSError:
            continue
    kind = card.get("kind") or ""
    return kind.startswith(("image/", "video/", "audio/")) if kind not in _NO_KIND else Path(card["name"]).suffix.lower() in MEDIA


def age(media_s: float | None = None, busy=lambda slot: False, days: float = KEEP_DAYS) -> None:
    """What nobody put anywhere goes after `days`, with a report the phone never fetched; with `media_s`, a picture, video or sound file
    that many seconds after its card last changed (such a report stays). Never one that is coming in, waits for his yes, or is of a chat
    where `busy(slot)` says something is under way."""
    def held(c: dict) -> bool:
        return any(_BYTES.fullmatch(p.name) for p in _dir(c["id"]).iterdir())

    def old(c: dict) -> str:
        if time.time() - c["at"] > days * 86400:
            return "all"
        if media_s is None or c["state"] not in ("ready", "stopped", "failed") or c["out"] and not held(c):      # (its file went already)
            return ""
        return "media" if time.time() - (_dir(c["id"]) / "card.json").stat().st_mtime > media_s and is_media(c) else ""
    waits = None
    for c in cards():
        with _LOCK:
            try:
                if not (c := load(c["id"])) or not (why := old(c)) or c["state"] in GOING or c["id"] in LIVE or busy(c["slot"]):
                    continue
                waits = {p.get("item") for a in fixer_yes.open_asks() for p in a["parts"]} if waits is None else waits
                if c["id"] in waits:
                    continue
                let_go(c["id"])
                if held(c):                              # a program has it open: the next look has another try
                    continue
                if not c["out"] or why == "all":
                    remove(c["id"])
                elif c["state"] == "ready":              # the phone does not have its report yet: that stays, the file is gone
                    change(c["id"], state="stopped")
            except OSError:                              # it went meanwhile
                continue


def collected(job: str) -> None:
    for c in cards():
        if c["job"] == job and c["out"]:
            change(c["id"], out=[])


def card_of(job: str) -> dict | None:
    live = next((x for x in list(LIVE.values()) if x.card["job"] == job), None)
    return frame_card(live.card, "now") if live else None


def steer(job: str, do: str) -> str | None:
    """Pause or resume from the phone."""
    live = next((x for x in list(LIVE.values()) if x.card["job"] == job), None)
    if not live or do not in ("pause", "resume"):
        return None
    live.paused = do == "pause"
    return "paused" if live.paused else "running"


# ---------------------------------------------------------------- the tool

def tools() -> list[dict]:
    _s = brain_agent._s
    return [brain_agent._fn("fetch", "Download any file from the web to my computer: a model, a program, an archive, a document. Work from a link: mine, or one "
                "a search or a page gave. get: one file. list: the files at a Hugging Face, GitHub or Civitai link; without a link, what this chat "
                "has fetched, and the known tools (git, node, ...): get takes their name in item, without a link. stop, drop: end one or "
                "throw it away. It waits in a holding place under an id; place puts it where it belongs. "
                "The computer asks me when a yes is needed: never ask for it yourself.", {
                    "action": {"type": "string", "enum": ["get", "list", "stop", "drop"]},
                    "link": _s("the whole https link"), "why": {"type": "string"},
                    "item": _s("a file name from a list, the id of something fetched, or a known tool")}, ["action"])]


def _mine(ctx, ident: str) -> dict:
    """An item of this chat, by its id or its name."""
    ident = str(ident or "").strip()
    here = cards(ctx.slot)
    c = next((c for c in here if c["id"] == ident), None) or next((c for c in reversed(here) if ident and c["name"].casefold() == ident.casefold()), None)
    if not c:
        raise Trouble("there is no such item in this chat; list shows them")
    return c


def one_of(slot, want: str) -> tuple[dict | None, bool]:
    """(the item of this chat that `want` means, as _mine takes it; is that all it can mean: its id, or a name that only one file has)."""
    here = cards(slot)
    if c := next((c for c in here if c["id"] == want), None):
        return c, True
    hits = [c for c in here if want and c["name"].casefold() == want.casefold()]
    return (hits[-1], len({(c["link"], c["url"], c["sha"], c["got"]) for c in hits}) == 1) if hits else (None, False)


def thing(c: dict, there: bool = True) -> dict:
    """What identifies an item to him: the link it came from, who gave that, and its own fingerprints. "lost": it can be named but not acted on (no
    link to show, a copy of a project's file, or its file is deleted already), so it is never tried."""
    got = {"id": c["id"], "name": c["name"], "link": "" if c.get("made") else c["link"] or c["url"], "url": c["url"], "source": c["source"],
           "sha": c["sha"], "got": c["got"]}
    return got if there and got["link"] else {**got, "lost": True}


def meant(args: dict, ctx, look: bool = True) -> tuple[dict, dict | None]:
    """For a call that may be made again later (fixer_self.py): its arguments with ids in the place of names, and what identifies the thing it
    means now. None (not exactly one thing) or "lost": the computer never makes the call again. `look`: the maker's list may be read, to say which
    link a known tool is."""
    import fixer_self
    link, want = (str(args.get(k) or "").strip() for k in ("link", "item"))
    if link:
        if url := file_link(link):                       # (the file itself: "url", without which it is never tried again)
            url = fixer_self.plain_link(url)
            return args, {"link": url, "want": want, "url": url}
        return args, {"link": fixer_self.plain_link(link), "want": want}
    tool = _tools().starter_name(want)
    if tool and not any(want.casefold() in (c["id"], c["name"].casefold()) for c in cards(ctx.slot)):
        return {**args, "item": tool}, _tools().starter_thing(tool, _tools().listed(tool, ctx.env)) if look and ctx.env else None
    c, sure = one_of(ctx.slot, want)
    if not (c and sure):
        return args, None
    return {**args, "item": c["id"]}, thing(c)


def _state(c: dict) -> str:
    live = LIVE.get(c["id"])
    if c["state"] == "going" and c.get("convert"):
        return "being converted"
    return {"going": f"coming in, {size_words(live.have)} so far" if live else "coming in", "ready": "here", "asked": "waits for my yes",
            "placed": "in place", "stopped": "stopped", "failed": f"failed: {c['why']}"}[c["state"]]


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    action, link, want = (str(args.get(k) or "").strip() for k in ("action", "link", "item"))
    if action == "list" and not link:
        rows = [f"{c['id']}  {c['name']}  {size_words(c['size'])}  {_state(c)}" for c in cards(ctx.slot)]
        return ("\n".join(rows) or "Nothing was fetched in this chat.") + "\n" + _tools().listing(), bool(rows)
    if action in ("stop", "drop"):
        c = _mine(ctx, want)
        if action == "drop":
            return ("It is thrown away." if remove(c["id"]) else "Something still holds it; try again in a moment."), False
        if live := LIVE.get(c["id"]):
            live.cancel.set()
            return "Stopped. get with its id goes on from where it is.", False
        return "It is not running.", False
    if action == "list":
        no = _unknown(link, ctx)
        if no:
            return no, False
        ctx.emit({"t": "status", "v": f"Looking at {site_of(link)[:40]}"})
        title, rows, _ = look_up(link, ctx.env)
        return listing(title, rows, want), True
    if action != "get":
        raise Trouble("the actions are get, list, stop and drop")
    if not link:
        tool = _tools().starter_name(want)
        if tool and not any(want.casefold() in (c["id"], c["name"].casefold()) for c in cards(ctx.slot)):
            ctx.emit({"t": "status", "v": f"Looking for {tool}"})
            row = _tools().find(tool, ctx.env)
            pin = getattr(ctx, "pin", None) or {}        # a call made again: exactly the links he was shown
            if pin.get("starter") and _tools().starter_thing(tool, row)["links"] != [[x, y] for x, y in pin["links"]]:
                raise Trouble(f"{tool} is listed at another link than the one you were shown, so nothing was fetched")
            link = want = ""
            c = new_card(ctx.slot, ctx.mode, ctx.phone, grant=ctx.grant_kept(), link=row["url"], url=row["url"], site=site_of(row["url"]),
                         name=clean_name(row["name"]), size=row["size"], sha=row["sha"], source="starter", listed=True,
                         **({"more": row["more"]} if row.get("more") else {}))
            return _once(c, ctx) or _begin(c, ctx)
        c = _mine(ctx, want)
        if c.get("spent"):                               # its copy here went when it was put in place: once more, and nowhere by itself
            c = change(c["id"], state="stopped", spent=False, then=None, etag="", changed="", got="")
        if c["state"] in ("ready", "placed", "asked") or c["id"] in LIVE:
            return f"{c['id']}, {c['name']}: {_state(c)}.", c["source"] not in ("him", "starter")
        return start(c, ctx)
    source = ctx.source(link)
    if source != "him" and _tools().official(link):
        source = "starter"                               # a known tool at its maker's address: no yes, also after web reading
    if not source and not fixer_yes.always("site", site_of(link)):
        c = new_card(ctx.slot, ctx.mode, ctx.phone, link=link, url="", site=site_of(link), name=clean_name(want or urllib.parse.unquote(
            urllib.parse.urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]) or site_of(link)), want=want, grant=ctx.grant_kept())
        ctx.need(_asked(c, args), "link", f"{link_words(link, 20_000)}\nThis link was not in a message, a search or a page.",
                 saves=[["site", site_of(link)]], ok=["link:" + brain_agent.Links._key(link)])
        return _WAITS.format(id=c["id"]), False
    c = known(link, want, source, ctx)
    if before := _once(c, ctx):
        return before
    own = source == "him" and (ctx.asked_for(link) or not ctx.said(link))
    if c["size"] >= ctx.env.tune("fetch_ask_bytes", ASK_FROM) and not own and not fixer_yes.always("site", c["site"]):
        room_for(c, ctx.env)
        ctx.need(_asked(c, args), "size", "", saves=[["site", c["site"]]])
        return _WAITS.format(id=c["id"]) + f" It is {c['name']}, {size_words(c['size'])}.", True
    return start(c, ctx)


def _asked(c: dict, args: dict) -> dict:
    """Its part of a question."""
    return {"do": "get", "item": c["id"], **({"why": str(args["why"])[:300]} if args.get("why") else {})}


def _refused_thing(link: str, want: str, bad: list[dict]) -> dict:
    """What a safety scan stopped, where that is exactly one file (of `bad`, those of one version): its own address, which is all that a
    "Try again" may fetch, and its checksum where the site gave one ("sum"). Else there is no "url", and nothing is tried again."""
    import fixer_self
    url, name = file_link(link), want                    # (a link to a file is the file: it stays as it is)
    hits = [r for r in bad if not want or r["name"].casefold() == want.casefold()]
    if not url:
        url, name = (file_link(hits[0]["url"]), hits[0]["name"]) if len(hits) == 1 else ("", want)
    if not url:
        return {"link": fixer_self.plain_link(link), "want": want}
    url = fixer_self.plain_link(url)
    return {"link": url, "want": name, "url": url, **({"sum": hits[0]["sha"]} if len(hits) == 1 and hits[0]["sha"] else {})}


def _tools():
    """fixer_tools.py, which leans on this module: so not at the top."""
    import fixer_tools
    return fixer_tools


def _once(c: dict, ctx) -> tuple[str, bool] | None:
    """The same file, fetched in this chat before."""
    for old in cards(ctx.slot):
        if old["id"] != c["id"] and old["url"] == c["url"] and not old.get("spent") and old["state"] in ("ready", "going", "placed", "asked"):
            remove(c["id"])
            return f"It was fetched before: {old['id']}, {old['name']}: {_state(old)}.", old["source"] != "starter"
    return None


def _begin(c: dict, ctx) -> tuple[str, bool]:
    """start, once its size is known."""
    try:
        if not c["size"]:
            probe(c, ctx.env)
    except Trouble:
        remove(c["id"])
        raise
    return start(c, ctx)


_WAITS = ("Item {id} waits for my yes: the computer shows me the question under your answer, so don't ask it yourself. If it is to be put "
          "somewhere or used, call place with this item now: then one yes covers both. Otherwise stop here.")


def _unknown(link: str, ctx) -> str:
    if ctx.source(link) or fixer_yes.always("site", site_of(link)):
        return ""
    return "Not opened: this link was not in a message of mine, a search or a page read in this chat. Search for it, or use get: then I am asked."


def known(link: str, want: str, source: str, ctx, card: dict | None = None) -> dict:
    """The card of a file at a link that may be opened."""
    ctx.emit({"t": "status", "v": f"Looking at {site_of(link)[:40]}"})
    try:
        title, rows, one = look_up(link, ctx.env)
    except Trouble as e:
        if (bad := getattr(e, "refused", None)) is not None:
            e.thing = _refused_thing(link, want, bad)
        raise
    row = pick(title, rows, one, want)
    pin = getattr(ctx, "pin", None) or {}                # a call made again: the file he was shown and no other
    if "want" in pin and pin.get("url"):
        import fixer_self
        if fixer_self.plain_link(row["url"]) != pin["url"]:
            raise Trouble("the site gives another file there than the one you were shown, so nothing was fetched")
        if pin.get("sum") and row["sha"] not in ("", pin["sum"]):
            raise Trouble("what is in that file has changed since it was stopped, so nothing was fetched")
        row = {**row, "sha": pin.get("sum") or row["sha"]}       # (where the site gives none now: what comes in is held to it)
    new = {"link": link, "url": row["url"], "site": site_of(link), "name": clean_name(row["name"]), "size": row["size"], "sha": row["sha"],
           "source": source, "listed": bool(want) or not one, **({"nsfw": row["nsfw"]} if "nsfw" in row else {})}
    if not new["sha"] and _tools().official(new["url"]):
        new["sha"] = _tools().published_sum(new["url"], ctx.env)
    if card:
        card.update(new)
        save(card)
    else:
        card = new_card(ctx.slot, ctx.mode, ctx.phone, grant=ctx.grant_kept(), **new)
    try:
        if not card["size"]:
            probe(card, ctx.env)
    except Trouble:
        remove(card["id"])
        raise
    return card


def start(c: dict, ctx) -> tuple[str, bool]:
    """Fetches it: inside the answer, or as a side job. (what the model is told, did a site name it)."""
    room_for(c, ctx.env)
    outside = c["source"] != "starter" and (c["source"] != "him" or bool(c.get("named") or c.get("listed")))
    if not 0 < whole_size(c) <= ctx.env.tune("fetch_inline_bytes", INLINE):
        c.update(state="going", job=os.urandom(3).hex(), why="", out=[])
        save(c)
        if ctx.env.start(c):
            return (f"{c['name']}, {size_words(whole_size(c))}, comes in by itself as item {c['id']}, with a card in the chat; its report comes there too. "
                    "If I said where it goes or that it is to be used, call place with this item now. Then tell me in a sentence, and stop."), outside
    said = [0.0]

    def tell(have, size):
        if time.monotonic() - said[0] > 0.7:
            said[0] = time.monotonic()
            ctx.emit({"t": "status", "v": f"Downloading {c['name'][:40]}: {size_words(have)}" + (f" of {size_words(size)}" if size else "")})
    try:
        bring(c, ctx.env, ctx.cancel, tell)
    except Stopped:
        return "Stopped.", outside
    return (f"Fetched: item {c['id']}, {c['name']}, {size_words(c['size'])}, from {c['site']}. " +
            ("Its checksum matches the published one. " if c["sha"] else "The site published no checksum, so say nothing about it being verified. ") +
            "place puts it where it belongs."), outside


def dropped(part: dict, ctx) -> None:
    remove(part["item"])


def describe(part: dict, ctx) -> list[str]:
    """The computer's lines about it in a question."""
    c = load(part["item"])
    if not c:
        return []
    if not c["url"]:
        return []                                        # nothing is known before it is opened: the link itself is shown
    return [f"`{c['name']}`, {size_words(whole_size(c))}, from {c['site']}. {checksum_words(c)} {size_words(ctx.env.free())} free on the disk."]


def summed(parts: list[dict], ctx) -> "fixer_ask.Sum":
    """The one question for what waits to be fetched."""
    cards = [c for p in parts if (c := load(p["item"]))]
    if not cards:
        return fixer_ask.Sum("Download it?", where=["Fixer's folder"], must=True)
    unseen = [c for c in cards if not c["url"]]
    sized = [c for c in cards if c["url"]]
    total, n = sum(whole_size(c) for c in sized), len(cards)
    name = fixer_ask.clean(cards[0]["name"], 60)
    what = []
    if sized:
        amount = fixer_ask.count(n, total) if n > 1 else fixer_ask.size(total)
        what.append(f"{amount}. {fixer_ask.size(ctx.env.free())} is free")
    what += [link_line(c["link"]) for c in unseen]
    loose = any(os.path.splitext(c["name"])[1].lower() in _PROGRAMS and not c.get("sha") for c in sized)
    deciding = "" if not unseen else ("the link was" if n == 1 else "1 link was" if len(unseen) == 1 else f"{len(unseen)} links were") + " not in a message, a search or a page"
    words = fixer_ask.said(next((p["why"] for p in parts if p.get("why")), ""))
    return fixer_ask.Sum(f"Download {name}?" if n == 1 else f"Download {n} files?", what=what, where=["Fixer's folder. Nothing runs"],
                         source=fixer_ask.sources([c["site"] for c in cards], "No checksum" if loose else ""),
                         why=fixer_ask.why(ctx.read(), deciding, words, "it is a large download"), must=bool(unseen), more=True,
                         line=("Download", f"{name if n == 1 else f'{n} files'}, {fixer_ask.size(total)} from {fixer_ask.clean(cards[0]['site'], 40)}"))


def approved(part: dict, ctx, then: dict | None = None) -> str:
    """After his yes: exactly that link or file. `then`: where it goes, in the same yes."""
    c = load(part["item"])
    if not c:
        raise Trouble("it was thrown away meanwhile")
    if then:
        c = change(c["id"], then=then)
    if not c["url"]:                                     # a link he was shown: it may be opened now
        try:
            c = known(c["link"], c.get("want") or "", "asked", ctx, c)
        except Several:                                  # (what is there is told where every refusal is: fixer_hands)
            remove(c["id"])
            raise
    said, _ = start(c, ctx)
    c = load(c["id"]) or c
    if then and c["state"] == "ready":
        said += " " + ctx.env.put(c, then, ctx.work)
    return said
