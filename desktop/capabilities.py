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
        p = str(args.get("path") or "").strip()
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
        try:
            r = subprocess.run(argv, cwd=str(tool), capture_output=True, text=True, timeout=36 * 3600)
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
