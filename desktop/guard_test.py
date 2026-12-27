"""Checks of the two local-server locks (11-18), with no GPU, no ComfyUI and no model:

  1. comfy_guard.py, run for real as a child process in front of a tiny stand-in "main.py" (an aiohttp app with one
     GET route, one WebSocket route and a sub-application): only Host 127.0.0.1 / localhost / [::1] with the app's own
     port is answered; the stand-in sees what "python -s main.py ..." would give it; no --port = no start.
  2. llama-server's per-start key, against a stub HTTP server that requires the bearer key on everything but /health:
     Fixer's one client helper, the real post-start proof and the real LlamaBrain._start (Popen faked; the stub plays
     the server), the key hand-off (environment only, never the argument list), /local/state, and the log.

    set FIXER_COMFY=0 && python desktop\\guard_test.py        (the install's venv: aiohttp + cryptography)

FIXER_HOME is a throwaway folder (made and deleted here). Every process this file starts is killed by its own pid.
"""
from __future__ import annotations

import asyncio
import base64
import http.client
import http.server
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import types
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer_guard_test_")
os.environ["FIXER_HOME"] = TMP
os.environ["FIXER_COMFY"] = "0"
HERE = Path(__file__).resolve().parent
GUARD = HERE / "comfy_guard.py"
sys.path.insert(0, str(HERE))

FAILS: list[str] = []
CHECKS = 0
STARTED: list[subprocess.Popen] = []


def check(cond, msg: str):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ 1. the ComfyUI host guard

STAND_IN = textwrap.dedent(r'''
    import json, os, sys
    from aiohttp import web
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "report.json"), "w", encoding="utf-8") as f:
        json.dump({"name": __name__, "file": __file__, "argv": sys.argv, "path0": sys.path[0],
                   "guard_dir_on_path": any(os.path.normcase(os.path.abspath(p or ".")) == os.path.normcase(sys.argv[-1])
                                            for p in sys.path)}, f)
    port = int(sys.argv[sys.argv.index("--port") + 1])

    async def ok(request):
        return web.Response(text="ok")

    async def ws(request):
        sock = web.WebSocketResponse()
        await sock.prepare(request)
        await sock.send_str("hello")
        await sock.close()
        return sock

    async def sub_ok(request):
        return web.Response(text="sub")

    if __name__ == "__main__":
        app = web.Application()
        app.router.add_get("/ok", ok)
        app.router.add_get("/ws", ws)
        sub = web.Application()
        sub.router.add_get("/x", sub_ok)
        app.add_subapp("/sub", sub)
        web.run_app(app, host="127.0.0.1", port=port, print=None)
''')


def raw(port: int, request: bytes, timeout: float = 5) -> tuple[int, bytes]:
    """Sends request bytes as they are; returns (status, body) of the answer (0 when none)."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(request)
        data = b""
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
                if b"\r\n\r\n" in data:
                    head, _, rest = data.partition(b"\r\n\r\n")
                    if head.startswith(b"HTTP/1.1 101"):
                        break
                    length = [int(l.split(b":", 1)[1]) for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:")]
                    if length and len(rest) >= length[0]:
                        break
        except socket.timeout:
            pass
    head, _, body = data.partition(b"\r\n\r\n")
    try:
        return int(head.split(b" ", 2)[1]), body
    except Exception:
        return 0, body


COMFY_KEY = "k" * 64
KEY_LINE = b"X-Fixer-Key: " + COMFY_KEY.encode() + b"\r\n"


def get(port: int, path: str, host: str | None, key_line: bytes = KEY_LINE) -> tuple[int, bytes]:
    host_line = b"" if host is None else b"Host: " + host.encode() + b"\r\n"
    return raw(port, b"GET " + path.encode() + b" HTTP/1.1\r\n" + host_line + key_line + b"Connection: close\r\n\r\n")


def ws_handshake(port: int, host: str, key_line: bytes = KEY_LINE) -> int:
    key = base64.b64encode(os.urandom(16))
    req = (b"GET /ws HTTP/1.1\r\nHost: " + host.encode() + b"\r\n" + key_line + b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
           b"Sec-WebSocket-Key: " + key + b"\r\nSec-WebSocket-Version: 13\r\nOrigin: http://" + host.encode() + b"\r\n\r\n")
    return raw(port, req)[0]


def start_guarded(folder: Path, flags: list[str], line: str | None = None) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-s", str(GUARD), *flags], cwd=str(folder), stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    STARTED.append(p)
    p.stdin.write((json.dumps({"key": COMFY_KEY, "args": []}) if line is None else line).encode() + b"\n")
    p.stdin.close()
    return p


def kill(p: subprocess.Popen) -> bool:
    if p.poll() is None:
        p.kill()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        return False
    return p.poll() is not None


class CardModel:
    def __init__(self, ram_gb: int, dynamic: bool = True, broken: bool = False):
        self.ram, self.card, self.model, self.dynamic, self.broken = ram_gb * 2 ** 30, 5, object(), dynamic, broken

    def is_dynamic(self):
        return self.dynamic

    def partially_unload(self, device, mem):
        if self.broken:
            raise RuntimeError("no")
        self.card = 0

    def partially_unload_ram(self, n):
        gone = min(n, self.ram)
        self.ram -= gone
        return gone

    def loaded_ram_size(self):
        return self.ram


def case_card_order():
    """12-25: comfy_guard's own page, on a fake queue, worker and models."""
    sys.path.insert(0, str(HERE))
    import comfy_guard
    G = 2 ** 30
    free, freed = [10 * G], []
    new, old, other = CardModel(12), CardModel(8), CardModel(1, dynamic=False)
    lms = [types.SimpleNamespace(model=m) for m in (new, other, old)]
    mm = types.SimpleNamespace(current_loaded_models=lms, get_all_torch_devices=lambda: ["d"], soft_empty_cache=lambda: None,
                               free_memory=lambda n, d, keep_loaded: freed.append([x.model for x in keep_loaded]))

    class Queue:
        flags: dict = {}
        worker = True

        def get_flags(self, reset=True):
            out = dict(self.flags)
            if reset:
                self.flags = {}
            return out

        def set_flag(self, name, data):
            self.flags[name] = data
            if self.worker:
                said.append(self.get_flags())

    said: list = []
    q = Queue()
    web = types.SimpleNamespace(json_response=lambda d: (200, d), Response=lambda status=200: (status, None))

    class Request:
        def __init__(self, body):
            self.body = body

        async def json(self):
            return self.body

    real_psutil = sys.modules.get("psutil")
    sys.modules["psutil"] = types.SimpleNamespace(virtual_memory=lambda: types.SimpleNamespace(available=free[0]))
    server = types.SimpleNamespace(PromptServer=types.SimpleNamespace(instance=types.SimpleNamespace(prompt_queue=q)))
    saved = {k: sys.modules.get(k) for k in ("server", "comfy.model_management")}

    def order(card, leave_gb, wait=5.0):
        body = {"card": card, "leave_free_mib": int(leave_gb * 1024)}
        return asyncio.run(comfy_guard._card_order(web, Request(body), wait))

    try:
        sys.modules.pop("server", None)
        check(order(True, 0)[0] == 404, "without ComfyUI's modules: 404")
        sys.modules.update({"server": server, "comfy.model_management": mm})
        for body in ({"card": 1, "leave_free_mib": 0}, {"card": True, "leave_free_mib": -1}, {"card": True}, []):
            st = asyncio.run(comfy_guard._card_order(web, Request(body)))[0]
            check(st == 400, f"a bad order {body}: 400 ({st})")

        st, out = order(True, 6)
        check(st == 200 and out == {"done": True, "ram_mib": 20 * 1024} and new.card == old.card == 0
              and new.ram == 12 * G and old.ram == 8 * G, f"off card keeps RAM: {out}")
        check(mm.current_loaded_models == lms, "off card leaves the models in the list")
        check(freed == [[new, old]], "other kinds of model go by ComfyUI's own unload")

        free[0], new.card = 3 * G, 5
        out = order(False, 6)[1]
        check(old.ram == 5 * G and new.ram == 12 * G, f"short of RAM: the oldest goes first, only the shortfall: {old.ram / G}")
        check(new.card == 5 and len(freed) == 1, "a trim leaves the card alone")
        out = order(False, 11)[1]
        check(old.ram == 0 and new.ram == 9 * G and out["ram_mib"] == 9 * 1024, f"then the newer one: {new.ram / G}")

        said.clear()
        real = comfy_guard._off_card
        q.worker = False
        q.flags = {"unload_models": True}
        comfy_guard._ORDERS.clear()
        answer = comfy_guard.concurrent.futures.Future()
        comfy_guard._ORDERS.append((True, 0, answer))
        q.flags[comfy_guard.CARD_FLAG] = True
        flags = q.get_flags()
        check(answer.result(0) == {"done": False, "ram_mib": 0} and flags == {"unload_models": True} and new.card == 5,
              "a full unload wins")

        broken = CardModel(2, broken=True)
        mm.current_loaded_models = [types.SimpleNamespace(model=broken)]
        q.worker = True
        said.clear()
        out = order(True, 0)[1]
        check(out["done"] is False and said[-1] == {"unload_models": True}, f"an error becomes a full unload: {said}")

        mm.current_loaded_models, q.worker = lms, False
        a, b = comfy_guard.concurrent.futures.Future(), comfy_guard.concurrent.futures.Future()
        comfy_guard._ORDERS.extend([(True, 0, a), (False, 0, b)])
        q.flags = {comfy_guard.CARD_FLAG: True}
        check(q.get_flags(reset=False) == {comfy_guard.CARD_FLAG: True} and not a.done(), "get_flags without reset changes nothing")
        q.get_flags()
        check(a.done() and b.done() and a.result() == b.result() and new.card == 0, "two orders are both answered")

        st, out = order(True, 0, wait=0.2)
        check(out == {"done": False, "ram_mib": 0, "waiting": True}, f"a running job says waiting: {out}")
        q.get_flags()
        check(not comfy_guard._ORDERS, "and the order is carried out when it ends")
        wrapped = q.get_flags
        comfy_guard._listen(q, mm)
        check(q.get_flags is wrapped and real is comfy_guard._off_card, "wrapped once")
    finally:
        comfy_guard._ORDERS.clear()
        for k, v in [*saved.items(), ("psutil", real_psutil)]:
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def case_comfy_guard():
    folder = Path(TMP) / "comfy_stand_in"
    folder.mkdir()
    (folder / "main.py").write_text(STAND_IN, encoding="utf-8")
    port = free_port()
    flags = ["--listen", "127.0.0.1", "--port", str(port), "--disable-auto-launch"]
    private = ["--temp-directory", str(folder / "t"), str(HERE)]   # the last one: the guard's folder, for the path check
    p = start_guarded(folder, flags, json.dumps({"key": COMFY_KEY, "args": private}))
    up = False
    end = time.monotonic() + 30
    while time.monotonic() < end and p.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                up = True
                break
        except OSError:
            time.sleep(0.1)
    check(up, f"the guarded stand-in serves on its port (exit {p.poll()})")
    if not up:
        kill(p)
        return
    try:
        for good in (f"127.0.0.1:{port}", f"localhost:{port}", f"LocalHost:{port}", f"[::1]:{port}",
                     f"localhost.:{port}", f"127.0.0.1.:{port}"):
            st, body = get(port, "/ok", good)
            check(st == 200 and body == b"ok", f"Host {good}: 200 ({st})")
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/sub/x", headers={"X-Fixer-Key": COMFY_KEY})
        r = c.getresponse()
        check(r.status == 200 and r.read() == b"sub", "http.client's own Host (127.0.0.1:port) reaches the sub-app")
        c.close()
        for bad in (f"evil.example:{port}", f"localhost.evil.example:{port}", f"127.0.0.1.evil.example:{port}",
                    "evil.example", f"127.0.0.1:{port + 1 if port < 65535 else 1}", "127.0.0.1:1", "localhost",
                    "127.0.0.1", f"localhost:0{port}", f"0.0.0.0:{port}", f"[::]:{port}", f"localhost..:{port}",
                    f"a@localhost:{port}", f"localhost:{port}:{port}", ""):
            for path in ("/ok", "/sub/x", "/nope"):
                st, body = get(port, path, bad)
                check(st == 403 and body == b"", f"Host {bad!r} on {path}: bare 403 ({st}, {body[:20]!r})")
        check(ws_handshake(port, f"127.0.0.1:{port}") == 101, "WebSocket handshake with the right Host: 101")
        for bad in (f"evil.example:{port}", f"localhost:{port + 1 if port < 65535 else 1}"):
            check(ws_handshake(port, bad) == 403, f"WebSocket handshake with Host {bad}: 403")
        st, _ = raw(port, b"GET /ok HTTP/1.0\r\n\r\n")
        check(st == 403, f"no Host at all (HTTP/1.0): refused ({st})")
        for host, key, want, what in ((f"127.0.0.1:{port}", None, 403, "without a key"),
                                      (f"evil.example:{port}", COMFY_KEY, 403, "with a forged Host"),
                                      (f"127.0.0.1:{port}", COMFY_KEY, 404, "with the key, on a stand-in")):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", "/fixer-card", body=b"{}", headers={"Host": host, **({"X-Fixer-Key": key} if key else {})})
            st = c.getresponse().status
            c.close()
            check(st == want, f"POST /fixer-card {what}: {want} ({st})")
        st, _ = raw(port, b"GET /ok HTTP/1.1\r\nConnection: close\r\n\r\n")
        check(st in (400, 403), f"no Host at all (HTTP/1.1): refused ({st})")
        st, _ = raw(port, f"GET /ok HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nHost: evil.example:{port}\r\n"
                          f"Connection: close\r\n\r\n".encode())
        check(st in (400, 403), f"two Host headers: refused ({st})")
        st, _ = raw(port, f"GET http://evil.example:{port}/ok HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                          f"Connection: close\r\n\r\n".encode())
        check(st == 403, f"an absolute request line naming another host: 403 ({st})")
        rep = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        check(rep["name"] == "__main__", f"the stand-in runs as __main__ ({rep['name']})")
        check(rep["argv"][0].endswith("main.py") and Path(rep["argv"][0]).resolve() == (folder / "main.py").resolve(),
              f"sys.argv[0] is the stand-in's main.py ({rep['argv'][0]})")
        check(rep["argv"][1:] == flags + private, "the flags reach main.py unchanged, the private folders after them")
        check(COMFY_KEY not in json.dumps(rep), "main.py is not told the key")
        # 12-24: the key
        import fixer_desktop as fd
        me = f"127.0.0.1:{port}"
        for what, line in (("no key", b""), ("a wrong key", b"X-Fixer-Key: " + b"x" * 64 + b"\r\n"), ("two keys", KEY_LINE * 2),
                           ("an empty key", b"X-Fixer-Key: \r\n")):
            for path in ("/ok", "/sub/x", "/nope", "/queue", "/history"):
                st, body = get(port, path, me, line)
                check(st == 403 and body == b"", f"{what} on {path}: bare 403 ({st})")
            check(ws_handshake(port, me, line) == 403, f"WebSocket handshake with {what}: 403")
        st, body = get(port, "/fixer-proof?n=abc", me, b"")
        check(st == 200 and fd._proves(body.decode(), COMFY_KEY, "abc") and COMFY_KEY.encode() not in body,
              "the proof page shows it knows the key, without the key")
        check(not fd._proves(body.decode(), COMFY_KEY, "abd") and not fd._proves("", COMFY_KEY, "abc"), "a proof is good for one question")
        check(get(port, "/fixer-proof?n=abc", f"evil.example:{port}", b"")[0] == 403, "the proof page checks the Host too")
        saved = (fd.COMFY.key, fd.COMFY_PORT)
        fd.COMFY.key, fd.COMFY_PORT = COMFY_KEY, port
        check(fd.COMFY._knows_key("n1") is True, "the server recognises the ComfyUI it started")
        fd.COMFY.key = "z" * 64
        check(fd.COMFY._knows_key("n1") is False, "and refuses another one on the port")
        fd.COMFY_PORT = free_port()
        check(fd.COMFY._knows_key("n1") is None, "nothing there yet: not an answer")
        fd.COMFY.key, fd.COMFY_PORT = saved
        check(Path(rep["file"]).resolve() == (folder / "main.py").resolve(), f"__file__ is main.py ({rep['file']})")
        check(Path(rep["path0"]).resolve() == folder.resolve(), f"sys.path[0] is the stand-in's folder ({rep['path0']})")
        check(not rep["guard_dir_on_path"], "the guard's own folder is not on sys.path (its files cannot shadow ComfyUI's)")
    finally:
        check(kill(p), "the guarded stand-in is killed by its pid")

    # no --port: a non-zero exit before main.py runs
    folder2 = Path(TMP) / "comfy_no_port"
    folder2.mkdir()
    (folder2 / "main.py").write_text(STAND_IN, encoding="utf-8")
    for flags2 in (["--listen", "127.0.0.1"], ["--listen", "127.0.0.1", "--port", "abc"], ["--port"]):
        p2 = start_guarded(folder2, flags2)
        try:
            code = p2.wait(30)
        except subprocess.TimeoutExpired:
            code = None
        kill(p2)
        check(code not in (0, None) and not (folder2 / "report.json").exists(),
              f"{flags2}: exits non-zero ({code}) and never runs main.py")

    for line in ("", "not json", '{"args": []}', json.dumps({"key": "short", "args": []}), json.dumps({"key": 5})):
        p2 = start_guarded(folder2, ["--listen", "127.0.0.1", "--port", str(free_port())], line)
        try:
            code = p2.wait(30)
        except subprocess.TimeoutExpired:
            code = None
        kill(p2)
        check(code == 68 and not (folder2 / "report.json").exists(), f"no usable key on stdin ({line[:20]!r}): not started ({code})")

    # no main.py in the working folder: also non-zero, nothing served
    folder3 = Path(TMP) / "comfy_no_main"
    folder3.mkdir()
    p3 = start_guarded(folder3, ["--port", str(free_port())])
    try:
        code = p3.wait(30)
    except subprocess.TimeoutExpired:
        code = None
    kill(p3)
    check(code not in (0, None), f"no main.py: exits non-zero ({code})")


def case_guard_unit():
    import comfy_guard as g
    check(g.port_from(["--port", "8188"]) == 8188 and g.port_from(["--port=8188"]) == 8188, "--port N / --port=N")
    for bad in ([], ["--port"], ["--port", "x"], ["--port", "0"], ["--port", "70000"], ["--port", "-1"]):
        check(g.port_from(bad) is None, f"no usable --port in {bad}")
    for good in ("127.0.0.1:8188", "LOCALHOST:8188", "[::1]:8188", "localhost.:8188"):
        check(g.host_ok(good, 8188), f"host_ok {good}")
    for bad in ("", None, "localhost", "127.0.0.1", "localhost:8189", "evil:8188", "localhost :8188", "[::1]8188",
                "::1:8188", "localhost.evil:8188"):
        check(not g.host_ok(bad, 8188), f"host_ok refuses {bad!r}")


# ------------------------------------------------------------------ 2. llama-server's key

class Stub(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), StubHandler)
        self.key: str | None = None        # the key it requires (None + ignore=False: refuses all but /health)
        self.ignore = False                # True: a server that answers without any key
        self.seen: list[tuple[str, str | None]] = []


class StubHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _authorised(self) -> bool:
        auth = self.headers.get("Authorization")
        self.server.seen.append((self.path, auth))
        if self.path == "/health" or self.server.ignore:
            return True
        return self.server.key is not None and auth == f"Bearer {self.server.key}"

    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._authorised():
            return self._send(401, b'{"error":{"code":401,"message":"Invalid API Key"}}')
        if self.path == "/health":
            return self._send(200, b'{"status":"ok","loaded":true}')
        if self.path == "/props":
            return self._send(200, b'{"n_ctx":4096}')
        self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        if not self._authorised():
            return self._send(401, b'{"error":{"code":401,"message":"Invalid API Key"}}')
        if self.path == "/v1/chat/completions":
            frames = [{"choices": [{"delta": {"content": "Hello"}}]}, {"choices": [{"delta": {"content": " there"}}]}]
            body = b"".join(b"data: " + json.dumps(f).encode() + b"\n\n" for f in frames) + b"data: [DONE]\n\n"
            return self._send(200, body, "text/event-stream")
        self._send(404, b"{}")


def start_stub() -> Stub:
    s = Stub()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class LogTap(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            self.lines.append(str(record.msg))


def case_llama_key():
    import fixer_desktop as fd
    tap = LogTap()
    fd.log.addHandler(tap)
    logging.getLogger().addHandler(tap)
    stub = start_stub()
    port = stub.server_address[1]
    brain = fd.LLAMA
    saved = (fd.subprocess.Popen, fd._JOB, fd.ensure_files, fd._gpu_info, fd._free_port, fd._local_config)
    saved_run = fd.subprocess.run
    used_keys: list[str] = []
    try:
        # the one client helper and the proof, straight
        stub.key = "k-" + "x" * 20
        brain.key = stub.key
        check(fd._llama_status(port, "GET", "/props") == 200, "the helper sends the brain's key: 200")
        check(stub.seen[-1] == ("/props", f"Bearer {stub.key}"), "Authorization: Bearer <key> on the wire")
        check(fd._llama_status(port, "GET", "/props", key=None) == 401, "key=None sends none: 401")
        check(fd._llama_status(port, "GET", "/health", key=None) == 200, "/health stays open")
        check(fd._llama_key_proof(port, stub.key) is True, "the proof passes against a server that needs the key")
        brain.key = "wrong"
        check(fd._llama_status(port, "GET", "/props") == 401, "a wrong key is refused")
        brain.key = stub.key
        out: list[dict] = []
        fd._chat_llama_once({"messages": [{"role": "user", "text": "hi"}]}, out.append, threading.Event(), port)
        check("".join(o.get("v", "") for o in out if o.get("t") == "text") == "Hello there"
              and stub.seen[-1] == ("/v1/chat/completions", f"Bearer {stub.key}"),
              f"a chat goes through the helper with the key ({out})")
        stub.ignore = True
        proof = fd._llama_key_proof(port, stub.key)
        check(proof is not True and isinstance(proof, str) and stub.key not in proof,
              f"a server that ignores keys fails the proof ({proof})")
        stub.ignore = False
        brain.key = None

        # the real _start, with Popen faked and the stub playing llama-server on its port
        seen: dict = {}

        class Proc:
            pid = 4242

            def __init__(self):
                self.dead = False

            def poll(self):
                return 0 if self.dead else None

            def terminate(self):
                self.dead = True
                seen["terminated"] = seen.get("terminated", 0) + 1

            kill = terminate

            def wait(self, t=None):
                return 0

        def popen(args, **kw):
            seen["args"], seen["env"] = list(args), kw.get("env")
            seen["key_file"] = Path(args[args.index("--api-key-file") + 1])
            stub.key = seen["key_file"].read_text()          # the stub takes its key the way Basalt does
            used_keys.append(stub.key)
            seen["proc"] = Proc()
            return seen["proc"]

        def run(args, **kw):                                 # never a real taskkill: the pid above is made up
            check(args[:3] == ["taskkill", "/PID", "4242"] and "/T" in args, f"stops the whole tree ({args})")
            seen["proc"].terminate()
        fd.subprocess.run = run
        fd._basalt_files = lambda repo=None: (Path(TMP) / "engine" / "r" / "bin" / "basalt.exe", Path(TMP) / "m.basalt")

        fd.subprocess.Popen = popen
        fd._JOB = types.SimpleNamespace(add=lambda p: None)
        fd.ensure_files = lambda repo, files, status, kind="model": TMP
        fd._gpu_info = lambda: ("test", 10.0, 24.0)
        fd._free_port = lambda: port
        fd._local_config = lambda: {}
        choice = ([], "w.gguf", None)
        brain._start("test/brain-gguf", choice, lambda s: None, gpu=False)
        key1 = brain.key
        check(brain.running() and brain.port == port and brain.key_state() is True, "keyed start: running, proven")
        check(key1 and len(key1) >= 32 and not seen["key_file"].exists(), "the key file is gone once it has started")
        check(all(key1 not in a for a in seen["args"]) and "--api-key" not in seen["args"],
              "the key is never in the argument list")
        check(key1 not in str(seen["env"]) and key1 not in str(dict(os.environ)), "no environment holds the key")
        check(seen["args"][seen["args"].index("--host") + 1] == "127.0.0.1", "it listens on this PC only")
        check(all(seen["env"][k].startswith(str(fd.BASALT_PRIVATE)) for k in ("APPDATA", "LOCALAPPDATA", "XDG_CACHE_HOME")), "and so does the rest of its home")
        check(all(seen["env"][k] == str(fd.BASALT_PRIVATE) for k in ("TEMP", "TMP", "USERPROFILE")),
              "its log and temporary photos go to the private folder")
        brain._start("test/brain-gguf", choice, lambda s: None, gpu=False)
        check(brain.key and brain.key != key1 and brain.key_state() is True, "a fresh key for every start")

        # /local/state: llama_keyed true while running, comfy_guarded null; never the key
        async def state():
            from aiohttp.test_utils import TestClient, TestServer
            client = TestClient(TestServer(fd.app(), host="127.0.0.1"), headers=fd.sec.local_headers(fd.ROOT))
            await client.start_server()
            try:
                r = await client.get("/local/state")
                return r.status, await r.text()
            finally:
                await client.close()
        st, text = asyncio.run(state())
        body = json.loads(text) if st == 200 else {}
        check(st == 200 and body.get("llama_keyed") is True and body.get("comfy_guarded", "missing") is None,
              f"/local/state llama_keyed true, comfy_guarded null {body}")
        check(not any(k in text for k in used_keys), "/local/state never carries the key")
        tm = json.dumps(fd._timings_report())
        check(not any(k in tm for k in used_keys), "/local/timings never carries the key")

        # a server that answers without the key: stopped, the usual error, nothing left running
        def popen_ignoring(args, **kw):
            p = popen(args, **kw)
            stub.ignore = True
            return p
        fd.subprocess.Popen = popen_ignoring
        seen.pop("terminated", None)
        try:
            brain._start("test/brain-gguf", choice, lambda s: None, gpu=False)
            err = ""
        except fd.UserFacing as e:
            err = str(e)
        check(err == "The chat model couldn't start on your computer." and not brain.running()
              and brain.key is None and brain.key_state() is None and seen.get("terminated", 0) >= 1,
              f"an unkeyed server: stopped, fail closed ({err!r})")
        check(any("key check failed" in line for line in tap.lines), "one warning line says the check failed")
        stub.ignore = False
        fd.subprocess.Popen = popen

        # the old "no key" knob does nothing any more: Basalt always starts with one
        fd._local_config = lambda: {"llama_key": 0}
        brain._start("test/brain-gguf", choice, lambda s: None, gpu=False)
        check(brain.running() and brain.key and brain.key_state() is True, "llama_key 0 can't start it without a key")
        brain.stop()
        check(brain.key_state() is None, "not running: llama_keyed null")
        check(not any(k in line for k in used_keys for line in tap.lines), "the key never appears in the log")
    finally:
        (fd.subprocess.Popen, fd._JOB, fd.ensure_files, fd._gpu_info, fd._free_port, fd._local_config) = saved
        fd.subprocess.run = saved_run
        os.environ.pop("LLAMA_ARG_API_KEY_FILE", None)
        brain.proc = None
        brain.stop()
        fd.log.removeHandler(tap)
        logging.getLogger().removeHandler(tap)
        stub.shutdown()
        stub.server_close()


def case_url_host_rule():
    """11-18: _from_this_pc also refuses an absolute request line naming another host."""
    import fixer_desktop as fd

    async def run():
        from aiohttp.test_utils import TestClient, TestServer
        client = TestClient(TestServer(fd.app(), host="127.0.0.1"), headers=fd.sec.local_headers(fd.ROOT))
        await client.start_server()
        try:
            port = client.port
            out = {}
            for label, line in (("absolute other host", f"GET http://evil.example:{port}/local/state HTTP/1.1"),
                                ("absolute loopback", f"GET http://127.0.0.1:{port}/local/state HTTP/1.1"),
                                ("plain", "GET /local/state HTTP/1.1")):
                req = (f"{line}\r\nHost: 127.0.0.1:{port}\r\nX-Fixer-Key: {fd.sec.local_key(fd.ROOT)}\r\n"
                       "Connection: close\r\n\r\n").encode()
                out[label] = await asyncio.get_running_loop().run_in_executor(None, raw, port, req)
            return out
        finally:
            await client.close()
    out = asyncio.run(run())
    check(out["absolute other host"][0] == 404, f"absolute URL naming another host: 404 ({out['absolute other host'][0]})")
    check(out["absolute loopback"][0] == 200, f"absolute URL naming 127.0.0.1: 200 ({out['absolute loopback'][0]})")
    check(out["plain"][0] == 200, f"plain request line: 200 ({out['plain'][0]})")


PLACES = ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "HF_HOME", "HF_HUB_CACHE", "HF_TOKEN_PATH", "TORCH_HOME", "PYTORCH_KERNEL_CACHE_PATH",
          "XDG_CACHE_HOME", "MPLCONFIGDIR", "CUDA_CACHE_PATH", "NUMBA_CACHE_DIR", "PIP_CACHE_DIR", "UV_CACHE_DIR", "PYTHONPYCACHEPREFIX")


def inside_env(env: dict, what: str, root: str) -> None:
    """What every helper's environment must be (12-26)."""
    up = {k.upper(): v for k, v in env.items()}
    check(len(up) == len(env), f"{what}: no name twice in another spelling")
    out = [k for k in PLACES if not up.get(k, "").lower().startswith(root.lower() + os.sep)]
    check(not out, f"{what}: every home and cache is inside: {out}")
    check(up["HOMEDRIVE"] + up["HOMEPATH"] == up["USERPROFILE"], f"{what}: one home under both names")
    check(not any("hf-secret" in v for v in env.values()), f"{what}: without the sign-in")
    check(all(up.get(k) == "1" for k in ("HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_DISABLE_IMPLICIT_TOKEN", "PIP_DISABLE_PIP_VERSION_CHECK"))
          and up.get("NPM_CONFIG_AUDIT") == "false", f"{what}: no usage reports")
    check(all(up.get(k) == os.environ[k] for k in ("PATH", "SYSTEMROOT", "PROGRAMDATA", "CUDA_PATH")), f"{what}: Windows, the driver and CUDA are found")
    kept = os.path.relpath(up["CUDA_CACHE_PATH"], root).split(os.sep)[0]
    check(kept in ("helpers", "voice"), f"{what}: compiled kernels outlast a restart: {kept}")


def case_helper_homes():
    import fixer_desktop as fd
    root, tap = str(fd.ROOT), LogTap()
    fd.log.addHandler(tap)
    saved = (fd.subprocess.Popen, fd._JOB, fd.COMFY._knows_key, fd._comfy_guard_proof, fd.REAL_HOME, fd.BROWSER._ok)
    before = {k: os.environ.get(k) for k in ("CUDA_PATH", "HF_TOKEN", "PYTHONPATH")}
    os.environ.update(CUDA_PATH=r"C:\CUDA", HF_TOKEN="hf-secret")
    seen: list = []

    class Dead:
        pid, stdin = 1, types.SimpleNamespace(write=lambda b: None, close=lambda: None)
        poll = wait = kill = lambda self, *a: 0
    fd.subprocess.Popen = lambda args, **k: seen.append(k.get("env")) or Dead()
    fd._JOB = types.SimpleNamespace(add=lambda p: None)

    def tried(f):
        try:
            f()
        except fd.UserFacing:
            pass
        return seen[-1]
    try:
        fd.COMFY.proc, fd.BROWSER.proc, fd.BROWSER._ok = None, None, True
        comfy, browser = tried(fd.COMFY.ensure), tried(fd.BROWSER.ensure)
        for what, env in {"the picture engine": comfy, "the browser": browser, "the chat engine": fd._basalt_env(), "the second engine": fd._basalt_env({"env_without": ["LLAMA_"]}),
                          "the picture helper": fd._helper_env("picture helper", fd.HELPER_PRIVATE, hf=fd.MODELS), "the voice": fd._voice_env("kokoro")}.items():
            inside_env(env, what, root)
        run = str(fd.ROOT / "run") + os.sep
        check(all(comfy[k].startswith(str(fd.COMFY_PRIVATE)) and browser[k].startswith(run) for k in ("USERPROFILE", "LOCALAPPDATA", "TEMP")), "their homes are wiped with run/")
        check(comfy["HF_HOME"] == str(fd.MODELS) and comfy["HF_HUB_CACHE"] == str(fd.MODELS / "hub"), "the picture engine still finds the models")
        check(browser["PLAYWRIGHT_BROWSERS_PATH"] == str(fd.BROWSER_HOME) and browser["FIXER_BROWSER_HOST"] == "127.0.0.1", "the browser its Chromium")
        starts = [x for x in tap.lines if " starts; its home: " in x]
        check(len(starts) >= 6, f"each start says which home it got: {starts}")
        # one name in REAL_HOME gives one helper his real folders back, and no more than those
        fd.REAL_HOME = ("picture engine", "chat engine")
        fd.COMFY.proc = fd.BROWSER.proc = None
        comfy, browser, chat = tried(fd.COMFY.ensure), tried(fd.BROWSER.ensure), fd._basalt_env()
        check(all(comfy.get(k) == os.environ.get(k) for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA")) and comfy["TEMP"].startswith(root) and comfy["CUDA_CACHE_PATH"].startswith(root)
              and "HF_TOKEN" not in comfy, "switched back: his folders; caches, temporary files and the sign-in as before")
        check(browser["USERPROFILE"].startswith(run), "the others stay inside")
        check(chat["USERPROFILE"] == chat["HOME"] == str(fd.BASALT_PRIVATE) and chat["APPDATA"] == os.environ["APPDATA"], "the chat engine's log and photos stay in the folder that is wiped")
    finally:
        fd.subprocess.Popen, fd._JOB, fd.COMFY._knows_key, fd._comfy_guard_proof, fd.REAL_HOME, fd.BROWSER._ok = saved
        fd.COMFY.proc = fd.BROWSER.proc = None
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        fd.log.removeHandler(tap)
        fd._wipe_basalt_private()


# the real picture helper, started both ways; in a program of its own, because confine() can't be taken off again
HELPER = """
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import fixer_desktop as fd, psutil
first = ("HF_TOKEN" in os.environ, fd._hf_token())
class In:
    said = [("sign-in", "from the server")]
    def recv(self):
        if not self.said: raise EOFError
        return self.said.pop()
got = []
for closed in (False, True):
    fd.CLOSED, w = closed, fd.Worker()
    w._start()
    end, env = time.time() + 60, {}
    while time.time() < end and "helper" not in str(env.get("CUDA_CACHE_PATH")):
        time.sleep(0.2)
        try: env = psutil.Process(w.proc.pid).environ()
        except psutil.Error: pass
    alive = w.alive
    w.stop()
    got.append([env, alive, fd.HELPER_PRIVATE.exists()])
fd._worker_main(In(), None)
print(json.dumps({"first": first, "got": got, "token": fd._hf_token(), "root": str(fd.ROOT)}))
"""


def case_real_helper():
    home = Path(TMP) / "helper-home"
    home.mkdir()
    r = subprocess.run([sys.executable, "-B", "-c", HELPER, str(HERE)], capture_output=True, text=True, timeout=180,
                       env={**os.environ, "FIXER_HOME": str(home), "TEMP": str(home), "TMP": str(home), "HF_TOKEN": "hf-secret", "CUDA_PATH": r"C:\CUDA"})
    lines = r.stdout.strip().splitlines()
    check(r.returncode == 0 and lines, f"it runs: {r.returncode} {r.stderr[-800:]}")
    if r.returncode or not lines:
        return
    d = json.loads(lines[-1])
    check(d["first"] == [False, "hf-secret"], f"a sign-in given to the server is out of its environment, and known: {d['first'][0]}")
    check(d["token"] == "from the server", "the helper is told it over the pipe")
    os.environ["CUDA_PATH"], was = r"C:\CUDA", os.environ.get("CUDA_PATH")
    for (env, alive, left), what in zip(d["got"], ("the helper", "the helper of a closed server")):
        check(alive and not left, f"{what}: it runs, and its home goes with it")
        inside_env(env, what, d["root"])
    os.environ.pop("CUDA_PATH") if was is None else os.environ.__setitem__("CUDA_PATH", was)


def case_sign_in():
    import fixer_desktop as fd
    his, was, real = Path(TMP) / "his", list(fd._HF_SIGN_IN), os.environ["USERPROFILE"]
    f, ours = his / ".cache" / "huggingface" / "token", fd.ROOT / "hf_token"
    f.parent.mkdir(parents=True)
    f.write_text("hf-his\n")
    calls: list = []

    class Api:
        def __init__(self, **k):
            calls.append(("api", k))

        def model_info(self, repo, **k):
            calls.append(("info", k))
            return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename="a.py", size=1)])

    def snapshot(repo, local_files_only=False, **k):
        calls.append(("here" if local_files_only else "fetch", k))
        if local_files_only:
            raise FileNotFoundError
        return TMP
    fake = types.SimpleNamespace(HfApi=Api, snapshot_download=snapshot, scan_cache_dir=lambda p: 1 / 0)
    hub, sys.modules["huggingface_hub"] = sys.modules.get("huggingface_hub"), fake
    os.environ["USERPROFILE"] = str(his)
    try:
        fd._HF_SIGN_IN.clear()
        check(fd._hf_token() == "hf-his" and fd.sec.is_sealed(ours) and f.read_text() == "hf-his\n", "his sign-in is used, copied sealed, and his file left alone")
        f.write_text("another")
        fd._HF_SIGN_IN.clear()
        check(fd._hf_token() == "hf-his", "read inside from then on")
        fd.ensure_model("a/b", ["*.py"], lambda s: None, revision="abc")
        got = {n: k for n, k in calls}
        check(got["api"] == {"token": "hf-his"} and got["fetch"]["token"] == "hf-his" and "token" not in got["here"], "what downloads gets it")
        check(all(got[n]["revision"] == "abc" for n in ("here", "info", "fetch")), "a revision that is asked for is the only one fetched")
        calls.clear()
        fd.ensure_model("a/b", ["*.py"], lambda s: None)
        check(not any("revision" in k for _, k in calls), "without one: as before")
        # the cut-out tool runs code from its folder: the revision that is here, offline
        asked, tool, snap = [], fd.ENGINE.tool, fd.MODELS / "hub" / "models--ZhengPeng7--BiRefNet_HR" / "snapshots" / "f00d"
        fd.ENGINE.tool = lambda *a, **k: asked.append((a, k))
        torch, sys.modules["torch"] = sys.modules.get("torch"), types.ModuleType("torch")
        loads, tf = [], sys.modules.get("transformers")
        sys.modules["transformers"] = types.SimpleNamespace(AutoModelForImageSegmentation=types.SimpleNamespace(from_pretrained=lambda p, **k: loads.append(k) or 1 / 0))
        try:
            fd._birefnet(fd.CUT_GENERAL, lambda s: None)
            snap.mkdir(parents=True)
            fd._birefnet(fd.CUT_GENERAL, lambda s: None)
            try:
                asked[-1][0][-1]("folder")
            except ZeroDivisionError:
                pass
        finally:
            fd.ENGINE.tool = tool
            for n, m in (("torch", torch), ("transformers", tf)):
                sys.modules.pop(n) if m is None else sys.modules.__setitem__(n, m)
        check([k for _, k in asked] == [{}, {"revision": "f00d"}] and loads == [{"trust_remote_code": True, "local_files_only": True}], f"pinned: {[k for _, k in asked]} {loads}")
    finally:
        os.environ["USERPROFILE"] = real
        sys.modules.pop("huggingface_hub") if hub is None else sys.modules.__setitem__("huggingface_hub", hub)
        fd._HF_SIGN_IN[:] = was
        ours.unlink(missing_ok=True)


def case_own_programs_stay_inside():
    """12-27: a service of Fixer's own and password recovery have their user's folder inside."""
    import capabilities
    import fixer_desktop as fd
    import fixer_self as fs
    import fixer_update as fu
    got = fs._own_folders("echo")
    check(all(got[k].startswith(str(fu.ROOT)) for k in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP")) and os.path.isdir(os.path.join(got["USERPROFILE"], "Documents")),
          f"a service: {got['USERPROFILE']}")
    tool = fd.ROOT / "tools" / "pwrecover" / "1.0.0"
    tool.mkdir(parents=True, exist_ok=True)
    (tool / "pwrecover.py").write_text("", encoding="utf-8")
    seen, real = [], capabilities.subprocess.run
    capabilities.subprocess.run = lambda argv, **k: seen.append((argv, k)) or types.SimpleNamespace(stdout='{"status": "not_found"}', returncode=0)
    try:
        capabilities._pwrecover("recover_password_file", {"path": "~/a.zip"}, None)
    finally:
        capabilities.subprocess.run = real
        shutil.rmtree(tool.parent, ignore_errors=True)
    env = seen[0][1].get("env") or {}
    check(all(str(env.get(k, "")).startswith(str(tool)) for k in ("USERPROFILE", "HOME", "APPDATA", "TEMP")), f"password recovery: {env.get('USERPROFILE')}")
    check(os.path.expanduser("~/a.zip") in seen[0][0], f"and ~ in the file's name is still his folder: {seen[0][0]}")


def main():
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            case()


if __name__ == "__main__":
    try:
        main()
    finally:
        for p in STARTED:
            if p.poll() is None:
                p.kill()
                try:
                    p.wait(10)
                except Exception:
                    pass
        left = [p.pid for p in STARTED if p.poll() is None]
        check(not left, f"no process this test started outlived it ({left})")
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{CHECKS} checks, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
