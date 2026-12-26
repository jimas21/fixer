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

Nothing is kept: each request gets a fresh browser context, closed when the request ends.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import queue
import select
import socket
import socketserver
import sys
import threading
import time
import urllib.parse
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
    return (parts.scheme or "").lower(), (parts.hostname or "").strip().strip("[]").rstrip(".").lower()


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


def _launch(port: int) -> dict:
    """How Chromium is started. "<-loopback>": it otherwise goes straight to 127.0.0.1, past the proxy. WebRTC would go round a
    proxy too, so it is off (also in _new_context)."""
    return {"headless": True, "chromium_sandbox": True, "proxy": {"server": f"http://127.0.0.1:{port}", "bypass": "<-loopback>"},
            "args": ["--disable-gpu", "--mute-audio", "--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", *QUIET]}


# ---------------------------------------------------------------- the browser, driven on one worker thread
# Playwright's sync objects must be used on the thread that made them, so all browser work runs on a single worker and
# HTTP handlers hand it jobs over a queue. One page at a time is plenty for an assistant and keeps memory flat.
class _Browser:
    def __init__(self):
        self.jobs: "queue.Queue[tuple]" = queue.Queue()
        self.ready = threading.Event()
        self.error: str | None = None
        self.started = False
        self.lock = threading.Lock()

    def start(self) -> None:
        with self.lock:
            if self.started:
                return
            self.started = True
            threading.Thread(target=self._worker, name="browser", daemon=True).start()
        self.ready.wait(120)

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
                browser = pw.chromium.launch(**launch)
                self.ready.set()
                while True:
                    fn, done = self.jobs.get()
                    if fn is None:
                        break
                    try:
                        done(("ok", fn(browser)))
                    except Exception as e:               # noqa: BLE001
                        done(("err", e))
                browser.close()
        except Exception as e:                           # noqa: BLE001
            self.error = self.error or f"the browser couldn't start ({type(e).__name__}: {str(e)[:200]})"
            self.ready.set()

    def do(self, fn, timeout: float = 60):
        """Run fn(browser) on the worker; return its result or raise what it raised."""
        if self.error:
            raise Refused(self.error)
        box: "queue.Queue" = queue.Queue(maxsize=1)
        self.jobs.put((fn, box.put))
        try:
            kind, val = box.get(timeout=timeout)
        except queue.Empty:
            raise Refused("the browser took too long") from None
        if kind == "err":
            raise val
        return val


BROWSER = _Browser()


def _new_context(browser):
    ctx = browser.new_context(
        accept_downloads=False, service_workers="block",
        viewport={"width": 1366, "height": 900}, locale="en-US", ignore_https_errors=False,
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"))

    def _guard(route):
        try:
            allowed = _request_allowed(route.request.url)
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


# ---------------------------------------------------------------- the local HTTP service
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

    def _allowed(self) -> bool:
        client = (self.client_address[0] or "").split("%")[0]
        self.close_connection = True                     # until it is let in: a refused request's body is never read as the next one
        try:
            if not ipaddress.ip_address(client).is_loopback:
                self._send(403, {"ok": False, "error": "this service answers only the local machine"})
                return False
        except ValueError:
            self._send(403, {"ok": False, "error": "this service answers only the local machine"})
            return False
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "::1", "localhost") or self.headers.get("Origin") is not None:
            self._send(403, {"ok": False, "error": "refused"})
            return False
        return True

    def _keyed(self) -> bool:
        given = self.headers.get_all("X-Fixer-Key") or []
        if KEY and len(given) == 1 and hmac.compare_digest(given[0].encode("utf-8", "replace"), KEY.encode()):
            return True
        self._send(403, {"ok": False, "error": "refused"})
        return False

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
    KEY = sys.stdin.readline(4096).strip()
    if len(KEY) < 32:
        KEY = ""
        print("no key on stdin; not starting", file=sys.stderr)
        return 2
    BROWSER.start()
    srv = _Server((HOST, PORT), _Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def selftest() -> int:
    """Render a few public pages and print the result. Exit 0 only if every one came back with HTML."""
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
