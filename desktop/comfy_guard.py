"""Starts ComfyUI with a key check and a Host check in front of every page it serves (11-18, key 12-24).

The key (12-24): any program on this PC could read the queue, the history (the words of a picture), the photo being edited
and the live previews, or run jobs, because ComfyUI has no password. Now every request needs the header X-Fixer-Key with a
key made for this one start. It arrives as one line of JSON on stdin, {"key": "...", "args": [...]}, together with the flags
that name private folders, so neither shows in the process list; stdin is closed to ComfyUI after that. One page answers
without the key: GET /fixer-proof?n=<text> gives HMAC-SHA256(key, text), so Fixer can tell this ComfyUI from another program
on the port before it sends the key.

Why: ComfyUI's own browser guard only compares Host with Origin. A web page using DNS rebinding (its own hostname
re-pointed at 127.0.0.1) passes that, because both are its hostname; it could then read live previews, the photo being
edited, prompts from /queue and /history, and queue or stop jobs. This refuses any request whose Host is not this
machine's loopback name with ComfyUI's own port: 127.0.0.1, localhost or [::1] (case-insensitive, one trailing dot
allowed). Everything else, a missing Host included, gets a bare 403 with no body.

Fixer starts it in place of main.py, with the same interpreter (ComfyUI's own .venv python, "-s"), the same flags and
cwd = the ComfyUI folder:

    <comfyui>\\.venv\\Scripts\\python.exe -s <root>\\comfy_guard.py --listen 127.0.0.1 --port <port> ...

It imports none of ComfyUI's modules itself (main.py has set-up that must run before they load). It only reads
--port, wraps aiohttp's web.Application.__init__ so every Application made in this process gets the Host check as its
FIRST middleware (the WebSocket handshake at /ws and sub-applications go through it too), and then runs main.py so it
sees exactly what "python -s main.py ..." would give it: __name__ == "__main__", __file__ and sys.argv[0] = the
absolute main.py path, sys.path[0] = the ComfyUI folder, the flags unchanged. If it cannot do its job it exits with
a non-zero code before ComfyUI starts: never a silent unguarded start.

12-25: one page of Fixer's own, POST /fixer-card {"card": bool, "leave_free_mib": int}, behind the same key and Host
check. ComfyUI's /free takes a model off the card and drops its RAM copy in one step; this does the two apart, on
ComfyUI's worker thread between jobs (it wraps that one queue's get_flags): "card" moves every model off the card and
keeps its RAM copy, and RAM copies go, oldest first, only while less than "leave_free_mib" of RAM is free. It takes
ComfyUI's modules from sys.modules; an error there becomes ComfyUI's own unload. It answers numbers only, logs nothing.
"""
import asyncio
import concurrent.futures
import hashlib
import hmac
import json
import os
import runpy
import sys
import threading

LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
URL_HOSTS = ("127.0.0.1", "localhost", "::1")      # the same names as yarl gives them back (no brackets)
EXIT_NO_PORT, EXIT_NO_AIOHTTP, EXIT_NOT_PATCHED, EXIT_NO_MAIN, EXIT_NO_KEY = 64, 65, 66, 67, 68
PROOF_PATH = "/fixer-proof"
CARD_PATH, CARD_FLAG = "/fixer-card", "fixer_card"
_ORDERS = []                                           # (card, leave_free bytes, answer) waiting for the worker
_ORDERS_LOCK = threading.Lock()


NET: list = []          # Fixer's folder, when the line says it: the VPN's wall goes on before ComfyUI's first line


def handed_over(stream):
    """(key, extra flags) from the one line on stdin; (None, []) when there is no usable key."""
    try:
        d = json.loads(stream.readline(65536))
        key, args = d["key"], d.get("args") or []
        if isinstance(d.get("net"), str):
            NET[:] = [d["net"]]
        if isinstance(key, str) and len(key) >= 32 and key.isascii() and all(isinstance(a, str) for a in args):
            return key, list(args)
    except Exception:                                  # noqa: BLE001
        pass
    return None, []


def proof(key, nonce):
    return hmac.new(key.encode(), nonce.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def port_from(argv):
    """The value of --port (also --port=N), as a 1..65535 int; None when it is missing or not a number."""
    val = None
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            val = argv[i + 1]
        elif a.startswith("--port="):
            val = a.split("=", 1)[1]
    try:
        n = int(val)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 65536 and str(n) == str(val).strip() else None


def host_ok(host, port):
    """True only for 127.0.0.1, localhost or [::1] followed by exactly ':<port>' (case-insensitive; one trailing dot
    allowed on the name). Anything else, a missing or empty Host included, is False."""
    if not host or not isinstance(host, str) or any(c.isspace() for c in host):
        return False
    host = host.lower()
    name, sep, p = host.rpartition(":")
    if not sep or p != str(int(port)):
        return False
    if name.endswith("."):
        name = name[:-1]
    return name in LOOPBACK


def _url_ok(request, port):
    """The request line may be an absolute URL (it then overrides the Host header in aiohttp's request.url): it must
    name the same loopback host and port too."""
    try:
        u = request.url
        h = (u.host or "").lower()
        if h.endswith("."):
            h = h[:-1]
        return h in URL_HOSTS and u.port == port
    except Exception:                                  # noqa: BLE001  (an unparseable target is refused)
        return False


def _off_card(mm, card, leave_free):
    """On ComfyUI's worker thread, between jobs. `card`: every model leaves the card and keeps its RAM copy (/free drops
    both). `leave_free`: bytes of RAM that must stay free; short of that, RAM copies go too, the model used longest ago
    first."""
    import psutil                                      # ComfyUI needs it itself
    held, seen = [], set()
    for lm in mm.current_loaded_models:                # newest first
        p = lm.model
        if p is not None and p.is_dynamic() and id(p.model) not in seen:
            seen.add(id(p.model))
            held.append(p)
    if card:
        for p in held:
            p.partially_unload(None, 1e32)
        keep = [lm for lm in mm.current_loaded_models if lm.model is not None and lm.model.is_dynamic()]
        for device in mm.get_all_torch_devices():
            mm.free_memory(1e30, device, keep_loaded=keep)     # any other kind of model: ComfyUI's own unload
        mm.soft_empty_cache()
    short = leave_free - psutil.virtual_memory().available
    for p in reversed(held):
        if short <= 0:
            break
        short -= p.partially_unload_ram(short)
    return {"done": True, "ram_mib": int(sum(p.loaded_ram_size() for p in held) / 2 ** 20)}


def _listen(q, mm):
    """The worker reads its flags only while no job runs: that is where an order is carried out."""
    real = q.get_flags
    if getattr(real, "_fixer", False):
        return

    def get_flags(reset=True):
        flags = real(reset)
        if not reset or not flags.pop(CARD_FLAG, None):
            return flags
        with _ORDERS_LOCK:
            orders, _ORDERS[:] = list(_ORDERS), []
        said = {"done": False, "ram_mib": 0}
        if orders and not (flags.get("unload_models") or flags.get("free_memory")):   # a full unload wins
            try:
                said = _off_card(mm, any(o[0] for o in orders), max(o[1] for o in orders))
            except Exception:                          # noqa: BLE001
                flags["unload_models"] = True          # ComfyUI's own unload instead, as before
        for *_, answer in orders:
            if not answer.done():
                answer.set_result(said)
        return flags

    get_flags._fixer = True
    q.get_flags = get_flags


async def _card_order(web, request, wait=5.0):
    server, mm = sys.modules.get("server"), sys.modules.get("comfy.model_management")
    q = getattr(getattr(getattr(server, "PromptServer", None), "instance", None), "prompt_queue", None)
    if q is None or mm is None:
        return web.Response(status=404)
    try:
        body = await request.json()
        card, leave = body["card"], body["leave_free_mib"]
        ok = isinstance(card, bool) and type(leave) is int and 0 <= leave <= 1048576
    except Exception:                                  # noqa: BLE001
        ok = False
    if not ok:
        return web.Response(status=400)
    _listen(q, mm)
    answer = concurrent.futures.Future()
    with _ORDERS_LOCK:
        _ORDERS.append((card, leave * 2 ** 20, answer))
    q.set_flag(CARD_FLAG, True)
    try:
        said = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(answer)), wait)
    except asyncio.TimeoutError:                       # a job runs: the order is carried out when it ends
        said = {"done": False, "ram_mib": 0, "waiting": True}
    return web.json_response(said)


def install(web, port, key):
    """Wraps web.Application.__init__ so every Application gets the Host and key check first. Returns the middleware."""

    @web.middleware
    async def comfy_host_guard(request, handler):
        hosts = request.headers.getall("Host", [])
        if len(hosts) != 1 or not host_ok(hosts[0], port) or not _url_ok(request, port):
            return web.Response(status=403)
        if request.method == "GET" and request.path == PROOF_PATH:
            return web.Response(text=proof(key, request.query.get("n", "")[:200]))
        given = request.headers.getall("X-Fixer-Key", [])
        if len(given) != 1 or not hmac.compare_digest(given[0].encode("utf-8", "replace"), key.encode()):
            return web.Response(status=403)
        if request.method == "POST" and request.path == CARD_PATH:
            return await _card_order(web, request)
        return await handler(request)

    original = web.Application.__init__
    if getattr(original, "_fixer_guarded", False):
        return comfy_host_guard

    def __init__(self, *args, middlewares=(), **kwargs):
        original(self, *args, middlewares=[comfy_host_guard, *list(middlewares or ())], **kwargs)

    __init__._fixer_guarded = True
    __init__.__wrapped__ = original
    web.Application.__init__ = __init__
    return comfy_host_guard


def _patched(web, guard):
    """Proves the patch took: a fresh Application has the guard as its first middleware."""
    try:
        app = web.Application()
        return len(app.middlewares) > 0 and app.middlewares[0] is guard
    except Exception:                                  # noqa: BLE001
        return False


def main():
    argv = sys.argv[1:]
    port = port_from(argv)
    if port is None:
        sys.stderr.write("comfy_guard: no --port; not starting ComfyUI\n")
        return EXIT_NO_PORT
    key, more = handed_over(sys.stdin)
    if key is None:
        sys.stderr.write("comfy_guard: no key on stdin; not starting ComfyUI\n")
        return EXIT_NO_KEY
    argv += more
    nothing = os.open(os.devnull, os.O_RDONLY)         # nothing after this can read what came in there
    os.dup2(nothing, 0)
    os.close(nothing)
    if NET:                                            # 12-27: with the VPN on nothing here goes out to the internet
        try:
            sys.path.append(os.path.dirname(os.path.abspath(__file__)))
            import fixer_secure
            fixer_secure.net_wall(NET[0])
        except Exception:                              # noqa: BLE001
            sys.stderr.write("comfy_guard: the VPN's wall could not be put up; not starting ComfyUI\n")
            return EXIT_NOT_PATCHED
    try:
        from aiohttp import web
    except Exception:                                  # noqa: BLE001
        sys.stderr.write("comfy_guard: aiohttp is missing; not starting ComfyUI\n")
        return EXIT_NO_AIOHTTP
    try:
        guard = install(web, port, key)
    except Exception:                                  # noqa: BLE001
        guard = None
    if guard is None or not _patched(web, guard):
        sys.stderr.write("comfy_guard: could not guard aiohttp; not starting ComfyUI\n")
        return EXIT_NOT_PATCHED
    folder = os.getcwd()                               # Fixer starts this with cwd = the ComfyUI folder
    main_py = os.path.join(folder, "main.py")
    if not os.path.isfile(main_py):
        sys.stderr.write("comfy_guard: no main.py in the working folder; not starting ComfyUI\n")
        return EXIT_NO_MAIN
    # What "python -s main.py ..." would have: the script's folder first on sys.path (not this file's folder), the
    # flags unchanged after argv[0]. run_path sets __name__, __file__ and sys.argv[0] (to main_py) while it runs.
    sys.argv[:] = [main_py, *argv]
    here = os.path.dirname(os.path.abspath(__file__))
    if sys.path and os.path.normcase(os.path.abspath(sys.path[0] or os.curdir)) == os.path.normcase(here):
        sys.path[0] = folder
    else:
        sys.path.insert(0, folder)
    runpy.run_path(main_py, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
