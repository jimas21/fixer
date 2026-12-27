"""Fixer's extra capabilities, as a registry rather than hand-wiring each one (12-23).

A capability is a small bundle: some tool specs (the OpenAI function shape the brain already uses) and one handler that
runs them. The brain offers the specs of every capability that is switched on, and when the model calls one, `handle`
runs it and the result goes back to the model like any other look-up. The browser below is the first; adding another is
appending a `Capability` here.

HOW FIXER ADDS ITS OWN -- and the line it keeps. Fixer reads its own running code with `my_code`, changes a working
copy with `change_code`, and since 12-23 (the owner asked for it) installs that itself with `update_myself`: the change
is checked, installed by the frozen recovery code in fixer_update.py, and taken back by itself if a real sealed chat
does not get an answer afterwards. A new capability goes the same way: Fixer writes the spec and handler here, says what
it added and why, and installs it. What keeps a page it reads from talking it into widening what it can do: a chat that
has taken in anything from outside (the web, a file, a picture; every capability tool counts, the browser included)
still makes the change and calls install, but there, while Ask After Web is on, the computer shows the owner what would go
in and asks once for the job, and his plain yes in that chat installs it. A page can never give that yes (fixer_self.py). A Python package or a new local service it needs is asked for with update_myself (add_packages, add_service):
the owner sees exactly what would be added and it happens only on his yes in that chat (fixer_self.py, fixer_update.py). A handler must also never become a way around a site's bot protection: use the honest, labelled client we ship (the browser is stock
Chromium, see browser_service.py) and let a 403/429/challenge come straight back.

A handler is called `handle(name, args, ctx)` and returns either a string for the model, or `(text, [image_base64])`
to also show it pictures. `ctx` is supplied by the server and offers:
    ctx.post(path, body, timeout)  -> dict     one JSON call to the capability's local service (or raises UserFacing)
    ctx.available(cap)             -> bool      is this capability's service installed and reachable
"""
from __future__ import annotations

import json
import re
import secrets
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


def _fn(name: str, description: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


def _s(d: str) -> dict:
    return {"type": "string", "description": d}


@dataclass
class Capability:
    name: str                                            # short id, e.g. "browser"
    specs: list[dict]                                    # the tool specs offered to the model
    handler: Callable[[str, dict, object], object]       # handle(name, args, ctx) -> str | (str, [b64])
    web: set[str] = field(default_factory=set)           # which of its tools read the open web (same link rules as read_page)

    @property
    def tool_names(self) -> set[str]:
        return {t["function"]["name"] for t in self.specs}


PART = {"type": "integer", "description": "of a long page: 2 for the second, and so on"}


# ---------------------------------------------------------------- the browser capability
_BROWSER_SPECS = [
    _fn("render_page", "Open a web page in a real browser so its JavaScript runs, then read the finished page. Use it "
        "when read_page gives back a page that looks empty, cut off, or says it needs JavaScript -- read_page is faster, "
        "so reach for this only when it wasn't enough. Gives the same as read_page: text, links and pictures.",
        {"url": _s("the full link, from a search result, a page or from me"), "part": PART}, ["url"]),
    _fn("page_screenshot", "A picture of how a web page actually looks, rendered in the browser. Use it when how the "
        "page looks matters, or to see something the text alone can't show.",
        {"url": _s("the full link"), "full_page": {"type": "boolean", "description": "true for the whole long page, not just the top"}}, ["url"]),
    _fn("page_dom", "Read just certain parts of a rendered web page by CSS selector, instead of the whole thing. Good "
        "for pulling out a list, a table's cells, prices, headings, or the addresses of links and pictures.",
        {"url": _s("the full link"), "selector": _s("a CSS selector, e.g. 'h2 a', '.price', 'table td'"),
         "all": {"type": "boolean", "description": "true for every match, false for only the first"},
         "attr": _s("read this attribute instead of the text, e.g. 'href' or 'src'")}, ["url", "selector"]),
]


def _browser(name: str, args: dict, ctx) -> object:
    from brain_agent import Page, addresses              # (it imports this file)
    if name == "use_page":
        return _use_page(args, ctx)
    url = str(args.get("url") or "").strip()
    # (what the browser says may hold the model's own words: it stands in the head, where no address becomes a known one)
    failed = lambda r: Page.of("", "", head=f"The browser couldn't load that: {r.get('error') or 'no page'}.", lists=False)  # noqa: E731
    if name == "render_page":
        r = ctx.post("/render", {"url": url, "wait": "domcontentloaded"})
        if not r.get("ok"):
            return failed(r)
        head = (f"Rendered {r.get('final_url') or url} (status {r.get('status')}). "
                f"Title: {r.get('title') or '(none)'}. {r.get('html_chars', 0)} characters of HTML.\n\n")
        return Page.of(r.get("final_url") or url, r.get("text") or "(the page rendered but had no readable text)", r.get("html") or "", head)
    if name == "page_screenshot":
        r = ctx.post("/screenshot", {"url": url, "full_page": bool(args.get("full_page"))}, timeout=70)
        if not r.get("ok"):
            return failed(r)
        note = f"Screenshot of {r.get('final_url') or url} (status {r.get('status')})."
        img = r.get("image_base64")
        note = Page.of(r.get("final_url") or url, "", head=note, lists=False)
        return (note, [img]) if img else note
    if name == "page_dom":
        r = ctx.post("/dom", {"url": url, "selector": str(args.get("selector") or ""),
                              "all": bool(args.get("all")), "attr": str(args.get("attr") or "")})
        if not r.get("ok"):
            return failed(r)
        at, html = r.get("final_url") or url, r.get("html") or ""
        matches, whole = addresses(html, at, str(args["attr"]), r.get("matches") or []) if args.get("attr") else (r.get("matches") or [], [])
        # (the selector is not said back: the model wrote it, and an address in it would read as one of the page)
        head = f"{len(matches)} match(es) on {at}:\n" if matches else f"Nothing on {at} matched that selector."
        return Page.of(at, "\n".join(f"{i}. {m}" for i, m in enumerate(matches, 1)), html, head, lists=False, more=whole)
    return f"There is no capability tool called {name}."


# ---------------------------------------------------------------- acting on a page (12-26)
# One page per chat stays open in the browser service (browser_service.py, "a page that stays open"). What is typed goes to a site he named
# in this chat, or said yes to: the service holds everything else back at the moment it would be typed or sent, and the question is asked
# the way the hands ask theirs (fixer_hands.py: this module is one of its ASKERS). Only his own message answers it.
STEPS = ("press", "type", "choose", "tick", "untick", "key", "scroll", "back", "wait")
STEPS_MOST = 20
DOTS = "\u2022" * 6
_CONTROLS_FIRST = 3500                                   # characters of the controls that stand before a page's words
_USE_PAGE = _fn(
    "use_page", "Do things on a web page: press, type, choose, tick, log in, go from step to step. The page stays open in this chat, also in "
    "later messages. Give url to open one, then steps by the numbers in its Controls and Links. You get what the page shows afterwards. "
    "Without url and steps it shows the open page again.",
    {"url": _s("a page to open first, a full link as for render_page"),
     "steps": {"type": "array", "description": "done in this order; it ends at the first that fails", "items": {"type": "object", "properties": {
         "do": {"type": "string", "enum": list(STEPS)},
         "number": {"type": "integer", "description": "of the control or link"},
         "text": _s("type: the words. choose: the choice. key: Enter, Tab, Escape, an arrow... scroll: down, up, top or bottom. wait: seconds, or "
                    "words to wait for")}, "required": ["do"]}},
     "picture": {"type": "boolean", "description": "true to see the page as well"}, "part": PART})


SAID: dict[str, set[str]] = {}                           # chat -> the sites he said yes or no to


class Chat:
    """One answer's way to the page of its chat (`ctx` of `handle`). `key`: the chat and its mode, `slot`: the chat as the yes book knows it,
    `hands`: the answer's fixer_hands.Hands (None = nothing can be asked), `sites`: gives the sites he named in this chat, `numbers`:
    (idle minutes, pages open at once, seconds for a step), `words`: gives his own messages of this chat."""

    def __init__(self, browser, key: str, slot, cancel, hands=None, sites=lambda: [], numbers=(15, 3, 15), words=lambda: []):
        self.browser, self.key, self.slot, self.cancel, self.hands, self.sites, self.numbers = browser, key, slot, cancel, hands, sites, numbers
        self.words = words

    def available(self, cap=None) -> bool:
        return self.browser.available(cap)

    def post(self, path: str, body: dict, timeout: float = 40) -> dict:
        return self.browser.post(path, body, timeout)

    def said(self, what: str) -> list[str]:
        """The sites he said yes ("type:") or no ("type-no:") to in this chat."""
        import fixer_yes
        job = fixer_yes._job(fixer_yes._book(), str(self.slot or "chat"), self.hands.pid if self.hands else "")
        return [x[len(what):] for x in {*job["ok"], *SAID.get(_chat(self.slot), ())} if x.startswith(what)]

    def act(self, url: str, steps: list[dict], picture: bool, wrote: list[str]) -> dict | None:
        """One call to the open page. None: he pressed Stop, which the browser hears at once."""
        idle, most, step_s = self.numbers
        ident, got, over = secrets.token_hex(8), {}, threading.Event()
        body = {"chat": self.key, "id": ident, "url": url, "steps": steps, "typing": [*self.sites(), *self.said("type:")], "wrote": wrote,
                "picture": picture, "idle_s": idle * 60, "most": most, "step_s": step_s}

        def go():
            try:
                got["back"] = self.browser.post("/page", body, 60 + step_s * (len(steps) + 1) * 1.5 + 100)
            except Exception as e:                       # noqa: BLE001 - raised below
                got["error"] = e
            finally:
                over.set()
        threading.Thread(target=go, daemon=True).start()
        while not over.wait(0.05):
            if self.cancel.is_set():
                try:
                    self.browser.post("/page/stop", {"id": ident}, 5)
                except Exception:                        # noqa: BLE001 - it ended with the browser
                    pass
                return None
        if "error" in got:
            raise got["error"]
        return got["back"]


_PASSWORD = r"(?:pass(?:word|code|phrase|wort|wd)|pwd|pw|pin|kennwort)"
_QUOTES = {'"': '"', "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019", "\u201e": "\u201c"}


def his_password(text: str, words: list[str]) -> str:
    """Did he give this as a password in his own messages (`words`)? "yes": he named it as one, and it is one word or stood in quotes.
    "maybe": it has several words and begins where he gave one: where it ends is not known. Nothing a page says counts here."""
    text, maybe = text.strip(), ""
    for said in words if text else ():
        for m in re.finditer(rf"\b{_PASSWORD}\b[*_]*(\s*(?:is|=|:|->|,)\s*|\s+)(?=([^\n]+))", said, re.I):
            rests = [m[2]]
            if re.match(r"(?:for|to|on|at|of)\s", m[2], re.I) and (far := re.search(r"(?:\s(?:is|=|->)|:)\s+(.+)", m[2][:200])):
                rests.append(m[2][far.start(1):])
            for rest in rests:
                rest = rest.lstrip("* ")
                end = rest.find(_QUOTES[rest[0]], 1) if rest[:1] in _QUOTES else -1
                word = rest.split()[0] if rest.split() else ""
                if text in ((rest[1:end],) if end > 0 else (word, word.rstrip(".,;:!?)*"))):
                    return "yes"
                if " " in text and rest.startswith(text):
                    maybe = "maybe"
        if " " not in text and re.search(rf"(?<!\S)[\"'`]?{re.escape(text)}[\"'`]?\s+(?:is|as)\s+(?:the|my)\s+{_PASSWORD}\b", said, re.I):
            return "yes"
    return maybe


def _chat(slot) -> str:
    return ":".join(str(slot or "chat").casefold().split(":")[:2])


def _answered(slot, pid: str, what: str) -> None:
    """His yes or no, for the rest of the chat: the yes book holds it for a day and over a restart."""
    import fixer_yes
    SAID.setdefault(_chat(slot), set()).add(what)
    fixer_yes.agree(slot, [what], pid)


def close_pages(browser, chats: set[str], gone: bool = False) -> bool:
    """Chats that were deleted (`gone`), or went into another mode ("chat:<id>" in lower case): their page is out of reach at once.
    True = it is."""
    for x in chats if gone else ():
        SAID.pop(x, None)
    if not browser.running():
        return True
    try:
        return browser.post("/page/close", {"chats": sorted(chats)}, 5).get("ok") is True
    except Exception:                                    # noqa: BLE001
        return browser.stop()


def clean_steps(args: dict) -> list[dict]:
    """The steps of a call: only what belongs to one."""
    steps = args.get("steps")
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except ValueError:
            steps = None
    out = []
    for x in [steps] if isinstance(steps, dict) else steps if isinstance(steps, list) else []:
        if isinstance(x, dict):
            step = {"do": str(x.get("do") or "").strip().casefold()}
            if str(x.get("number") or "").strip().isdigit():
                step["number"] = int(str(x["number"]).strip())
            if x.get("text") not in (None, ""):
                step["text"] = str(x["text"])
            out.append(step)
    return out


def without(args: dict, secret) -> dict:
    """The arguments with dots for the text of the steps at `secret`: those went to a password field."""
    return {**args, "steps": [{**x, "text": DOTS} if i in secret else x for i, x in enumerate(clean_steps(args))]}


def kept_args(args: dict, plain=(), site: str = "") -> dict:
    """The arguments of a call as they may be kept: a typed text only where the browser said its field is an ordinary one (`plain`: the
    places of those steps). The record keeps short ones whole: of a long text only its opening and what can be an address stay, and where
    that is still too much, on which `site` something was typed that is not kept (Links.recall)."""
    steps = [{**x, "text": DOTS} if x["do"] not in ("choose", "key", "scroll") and i not in plain and "text" in x and not (
        x["do"] == "wait" and x["text"].strip().isdigit()) else x for i, x in enumerate(clean_steps(args))]
    out = {**{k: args[k] for k in ("url", "picture", "part") if args.get(k) not in (None, "", False)}, **({"steps": steps} if args.get("steps") else {})}
    if any(x["do"] == "type" and i not in plain and "." in x.get("text", "") and "/" in x["text"] for i, x in enumerate(clean_steps(args))):
        out["not_kept"] = site or "?"                    # (it can have been an address)
    if len(json.dumps(out, ensure_ascii=False)) > 1100:
        out["steps"] = [{**x, "text": x["text"][:60] + "\u2026 " + " ".join(y for y in x["text"].split() if "." in y.strip("."))}
                        if len(x.get("text") or "") > 80 else x for x in steps]
    if len(json.dumps(out, ensure_ascii=False)) > 1100:
        out = {"url": str(out.get("url") or "")[:250], "steps": f"{len(steps)} steps, too long to keep", "not_kept": site or "?"}
    return out


def typed_in(args: dict) -> list[str]:
    return [x["text"] for x in clean_steps(args) if x["do"] == "type" and "text" in x]


def _row(x: dict) -> str:
    """One control, as the model is shown it."""
    kind, label = x.get("kind") or "button", x.get("label") or ""
    said = f"{x['n']}. {kind}" + (f' "{label}"' if label else "")
    if kind == "password field":
        said += f": {DOTS}" if x.get("full") else ": empty"
    elif kind == "field":
        said += (f" ({x['sort']})" if x.get("sort") else "") + (f': "{x["value"]}"' if x.get("value") else ": empty")
    elif kind == "list":
        said += f': "{x.get("value") or ""}"'
    elif kind in ("tick box", "choice"):
        said += ": on" if x.get("on") else ": off"
    if x.get("choices"):
        said += " (choices: " + ", ".join(x["choices"]) + (f", {x['more']} more" if x.get("more") else "") + ")"
    if x.get("open") in ("true", "false"):
        said += " (open)" if x["open"] == "true" else " (closed)"
    return said + (" (not active)" if x.get("off") else "")


def _controls(r: dict) -> list[str]:
    """The controls of a page in rows, each form's together: the one in the middle of the page first, menus and the footer last."""
    out, forms, now, rows = [], r.get("forms") or [], None, r.get("controls") or []
    first = {}
    for i, x in enumerate(rows):
        first.setdefault((x["rank"], x["form"]), i)
    for x in sorted(rows, key=lambda x: (x["rank"], first[(x["rank"], x["form"])])):
        at = x["form"], x["rank"]
        if at != now:
            f = forms[x["form"]] if 0 <= x["form"] < len(forms) else None
            if f is not None:
                out.append("Form" + (f' "{f["name"]}"' if f.get("name") else "") + (f", sends to {f['to']}" if f.get("to") else "") + ":")
            elif now is not None:
                out.append("In a menu or the footer:" if x["rank"] >= 4 else "Not in a form:")
            now = at
        out.append(_row(x))
    return out + ([f"({r['more']} more controls are not listed.)"] if r.get("more") else [])


_FAILED = {
    "gone": "there is no control {number} on the page any more; what is there now stands below",
    "off": "control {number} is not active now",
    "no field": "control {number} takes no typed words",
    "no site": "control {number} stands in a frame of the page that belongs to no site, and nothing is typed there",
    "no tick": "control {number} can't be ticked; press it",
    "no list": "control {number} is not a list of the page's own; press it, and its choices become controls",
    "no change": "control {number} did not change",
    "no choice": "that is not one choice of the list. Its choices: {choices}",
    "not taken": "control {number} did not take that",
    "no key": "only keys like Enter, Tab, Escape and the arrows are pressed; words are typed",
    "no back": "there is no page before this one",
    "not there": "those words did not come up within {seconds} seconds",
    "file": "that control takes a file, and none is handed to a page",
    "long": "that is more than 5,000 characters for one field",
    "unknown": "that is no step; the steps are " + ", ".join(STEPS),
    "page": "the page could not be loaded",
    "failed": "the page did not let it through",
}
_SAID = {
    "window": "It opened a new window: that is the page now, and back leads to the one before.",
    "closed": "That window closed: this is the page before it.",
    "download": "The page offered a download: refused.",
    "slow": "It was still loading after {0} seconds.",
    "waited": "It waited {0} seconds, the most for one step.",
}
_WHY_GONE = {"idle": "The page of this chat was closed because nobody used it for a while.", "many": "The page of this chat was closed because other chats opened theirs.",
             "lost": "The page of this chat was lost when the browser was restarted."}
WAITS = ("Waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a sentence what it is for, "
         "and stop. My yes in this chat lets you type there.")


def _use_page(args: dict, ctx) -> object:
    from brain_agent import CANT_SEE, Page, whole
    url, steps = str(args.get("url") or "").strip(), clean_steps(args)
    words = ctx.words() if isinstance(ctx, Chat) else []
    his = {i for i, x in enumerate(steps) if x["do"] == "type" and his_password(x.get("text") or "", words)}      # (whatever its field is)

    def plain(text):                                     # (no address in it becomes a known one)
        got = Page.of("", "", head=text, lists=False)
        got.secret = sorted(his)
        return got
    if not isinstance(ctx, Chat):
        return plain("Not done: no page can stay open here.")
    if args.get("steps") and not steps:
        return plain('Not done: steps is a list like [{"do": "press", "number": 3}].')
    if len(steps) > STEPS_MOST:
        return plain(f"Not done: at most {STEPS_MOST} steps in one call.")
    if any(x["do"] == "type" and x.get("text", "").strip("\u2022 ") == "" != x.get("text", "").strip() for x in steps):
        return plain("Not done: those dots only stand for what I typed in my message. Take the words from there, or ask me for them.")
    sees = args.get("_sees") is not False
    r = ctx.act(url, [{**x, "mine": True} if i in his else x for i, x in enumerate(steps)], args.get("picture") is True and sees, list(args.get("_wrote") or []))
    if r is None or r.get("stopped"):
        return plain("Stopped.")
    if not r.get("ok"):
        return plain(f"Not done: {r.get('error') or 'no page'}.")
    if r.get("none"):
        return plain(f"Not done: {_WHY_GONE.get(r.get('why'), 'No page is open in this chat.')} Open one with url.")
    head, failed, done = [], r.get("failed") or {}, int(r.get("done") or 0)
    if failed.get("code") == "ask":
        head.append(_asked(r.get("asks") or [], steps, ctx))
        if len(steps) > 1:
            head.append(f"{done} of {len(steps)} steps are done.")
    elif failed:
        why = _FAILED.get(failed["code"], _FAILED["failed"]).format_map({
            "number": failed.get("number") or "(none)", "seconds": failed.get("seconds"),
            "choices": ", ".join(failed.get("choices") or []) + (f", {failed['more']} more" if failed.get("more") else "")})
        head.append("Not done: " + (f"step {done + 1} of {len(steps)}, " if len(steps) > 1 else "") + why + "." + (
            f" The {done} before it {'is' if done == 1 else 'are'} done." if done else ""))
    elif steps:
        head.append("Done." if len(steps) == 1 else f"All {len(steps)} steps are done.")
    for code, words in r.get("said") or []:
        head.append(f'The page asked "{words}": {"it got no answer" if code == "prompt" else "answered with OK"}.' if code in ("dialog", "prompt") else _SAID[code].format(words))

    def told(got):                                       # what brain_agent.py needs to know beside the words
        got.secret = sorted(his | set(r.get("secret") or []))
        got.typed, got.asks = [i for i in r.get("typed") or [] if i not in got.secret], failed.get("code") == "ask"
        return got
    if "url" not in r:
        return told(plain(" ".join(head)))
    if args.get("picture") is True and (not sees or r.get("no_picture")):
        head.append(CANT_SEE if not sees else "No picture: a password would show in it.")
    at = r["url"]
    if not at:
        return told(plain(" ".join([*head, "The page is empty or could not be loaded."])))
    after = bool(steps) and "new" in r and not url       # the same page after steps: what is new on it, not all of it again
    rows = _controls(r)
    first, size = [], 0
    while rows and size < _CONTROLS_FIRST:
        first.append(rows.pop(0))
        size += len(first[-1]) + 1
    # (the address stands in the head: there no address becomes a known one by itself)
    head.append(f"{'The same page' if after else 'Page'}: {at}" + (f" (status {r['status']})" if (r.get("status") or 200) != 200 else "") + (
        f". Title: {r['title']}" if r.get("title") else "") + ".")
    words = ("Controls on this page:\n" + "\n".join(first) + "\n\n" if first else "No controls on this page.\n\n") + (
        ("New on it:\n" + r["new"] if r["new"].strip() else "No new words on it.") if after else r.get("text") or "(no readable text)") + (
        "\n\nMore controls:\n" + "\n".join(rows) if rows else "")
    page = Page.of(at, words, r.get("html") or "", " ".join(head) + "\n\n", more=r.get("links") or ())
    numbers = {whole(u, u): n for u, n in (r.get("links") or {}).items()}
    fresh = {whole(u, u) for u in r.get("new_links") or []}
    links = [(row.split(". ", 1)[1], row.rpartition(" ")[2]) for row in page.links]
    page.links = [f"{numbers[u]}. {x}" if u in numbers else f"- {x}" for x, u in links if not after or u in fresh]
    if after:
        page.pics, page.above = [], ""
    out = Page(page.part(1, 10 ** 9))
    out.__dict__.update(page.__dict__)
    told(out).view = "after" if after else ""
    return (out, [r["image_base64"]]) if r.get("image_base64") else out


# ---- the question before something is typed on a site he did not name
YOURS = "your password"
SHOWN_MOST = 5000                                        # characters of one text: more is never typed into one field


def _shown(text: str, words: list[str]) -> str:
    """Typed words as he is shown them: all of them, on one line, and nothing in them reads as part of the question. Only what he gave as a
    password himself is named instead; what the page says its field is changes nothing."""
    if his_password(text, words) == "yes":
        return YOURS
    text, half = " ".join("".join(x if x.isprintable() else " " for x in text).replace("`", "'").split()), SHOWN_MOST // 2
    return f"`{text}`" if len(text) <= SHOWN_MOST else f"`{text[:half]}` ({len(text) - 2 * half:,} more characters here) `{text[-half:]}`"


def _asked(asks: list[dict], steps: list[dict], ctx) -> str:
    """Puts what waits for his yes down for the question under this answer. What the model is told."""
    sites, words = {site: [] for x in asks for site in x.get("sites") or []}, ctx.words()
    for x in asks:                                       # (a field that is not there yet goes with the first site)
        texts = [_shown(steps[x["step"]].get("text") or "", words)] if 0 <= x["step"] < len(steps) else [_shown(t, words) for t in x.get("typed") or []]
        for site in x.get("sites") or ([] if x.get("there") else list(sites)[:1]):
            sites[site] += [t for t in texts if t not in sites[site]]
    no = [s for s in sites if s in ctx.said("type-no:")]
    if no or not ctx.hands or not sites:
        return (f"Not typed: I said no to typing on {', '.join(no)} in this chat. Go on without it, and say so. If I want it after all, I name the site." if no else
                "Not typed: that needs my yes, and asking is switched off on this computer. Naming the site in my message is enough.")
    for site, texts in sites.items():
        ctx.hands.need({"do": "type", "item": site, "texts": texts}, "type")
    return WAITS


# what fixer_hands.py asks of a module whose question it puts to him
NAMES, DOES = (), ("type",)
OUTSIDE = False                                          # his yes brings no words from outside in


def tools() -> list[dict]:
    return []


def head(parts: list[dict]) -> str:
    return f"Type this on {' and '.join(dict.fromkeys(p['item'] for p in parts))}?"


def describe(part: dict, ctx) -> list[str]:
    return [f"{part['item']}: " + ", ".join(part["texts"])]


def approved(part: dict, ctx) -> str:
    _answered(ctx.slot, ctx.pid, "type:" + part["item"])
    return (f"typing on {part['item']} is allowed for the rest of this chat. Nothing of it was typed yet: use_page shows the open page, then "
            "send those steps.")


def dropped(part: dict, ctx) -> None:
    _answered(ctx.slot, ctx.pid, "type-no:" + part["item"])


BROWSER = Capability(name="browser", specs=[*_BROWSER_SPECS, _USE_PAGE], handler=_browser,
                     web={"render_page", "page_screenshot", "page_dom", "use_page"})

# ---------------------------------------------------------------- the pwrecover capability
# Recovers the OWNER'S OWN forgotten passwords from files/archives/vaults/hashes already on this PC, on the GPU
# (hashcat), through the pwrecover tool placed under ROOT/tools/pwrecover/<version>/. Hard, owner-only scope: offline,
# on data the owner already holds; NEVER a live-service login (for a forgotten website password, point at that site's
# own reset flow and decline). Runs on Fixer's own venv Python, one job at a time, and wipes the tool's work/ after each
# result so no plaintext is left behind; the recovered password goes back to the model only, never into a server log.
_PW_LOCK = threading.Lock()                              # one crack at a time: shared GPU + one hashcat session
_PW_DEFAULT_RUNTIME = 300                                # seconds per stage, so a slow KDF can't hang the turn

_PWRECOVER_SPECS = [
    _fn("recover_password_file",
        "Recover the owner's OWN forgotten password for an encrypted file they already have on this PC "
        "(zip, 7z, rar, pdf, Word/Excel/PowerPoint, KeePass). Use it for 'open my locked <file>', "
        "'I forgot the password on this archive/vault'. Reads the file, works the password out on the GPU, "
        "and hands it back. Only for files the owner holds; never for a live website or service login.",
        {"path": _s("full path to the encrypted file on this PC"),
         "level": {"type": "string", "enum": ["fast", "simple", "thorough"],
                   "description": "how hard to try: fast (short simple), simple (default), thorough (slower, adds capitals)"},
         "max_len": {"type": "integer", "description": "longest password length to try (default 8)"},
         "mask": _s("optional hashcat mask when the owner knows the shape, e.g. ?l?l?l?l?d?d; runs alone"),
         "wordlist": _s("optional path to a wordlist to try instead; runs alone")},
        ["path"]),
    _fn("recover_hash",
        "Recover the plaintext behind a raw hash the owner already holds (for example their own row from a "
        "database dump of a site they run, or an .htpasswd line from their own server). Use it for 'crack this "
        "hash'. Only hashes the owner legitimately holds; never to break into a service.",
        {"hash": _s("the hash string, or a full path to a file of hashes"),
         "mode": {"type": "integer", "description": "hashcat -m type if known (0=MD5, 1000=NTLM, 3200=bcrypt, 1600=htpasswd); omit to autodetect"},
         "level": {"type": "string", "enum": ["fast", "simple", "thorough"], "description": "how hard to try (default simple)"},
         "max_len": {"type": "integer", "description": "longest length to try (default 8)"},
         "mask": _s("optional hashcat mask; runs alone"),
         "wordlist": _s("optional wordlist path; runs alone")},
        ["hash"]),
    _fn("identify_encrypted_file",
        "Say what kind of encrypted file this is and which hashcat modes fit it, without cracking anything. "
        "Use it to check a file before a recover, or when a recover came back unsure of the type.",
        {"path": _s("full path to the file on this PC")}, ["path"]),
    _fn("password_recovery_gpu",
        "Show which GPU the password recovery will run on. Use it only if the owner asks whether the card is being used.",
        {}, []),
]


def _pwrecover(name: str, args: dict, ctx) -> object:
    import fixer_desktop as fd                            # ROOT and the venv live here
    try:
        import fixer_tools as ft
        found = next((t for t in ft.in_use() if t["name"] == "pwrecover"), None)
        tool = Path(found["dir"]) if found else (fd.ROOT / "tools" / "pwrecover" / "1.0.0")
    except Exception:                                     # noqa: BLE001
        tool = fd.ROOT / "tools" / "pwrecover" / "1.0.0"
    script = tool / "pwrecover.py"
    py = fd.ROOT / "venv" / "Scripts" / "python.exe"
    if not script.is_file():
        return "Password recovery isn't installed on this computer."

    cmd = {"recover_password_file": "recover", "recover_hash": "crack-hash",
           "identify_encrypted_file": "identify", "password_recovery_gpu": "devices"}[name]
    argv = [str(py), "-I", str(script), cmd, "--json"]
    if name in ("recover_password_file", "identify_encrypted_file"):
        p = os.path.expanduser(str(args.get("path") or "").strip())   # (~ is his folder: the program's own is inside)
        if not p:
            return "Tell me which file to open."
        argv += ["--file", p]
    if name == "recover_hash":
        h = str(args.get("hash") or "").strip()
        if not h:
            return "Give me the hash to recover."
        argv += ["--hash", h]
    if name in ("recover_password_file", "recover_hash"):
        if args.get("level") in ("fast", "simple", "thorough"):
            argv += ["--level", str(args["level"])]
        if isinstance(args.get("max_len"), int):
            argv += ["--max-len", str(args["max_len"])]
        if str(args.get("mask") or "").strip():
            argv += ["--mask", str(args["mask"]).strip()]
        if str(args.get("wordlist") or "").strip():
            argv += ["--wordlist", str(args["wordlist"]).strip()]
        if name == "recover_hash" and isinstance(args.get("mode"), int):
            argv += ["--mode", str(args["mode"])]
        argv += ["--runtime", str(_PW_DEFAULT_RUNTIME)]  # bound each stage so the turn can't hang

    with _PW_LOCK:                                        # one crack at a time
        import fixer_wall                                 # its user's folder is inside, in work, which goes afterwards
        home = tool / "work" / "home"
        own = fixer_wall.inside(home, home / "cache", fd.ROOT / "helpers" / "pwrecover")
        for k in ("APPDATA", "LOCALAPPDATA", "TEMP", "CUDA_CACHE_PATH"):
            os.makedirs(own[k], exist_ok=True)
        try:
            r = subprocess.run(argv, cwd=str(tool), capture_output=True, text=True, timeout=36 * 3600, env={**os.environ, **own})
        except subprocess.TimeoutExpired:
            return "Password recovery ran out of time. Try a shorter length, a mask you know, or let it run longer."
        except OSError as e:                              # noqa: BLE001
            return f"Couldn't start password recovery ({type(e).__name__})."
        finally:
            shutil.rmtree(tool / "work", ignore_errors=True)   # no plain leftovers: clear pot/current.hash/found.txt
    try:
        out = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "Password recovery didn't return a readable result."

    status = out.get("status")
    if status == "cracked":
        extra = f" (took {round(out.get('elapsed_sec', 0))}s)" if out.get("elapsed_sec") else ""
        return f"Recovered the password: {out.get('password')}{extra}"
    if status == "not_found":
        return (f"Couldn't find the password within what was tried ({round(out.get('elapsed_sec', 0))}s). "
                "A longer length, 'thorough', or a mask/wordlist you know would widen the search.")
    if status == "ok" and name == "password_recovery_gpu":
        d = out.get("devices") or []
        return "Password recovery runs on: " + (", ".join(f"{g.get('name')} {g.get('memory', '')}".strip() for g in d) or "no GPU found")
    if status == "ok":                                   # identify
        return f"That looks like hashcat mode {out.get('best_mode')} (candidates {out.get('candidates')})."
    cands = out.get("candidates")
    return "Couldn't recover that" + (f"; the type is unclear (candidate modes {cands}) -- tell me which if you know." if cands else f": {out.get('error') or 'unknown error'}.")


PWRECOVER = Capability(name="pwrecover", specs=_PWRECOVER_SPECS, handler=_pwrecover, web=set())


# The registry. Order is the order the tools are offered in.
REGISTRY: list[Capability] = [BROWSER, PWRECOVER]


# ---------------------------------------------------------------- what the brain asks this module
def _enabled(enabled: set[str] | None) -> list[Capability]:
    return [c for c in REGISTRY if enabled is None or c.name in enabled]


def extra_tools(enabled: set[str] | None = None) -> list[dict]:
    """The tool specs of every switched-on capability, to add to the toolbox."""
    out: list[dict] = []
    for c in _enabled(enabled):
        out += c.specs
    return out


def tool_names(enabled: set[str] | None = None) -> set[str]:
    names: set[str] = set()
    for c in _enabled(enabled):
        names |= c.tool_names
    return names


def web_names(enabled: set[str] | None = None) -> set[str]:
    """Capability tools that read the open web, so the brain holds them to the same link rules as read_page."""
    names: set[str] = set()
    for c in _enabled(enabled):
        names |= c.web
    return names


def handle(name: str, args: dict, ctx) -> object:
    for c in REGISTRY:
        if name in c.tool_names:
            return c.handler(name, args, ctx)
    return f"There is no capability tool called {name}."
