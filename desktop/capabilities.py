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

from dataclasses import dataclass, field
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


BROWSER = Capability(name="browser", specs=_BROWSER_SPECS, handler=_browser,
                     web={"render_page", "page_screenshot", "page_dom"})

# The registry. Order is the order the tools are offered in.
REGISTRY: list[Capability] = [BROWSER]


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
