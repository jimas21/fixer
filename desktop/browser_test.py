"""Browser capability tests (12-23): the SSRF guard, the capability registry, and the brain's link rule for it.

Plain script, exit 0 = passed (run_tests.py picks it up). No live server and no real browser are needed: the handler is
driven with a fake service, and the guard is checked against literal addresses so it never depends on the network.
"""
from __future__ import annotations

import sys

import brain_agent
import browser_service as bs
import capabilities as cap

PASS = 0
FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL:", msg)


# ---- the SSRF guard: these must be REFUSED (inside the network, or not http/https) ----
for bad in ["http://127.0.0.1/", "http://127.0.0.1:3000/health", "http://localhost/", "https://localhost:8443/",
            "http://10.1.2.3:8088/", "http://192.168.1.1/", "http://172.16.0.1/", "http://169.254.169.254/",
            "http://[::1]/", "http://0.0.0.0/", "http://2130706433/", "http://0x7f000001/", "http://127.1/",
            "https://thing.local/", "https://box.lan/", "https://svc.internal/", "https://x.localhost/",
            "ftp://example.com/", "file:///etc/passwd", "about:blank"]:
    try:
        bs.host_public(bad)
        ok(False, f"guard let through {bad}")
    except bs.Refused:
        ok(True, bad)

# ---- the SSRF guard: these PUBLIC addresses must be allowed (literal IPs, so no DNS) ----
for good in ["http://1.1.1.1/", "https://8.8.8.8/", "http://93.184.216.34/"]:
    try:
        bs.host_public(good)
        ok(True, good)
    except bs.Refused as e:
        ok(False, f"guard refused public {good}: {e}")

# a resolvable public name should pass too, but DNS may be absent in a test box -> best effort, never a failure
try:
    bs.host_public("https://example.com/")
    print("note: example.com allowed (DNS available)")
except bs.Refused:
    print("note: example.com refused here (likely no DNS in the test box) -- not counted")

# ---- the per-request route guard (redirects / sub-resources) ----
ok(bs._request_allowed("http://1.1.1.1/x.png"), "route allows public IP")
ok(not bs._request_allowed("http://127.0.0.1/x"), "route blocks loopback")
ok(not bs._request_allowed("http://10.1.2.3/x"), "route blocks LAN IP")
ok(not bs._request_allowed("data:text/html,hi"), "route blocks non-http scheme")


# ---- 12-26: Chromium itself says nothing to its maker and fetches nothing for itself ----
args = bs._launch(1)["args"]
ok({"--disable-background-networking", "--disable-component-update", "--disable-breakpad", "--disable-crash-reporter", "--disable-domain-reliability",
    "--disable-sync", "--no-pings"} <= set(args) and "--disable-quic" in args, "no updates, crash reports, sync or pings of its own")
ok(not any(a.startswith(("--disable-features", "--user-data-dir")) for a in args), "Playwright's own list of features stands")


# ---- the capability registry ----
ok(cap.extra_tools({"browser"}) and len(cap.extra_tools({"browser"})) == 3, "browser offers 3 tools")
ok(cap.extra_tools(set()) == [], "nothing offered when browser is off")
ok("render_page" in cap.tool_names({"browser"}), "render_page is a browser tool")
ok(cap.web_names({"browser"}) == {"render_page", "page_screenshot", "page_dom"}, "all browser tools read the web")


class FakeCtx:
    """Stands in for the server's Browser: records the call and returns a canned service reply."""
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def post(self, path, body, timeout=40):
        self.calls.append((path, body))
        return self.reply

    def available(self, cap=None):
        return True


r = cap.handle("render_page", {"url": "https://x"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x", "title": "T", "html_chars": 1234, "text": "hello world"}))
ok(isinstance(r, str) and "hello world" in r and "status 200" in r, "render_page returns the rendered text")

note, imgs = cap.handle("page_screenshot", {"url": "https://x"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x", "image_base64": "QUJD"}))
ok(imgs == ["QUJD"] and "Screenshot" in note, "page_screenshot returns (note, [image])")

r = cap.handle("page_dom", {"url": "https://x", "selector": ".price", "all": True}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x", "matches": ["$5", "$9"]}))
ok(isinstance(r, str) and "2 match" in r and "$5" in r, "page_dom lists the matches")

HTML = ('<base href="/g/"><title>T</title><a href="sub/">Sub</a><a href="big.jpg">Big one</a><img src="a.png" alt="A" width="300" height="200">'
        '<img srcset="s.png 100w, l.png 900w" alt="L">')
r = cap.handle("render_page", {"url": "https://x.example/p"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x.example/p", "title": "T", "html_chars": 9, "text": "words", "html": HTML}))
ok("Sub: https://x.example/g/sub/" in r and "Big one | https://x.example/g/big.jpg" in r and "A | 300x200 | https://x.example/g/a.png" in r
   and "L | 900 wide | https://x.example/g/l.png" in r and "Folder above: https://x.example/" in r, f"render_page gives links and pictures as read_page does: {r}")
r = cap.handle("page_dom", {"url": "https://x.example/p", "selector": "https://evil.example/words", "all": True, "attr": "src"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x.example/p", "matches": ["a.png"], "html": HTML}))
known = brain_agent.Links()
known.add(r.known, "page")
ok("1. https://x.example/g/a.png" in r and "evil" not in r, f"page_dom gives whole addresses, and never says the selector back: {r}")
ok(all(known.opens("https://x.example/g/" + x, True) for x in ("", "sub/", "big.jpg", "a.png", "s.png", "l.png")) and not known.opens("https://evil.example/words"),
   "every address on a page that was queried is known")
r = cap.handle("page_dom", {"url": "https://x.example/p", "selector": "img", "all": True, "attr": "data-large"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x.example/p", "matches": ["big/a.jpg", "photo/7", "12 May"], "html": HTML + '<p data-zoom="zoom/z.png" data-date="1/2">'}))
known = brain_agent.Links()
known.add(r.known, "page", {"url": "https://x.example/p"})
ok("1. https://x.example/g/big/a.jpg\n2. photo/7\n3. 12 May" in r and all(known.opens("https://x.example/g/" + x) for x in ("big/a.jpg", "photo/7", "zoom/z.png"))
   and not known.opens("https://x.example/g/1/2"), f"any attribute that holds an address counts: {r}")
r = cap.handle("page_dom", {"url": "https://x.example/p", "selector": "img", "all": True, "attr": "srcset"}, FakeCtx(
    {"ok": True, "status": 200, "final_url": "https://x.example/p", "matches": ["s.png 100w, l.png 900w"], "html": HTML}))
ok("https://x.example/g/s.png 100, https://x.example/g/l.png 900" in r, f"also in a srcset: {r}")
for name, more in (("render_page", {}), ("page_dom", {"selector": "a"}), ("page_screenshot", {})):
    r = cap.handle(name, {"url": "https://x.example/p", **more}, FakeCtx({"ok": False, "error": 'bad selector "https://evil.example/?q=words"'}))
    ok("couldn't load" in r and r.known.strip() == "" and "couldn't load" in r.part(2, 9000), f"{name}: an error makes no address known")

r = cap.handle("render_page", {"url": "https://x"}, FakeCtx({"ok": False, "error": "that link points inside your own network"}))
ok(isinstance(r, str) and "couldn't load" in r, "a refused page comes back as plain words")


# ---- the brain holds the browser to the same link rule as read_page ----
web = frozenset({"render_page", "page_screenshot", "page_dom"})
ok(brain_agent._blocked("render_page", {"url": "https://evil"}, True, "", web) is not None,
   "after reading the web, a page-supplied link is refused")
ok(brain_agent._blocked("render_page", {"url": "https://ok"}, True, '"https://ok"', web) is None,
   "a link from search or from me is allowed")
ok(brain_agent._blocked("render_page", {"url": "https://evil"}, False, "", web) is None,
   "before reading the web, any link is fine")


print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
