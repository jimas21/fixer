"""What the VPN's suites (tunnel_test.py, vpn_leak_test.py) stand in for: PIA, the tunnel program, and the outside world.

The fake tunnel program is this file run as a script: it takes wireproxy's arguments, listens as its [http] proxy and its /metrics
page, answers names over "TCP 53" and leads the public addresses of its table to servers on 127.0.0.1. The recorder sits under
fixer_tunnel's hook: it takes the place of Windows' connect and lookup, notes every one that would have left the PC and lets
none out. No suite that uses it talks to anything but 127.0.0.1."""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import os
import re
import select
import socket
import socketserver
import struct
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "fixer_secure.py").is_file() else HERE.parent))
import fixer_secure as sec  # noqa: E402

SITE = "93.184.216.34"                  # the public address the fake names lead to
SERVER = "93.184.216.50"                # PIA's server in the fake list
DNS = "10.64.0.243"                     # the name server inside the tunnel (PIA's are addresses of this kind)
REAL_CONNECT = socket.socket.connect    # before any recorder or hook


# ---------------------------------------------------------------- the recorder
# It judges by rules of its own, never by fixer_secure's: it notes what is really sent to Windows, so that it sees the next name
# or number the code reads otherwise than Windows does.

def sent(host) -> str:
    """A host as Python's socket hands it to Windows: a text that is not plain goes in its idna form, bytes go as they are."""
    if isinstance(host, (bytes, bytearray)):
        return bytes(host).decode("latin-1")
    text = str(host)
    if not text.isascii():
        try:
            return text.encode("idna").decode("ascii")
        except UnicodeError:
            pass
    return text


def number(host):
    """The address a sent text stands for without any lookup, or None. A "%" ends an IPv6 address only."""
    head, percent, zone = sent(host).partition("%")
    try:
        ip = ipaddress.ip_address(head)
    except ValueError:
        if not head[:1].isdigit() or set(head.lower()) - set("0123456789abcdefx."):
            return None
        try:
            ip = ipaddress.ip_address(socket.inet_aton(head))
        except (OSError, ValueError):
            return None
    if percent and not (ip.version == 6 and ip.is_link_local and re.fullmatch(r"[0-9]{1,10}", zone) and 0 < int(zone) < 2 ** 32):
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


# This network's ranges and names, written here by the suites themselves
OWN_NETS = tuple(ipaddress.ip_network(n) for n in ("0.0.0.0/32", "255.255.255.255/32", "127.0.0.0/8", "10." "0.0.0/8", "172.16.0.0/12",
                                                   "192.168.0.0/16", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))


def home_number(ip) -> bool:
    return any(ip in n for n in OWN_NETS)


def one_label(host) -> bool:
    """A name Windows would only ask the home network for (with the VPN on Fixer asks it for none of these): one label of plain letters, digits and hyphens that begins with a letter, or this
    PC's own name."""
    name = sent(host)
    return name.lower() == socket.gethostname().lower() or re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,62}", name) is not None


def this_pc(host) -> bool:
    return sent(host).lower().rstrip(".") in ("localhost", socket.gethostname().lower())


class Recorder:
    """Every connect to a public address and every lookup of an internet name that reached the bottom. `names` is what Windows
    "answers" for them while the VPN is off. Nothing public is ever let out."""

    def __init__(self):
        self.public: list = []          # (address, port): would have gone out direct
        self.asked: list = []           # internet names asked of Windows
        self.setup: list = []           # the same while the tunnel was being built (allowed)
        self.home: list = []            # names of one label asked of Windows: they stay in the home network
        self.names = lambda name: [SITE]

    def clear(self) -> None:
        self.public.clear()
        self.asked.clear()
        self.setup.clear()
        self.home.clear()

    @property
    def clean(self) -> bool:
        return not self.public and not self.asked

    @staticmethod
    def _out(sock, address) -> bool:
        """Goes no further: a public address, or a name Windows would have to be asked for."""
        if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
            return False
        host = address[0]
        if sent(host) in ("", "<broadcast>"):
            return False
        ip = number(host)
        return not this_pc(host) if ip is None else not home_number(ip)

    def install(self) -> "Recorder":
        connect, connect_ex, sendto = socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto
        getaddrinfo, gethostbyname = socket.getaddrinfo, socket.gethostbyname

        def note(address):
            if number(address[0]) is None and one_label(address[0]):
                self.home.append(sent(address[0]))
            else:
                (self.setup if getattr(sec._VPN, "setup", None) is not None else self.public).append((str(address[0]), address[1]))

        def rec_connect(s, address):
            if self._out(s, address):
                note(address)
                raise ConnectionRefusedError("recorded: would have left the PC")
            return connect(s, address)

        def rec_connect_ex(s, address):
            if self._out(s, address):
                note(address)
                return 10061
            return connect_ex(s, address)

        def rec_sendto(s, *args):
            if self._out(s, args[-1]):
                note(args[-1])
                raise OSError("recorded: would have left the PC")
            return sendto(s, *args)

        def answer(host) -> list[str]:
            """What "Windows" says for a name: noted when it is an internet name. A made-up name of one label is never really asked
            (Windows would send it to the home router): it is noted apart and there is none."""
            name = sent(host)
            if one_label(host):
                self.home.append(name)
                raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
            self.asked.append(name)
            return self.names(name)

        def rec_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
            if not host or number(host) is not None or this_pc(host):
                return getaddrinfo(host, port, family, type, proto, flags)
            return [a for ip in answer(host) for a in getaddrinfo(ip, port, family, type, proto, flags)]

        def rec_gethostbyname(name):
            if number(name) is not None or this_pc(name):
                return gethostbyname(name)
            return answer(name)[0]

        socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = rec_connect, rec_connect_ex, rec_sendto
        socket.getaddrinfo, socket.gethostbyname = rec_getaddrinfo, rec_gethostbyname
        if sys.platform == "win32":
            proactor = asyncio.windows_events.IocpProactor
            real = proactor.connect

            def rec_async(loop_self, conn, address):
                if self._out(conn, address):
                    note(address)
                    raise ConnectionRefusedError("recorded")
                return real(loop_self, conn, address)
            proactor.connect = rec_async
        return self


# ---------------------------------------------------------------- servers on 127.0.0.1

class _Threads(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve(handler) -> _Threads:
    s = _Threads(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def web_server(body: bytes = b"<html><body><p>Carried through the tunnel.</p></body></html>", seen: list | None = None):
    """A plain HTTP server: what stands behind a public address of the fake tunnel."""
    class Page(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(10)
            try:
                got = self.request.recv(65536)
                if seen is not None:
                    seen.append(got)
                if got[:1] == b"\x16":          # a TLS hello: this is no TLS server
                    return
                self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: "
                                     + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
            except OSError:
                pass
    return serve(Page)


# ---------------------------------------------------------------- the fake tunnel program

def _dns_answer(query: bytes, names: dict) -> bytes:
    ident = query[:2]
    at, labels = 12, []
    while query[at]:
        labels.append(query[at + 1:at + 1 + query[at]].decode())
        at += query[at] + 1
    question = query[12:at + 5]
    found = names.get(".".join(labels).lower())
    if found is None:
        return ident + struct.pack(">5H", 0x8183, 1, 0, 0, 0) + question
    rows = b"".join(struct.pack(">3HIH", 0xC00C, 1, 1, 60, 4) + socket.inet_aton(ip) for ip in found)
    return ident + struct.pack(">5H", 0x8180, 1, len(found), 0, 0) + question + rows


def wireproxy(argv: list[str]) -> None:
    table_path, argv = Path(argv[0]), argv[1:]
    conf = Path(argv[argv.index("-c") + 1]).read_text(encoding="ascii")
    info = int(argv[argv.index("-i") + 1].rsplit(":", 1)[1])
    said = dict(x.split(" = ", 1) for x in conf.splitlines() if " = " in x)
    table = json.loads(table_path.read_text(encoding="utf-8"))
    mode = lambda: Path(table["mode"]).read_text(encoding="utf-8").split()        # noqa: E731 - changed while it runs
    log = lambda line: open(table["log"], "a", encoding="utf-8").write(line + "\n")    # noqa: E731
    log(f"START {os.getpid()} key={said['PrivateKey']}")
    if "die" in mode():
        sys.exit(1)
    if "hang" in mode():
        time.sleep(600)
    auth = "Basic " + base64.b64encode(f"{said['Username']}:{said['Password']}".encode()).decode()
    sent = [100]

    class Proxy(socketserver.BaseRequestHandler):
        def handle(self):
            c, head = self.request, b""
            c.settimeout(20)
            try:
                while b"\r\n\r\n" not in head:
                    more = c.recv(1)
                    if not more:
                        return
                    head += more
                lines = head.decode().split("\r\n")
                target = lines[0].split()[1]
                if f"Proxy-Authorization: {auth}" not in lines and "nopass" not in mode():
                    c.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")
                    return
                log(f"CONNECT {target}")
                if target == f"{DNS}:53":
                    if "dead53" in mode():
                        return
                    c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                    size = struct.unpack(">H", c.recv(2))[0]
                    answer = _dns_answer(c.recv(size), json.loads(table_path.read_text(encoding="utf-8"))["names"])
                    c.sendall(struct.pack(">H", len(answer)) + answer)
                    return
                port = json.loads(table_path.read_text(encoding="utf-8"))["routes"].get(target)
                if port is None:
                    return                                                   # as wireproxy: closed, no answer
                with socket.create_connection(("127.0.0.1", port), 10) as up:
                    c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                    while True:
                        ready, _, _ = select.select([c, up], [], [], 30)
                        if not ready:
                            return
                        for s in ready:
                            data = s.recv(65536)
                            if not data:
                                return
                            sent[0] += len(data)
                            (up if s is c else c).sendall(data)
            except OSError:
                pass

    class Info(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            m, now = mode(), int(time.time())
            if "stale" in m:
                sent[0] += 10000
            shook = 0 if "noshake" in m else now - 1000 if "stale" in m else now
            body = f"private_key=REDACTED\nlast_handshake_time_sec={shook}\ntx_bytes={sent[0]}\n".encode()
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)

    serve_info = _Threads(("127.0.0.1", info), Info)
    threading.Thread(target=serve_info.serve_forever, daemon=True).start()
    host, port = said["BindAddress"].rsplit(":", 1)
    _Threads((host, int(port)), Proxy).serve_forever()


class Program:
    """Stands where fixer_tunnel.Program does: the fake tunnel program, run with the base Python (the venv's starts another)."""

    def __init__(self, folder: Path, routes: dict | None = None, names: dict | None = None):
        folder.mkdir(parents=True, exist_ok=True)
        self.table, self.mode_file, self.log = folder / "table.json", folder / "mode.txt", folder / "log.txt"
        self.routes, self.names = dict(routes or {}), {"www.privateinternetaccess.com": [SITE], **(names or {})}
        self.missing = self.wrong = False
        self.gets = self.starts = 0
        self.mode("")
        self.log.write_text("", encoding="utf-8")
        self.write()

    def write(self) -> None:
        self.table.write_text(json.dumps({"routes": self.routes, "names": self.names, "mode": str(self.mode_file), "log": str(self.log)}), encoding="utf-8")

    def mode(self, what: str) -> None:
        self.mode_file.write_text(what, encoding="utf-8")

    def lines(self, kind: str = "CONNECT") -> list[str]:
        return [x.split(" ", 1)[1] for x in self.log.read_text(encoding="utf-8").splitlines() if x.startswith(kind + " ")]

    def get(self) -> None:
        import fixer_tunnel
        self.gets += 1
        if self.missing:
            raise fixer_tunnel.down("Not Installed")

    def present(self) -> bool:
        return not self.missing and not self.wrong

    def held(self):
        import contextlib

        import fixer_tunnel

        @contextlib.contextmanager
        def held():
            if self.missing:
                raise fixer_tunnel.down("Not Installed")
            if self.wrong:
                raise fixer_tunnel.down("Wrong File")
            self.starts += 1
            yield [sys._base_executable, str(Path(__file__).resolve()), "--wireproxy", str(self.table)]
        return held()


# ---------------------------------------------------------------- the fake PIA

class Pia:
    """Stands where fixer_tunnel.Web does: the token, the signed list, the key."""

    def __init__(self, regions: list | None = None):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public = self.private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        row = {"wg": [{"ip": SERVER, "cn": "server401"}], "meta": [{"ip": SERVER, "cn": "server401"}]}
        self.regions = regions if regions is not None else [
            {"id": "ca_toronto", "name": "CA Toronto", "auto_region": True, "geo": False, "offline": False, "servers": row},
            {"id": "us_east", "name": "US East", "auto_region": False, "geo": False, "offline": False, "servers": row}]
        self.calls: list = []
        self.token_status, self.token_body = 200, None
        self.key_status, self.key_wrong_peer, self.down_list, self.bad_signature = "OK", False, False, False
        self.token = "fake-token-4f1b9c"
        self.tokens = 0

    def signed(self) -> bytes:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        body = json.dumps({"groups": {}, "regions": self.regions}).encode()
        signature = self.private.sign(body + (b"x" if self.bad_signature else b""), padding.PKCS1v15(), hashes.SHA256())
        text = base64.b64encode(signature)
        return body + b"\n\n" + b"\n".join(text[i:i + 64] for i in range(0, len(text), 64)) + b"\n"

    def fetch(self, url, form=None, most=0, timeout=0):
        self.calls.append(("fetch", url, form is not None))
        if "token" in url:
            self.tokens += 1
            return self.token_status, self.token_body if self.token_body is not None else json.dumps({"token": self.token}).encode()
        if self.down_list:
            raise OSError("unreachable")
        return 200, self.signed()

    def add_key(self, ip, name, token, public, timeout=0):
        self.calls.append(("add_key", ip, name))
        return json.dumps({"status": self.key_status, "server_key": base64.b64encode(b"S" * 32).decode(), "server_port": 1337,
                           "server_ip": ip, "peer_ip": "10.20.30.40", "peer_pubkey": "wrong" if self.key_wrong_peer else public,
                           "dns_servers": [DNS]}).encode()

    def reach(self, ip, port, timeout):
        return 0.01


def tunnel(root: Path, routes: dict | None = None, names: dict | None = None, signed_in: bool = True, **more):
    """(a Tunnel on fakes, its fake PIA, its fake program)."""
    import fixer_tunnel

    pia, program = Pia(), Program(root / "fake-tunnel", routes, names)
    if signed_in:
        fixer_tunnel.Account(root).sign_in("p1234567", "secret-password-9d2e")
    made = fixer_tunnel.Tunnel(root, web=pia, program=program, servers=fixer_tunnel.Servers(root, pia, key=pia.public), watch=False, **more)
    return made, pia, program


if __name__ == "__main__" and sys.argv[1:2] == ["--wireproxy"]:
    wireproxy(sys.argv[2:])
