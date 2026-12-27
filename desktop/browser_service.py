"""Stock headless Chromium as a small local service (12-23).

Some sites send a plain HTTP client (our `read_page` / search) a near-empty shell and fill the page in with JavaScript.
This service renders such a page in a real browser engine and hands back the finished HTML, the rendered text, a
screenshot, or the text of chosen elements. It is STOCK Chromium driven by Playwright -- not an anti-detect or
"stealth" browser. It does nothing to hide that it is automated and nothing to get around a site that is actively
refusing automated clients: a 403/429/challenge comes straight back as that status. Its job is to run the page's own
JavaScript, not to defeat anyone's bot protection.

It listens on 127.0.0.1 ONLY and answers only a loopback client that sends the key of this start (X-Fixer-Key), which the
server hands over as one line on stdin; a web page (Origin) is refused. GET /health with X-Fixer-Nonce needs no key: it proves
that this service has it, before the server sends anything. Every URL it is asked to open is checked the
same way the rest of the server checks a link (host_public below mirrors fixer_desktop._song_host_public): a host that
is, or resolves to, a private / loopback / link-local / reserved / CGNAT address is refused, so the browser can never
be steered into this network (the NAS, 127.0.0.1, a LAN name). Chromium's only way out is a proxy of this service (the
door), which checks the address it really connects to: every redirect, sub-resource and WebSocket, and a name that resolves
differently the second time. Only http/https are allowed; file:// and the rest are blocked.

Check it: python browser_service.py --selftest      (renders a few public pages and prints the result)

Nothing is kept: each request gets a fresh browser context, closed when the request ends. 12-26: but for the one page a chat may have
open (/page, "a page that stays open" below): that lives in the memory of this process alone, until it is closed.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html as markup
import ipaddress
import json
import os
import queue
import re
import select
import signal
import socket
import socketserver
import sys
import threading
import time
import unicodedata
import urllib.parse
from html.entities import codepoint2name
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("FIXER_BROWSER_HOST", "127.0.0.1")
PORT = int(os.environ.get("FIXER_BROWSER_PORT", "3000"))
EXECUTABLE = os.environ.get("FIXER_BROWSER_EXECUTABLE", "")   # a Chromium binary to use instead of Playwright's own
CHANNEL = os.environ.get("FIXER_BROWSER_CHANNEL", "")         # e.g. "chrome" / "msedge" to use an installed browser

NAV_TIMEOUT_MS = 20_000          # how long one navigation may take
NAV_TIMEOUT_MAX_MS = 45_000
HTML_CAP = 3_000_000             # characters of rendered HTML returned
TEXT_CAP = 200_000               # characters of rendered text returned
SHOT_CAP = 8_000_000             # bytes of a screenshot before base64
# 12-26: nothing of Chromium's own goes out: no updates, crash or usage reports, account sync, or pings that a link asks for
QUIET = ("--disable-background-networking", "--disable-component-update", "--disable-breakpad", "--disable-crash-reporter",
         "--disable-domain-reliability", "--disable-sync", "--metrics-recording-only", "--no-pings", "--no-first-run")
KEY = ""                         # this start's key; without one the service does not run
PRIVATE_SUFFIXES = (".localhost", ".local", ".lan", ".internal")


class Refused(Exception):
    """A request we will not make (a bad or inside-the-network link). Comes back to the caller in plain words."""


# ---------------------------------------------------------------- the SSRF guard (mirrors fixer_desktop)
def _ip_not_public(ip) -> bool:
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified or not ip.is_global)


def _host_of(url: str) -> tuple[str, str]:
    """(scheme, host) of a URL, host lowered and stripped of brackets/trailing dot."""
    import urllib.parse
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").strip().strip("[]").rstrip(".").lower()
    tunnel = sys.modules.get("fixer_tunnel")
    if not host.isascii() and tunnel and tunnel.on():      # 12-27: with the VPN on, judged as the name it is sent as
        host = sys.modules["fixer_secure"].link_host(host)
    return (parts.scheme or "").lower(), host


def host_public(url: str) -> None:
    """Refuse a link that isn't http/https, or whose host is or resolves to a non-public address. A name that does not
    resolve at all is let through (the browser then fails on its own). Numeric forms (2130706433, 127.1, 0x7f000001)
    are read the way the network stack reads them."""
    scheme, h = _host_of(url)
    if scheme not in ("http", "https"):
        raise Refused("that isn't an http or https link")
    if not h:
        raise Refused("that link has no web address")
    if h == "localhost" or h.endswith(PRIVATE_SUFFIXES):
        raise Refused("that link points inside your own network")
    try:                                                 # a numeric IPv4 form, read as the stack reads it
        if _ip_not_public(ipaddress.ip_address(socket.inet_aton(h))):
            raise Refused("that link points inside your own network")
    except (OSError, ValueError):
        pass
    try:
        ip = ipaddress.ip_address(h)                     # a literal IP (v4 or v6)
        if _ip_not_public(ip):
            raise Refused("that link points inside your own network")
        return
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(h, None)
    except (OSError, ValueError):
        return                                           # doesn't resolve: let the browser fail plainly
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        except ValueError:
            continue
        if _ip_not_public(ip):
            raise Refused("that link points inside your own network")




def _request_allowed(url: str) -> bool:
    """For the route guard, on every request the page makes: scheme, local names and literal addresses. What a name resolves
    to is checked by the door (below), at the moment it is connected to."""
    scheme, h = _host_of(url)
    if scheme not in ("http", "https"):
        return False
    if not h or h == "localhost" or h.endswith(PRIVATE_SUFFIXES):
        return False
    try:
        return not _ip_not_public(ipaddress.ip_address(h))
    except ValueError:
        return True


# ---------------------------------------------------------------- the door: the browser's only way out
# 12-25: Playwright's route guard is called for the first address of a redirect chain only, never for a WebSocket, and
# Chromium looks names up again by itself. So Chromium gets a proxy of this service as its only way out: the proxy looks the
# name up once, refuses an inside address, and connects to the address it checked. Every hop goes through it.
INSIDE = "that link points inside your own network"


def _connect(host: str, port: int) -> socket.socket:
    """A connection to a public address only. The name is looked up once, here, and what was checked is what is connected to."""
    h = host.strip().strip("[]").rstrip(".").lower()
    if not h or h == "localhost" or h.endswith(PRIVATE_SUFFIXES):
        raise Refused(INSIDE)
    found = socket.getaddrinfo(h, port, type=socket.SOCK_STREAM)
    if not found or any(_ip_not_public(ipaddress.ip_address(str(a[4][0]).split("%")[0])) for a in found):
        raise Refused(INSIDE)
    why: Exception = OSError("no address")
    for family, kind, proto, _, addr in found:
        s = socket.socket(family, kind, proto)
        s.settimeout(10)
        try:
            s.connect(addr)
            s.settimeout(60)
            return s
        except OSError as e:
            s.close()
            why = e
    raise why


class _Door(socketserver.BaseRequestHandler):
    """One connection from the browser. A refused address gets no answer at all: the page fails."""

    def handle(self):
        c, head = self.request, b""
        c.settimeout(60)
        try:
            while b"\r\n\r\n" not in head:
                more = c.recv(65536)
                if not more or len(head) > 65536:
                    return
                head += more
            head, _, rest = head.partition(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ")
            tunnel = method == "CONNECT"                 # https, and every WebSocket
            u = urllib.parse.urlsplit("//" + target if tunnel else target)
            if not tunnel and u.scheme != "http":
                return
            # A plain request is for one address only: what follows its body would be for whatever host comes next.
            said = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
            body = None if tunnel or "chunked" in said.get("transfer-encoding", "").lower() else int(said.get("content-length") or 0)
            with _connect(u.hostname or "", u.port or (443 if tunnel else 80)) as up:
                if tunnel:
                    c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                else:
                    path = urllib.parse.urlunsplit(("", "", u.path or "/", u.query, ""))
                    keep = [x for x in lines[1:] if x.split(":")[0].strip().lower() not in
                            ("proxy-connection", "proxy-authorization", "connection")]
                    if body is not None:
                        rest, body = rest[:body], body - len(rest[:body])
                    rest = ("\r\n".join([f"{method} {path} {version}", *keep, "Connection: close"]) + "\r\n\r\n").encode("latin-1") + rest
                if rest:
                    up.sendall(rest)
                while True:
                    ready, _, _ = select.select([c, up], [], [], 120)
                    if not ready:
                        return
                    for s in ready:
                        data = s.recv(65536)
                        if not data:
                            return
                        if s is c and body is not None:
                            if not body:
                                return
                            data, body = data[:body], body - len(data[:body])
                        (up if s is c else c).sendall(data)
        except (Refused, OSError, ValueError):
            return


class _DoorServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def _open_door() -> _DoorServer:
    door = _DoorServer(("127.0.0.1", 0), _Door)
    threading.Thread(target=door.serve_forever, name="browser-door", daemon=True).start()
    return door


def _vpn_args() -> list[str]:
    """12-27: with the VPN on Chromium may look up no name by itself (its one way out, the door, does that)."""
    fixer_tunnel = sys.modules.get("fixer_tunnel")
    return ["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"] if fixer_tunnel and fixer_tunnel.on() else []


def _launch(port: int) -> dict:
    """How Chromium is started. "<-loopback>": it otherwise goes straight to 127.0.0.1, past the proxy. WebRTC would go round a
    proxy too, so it is off (also in _new_context)."""
    return {"headless": True, "chromium_sandbox": True, "proxy": {"server": f"http://127.0.0.1:{port}", "bypass": "<-loopback>"},
            "args": ["--disable-gpu", "--mute-audio", "--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", *_vpn_args(), *QUIET]}


# ---------------------------------------------------------------- the browser, driven on one worker thread
# Playwright's sync objects must be used on the thread that made them, so all browser work runs on a single worker and
# HTTP handlers hand it jobs over a queue. One page at a time is plenty for an assistant and keeps memory flat.
class _Job:
    def __init__(self, fn, done):
        self.fn, self.done, self.began, self.dropped = fn, done, 0.0, False


class _Browser:
    def __init__(self):
        self.jobs: "queue.Queue[_Job | None]" = queue.Queue()
        self.ready = threading.Event()
        self.error: str | None = None
        self.started = False
        self.lock = threading.Lock()
        self.pid = 0                                     # of Chromium
        self.turns = None                                # hears of every page that is answered with another address

    def start(self) -> None:
        with self.lock:
            if self.started:
                return
            self.started = True
            threading.Thread(target=self._worker, name="browser", daemon=True).start()
        self.ready.wait(120)

    def _launched(self, pw, launch: dict):
        browser, self.turns = pw.chromium.launch(**launch), None
        try:
            session = browser.new_browser_cdp_session()
            self.pid = next(int(x["id"]) for x in session.send("SystemInfo.getProcessInfo")["processInfo"] if x["type"] == "browser")
            session.detach()
        except Exception:                                # noqa: BLE001
            self.pid = 0
        return browser

    def hear_turns(self, browser) -> None:
        """The route guard is called for the first address of a redirect only, and a 307 or 308 sends a form on as it is. Here every answer
        that leads elsewhere is heard before it is followed, in every window and frame (on the page's own session a new window is heard
        too late). Only "Aborted" stops one and leaves the page standing."""
        if self.turns is not None:
            return
        session = browser.new_browser_cdp_session()

        def came(e):
            to = next((x["value"] for x in e.get("responseHeaders") or [] if x["name"].lower() == "location"), "") if 300 <= (e.get("responseStatusCode") or 0) < 400 else ""
            how, what = "Fetch.continueRequest", {}
            if to and _turned_away(e["request"], e["responseStatusCode"], to):
                how, what = "Fetch.failRequest", {"errorReason": "Aborted"}
            try:
                session.send(how, {"requestId": e["requestId"], **what})
            except Exception:                            # noqa: BLE001 - its page is gone
                pass
        session.on("Fetch.requestPaused", came)
        session.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "resourceType": "Document", "requestStage": "Response"}]})
        self.turns = session

    def _worker(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:                           # noqa: BLE001
            self.error = f"Playwright isn't installed ({type(e).__name__}). Run: python -m playwright install chromium"
            self.ready.set()
            return
        try:
            with sync_playwright() as pw:
                launch = _launch(_open_door().server_address[1])
                if EXECUTABLE:
                    launch["executable_path"] = EXECUTABLE
                if CHANNEL:
                    launch["channel"] = CHANNEL
                browser = self._launched(pw, launch)
                self.ready.set()
                while True:
                    try:
                        job = self.jobs.get(timeout=2)
                    except queue.Empty:
                        _tidy()
                        continue
                    if job is None:
                        break
                    if job.dropped:
                        continue
                    if not browser.is_connected():       # it was ended (kill): a new one, and what was open is gone
                        _lost()
                        browser = self._launched(pw, launch)
                    job.began = time.monotonic()
                    try:
                        job.done(("ok", job.fn(browser)))
                    except Exception as e:               # noqa: BLE001
                        job.done(("err", e))
                    _tidy()
                for key in list(LIVE):
                    close_pages({key})
                _tidy()
                browser.close()
        except Exception as e:                           # noqa: BLE001
            self.error = self.error or f"the browser couldn't start ({type(e).__name__}: {str(e)[:200]})"
            self.ready.set()

    def kill(self) -> None:
        """Ends Chromium: a page whose script never ends would hold the worker, and with it every other page, for good."""
        pid, self.pid = self.pid, 0
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def do(self, fn, timeout: float = 60, stop: threading.Event | None = None):
        """Run fn(browser) on the worker; return its result or raise what it raised. `stop`: set when nobody waits for it any more."""
        if self.error:
            raise Refused(self.error)
        box: "queue.Queue" = queue.Queue(maxsize=1)
        job, asked, stopped = _Job(fn, box.put), time.monotonic(), 0.0
        self.jobs.put(job)
        while True:
            try:
                kind, val = box.get(timeout=0.2)
                break
            except queue.Empty:
                now = time.monotonic()
            if stop is not None and stop.is_set():
                stopped = stopped or now
            if not job.began:
                if stopped or now - asked > max(timeout, 90):
                    job.dropped = True
                    raise Refused("stopped" if stopped else "the browser is busy")
            elif now - job.began > timeout or stopped and now - stopped > 5:
                self.kill()
                raise Refused("the browser took too long")
        if kind == "err":
            raise val
        return val


BROWSER = _Browser()


def _new_context(browser, may=None):
    """`may(request)`: a further say in what a page may ask for."""
    ctx = browser.new_context(
        accept_downloads=False, service_workers="block",
        viewport={"width": 1366, "height": 900}, locale="en-US", ignore_https_errors=False,
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"))

    def _guard(route):
        try:
            allowed = _request_allowed(route.request.url)
            if allowed and may is not None and not may(route.request) and (allowed := route.request.is_navigation_request()):
                route.fulfill(status=204)                # held back: the page stays as it is
                return
        except Exception:                                # noqa: BLE001
            allowed = False
        (route.continue_ if allowed else route.abort)()
    ctx.route("**/*", _guard)                            # sub-resources; redirects and WebSockets are the door's
    ctx.add_init_script("for (const k of ['RTCPeerConnection','webkitRTCPeerConnection','WebTransport']) "
                        "{ try { delete window[k] } catch (e) {} }")
    return ctx


def _goto(browser, url: str, wait: str, timeout_ms: int):
    host_public(url)
    ctx = _new_context(browser)
    try:
        page = ctx.new_page()
        page.set_default_navigation_timeout(timeout_ms)
        resp = page.goto(url, wait_until=wait)
        try:
            page.wait_for_load_state("networkidle", timeout=min(6000, timeout_ms))
        except Exception:                                # noqa: BLE001
            pass                                         # some pages never go idle; what rendered is enough
        host_public(page.url)                            # a refused page gives nothing back
        return page, ctx, resp
    except Exception:
        ctx.close()
        raise


def _scroll(page) -> None:
    """Down the page and back, a few screens at most: many pages put a picture in only when its place comes into view."""
    try:
        for i in range(1, 11):
            if not page.evaluate("y => { window.scrollTo(0, y); return y < document.documentElement.scrollHeight }", i * 800):
                break
            page.wait_for_timeout(100)
        page.evaluate("window.scrollTo(0, 0)")
    except Exception:                                    # noqa: BLE001
        pass                                             # what rendered is enough


def render(url: str, wait: str = "domcontentloaded", timeout_ms: int = NAV_TIMEOUT_MS) -> dict:
    # 'domcontentloaded' not 'load': many pages (e.g. duckduckgo.com) hold connections open so the load event never
    # fires; the networkidle settle below then gives their JavaScript time to fill the page in.
    def job(browser):
        page, ctx, resp = _goto(browser, url, wait, timeout_ms)
        try:
            _scroll(page)
            html = page.content()
            try:
                text = page.inner_text("body")
            except Exception:                            # noqa: BLE001
                text = ""
            host_public(page.url)                        # it may have moved on while it was read
            return {"ok": True, "status": resp.status if resp else None, "final_url": page.url,
                    "title": (page.title() or "")[:500], "html": html[:HTML_CAP], "text": text[:TEXT_CAP],
                    "html_chars": len(html), "text_chars": len(text)}
        finally:
            ctx.close()
    return BROWSER.do(job, timeout=timeout_ms / 1000 + 20)


def screenshot(url: str, full_page: bool = False, timeout_ms: int = NAV_TIMEOUT_MS) -> dict:
    def job(browser):
        page, ctx, resp = _goto(browser, url, "domcontentloaded", timeout_ms)
        try:
            # JPEG: the brain shows a tool's picture to the model as image/jpeg, and it keeps a full page small.
            img = page.screenshot(full_page=full_page, type="jpeg", quality=80)
            if len(img) > SHOT_CAP:
                img = page.screenshot(full_page=False, type="jpeg", quality=65)
            host_public(page.url)
            return {"ok": True, "status": resp.status if resp else None, "final_url": page.url,
                    "image_base64": base64.b64encode(img).decode(), "bytes": len(img), "mime": "image/jpeg"}
        finally:
            ctx.close()
    return BROWSER.do(job, timeout=timeout_ms / 1000 + 20)


def dom(url: str, selector: str, want_all: bool = False, attr: str = "", timeout_ms: int = NAV_TIMEOUT_MS) -> dict:
    def job(browser):
        page, ctx, resp = _goto(browser, url, "domcontentloaded", timeout_ms)
        try:
            els = page.query_selector_all(selector) if want_all else (
                [page.query_selector(selector)] if page.query_selector(selector) else [])
            out = []
            for el in els[:200]:
                if el is None:
                    continue
                out.append(el.get_attribute(attr) if attr else (el.inner_text() or "").strip())
            html = page.content()[:HTML_CAP]             # what the addresses in it are held against
            host_public(page.url)
            return {"ok": True, "status": resp.status if resp else None, "final_url": page.url,
                    "selector": selector, "count": len(out), "matches": [x for x in out if x is not None][:200], "html": html}
        finally:
            ctx.close()
    return BROWSER.do(job, timeout=timeout_ms / 1000 + 20)


# ---------------------------------------------------------------- a page that stays open (12-26)
# One page per chat, kept between the calls of an answer and between his messages, so that a task of several steps and a login last.
# `chat` in a request is the server's name for the chat and its mode: nothing else reaches the page. Cookies, what was typed and what was
# read are in this process and Chromium's memory only; nothing here writes a file or a log.
#
# What was typed goes only to a site of `typing` (those he named or said yes to; the server says which with every call):
#   - a field is filled only when the document it stands in belongs to such a site (_Live.site_of), and the address its form goes to;
#   - a page that is opened by sending a form is held where it would carry what was typed to another site, whatever the page said before,
#     also when the site it was sent to passes it on (hear_turns);
#   - an address the model typed into a page is never asked for because that page made a link or a picture of it.
STEPS_MOST, TYPED_MOST = 20, 5000                        # steps of one call; characters typed into one field
SETTLE_S, QUIET_S = 6.0, 0.4                             # how long a page may go on loading after a step; when it counts as still
CONTROLS_MOST, LINKS_MOST = 400, 600                     # of one page
FRAMES_MOST = 12
CALLS_KEPT = 200
DOTS = "\u2022" * 6
# sites whose parts belong to different people: a name under one of them is a site of its own
SHARED = ("github.io", "gitlab.io", "pages.dev", "workers.dev", "vercel.app", "netlify.app", "web.app", "firebaseapp.com", "herokuapp.com", "blogspot.com",
          "wordpress.com", "tumblr.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com", "appspot.com", "run.app", "fly.dev", "onrender.com",
          "glitch.me", "neocities.org", "wixsite.com", "weebly.com", "substack.com", "myshopify.com", "ngrok.io", "ngrok-free.app", "co.uk", "org.uk",
          "ac.uk", "gov.uk", "com.au", "net.au", "org.au", "co.nz", "co.jp", "co.za", "co.in", "co.kr", "com.br", "com.mx", "com.tr", "com.cn")
KEYS = {"enter": "Enter", "return": "Enter", "tab": "Tab", "escape": "Escape", "esc": "Escape", "space": "Space", "backspace": "Backspace",
        "delete": "Delete", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight", "arrowup": "ArrowUp",
        "arrowdown": "ArrowDown", "arrowleft": "ArrowLeft", "arrowright": "ArrowRight", "pageup": "PageUp", "pagedown": "PageDown",
        "home": "Home", "end": "End"}

# Is it a field whose content is never read? (also one that only looks like a password field: its letters are shown as dots)
_SECRET = r"""e => e.type === 'password' || /password|one-time-code|cc-/i.test(e.getAttribute('autocomplete') || '') || /passw|pwd/i.test((e.getAttribute('name') || '') + ' ' + (e.id || ''))
    || !['', 'none'].includes(getComputedStyle(e).webkitTextSecurity || '')"""
# What can be acted on in one document. `all`: what was numbered in it before (an element keeps its place in it), `secret`: fields whose
# content is never read.
_CONTROLS = r"""({all, secret, most}) => {
  const at = new Map(all.map((e, i) => [e, i])), out = [], line = (s, n) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true})); };
  const words = e => line(e.innerText || e.getAttribute('aria-label') || e.title || (e.querySelector('img[alt]') || {}).alt || (e.querySelector('svg title') || {}).textContent, 120);
  const root = e => e.getRootNode();
  const said = l => { const w = document.createTreeWalker(l, 4), t = []; while (w.nextNode()) if (!w.currentNode.parentElement.closest('select,textarea,script,style')) t.push(w.currentNode.data); return t.join(' '); };
  const label = e => {
    const by = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => i && root(e).getElementById && root(e).getElementById(i)).filter(Boolean);
    const own = e.labels ? [...e.labels].map(said).join(' ') : '';
    return line(by.map(x => x.innerText).join(' ') || e.getAttribute('aria-label') || own || e.getAttribute('placeholder') || e.title || e.alt || e.getAttribute('name') || e.id, 120);
  };
  const hidden = e => secret.includes(e) || (__SECRET__)(e);
  const forms = [];
  const formOf = e => { const f = e.form || e.closest('form'); if (!f || !f.querySelectorAll) return -1; let i = forms.indexOf(f); if (i < 0) i = forms.push(f) - 1; return i; };
  const rank = (e, f) => {
    if (e.closest('dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]')) return 0;
    const asks = f >= 0 && !!forms[f].querySelector('input:not([type=hidden]):not([type=submit]):not([type=button]),textarea,select');
    if (e.closest('footer,[role=contentinfo]')) return 6;
    if (e.closest('nav,header,aside,[role=navigation],[role=banner]')) return asks ? 4 : 5;
    return asks ? 1 : e.closest('main,article,[role=main]') ? 2 : 3;
  };
  const put = (e, row) => {
    let i = at.get(e); if (i === undefined) { i = all.push(e) - 1; at.set(e, i); }
    const f = formOf(e); out.push({i, form: f, rank: rank(e, f), off: !!e.disabled || e.getAttribute('aria-disabled') === 'true', ...row});
  };
  let looked = 0;
  const walk = top => {
    for (const e of top.querySelectorAll('*')) {
      if (++looked > 20000 || out.length >= most) return;
      if (e.shadowRoot) walk(e.shadowRoot);
      const tag = e.tagName, role = (e.getAttribute('role') || '').toLowerCase(), type = String(e.type || '').toLowerCase();
      if (tag === 'INPUT') {
        if (type === 'hidden') continue;
        const box = type === 'checkbox' || type === 'radio';
        if (!shown(e) && !((box || type === 'file') && [...(e.labels || [])].some(shown))) continue;
        if (box) put(e, {kind: type === 'radio' ? 'choice' : 'tick box', label: label(e), on: e.checked});
        else if (['submit', 'button', 'reset', 'image'].includes(type)) put(e, {kind: 'button', label: line(e.value || label(e) || type, 120)});
        else if (type === 'file') put(e, {kind: 'file field', label: label(e)});
        else { const h = hidden(e); put(e, {kind: h ? 'password field' : 'field', label: label(e), secret: h, value: h ? '' : line(e.value, 200), full: !!e.value,
                 choices: e.list ? [...e.list.options].slice(0, 30).map(o => line(o.value, 60)) : [], sort: ['text', 'search', ''].includes(type) ? '' : type}); }
      } else if (tag === 'TEXTAREA') { if (shown(e)) put(e, {kind: 'field', label: label(e), secret: hidden(e), value: hidden(e) ? '' : line(e.value, 200), full: !!e.value}); }
      else if (tag === 'SELECT') { if (shown(e) || [...(e.labels || [])].some(shown)) put(e, {kind: 'list', label: label(e), value: line([...e.selectedOptions].map(o => o.label).join(', '), 200),
                 choices: [...e.options].slice(0, 30).map(o => line(o.label, 60)), more: Math.max(0, e.options.length - 30)}); }
      else if (e.isContentEditable && !(e.parentElement && e.parentElement.isContentEditable)) { if (shown(e)) put(e, {kind: 'field', label: label(e), secret: hidden(e), value: hidden(e) ? '' : line(e.innerText, 200), full: !!line(e.innerText, 1)}); }
      else if (tag === 'A' && /^https?:/.test(e.href) && !/^\s*#/.test(e.getAttribute('href'))) { if (shown(e)) put(e, {kind: 'link', label: words(e), href: e.href}); }
      else if (tag === 'BUTTON' || tag === 'SUMMARY' || role === 'button') { if (shown(e)) put(e, {kind: 'button', label: words(e), open: e.getAttribute('aria-expanded') || ''}); }
      else if (['checkbox', 'switch', 'radio', 'menuitemcheckbox', 'menuitemradio'].includes(role)) { if (shown(e)) put(e, {kind: 'tick box', label: label(e) || words(e), on: e.getAttribute('aria-checked') === 'true'}); }
      else if (tag === 'A' || ['link', 'tab', 'menuitem', 'option', 'combobox', 'treeitem'].includes(role) || e.hasAttribute('onclick')) { if (shown(e) && (words(e) || label(e))) put(e, {kind: tag === 'A' || role === 'link' ? 'script link' : role || 'button', label: words(e) || label(e)}); }
      else if (e.childElementCount < 6 && !['HTML', 'BODY', 'LABEL', 'IMG', 'SVG'].includes(tag.toUpperCase()) && getComputedStyle(e).cursor === 'pointer' && (!e.parentElement || getComputedStyle(e.parentElement).cursor !== 'pointer')
               && !e.closest('a,button,label,summary,[role=button]') && !e.querySelector('a,button,input,select,textarea') && shown(e) && words(e)) put(e, {kind: 'button', label: words(e)});
    }
  };
  if (document.documentElement) walk(document);
  const name = f => line(f.getAttribute('aria-label') || (f.querySelector('legend,h1,h2,h3') || {}).innerText || f.getAttribute('name') || f.id, 80);
  const goes = f => { try { return new URL(f.getAttribute('action') || location.href, document.baseURI).href; } catch (e) { return ''; } };
  return {rows: out, forms: forms.map(f => ({name: name(f), to: goes(f)})), text: document.body ? document.body.innerText.slice(0, 200000) : ''};
}""".replace("__SECRET__", _SECRET)
_FIELD = r"""(all, i) => {
  const e = all[i]; if (!e || !e.isConnected) return null;
  const f = e.form || e.closest('form');
  let to = ''; if (f && f.getAttribute && f.getAttribute('action')) { try { to = new URL(f.getAttribute('action'), document.baseURI).href; } catch (x) {} }
  const link = e.closest('a[href]');
  return {tag: e.tagName, type: String(e.type || '').toLowerCase(), role: (e.getAttribute('role') || '').toLowerCase(), off: !!e.disabled || e.getAttribute('aria-disabled') === 'true', fixed: !!e.readOnly,
          edit: !!e.isContentEditable, to, href: link ? link.href : '', on: e.checked === true || e.getAttribute('aria-checked') === 'true',
          secret: (__SECRET__)(e),
          label: String(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('placeholder') || e.getAttribute('name') || '').replace(/\s+/g, ' ').trim().slice(0, 80)};
}""".replace("__SECRET__", _SECRET)
# Puts a text into a field from inside its own document. Keys and Playwright's fill go to whatever has the focus when they arrive, and a frame
# of another site can take the focus in between. "" = it is in; a field that made place for another one as it was entered (a password field
# behind a plain one) gives that one.
_TYPE = r"""([all, i, text]) => {
  let e = all[i]; if (!e || !e.isConnected) return 'gone';
  const now = () => { let a = e.getRootNode().activeElement || document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; };
  e.scrollIntoView({block: 'nearest'}); e.focus();
  const other = document.activeElement;
  if ((!e.isConnected || !e.getClientRects().length) && other && other !== e && ['INPUT', 'TEXTAREA'].includes(other.tagName)) e = other;
  if (!e.isConnected) return 'gone';
  if (e.disabled || e.readOnly) return 'off';
  const flat = ['INPUT', 'TEXTAREA'].includes(e.tagName), was = flat ? e.value : null;
  const by = flat && ['text', 'search', 'url', 'tel', 'password', 'email', 'number', 'textarea'].includes(e.type) || !flat;
  let went = was === text;
  if (!went && by && (now() === e || !flat && e.contains(now()))) {
    if (flat) e.select(); else { const s = getSelection(), r = document.createRange(); r.selectNodeContents(e); s.removeAllRanges(); s.addRange(r); }
    went = document.execCommand(text ? 'insertText' : 'delete', false, text) || !text && !(flat ? e.value : e.textContent);
  }
  if (!went) {
    if (flat) Object.getOwnPropertyDescriptor(e.tagName === 'INPUT' ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype, 'value').set.call(e, text); else e.textContent = text;
    e.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
    if (flat && text && !e.value) return 'not taken';
  }
  return '';
}"""
# Does a password field of this document hold it?
_HOLDS = r"""text => {
  const secret = __SECRET__, walk = top => [...top.querySelectorAll('*')].some(e => e.shadowRoot && walk(e.shadowRoot)
    || ['INPUT', 'TEXTAREA'].includes(e.tagName) && e.type !== 'hidden' && (text.length < 3 ? e.value === text : e.value.includes(text)) && secret(e));
  return walk(document);
}""".replace("__SECRET__", _SECRET)


class _No(Exception):
    """A step that did not go through: `code` and what belongs to it. The server has the words for it."""

    def __init__(self, code: str, **more):
        super().__init__(code)
        self.code, self.more = code, more


class _Stopped(Exception):
    pass


def bare_host(host: str) -> str:
    return re.sub(r"^www\.", "", (host or "").strip().rstrip(".").lower())


def same_site(host: str, named: str) -> bool:
    """Is it the site he named, or a part of it?"""
    host, named = bare_host(host), bare_host(named)
    return bool(host and named) and (host == named or host.endswith("." + named) and "." in named and named not in SHARED
                                     and not re.fullmatch(r"[\d.]+", named))


def letters(text: str) -> str:
    """Its letters, digits, dots and slashes, however it was spelled (as brain_agent.Links._bare)."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    for _ in range(6):
        text = "".join(x for x in text if x.isprintable() and not x.isspace())
        was, text = text, urllib.parse.unquote(markup.unescape(text), errors="ignore")
        if text == was:
            break
    return re.sub(r"[^\w./]|_", "", unicodedata.normalize("NFKC", text).replace("\\", "/").replace("\u3002", ".")).casefold()


def addresses_in(text: str) -> list[str]:
    """What in a typed text can be an address, by its letters."""
    return [said for x in dict.fromkeys([text, *text.split()]) if "." in (said := letters(x))]


def names_it(url: str, typed: list[str]) -> bool:
    """Is this an address the model typed (`typed`: addresses_in), or one made from it? The name of a site alone is not: there are no
    words in it."""
    host = bare_host(_host_of(url)[1])
    if not typed or not (name := letters(host)):
        return False
    rest = letters(url).partition(name)[2].strip("/")
    for said in typed:
        i = said.find(name)
        while i >= 0:
            after = said[i + len(name):].strip("/")
            if host.count(".") > 1 or after and rest and (after in rest or rest in after):
                return True
            i = said.find(name, i + 1)
    return False


def _carries(said: str, typed: list[str]) -> bool:
    """Does a query or the body of a form hold something that was typed? A short word only as a whole value."""
    flat = lambda x: " ".join(urllib.parse.unquote_plus(x, errors="replace").split()).casefold()  # noqa: E731
    whole, values = flat(said), {flat(v) for part in re.split(r"[&;\r\n]", said) for v in (part, part.partition("=")[2])}
    return any(t and (t in whole if len(t) >= 4 else t in values) for t in (" ".join(x.split()).casefold() for x in typed))


# What was typed into a password field is looked for in what a text says once it is decoded, never by its spellings: percent codes (of any
# character set, coded twice as well), "+", entities and script escapes are undone, and only plain letters and digits are compared.
def _undone(text: str):
    """The text, and the same with one layer of coding less each time."""
    for _ in range(6):
        yield text
        was, text = text, urllib.parse.unquote(markup.unescape(re.sub(
            r"\\(?:u\{?([0-9a-fA-F]{1,6})\}?|x([0-9a-fA-F]{2}))", lambda m: chr(min(int(m[1] or m[2], 16), 0x10FFFF)), text)), errors="replace")
        if text == was:
            return


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


class _Secret:
    """One text that went into a password field, and how to find it."""

    def __init__(self, text: str):
        self.text, self.plain, raw = text, {p for x in _undone(text) if (p := _plain(x))}, text.encode("utf-8", "replace")
        # too short, or with letters every character set codes in its own way: an address is not searched for it, it loses what may hold it
        self.dim = not text.isascii() or min(map(len, self.plain), default=0) < 3
        self.packed = [x for off in range(3) for x in [base64.b64encode(b"\0" * off + raw).decode()[(0, 2, 3)[off]:(off + len(raw)) * 8 // 6]] if len(x) >= 6]
        self.packed += [x.replace("+", "-").replace("/", "_") for x in self.packed if "+" in x or "/" in x]
        self.hex = raw.hex() if len(raw) >= 3 else ""
        one = "".join(self._letter(x) for x in text)
        self.find = re.compile(one if len(text) >= 3 else rf"(?<!\w){one}(?!\w)", re.I) if len(text) > 1 else None

    @staticmethod
    def _letter(x: str) -> str:
        coded = lambda raw: "".join(f"%(?:25)*{b:02x}" for b in raw)  # noqa: E731
        ways = [re.escape(x), coded(x.encode("utf-8", "replace")), rf"&(?:amp;)*#0*{ord(x)};", rf"&(?:amp;)*#x0*{ord(x):x};", rf"\\u\{{?0*{ord(x):x}\}}?"]
        ways += [coded(bytes([ord(x)])), rf"\\x{ord(x):02x}"] if ord(x) < 256 else []
        ways += [rf"&(?:amp;)*{n};" for n in ([codepoint2name[ord(x)]] if ord(x) in codepoint2name else ["apos"] if x == "'" else [])]
        return "(?:" + "|".join(ways + ([r"\+", r"\s"] if x.isspace() else [])) + ")"

    def said_in(self, text: str, least: int = 3) -> bool:
        for x in _undone(text):
            flat = _plain(x)
            if any(len(p) >= least and p in flat for p in self.plain) or any(p in x for p in self.packed) or self.hex and self.hex in flat:
                return True
        return False


class _Live:
    """The page a chat has open. Used on the worker's thread only, but for `dead`."""

    def __init__(self, key: str):
        self.key, self.ctx, self.page, self.older, self.dead = key, None, None, [], False
        self.used, self.idle = time.monotonic(), 900.0
        self.born: list = []                             # windows its pages opened, not looked at yet
        self.loading: dict = {}                          # requests under way -> is it a page
        self.docs: dict = {}                             # frame -> (what is numbered in it, the numbers)
        self.at: dict[int, tuple] = {}                   # number -> (frame, place in it)
        self.next, self.hidden = 1, set()                # hidden: (frame, place) of fields whose content is never read
        self.typed: list[str] = []
        self.secrets: list[_Secret] = []
        self.clear: set[str] = set()                     # addresses that were there before the first of them was typed
        self.entered: dict[int, dict] = {}               # of this call: step -> its field, its text, whether it went to a password field
        self.earlier: list[dict] = []                    # the same of the calls before it
        self.wrote: list[str] = []                       # the addresses in what the model typed into pages of this chat, also before this page
        self.typing: list[str] = []
        self.offered: set[str] = set()                   # where the links of the page lead
        self.held: list[tuple] = []                      # (site a request was held for, what it would have carried there)
        self.said: list = []                             # what happened beside a step: (code, words)
        self.before: tuple | None = None                 # (address, its lines, its links) as the model was last shown it
        self.status, self.stop = None, threading.Event()

    # ---- what leaves
    def allowed(self, host: str) -> bool:
        return any(same_site(host, x) for x in self.typing)

    def may(self, r) -> bool:
        host = _host_of(r.url)[1]
        if self.allowed(host):
            return True
        page, query = r.is_navigation_request(), urllib.parse.urlsplit(r.url).query
        said = [r.post_data or ""] + ([query] if r.url not in self.offered else []) if page else []
        return not self._hold(r.url, said, page and (r.method != "GET" or not self._framed(r)))     # (in a frame it is an advert or the like: held, and no question)

    def _hold(self, url: str, said: list[str], ask: bool, blind: bool = False) -> bool:
        """Is this request to a site he did not name held? `said`: what it carries. `blind`: it carries something that can't be read."""
        named = names_it(url, self.wrote)
        held = named or bool(self.typed) and (blind or any(_carries(x, self.typed) for x in said))
        if held and ask:
            self.held.append((_host_of(url)[1], [t for t in self.typed if any(_carries(x, [t]) for x in said) or named and names_it(url, addresses_in(t))] or [
                *(self.typed if blind else ()), url]))
        return held

    def turned(self, request: dict, status: int, to: str) -> bool:
        """A page or a form was answered with another address (`to`). Held as if it had been sent there."""
        if self.allowed(_host_of(to)[1]):
            return False
        mine = [r for r in list(self.loading) if r.url == request["url"]]
        said, blind = [urllib.parse.urlsplit(to).query], False
        if status in (307, 308) and request["method"] != "GET":                  # (the form goes along as it is)
            said.append(request.get("postData") or "")
            blind = not request.get("postData") and bool(request.get("hasPostData"))
        return self._hold(to, said, request["method"] != "GET" or not any(map(self._framed, mine)), blind)

    @staticmethod
    def _framed(r) -> bool:
        try:
            return r.frame.parent_frame is not None
        except Exception:                                # noqa: BLE001 - a new window has none yet
            return False

    # ---- the browser's side
    def watch(self, page) -> None:
        page.on("dialog", self._dialog)
        page.on("download", lambda d: self.said.append(("download", "")))

    def _dialog(self, d) -> None:
        ask = d.type == "prompt"
        if d.type != "beforeunload":
            self.said.append(("prompt" if ask else "dialog", " ".join(str(d.message).split())[:300]))
        try:
            (d.dismiss if ask else d.accept)()
        except Exception:                                # noqa: BLE001 - its page is gone
            pass

    def open(self, browser) -> None:
        BROWSER.hear_turns(browser)
        self.ctx = _new_context(browser, self.may)
        self.ctx.set_default_timeout(5000)
        self.ctx.on("request", lambda r: self.loading.__setitem__(r, r.is_navigation_request()))
        for over in ("requestfinished", "requestfailed"):
            self.ctx.on(over, lambda r: self.loading.pop(r, None))
        self.ctx.on("response", self._came)
        self.page = self.ctx.new_page()
        self.watch(self.page)
        self.ctx.on("page", self.born.append)

    def _came(self, r) -> None:
        try:
            if r.request.is_navigation_request() and self.page and r.frame == self.page.main_frame:
                self.status = r.status
        except Exception:                                # noqa: BLE001 - its frame is gone already
            pass

    def close(self) -> None:
        self.dead = True
        ctx, self.ctx, self.page, self.older = self.ctx, None, None, []
        if ctx is not None:
            try:
                ctx.close()
            except Exception:                            # noqa: BLE001 - Chromium ended already
                pass

    def follow(self) -> bool:
        """A window its page opened is the page from here on; one that closed itself gives the page before it back."""
        moved, new = False, [p for p in self.born if not p.is_closed()]
        self.born.clear()
        for p in new:
            self.watch(p)
            self.older.append(self.page)
            self.page, moved = p, True
            self.said.append(("window", ""))
        while self.page.is_closed() and self.older:
            self.page, moved = self.older.pop(), True
            self.said.append(("closed", ""))
        self.older = [p for p in self.older if not p.is_closed()]
        while len(self.older) > 3:
            self.older.pop(0).close()
        if moved:
            self.page.bring_to_front()
        return moved

    # ---- waiting
    def pause(self, seconds: float) -> None:
        if self.stop.is_set() or self.dead:
            raise _Stopped
        if self.page.is_closed():
            time.sleep(min(seconds, 0.05))
        else:
            self.page.wait_for_timeout(seconds * 1000)
        if self.stop.is_set() or self.dead:
            raise _Stopped

    def settle(self, step_s: float) -> None:
        """Until the page is still: a page on its way gets the whole time of a step, anything else a few seconds."""
        began, still = time.monotonic(), 0.0
        while True:
            self.pause(0.1)
            if self.follow():
                still = 0.0
            now = time.monotonic()
            if self.loading:
                still = 0.0
            else:
                still = still or now
                if now - still >= QUIET_S:
                    return
            late = now - began
            if late > step_s or late > SETTLE_S and not any(self.loading.values()):
                if any(self.loading.values()):
                    self.said.append(("slow", f"{step_s:g}"))
                self.loading.clear()
                return

    def goto(self, url: str, step_s: float) -> None:
        host_public(url)
        self.status, was = None, self.page.url
        self.loading.clear()
        self.offered.add(url)
        try:
            self.page.goto(url, wait_until="commit", timeout=400)       # (it goes on loading after that: Stop is heard in between)
        except Exception as e:                           # noqa: BLE001
            if type(e).__name__ != "TimeoutError" and "interrupted" not in str(e):
                raise _No("page") from None
            end = time.monotonic() + step_s              # on a busy PC even the request can take longer than that: until then nothing is still
            while not self.loading and self.status is None and self.page.url == was:
                if time.monotonic() > end:
                    raise _No("page") from None
                self.pause(0.1)
        self.settle(step_s)
        if not self.page.url.startswith("http") or self.status is None and self.page.url == was != url:
            raise _No("page")

    # ---- the steps
    def find(self, number):
        """(frame, what is numbered in it, place, what it is now)"""
        try:
            frame, i = self.at[int(number)]
            all_ = self.docs[frame][0]
            now = all_.evaluate("(all, i) => (" + _FIELD + ")(all, i)", i)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise _No("gone", number=number) from None
        except Exception:                                # noqa: BLE001 - its document is gone
            raise _No("gone", number=number) from None
        if not now:
            raise _No("gone", number=number)
        now["secret"] = now["secret"] or (frame, i) in self.hidden
        return frame, all_, i, now

    def _origins(self, page) -> list[tuple]:
        """(address, where it really comes from) of every document of a page, as Chromium itself has it: a document can say anything of
        itself. One that is shut off from its own site (a sandbox) has no origin."""
        out = self._origins_in(page)
        for f in page.frames[1:]:                        # (Chromium may run a site's frames in a process of their own: those answer for themselves)
            if f.url.startswith("http") and all(u != f.url.partition("#")[0] for u, _ in out):
                try:
                    out += self._origins_in(f)
                except Exception:                        # noqa: BLE001 - it has none of its own, or is gone: it belongs to no site
                    pass
        return out

    def _origins_in(self, target) -> list[tuple]:
        session, got, at = self.ctx.new_cdp_session(target), [], {}
        try:
            session.on("Runtime.executionContextCreated", lambda e: got.append(e["context"]))
            session.send("Runtime.enable")
            todo = [session.send("Page.getFrameTree")["frameTree"]]
            while todo:
                x = todo.pop()
                at[x["frame"]["id"]] = x["frame"]["url"]
                todo += x.get("childFrames") or []
        finally:
            session.detach()
        return [(at.get(x["auxData"].get("frameId")), x["origin"]) for x in got if (x.get("auxData") or {}).get("isDefault")]

    def site_of(self, frame, origins: list | None = None) -> str:
        """The site a document belongs to ("" = none, and nothing is typed there). One rule for every way a document can stand in another:
          - with an address of the web, it belongs to the site of that address, if Chromium says that it comes from there;
          - with any other address (data:, blob:, about:), it belongs to the document around it only if that one can read it. Then that one
            made it. It never belongs to a site just because it stands in one."""
        try:
            origins = self._origins(frame.page) if origins is None else origins
            while True:
                scheme, host = _host_of(frame.url)
                if scheme in ("http", "https"):
                    real = {_host_of(o) for u, o in origins if u == frame.url.partition("#")[0]}
                    return host if real == {(scheme, host)} else ""
                if frame.parent_frame is None or frame.frame_element().evaluate("e => { try { return !!e.contentDocument } catch (x) { return false } }") is not True:
                    return ""
                frame = frame.parent_frame
        except Exception:                                # noqa: BLE001 - it is gone, or on its way
            return ""

    def wants(self, step: dict) -> dict:
        """What typing this step's text would need: the sites it goes to that he has not named or said yes to."""
        frame, _, _, now = self.find(step.get("number"))
        if not (here := self.site_of(frame)):
            raise _No("no site", number=step.get("number"))
        sites = [here] + ([_host_of(now["to"])[1]] if _host_of(now["to"])[0] in ("http", "https") else [])
        return {"secret": now["secret"] or step.get("mine") is True, "label": now["label"], "sites": [x for x in dict.fromkeys(map(bare_host, sites)) if not self.allowed(x)]}

    def hide(self, text: str) -> None:
        """From here on nothing that goes back says this."""
        if text and all(x.text != text for x in self.secrets):
            self.clear |= self.offered if not self.secrets else set()
            self.secrets.append(_Secret(text))

    def judge(self) -> None:
        """What was typed, looked at again: a field can become a password field when it is entered, typed into or left, also in a later call."""
        for x in [*self.earlier, *self.entered.values()]:
            if x["secret"]:
                continue
            try:
                now = x["all"].evaluate(_FIELD, x["i"])
            except Exception:                            # noqa: BLE001 - its document is gone
                now = None
            try:
                x["secret"] = bool(now and now["secret"]) or bool(x["text"]) and x["frame"].evaluate(_HOLDS, x["text"])
            except Exception:                            # noqa: BLE001
                pass
            x["seen"] = x["seen"] or bool(now)
            if x["secret"]:
                self.hide(x["text"])
                if now and now["secret"]:
                    self.hidden.add((x["frame"], x["i"]))

    def type_(self, step: dict, at: int) -> None:
        text = str(step.get("text") or "")
        frame, all_, i, now = self.find(step.get("number"))
        if now["type"] == "file":
            raise _No("file")
        if now["tag"] == "SELECT" or now["type"] in ("checkbox", "radio", "submit", "button", "reset", "image") or not (now["tag"] in ("INPUT", "TEXTAREA") or now["edit"]):
            raise _No("no field", number=step.get("number"))
        if now["off"] or now["fixed"]:
            raise _No("off", number=step.get("number"))
        if len(text) > TYPED_MOST:
            raise _No("long")
        wants = self.wants(step)
        if wants["sites"]:
            raise _No("ask")
        if wants["secret"]:
            self.hide(text)
            if now["secret"]:
                self.hidden.add((frame, i))
        if text and text not in self.typed:              # before it is there: a page can send it at the first letter
            self.typed.append(text)
            self.wrote += addresses_in(text)
            del self.typed[:-200]
        self.entered[at] = {"frame": frame, "all": all_, "i": i, "text": text, "secret": wants["secret"], "seen": False}
        try:
            went = all_.evaluate("(all, [i, text]) => (" + _TYPE + ")([all, i, text])", [i, text])
        except Exception:                                # noqa: BLE001 - never its words: they hold the text
            went = "not taken"
        self.judge()
        if went:
            raise _No(went, number=step.get("number"))

    def press(self, step: dict, tick: bool | None = None) -> None:
        frame, all_, i, now = self.find(step.get("number"))
        if now["off"]:
            raise _No("off", number=step.get("number"))
        if now["type"] == "file":
            raise _No("file")
        if tick is not None:
            if now["type"] not in ("checkbox", "radio") and now["role"] not in ("checkbox", "switch", "radio", "menuitemcheckbox", "menuitemradio"):
                raise _No("no tick", number=step.get("number"))
            if now["on"] == tick:
                return
        self.offered.add(now["href"])
        el = all_.evaluate_handle("(all, i) => all[i]", i).as_element()
        try:
            el.click(timeout=2500, no_wait_after=True)
        except Exception:                                # noqa: BLE001 - something lies over it, or it moves: as a script does it
            try:
                el.evaluate("e => e.click()")
            except Exception:                            # noqa: BLE001
                raise _No("gone", number=step.get("number")) from None
        if tick is not None:
            self.pause(0.1)
            try:
                if self.find(step.get("number"))[3]["on"] != tick:
                    raise _No("no change", number=step.get("number"))
            except _No as e:
                if e.code != "gone":
                    raise

    def choose(self, step: dict) -> None:
        want = " ".join(str(step.get("text") or "").split()).casefold()
        _, all_, i, now = self.find(step.get("number"))
        if now["tag"] != "SELECT":
            raise _No("no list", number=step.get("number"))
        if now["off"]:
            raise _No("off", number=step.get("number"))
        options = all_.evaluate("(all, i) => [...all[i].options].map(o => [o.label.replace(/\\s+/g, ' ').trim(), o.disabled])", i)
        names = [str(x[0]).casefold() for x in options]
        hits = [k for k, x in enumerate(names) if x == want] or [k for k, x in enumerate(names) if want and x.startswith(want)] \
            or [k for k, x in enumerate(names) if want and want in x]
        if not hits or len(hits) > 1 and names[hits[0]] != want or options[hits[0]][1]:
            near = [options[k][0] for k in hits] or [x[0] for x in options]
            raise _No("no choice", choices=[x[:60] for x in near[:40]], more=max(0, len(near) - 40))
        try:
            all_.evaluate_handle("(all, i) => all[i]", i).as_element().select_option(index=hits[0], timeout=4000)
        except Exception:                                # noqa: BLE001
            raise _No("not taken", number=step.get("number")) from None

    def key_(self, step: dict) -> None:
        name = KEYS.get(re.sub(r"[\s_-]", "", str(step.get("text") or "enter")).casefold())
        if not name:                                     # letters are typed, and that has its own rule
            raise _No("no key")
        if step.get("number") not in (None, ""):
            _, all_, i, _ = self.find(step["number"])
            all_.evaluate("(all, i) => all[i].focus()", i)
        self.page.keyboard.press(name)

    def scroll(self, step: dict) -> None:
        if step.get("number") not in (None, ""):
            _, all_, i, _ = self.find(step["number"])
            all_.evaluate("(all, i) => all[i].scrollIntoView({block: 'center'})", i)
            return
        way = str(step.get("text") or "down").strip().casefold()
        self.page.evaluate("way => { const d = document.scrollingElement || document.body, h = innerHeight * 0.9; "
                           "scrollTo(0, way === 'top' ? 0 : way === 'bottom' ? d.scrollHeight : scrollY + (way === 'up' ? -h : h)); }", way)

    def back(self) -> None:
        session = self.ctx.new_cdp_session(self.page)
        try:
            past = session.send("Page.getNavigationHistory")
            i = int(past["currentIndex"]) - 1
            if i >= 0 and str(past["entries"][i]["url"]).startswith("http"):
                session.send("Page.navigateToHistoryEntry", {"entryId": past["entries"][i]["id"]})
                return
        finally:
            session.detach()
        if not self.older:
            raise _No("no back")
        self.page.close()                                # a window of its own: back is the page that opened it

    def wait(self, step: dict, step_s: float) -> None:
        text = " ".join(str(step.get("text") or "2").split())
        if m := re.fullmatch(r"(\d{1,6}(?:\.\d*)?) ?(?:s|sec|secs|seconds?)?", text, re.I):
            seconds, words = float(m[1]), ""
            if seconds > step_s:
                self.said.append(("waited", f"{step_s:g}"))
        else:
            seconds, words = step_s, text.casefold()
        end = time.monotonic() + min(seconds, step_s)
        while time.monotonic() < end:
            if words:
                try:
                    if words in " ".join(self.page.evaluate("() => document.body ? document.body.innerText : ''").split()).casefold():
                        return
                except Exception:                        # noqa: BLE001 - it is moving on
                    pass
            self.pause(min(0.25, max(0.01, end - time.monotonic())))
        if words:
            raise _No("not there", seconds=f"{step_s:g}")

    def step(self, step: dict, step_s: float, at: int = 0) -> None:
        do = str(step.get("do") or "").strip().casefold()
        self.held.clear()
        if do == "type":
            self.type_(step, at)
        elif do in ("press", "tick", "untick"):
            self.press(step, {"tick": True, "untick": False}.get(do))
        elif do == "choose":
            self.choose(step)
        elif do == "key":
            self.key_(step)
        elif do == "scroll":
            self.scroll(step)
        elif do == "back":
            self.back()
        elif do == "wait":
            self.wait(step, step_s)
        else:
            raise _No("unknown")
        if do != "wait":
            self.settle(step_s)
        if self.held:                                    # it stands where it stood: nothing went out
            if not self.page.url.startswith("http") and self.older:              # (a window that was opened for it has nothing in it)
                self.page.close()
                self.follow()
            raise _No("ask", sites=list(dict.fromkeys(bare_host(x) for x, _ in self.held)))

    # ---- what it shows
    def clean(self, text: str, cut: bool = True) -> str:
        """Without a password that was typed, in whatever coding. An address that holds one is cut to its site and path."""
        dim = cut and any(x.dim for x in self.secrets)
        if not text or not self.secrets or not dim and not any(x.said_in(text) or x.find and x.find.search(text) for x in self.secrets):
            return text
        says = lambda x, least=3: any(y.said_in(x, least) for y in self.secrets)  # noqa: E731

        def address(m):
            whole, bare = m[0], re.split(r"[?#]", m[0], maxsplit=1)[0]
            if bare == whole and "/" not in whole or not says(whole) and not (
                    dim and bare != whole and urllib.parse.urljoin(self.page.url, markup.unescape(whole)) not in self.clear):
                return whole
            if not says(bare):
                return bare
            site = re.match(r"[a-z]+://[^/]+", bare, re.I)
            return site[0] + "/" if site and not says(site[0]) else DOTS
        text = "".join(re.sub(r"\S+", address, x) for x in re.split(r'(["<>\n])', text))
        for x in self.secrets:
            text = x.find.sub(DOTS, text) if x.find else text
        return "".join(DOTS if says(x, 6) else x for x in re.split(r'(["<>\n])', text))

    def _read(self, frame, most: int) -> dict:
        """The controls of one document, each with its number."""
        have = self.docs.get(frame)
        try:
            if have:
                have[0].evaluate("all => all.length")
        except Exception:                                # noqa: BLE001 - another document stands there now
            have = None
        if not have:
            self.hidden = {x for x in self.hidden if x[0] != frame}
            have = self.docs[frame] = (frame.evaluate_handle("() => []"), [])
        secret = [have[0].evaluate_handle("(all, i) => all[i]", i) for f, i in self.hidden if f == frame]
        got = frame.evaluate(_CONTROLS, {"all": have[0], "secret": secret, "most": most})
        for x in got["rows"]:
            while len(have[1]) <= x["i"]:
                have[1].append(self.next)
                self.next += 1
            x["n"] = have[1][x["i"]]
            self.at[x["n"]] = (frame, x["i"])
            if x.get("secret"):
                self.hidden.add((frame, x["i"]))
        return got

    def _frames(self) -> list:
        """The page and what is framed in it, but for the small and the hidden."""
        out = [self.page.main_frame]
        for f in self.page.frames:
            if f != self.page.main_frame and len(out) < FRAMES_MOST:
                try:
                    box = f.frame_element().bounding_box()
                    if box and box["width"] >= 60 and box["height"] >= 30:
                        out.append(f)
                except Exception:                        # noqa: BLE001 - gone meanwhile
                    pass
        return out

    def view(self, shot: bool, step_s: float) -> dict:
        end = time.monotonic() + step_s
        while True:
            self.follow()
            try:
                return self._view(shot)
            except (Refused, _Stopped):
                raise
            except Exception:                            # noqa: BLE001 - it moved on while it was read
                if time.monotonic() > end:
                    raise _No("page") from None
                self.pause(0.3)

    def _view(self, shot: bool) -> dict:
        url = self.page.url
        if not url.startswith("http"):
            return {"url": "", "title": "", "text": "", "html": "", "controls": [], "forms": [], "links": {}, "status": None}
        host_public(url)                                 # a refused page gives nothing back
        frames, rows, forms, links, texts, origins = self._frames(), [], [], {}, [], self._origins(self.page)
        self.docs = {f: d for f, d in self.docs.items() if f in self.page.frames or any(f in p.frames for p in self.older)}
        self.at = {}
        for f in frames:
            main = f == self.page.main_frame
            try:
                got = self._read(f, CONTROLS_MOST + LINKS_MOST - len(rows))
            except Exception:                            # noqa: BLE001
                if main:
                    raise
                continue
            base, here = len(forms), bare_host(self.site_of(f, origins))
            for x in got["forms"]:
                to = _host_of(x["to"])
                forms.append({"name": x["name"], "to": bare_host(to[1]) if to[0] in ("http", "https") and bare_host(to[1]) != here else ""})
            for x in got["rows"]:
                x["form"] = base + x["form"] if x["form"] >= 0 else -1
                if x["kind"] == "link" and main:
                    links.setdefault(x["href"], x["n"])
                else:
                    x.pop("href", None)
                    rows.append(x)
            texts.append(got["text"] if main else f"[Framed: {here or 'no site'}]\n{got['text'][:20_000]}" if got["text"].strip() else "")
        rows.sort(key=lambda x: x["rank"])               # (each keeps its order on the page)
        html = self.page.content()[:HTML_CAP]
        text = "\n\n".join(x for x in texts if x.strip())
        host_public(self.page.url)                       # it may have moved on while it was read
        if self.page.url != url:
            raise RuntimeError("moved on")
        self.offered = set(links) | {self.page.url}
        lines = [x for x in (" ".join(y.split()) for y in text.split("\n")) if x]
        out = {"url": url, "title": (self.page.title() or "")[:300], "text": text[:TEXT_CAP], "html": html, "links": links, "status": self.status,
               "controls": rows[:CONTROLS_MOST], "forms": forms, "more": max(0, len(rows) - CONTROLS_MOST)}
        was, spot = self.before, url.partition("#")[0]
        if was and was[0] == spot:
            out["new"] = "\n".join(x for x in lines if x not in was[1])[:TEXT_CAP]
            out["new_links"] = [x for x in links if x not in was[2]]
        self.before = (spot, set(lines), set(links))
        self.judge()
        for k in ("url", "title", "text", "html", "new"):
            if k in out:
                out[k] = self.clean(out[k])
        out["controls"] = [{k: self.clean(v) if isinstance(v, str) else [self.clean(c) for c in v] if k == "choices" else v for k, v in x.items()} for x in out["controls"]]
        out["forms"] = [{k: self.clean(v) for k, v in x.items()} for x in forms]
        out["links"], out["new_links"] = {self.clean(k): v for k, v in links.items()}, [self.clean(x) for x in out.get("new_links", [])]
        if shot:
            out.update(self._shot(self.clean(text, False) != text))
        return out

    def _shot(self, tells: bool) -> dict:
        if tells:                                        # the page itself shows a password in its words
            return {"no_picture": True}
        hidden = [self.docs[f][0].evaluate_handle("(all, i) => all[i]", i) for f, i in self.hidden if f in self.docs]
        dots = "(e, on) => { if (e && e.style) e.style.webkitTextSecurity = on ? 'disc' : ''; }"
        for e in hidden:
            e.evaluate(dots, True)
        try:
            img = self.page.screenshot(type="jpeg", quality=75, timeout=15_000)
        finally:
            for e in hidden:
                e.evaluate(dots, False)
        return {"image_base64": base64.b64encode(img).decode()} if len(img) <= SHOT_CAP else {"no_picture": True}


LIVE: dict[str, _Live] = {}                              # chat and mode -> its page
WENT: dict[str, str] = {}                                # why a chat's page was closed, for when it is asked for again: "idle", "many", "lost"
DOOMED: list[_Live] = []                                 # out of reach already, for the worker to close
RUNS: dict[str, tuple[str, threading.Event]] = {}        # a call under way -> (its chat and mode, its Stop)
STOPPED: list[str] = []                                  # calls that were stopped, also one that was not here yet
PAGES = threading.RLock()


def _gone(key: str, why: str = "") -> None:
    with PAGES:
        live = LIVE.pop(key, None)
        WENT.pop(key, None)
        if live:
            live.dead = True
            DOOMED.append(live)
            if why:
                WENT[key] = why
                while len(WENT) > CALLS_KEPT:
                    WENT.pop(next(iter(WENT)))


def close_pages(keys=None, chats=()) -> int:
    """Out of reach from this moment on, whatever is under way in them: `keys`, and all of `chats` whatever their mode."""
    with PAGES:
        mine = {k for k in {*LIVE, *WENT, *(k for k, _ in RUNS.values())} if k in (keys or ()) or k.rpartition("|")[0] in chats}
        for key, stop in RUNS.values():
            if key in mine:
                stop.set()
        for k in mine:
            _gone(k)
        return len(mine)


def _lost() -> None:
    with PAGES:
        for k in list(LIVE):
            _gone(k, "lost")


def _tidy() -> None:
    """On the worker, between its jobs: pages nobody used for a while, and those that were given up."""
    with PAGES:
        for k, x in list(LIVE.items()):
            if time.monotonic() - x.used > x.idle:
                _gone(k, "idle")
        gone, DOOMED[:] = DOOMED[:], []
    for x in gone:
        x.close()


def act(key: str, ident: str, url: str, steps: list, typing: list, wrote: list, shot: bool, idle_s: float, most: int, step_s: float) -> dict:
    """Opens an address in the chat's page, takes steps in it, and says what it shows after them. Ends at the first that fails."""
    stop = threading.Event()
    with PAGES:
        if ident in STOPPED:
            return {"ok": False, "stopped": True}
        RUNS[ident] = (key, stop)
    limit = 30 + step_s * (len(steps) + bool(url)) * 1.5

    def job(browser) -> dict:
        with PAGES:
            live, why = LIVE.get(key), WENT.get(key, "")
            if stop.is_set():
                raise _Stopped
            new = live is None
            if new and not url:
                return {"ok": True, "none": True, "why": why}
            if new:
                for k in sorted(LIVE, key=lambda k: LIVE[k].used)[:max(0, len(LIVE) + 1 - most)]:
                    _gone(k, "many")
                live = LIVE[key] = _Live(key)
                WENT.pop(key, None)
            live.used = time.monotonic()                 # (in use again: it does not end as idle now)
        _tidy()
        live.earlier, live.entered = [*live.earlier, *live.entered.values()][-STEPS_MOST:], {}
        live.stop, live.idle, live.typing, live.wrote, live.said = stop, idle_s, typing, [y for x in wrote for y in addresses_in(x)] + (live.wrote if live.typed else []), []
        out: dict = {"ok": True, "done": 0, "typed": [], "secret": []}

        def kinds() -> None:                             # a text for an ordinary field may be kept, one for a password never
            live.judge()
            out["typed"], out["secret"] = [], []
            for i, step in enumerate(steps):
                if step.get("do") != "type":
                    continue
                try:
                    x = live.entered.get(i) or {**live.wants(step), "seen": True}
                except _No:                              # what field it is is not known
                    x = {"secret": step.get("mine") is True, "seen": False}
                if x["secret"] or x["seen"]:
                    out["secret" if x["secret"] else "typed"].append(i)
        try:
            if new:
                live.open(browser)
            live.follow()
            try:
                if url:
                    live.goto(url, step_s)
                for i, step in enumerate(steps):
                    try:
                        live.step(step, step_s, i)
                    except (_No, _Stopped, Refused):
                        raise
                    except Exception:                    # noqa: BLE001 - never its words: they may hold what was typed
                        raise _No("failed") from None
                    finally:
                        live.judge()
                    out["done"] = i + 1
            except _No as e:
                out["failed"] = {"code": e.code, **e.more}
                if e.code == "ask":
                    out["asks"] = _asks(live, steps[out["done"]:], e.more.get("sites") or [], out["done"])
                if e.code == "page" and new:             # nothing was opened: nothing stays
                    _gone(key)
                    return out
            if live.dead:
                raise _Stopped
            kinds()                                      # (before it is shown: from here on a password is known as one)
            if "choices" in (out.get("failed") or {}):
                out["failed"]["choices"] = [live.clean(x) for x in out["failed"]["choices"]]
            out.update(live.view(shot, step_s))
            kinds()
            out["said"] = [(code, live.clean(words)) for code, words in live.said][-12:]
            return out
        except _No:
            return {**out, "failed": out.get("failed") or {"code": "page"}}
        except Refused:                                  # it ended inside: nothing of it is given back, and it does not stay
            _gone(key)
            raise
        finally:
            live.used = time.monotonic()
            live.stop = threading.Event()
    try:
        return BROWSER.do(job, timeout=limit, stop=stop)
    except _Stopped:
        return {"ok": False, "stopped": True}
    except Refused as e:
        return {"ok": False, "stopped": True} if stop.is_set() else {"ok": False, "error": str(e)}
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": type(e).__name__}
    finally:
        with PAGES:
            RUNS.pop(ident, None)


def _asks(live: _Live, steps: list, sites: list, at: int) -> list[dict]:
    """What he has to be asked about: every text this call still wants to type, with the sites it would go to. `there`: is its field on
    the page yet? What he is shown of it is not decided here: the page has a say in what its fields are."""
    out = []
    for i, step in enumerate(steps):
        if step.get("do") == "type":
            try:
                out.append({"step": at + i, "there": True, "sites": live.wants(step)["sites"]})
            except _No:
                out.append({"step": at + i, "there": False, "sites": []})
    for site in sites:                                   # a form that was held: it goes to these
        out.append({"step": -1, "there": True, "sites": [site], "typed": list(dict.fromkeys(t for x, texts in live.held if bare_host(x) == site for t in texts))})
    return out


def _turned_away(request: dict, status: int, to: str) -> bool:
    """Is a page that was answered with another address held back? Asked of the chat whose page asked for it, or of all if that is not known."""
    with PAGES:
        lives = [x for x in LIVE.values() if not x.dead]
    try:
        to = urllib.parse.urljoin(request["url"], to)
        return any([x.turned(request, status, to) for x in [y for y in lives if any(r.url == request["url"] for r in list(y.loading))] or lives])
    except Exception:                                    # noqa: BLE001 - an address nobody can read
        return any(x.typed for x in lives)


def _page(path: str, args: dict) -> dict:
    """The requests about pages that stay open."""
    if path == "/page/stop":
        ident = str(args.get("id") or "")
        with PAGES:
            STOPPED.append(ident)
            del STOPPED[:-CALLS_KEPT]
            if ident in RUNS:
                RUNS[ident][1].set()
        return {"ok": True}
    if path == "/page/close":
        return {"ok": True, "closed": close_pages(chats=[str(x) for x in args.get("chats") or []])}
    key, ident = str(args.get("chat") or ""), str(args.get("id") or "")
    if not key or not ident:
        return {"ok": False, "error": "no chat"}
    BROWSER.start()
    number = lambda k, usual, lo, hi: max(lo, min(hi, float(args.get(k) or usual)))  # noqa: E731
    texts = lambda k: [str(x) for x in args.get(k) or []][:500]  # noqa: E731
    return act(key, ident, str(args.get("url") or "").strip(), [x for x in args.get("steps") or [] if isinstance(x, dict)][:STEPS_MOST], texts("typing"),
               texts("wrote"), bool(args.get("picture")), number("idle_s", 900, 1, 86_400), int(number("most", 3, 1, 20)), number("step_s", 15, 1, 60))


# ---------------------------------------------------------------- the local HTTP service
REFUSED_S, REFUSED_MAX = 1.0, 2 ** 20                   # how long, and how much, a refused caller may still send into nothing


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):                           # no console spam
        pass

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:                                # noqa: BLE001
            pass

    def _refuse(self, why: str) -> bool:
        """The refusal, and then what the caller still sends is thrown away unread, REFUSED_S and REFUSED_MAX at most: closed with that
        still coming in, Windows cuts the connection and the refusal is lost with it."""
        self._send(403, {"ok": False, "error": why})
        until, left = time.monotonic() + REFUSED_S, REFUSED_MAX
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while left > 0 and (wait := until - time.monotonic()) > 0:
                self.connection.settimeout(wait)
                if not (got := self.rfile.read1(65536)):
                    break
                left -= len(got)
        except OSError:                                  # (gone already, or slow)
            pass
        return False

    def _allowed(self) -> bool:
        client = (self.client_address[0] or "").split("%")[0]
        self.close_connection = True                     # until it is let in: a refused request's body is never read as the next one
        try:
            if not ipaddress.ip_address(client).is_loopback:
                return self._refuse("this service answers only the local machine")
        except ValueError:
            return self._refuse("this service answers only the local machine")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "::1", "localhost") or self.headers.get("Origin") is not None:
            return self._refuse("refused")
        return True

    def _keyed(self) -> bool:
        given = self.headers.get_all("X-Fixer-Key") or []
        if KEY and len(given) == 1 and hmac.compare_digest(given[0].encode("utf-8", "replace"), KEY.encode()):
            return True
        return self._refuse("refused")

    def do_GET(self):
        if not self._allowed():
            return
        nonce = self.headers.get("X-Fixer-Nonce")
        if KEY and nonce and self.path == "/health":
            self._send(200, {"proof": hmac.new(KEY.encode(), nonce[:200].encode("utf-8", "replace"), hashlib.sha256).hexdigest()})
            return
        if not self._keyed():
            return
        if self.path.startswith("/health"):
            self._send(200, {"ok": True, "browser_error": BROWSER.error, "port": PORT})
            return
        self._send(404, {"ok": False, "error": "unknown path"})

    def do_POST(self):
        if not self._allowed() or not self._keyed():
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            args = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except (ValueError, json.JSONDecodeError):
            self._send(400, {"ok": False, "error": "bad JSON body"})
            return
        path = self.path.split("?")[0].rstrip("/")
        if path in ("/page", "/page/stop", "/page/close"):
            self._send(200, _page(path, args if isinstance(args, dict) else {}))
            return
        url = str(args.get("url") or "").strip()
        tmo = max(1000, min(NAV_TIMEOUT_MAX_MS, int(args.get("timeout_ms") or NAV_TIMEOUT_MS)))
        try:
            BROWSER.start()
            if path == "/render":
                out = render(url, str(args.get("wait") or "load"), tmo)
            elif path == "/screenshot":
                out = screenshot(url, bool(args.get("full_page")), tmo)
            elif path == "/dom":
                out = dom(url, str(args.get("selector") or ""), bool(args.get("all")), str(args.get("attr") or ""), tmo)
            else:
                self._send(404, {"ok": False, "error": "unknown path"})
                return
            self._send(200, out)
        except Refused as e:
            self._send(200, {"ok": False, "error": str(e)})
        except Exception as e:                           # noqa: BLE001
            self._send(200, {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False                          # on Windows "reuse" would let another program share the port
    daemon_threads = True


def serve() -> int:
    global KEY
    line = sys.stdin.readline(4096).split()            # its key, then the VPN's door: port and key
    KEY = line[0] if line else ""
    if len(line) != 3 or len(KEY) < 32 or not line[1].isdigit():
        KEY = ""
        print("no key on stdin; not starting", file=sys.stderr)
        return 2
    import fixer_tunnel                                # 12-27: with the VPN on, this program goes out through the server's door only
    fixer_tunnel.child(int(line[1]), line[2])
    BROWSER.start()
    srv = _Server((HOST, PORT), _Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def selftest() -> int:
    """Render a few public pages and print the result. Exit 0 only if every one came back with HTML."""
    import fixer_secure
    if fixer_secure.vpn_on(os.environ.get("FIXER_HOME", r"D:\FixerDesktop")):   # run by hand it has no door: nothing is loaded
        print("FAIL: the VPN is on; turn it off to run this")
        return 1
    BROWSER.start()
    if BROWSER.error:
        print("FAIL:", BROWSER.error)
        return 1
    sites = ["https://example.com", "https://www.google.com", "https://duckduckgo.com"]
    bad = 0
    for u in sites:
        try:
            t0 = time.monotonic()
            r = render(u)
            dt = time.monotonic() - t0
            ok = bool(r.get("ok")) and (r.get("html_chars") or 0) > 500
            bad += 0 if ok else 1
            print(f"{'ok ' if ok else 'BAD'} {u}  status={r.get('status')}  "
                  f"html={r.get('html_chars')}  text={r.get('text_chars')}  title={r.get('title','')[:60]!r}  {dt:.1f}s")
            if not ok and r.get("error"):
                print("     error:", r["error"])
        except Exception as e:                           # noqa: BLE001
            bad += 1
            print(f"BAD {u}  {type(e).__name__}: {str(e)[:200]}")
    # the guard must refuse the inside of the network
    for u in ("http://127.0.0.1:3000/health", "http://10.1.2.3:8088/", "http://localhost/"):
        try:
            host_public(u)
            print(f"BAD guard let through {u}")
            bad += 1
        except Refused:
            print(f"ok  guard refused {u}")
    print("SELFTEST", "PASS" if not bad else f"FAIL ({bad})")
    return 0 if not bad else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    raise SystemExit(serve())
