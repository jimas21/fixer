"""Fixer's own VPN: PIA over WireGuard, carried by the tunnel program wireproxy (12-27).

With the switch on, no public connection of Fixer's goes out direct: it is carried through the tunnel or it is refused, also
while the tunnel starts, rests, reconnects, changes region or is broken. The switch alone decides that (fixer_secure.vpn_on),
never the tunnel's state. What holds without this file is in fixer_secure: what "on" means, and the audit wall beneath the hook
here.

install()   the hook on this process's sockets and name lookups. It goes in before the server's link guard, which sits above it:
            caller -> link guard -> this hook -> audit wall -> Windows. Until carry_with() says what carries, a public connection
            with the switch on is refused.
Tunnel      sign-in, server list, key, program, proof, watch and rest: what the server carries with.
Gate        a password-protected proxy on 127.0.0.1, the way out for Fixer's own child programs (child()).

The only public connections made direct while on are those that build the tunnel, under fixer_secure.building_tunnel: PIA's two
names, the addresses of PIA's signed list and GitHub for the program. They show that PIA is used, not what for.

NOT PROVEN until a first run with a real sign-in: that PIA's certificate and list are accepted, the program's name inside its
archive, that PIA's name servers answer over TCP, and everything about the real wireproxy. The tests use a fake in its place.

Standard library only when imported; cryptography and psutil where they are used."""
from __future__ import annotations

import base64
import collections
import contextlib
import errno
import gc
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import secrets
import select
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import _socket
from pathlib import Path

import fixer_secure as sec

Down = sec.VpnDown

OFFER = True                  # may the switch be turned on in this version? (slice 1: no; sign-in and Check work)

# ---------------------------------------------------------------- what is said

WHY = {"Sign In Needed": "The VPN needs your PIA sign-in. Add it in Settings.",
       "Sign-In Refused": "PIA refused the sign-in. Sign in again in Settings.",
       "Try Tomorrow": "PIA takes no more sign-ins for now. Fixer tries again tomorrow.",
       "Not Connected": "The VPN did not connect, so Fixer stayed offline.",
       "Not Installed": "The VPN program is not installed. Tap Check in Settings.",
       "Wrong File": "The VPN program is not the expected file, so it was not started.",
       "Region Not Available": "That VPN region is not available."}
INSTALLERS = "Installers can't use the VPN. Turn it off to run this one."
VIDEO = "That video can't be fetched through the VPN."
PROGRAMS = "Programs are off while the VPN is on."
NO_SEARCH = "Web search is not set up for the VPN yet."


def down(label: str = "Not Connected", said: str = "") -> Down:
    return Down(said or WHY.get(label, WHY["Not Connected"]), label)


def why(e: BaseException) -> str:
    """The words of the VPN's refusal behind an error, or ""."""
    todo, seen = [e], set()
    while todo:
        x = todo.pop()
        if not isinstance(x, BaseException) or id(x) in seen:
            continue
        if isinstance(x, Down):
            return x.said
        seen.add(id(x))
        info = getattr(x, "exc_info", None)              # yt-dlp's errors
        todo += [getattr(x, "reason", None), x.__cause__, x.__context__, *(info if isinstance(info, tuple) else ()), *x.args]
    return ""


# ---------------------------------------------------------------- the hook

_REAL: dict = {}                       # Windows' functions (or what stood there before the hook)
_ROOT: list = []
_CARRIER: list = [None]                # what has need() and look_up(); None: refused
_NOTED: set[tuple] = set()             # the peers of the public connections made direct, for the switch turned on
_NOTED_LOCK = threading.Lock()


def on() -> bool:
    return bool(_ROOT) and sec.vpn_on(_ROOT[0])


def _surely_on() -> bool:
    """For closing a connection that was made while off: one bad read of the switch does not."""
    return bool(_ROOT) and sec.vpn_settled(_ROOT[0]) is True


def carry_with(carrier) -> None:
    _CARRIER[0] = carrier


def install(root: str | os.PathLike | None = None) -> None:
    """Puts the hook on socket.socket and the name lookups. A second call does nothing."""
    if _REAL:
        return
    if getattr(socket.socket.connect, "_fixer_song_guard", False):
        raise RuntimeError("the VPN hook goes in before the link guard, not above it")
    _ROOT[:] = [os.fspath(root or os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))]
    sec.wall_sockets(_ROOT[0])                           # under the hook: what is not carried is judged again there
    _REAL.update(connect=socket.socket.connect, connect_ex=socket.socket.connect_ex, sendto=socket.socket.sendto,
                 getaddrinfo=socket.getaddrinfo, gethostbyname=socket.gethostbyname)
    socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = _connect, _connect_ex, _sendto
    socket.getaddrinfo, socket.gethostbyname = _getaddrinfo, _gethostbyname


def _target(sock, address):
    """(the literal address or None for a name, the name or literal as text), or None: not an internet connection. Bytes that
    are not plain stay bytes: they go to Windows as they are, and count as no name of this network."""
    if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple) or len(address) < 2:
        return None
    host = address[0]
    if isinstance(host, (bytes, bytearray)):
        if not host.isascii():
            return None, bytes(host)
        host = host.decode()
    if not isinstance(host, str):                        # no name at all: the socket says what is wrong with it
        return None
    return sec.literal_address(host), host


def _public(ip) -> bool:
    return ip is not None and not sec.stays_direct(str(ip))


def _note(sock, peer) -> None:
    if sock.fileno() >= 0:
        with _NOTED_LOCK:
            _NOTED.add((str(peer[0]), peer[1]))


def _open_sockets() -> list[tuple]:
    """[(socket, its peer)] of what is connected at this moment, from Python's own list of its objects. Never by a handle kept from
    before: Windows gives the number of a closed one to anything, and asking whether a pipe that is being read is a socket waits for
    that read with every thread of this process standing still (12-27: the server froze as the VPN was switched on)."""
    out = []
    for o in gc.get_objects():
        if issubclass(type(o), _socket.socket):
            with contextlib.suppress(OSError):
                peer = o.getpeername()
                if isinstance(peer, tuple):
                    out.append((o, (str(peer[0]), peer[1])))
    return out


def _direct(sock, address, real):
    """Off: as before. The peer is noted, and the switch is asked again once connected, so one turned on meanwhile is not missed."""
    _note(sock, address)
    try:
        return real(sock, address)
    finally:
        if _surely_on():
            with contextlib.suppress(OSError):
                sock.close()
            raise down()
        with contextlib.suppress(OSError):               # the literal it came to, also for one asked by name
            _note(sock, sock.getpeername())


def _connect(self, address):
    real, got = _REAL["connect"], _target(self, address)
    if got is None:
        return real(self, address)
    ip, host = got
    if ip is None:
        if host in ("", "<broadcast>"):
            return real(self, address)
        if not on():
            return real(self, address) if sec.stays_direct(host) else _direct(self, address, real)
        # on: the name is looked up here, once (this PC's by Windows, any other through the tunnel), and what was looked up is used
        family = socket.AF_INET if self.family == socket.AF_INET else 0
        found = socket.getaddrinfo(host, address[1], family, socket.SOCK_STREAM)
        if sec.stays_direct(host) and any(not sec.stays_direct(a[4][0]) for a in found):
            raise down()
        if found[0][0] != self.family:
            raise down()
        address = found[0][4]
        ip = sec.literal_address(address[0])
    if not _public(ip):
        return real(self, address)
    if not on():
        return _direct(self, address, real)
    if sec.setup_allows(str(ip), address[1]):            # building the tunnel
        return real(self, address)
    return _carried(self, str(ip), address[1])


def _connect_ex(self, address):
    got = _target(self, address)
    if got is None or got[0] is not None and not _public(got[0]):
        return _REAL["connect_ex"](self, address)
    if not on():
        _note(self, address)
        result = _REAL["connect_ex"](self, address)
        if _surely_on():
            with contextlib.suppress(OSError):
                self.close()
            return errno.ENETDOWN
        return result
    try:
        _connect(self, address)
        return 0
    except Down:
        return errno.ENETDOWN
    except TimeoutError:
        return errno.ETIMEDOUT
    except OSError as e:
        return e.errno or errno.ECONNREFUSED


def _sendto(self, *args):
    got = _target(self, args[-1]) if args else None
    if got is not None and on():
        ip, host = got
        if _public(ip) or ip is None and not sec.stays_direct(host):
            raise down()                                 # (localhost, this PC: the wall below judges what it is answered with)
    return _REAL["sendto"](self, *args)


def _carried(sock, ip: str, port) -> None:
    """A public TCP connection with the switch on: through the tunnel, or not at all."""
    if sock.family != socket.AF_INET or sock.type != socket.SOCK_STREAM or sock.gettimeout() == 0 or _CARRIER[0] is None:
        raise down()
    _through(sock, _CARRIER[0].need(), f"{ip}:{int(port)}")


def _through(sock, link, target: str) -> None:
    """Connects `sock` to the link's proxy and asks it for `target`. The password goes only to a link that is still alive: a dead
    program's port could be another program's by now. The plain send and recv of the socket are used, so this works inside
    ssl's connect."""
    raw, answer = socket.socket, b""
    if not link.alive():
        raise down()
    try:
        _REAL["connect"](sock, (link.host, link.port))
        if link.alive():
            auth = base64.b64encode(f"{link.user}:{link.password}".encode()).decode()
            raw.sendall(sock, f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\nProxy-Authorization: Basic {auth}\r\n\r\n".encode("ascii"))
            while not answer.endswith(b"\r\n\r\n") and len(answer) < 4096:
                more = raw.recv(sock, 1)                 # one at a time: what follows belongs to the caller
                if not more:
                    break
                answer += more
            line = answer.split(b"\r\n", 1)[0].split()
            if answer.endswith(b"\r\n\r\n") and len(line) > 1 and line[1] == b"200":
                return
    except OSError:
        pass
    with contextlib.suppress(OSError):
        sock.close()
    if said := re.search(rb"X-Why: ([A-Za-z -]{1,40})\r\n", answer):          # (a child's gate says why)
        raise down(said.group(1).decode())
    if link.alive():
        raise ConnectionRefusedError(errno.ECONNREFUSED, "The address did not answer through the VPN.")
    raise down()


def _getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    real = _REAL["getaddrinfo"]
    name = bytes(host).decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else host
    if name is not None and sec.setup_name(name):        # building the tunnel: what answers is noted for the walls
        got = real(host, port, family, type, proto, flags)
        sec.setup_found([a[4][0] for a in got], port if isinstance(port, int) and port else 443)
        return got
    if not name or not on():
        return real(host, port, family, type, proto, flags)
    if (ip := sec.literal_address(name)) is not None:    # no lookup happens for a literal
        return real(str(ip), port, family, type, proto, flags | socket.AI_NUMERICHOST)
    if sec.stays_direct(host):
        return real(host, port, family, type, proto, flags)
    clean = sec.resolver_name(host)
    # asked of nobody: no clean form, a number written oddly, or another writing of localhost or of this PC's name
    if not clean or sec.literal_address(clean) is not None or sec.stays_direct(clean):
        raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
    if family == socket.AF_INET6:
        raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
    if _CARRIER[0] is None:
        raise down()
    return [x for found in _CARRIER[0].look_up(clean) for x in real(found, port, socket.AF_INET, type, proto, flags | socket.AI_NUMERICHOST)]


def _gethostbyname(name):
    if not on() or sec.literal_address(name) is not None or sec.stays_direct(name):
        return _REAL["gethostbyname"](name)
    return _getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]


# ---------------------------------------------------------------- loopback: below the link guard, which may be on in this thread

def _loopback(port: int, timeout: float = 5.0) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        _REAL["connect"](s, ("127.0.0.1", port))
    except BaseException:
        s.close()
        raise
    return s


def _asked(port: int, head: str, most: int = 1 << 20, timeout: float = 5.0) -> tuple[int, bytes, bytes]:
    """One request to a program on 127.0.0.1: (status, headers, body)."""
    with _loopback(port, timeout) as s:
        socket.socket.sendall(s, head.encode("ascii"))
        got = b""
        while len(got) < most:
            more = socket.socket.recv(s, 65536)
            if not more:
                break
            got += more
            top, sep, body = got.partition(b"\r\n\r\n")
            if sep:
                n = re.search(rb"(?i)\r\ncontent-length: *([0-9]+)", top)
                if n and len(body) >= int(n.group(1)) or top.split()[1:2] in ([b"407"], [b"200"]) and head.startswith("CONNECT"):
                    break
    top, _, body = got.partition(b"\r\n\r\n")
    first = top.split(b" ", 2)
    return int(first[1]) if len(first) > 1 and first[1].isdigit() else 0, top, body


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- names, through the tunnel

def _question(name: str) -> tuple[int, bytes]:
    labels = name.rstrip(".").encode("idna").split(b".")
    if not labels or any(not x or len(x) > 63 for x in labels):
        raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
    ident = secrets.randbelow(65536)
    return ident, struct.pack(">6H", ident, 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(x)]) + x for x in labels) + b"\0" + struct.pack(">2H", 1, 1)


def _name_at(data: bytes, at: int) -> tuple[str, int]:
    """A name of a DNS answer (with its back references): (name, where the record goes on)."""
    parts, end, hops = [], None, 0
    while True:
        n = data[at]
        if n >= 0xC0:
            end = at + 2 if end is None else end
            at, hops = ((n & 0x3F) << 8) | data[at + 1], hops + 1
            if hops > 20:
                raise OSError("a name that goes round")
            continue
        at += 1
        if not n:
            return ".".join(parts).lower(), at if end is None else end
        parts.append(data[at:at + n].decode("ascii", "replace"))
        at += n


def _answer(data: bytes, ident: int, name: str) -> list[str]:
    """The IPv4 addresses of an answer to our question, CNAMEs followed inside it."""
    try:
        got, flags, asked, answers = struct.unpack(">4H", data[:8])
        asked_name, at = _name_at(data, 12)
        want = name.rstrip(".").encode("idna").decode("ascii").lower()
        if got != ident or not flags & 0x8000 or asked != 1 or asked_name != want:
            raise OSError("not the answer to the question")
        if flags & 0xF == 3:
            raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
        if flags & 0xF:
            raise OSError("the name server could not answer")
        at, names, found = at + 4, {}, []
        for _ in range(answers):
            owner, at = _name_at(data, at)
            kind, _cls, _ttl, size = struct.unpack(">2HIH", data[at:at + 10])
            at += 10
            if kind == 5:
                names[owner] = _name_at(data, at)[0]
            elif kind == 1 and size == 4:
                found.append((owner, socket.inet_ntoa(data[at:at + 4])))
            at += size
    except (struct.error, IndexError, UnicodeError) as e:
        raise OSError("a damaged answer") from e
    chain = [want]
    while chain[-1] in names and names[chain[-1]] not in chain:
        chain.append(names[chain[-1]])
    out = [ip for owner, ip in found if owner in chain]
    if not out:
        raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
    return out


def _read_exactly(s, n: int) -> bytes:
    got = b""
    while len(got) < n:
        more = s.recv(n - len(got))
        if not more:
            raise OSError("cut off")
        got += more
    return got


def _ask_tcp(link, server: str, name: str) -> list[str]:
    ident, q = _question(name)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(6)
        _through(s, link, f"{server}:53")
        socket.socket.sendall(s, struct.pack(">H", len(q)) + q)
        size = struct.unpack(">H", _read_exactly(s, 2))[0]
        return _answer(_read_exactly(s, size), ident, name)


DOH = ("1.1.1.1", "/dns-query")


def _ask_https(link, name: str) -> list[str]:
    ident, q = _question(name)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(8)
        _through(s, link, f"{DOH[0]}:443")
        s = ssl.create_default_context().wrap_socket(s, server_hostname=DOH[0])
        s.sendall((f"POST {DOH[1]} HTTP/1.1\r\nHost: {DOH[0]}\r\nContent-Type: application/dns-message\r\nAccept: application/dns-message\r\n"
                   f"Content-Length: {len(q)}\r\nConnection: close\r\n\r\n").encode("ascii") + q)
        answer = http.client.HTTPResponse(s)
        answer.begin()
        if answer.status != 200:
            raise OSError("the name server could not answer")
        return _answer(answer.read(65536), ident, name)
    except http.client.HTTPException as e:
        raise OSError("a damaged answer") from e
    finally:
        s.close()


# ---------------------------------------------------------------- the sign-in

class Account:
    """The PIA sign-in, sealed in ROOT/pia_account: {user, password, token, token_at, tried_at, refused, blocked_until}."""

    def __init__(self, root: str | os.PathLike):
        self.path = Path(root) / "pia_account"

    def __repr__(self) -> str:
        return "<account>"

    def read(self) -> dict:
        try:
            d = json.loads(sec.read_text(self.path) or "{}")
            return d if isinstance(d, dict) else {}
        except Exception:                                # noqa: BLE001 - one that can't be opened is none
            return {}

    def change(self, **more) -> None:
        with sec.file_lock(self.path):
            sec.write_text(self.path, json.dumps({**self.read(), **more}))

    def signed_in(self) -> bool:
        d = self.read()
        return bool(d.get("user") and (d.get("password") or d.get("token")))

    def sign_in(self, user: str, password: str) -> None:
        with sec.file_lock(self.path):                   # PIA's block of a day stays; all else starts anew
            sec.write_text(self.path, json.dumps({"user": user, "password": password, "blocked_until": self.read().get("blocked_until", 0)}))

    def sign_out(self) -> None:
        with sec.file_lock(self.path):
            self.path.unlink(missing_ok=True)


# ---------------------------------------------------------------- the three requests to PIA, and the program's download

TOKEN_URL = "https://www.privateinternetaccess.com/api/client/v2/token"
LIST_URL = "https://serverlist.piaservers.net/vpninfo/servers/v6"
KEY_PORT, PING_PORT = 1337, 443

# PIA's certificate authority (self-signed, RSA 4096, to 2034-04-12) and the key that signs its server list. Both public, from
# pia-foss/manual-connections (MIT) and, for the key, thrnz/docker-wireguard-pia, compared with pia-foss/desktop. Never fetched
# while running. The certificate's own signature was checked when it was taken in (tunnel_test.py checks it again).
PIA_CA = """-----BEGIN CERTIFICATE-----
MIIHqzCCBZOgAwIBAgIJAJ0u+vODZJntMA0GCSqGSIb3DQEBDQUAMIHoMQswCQYD
VQQGEwJVUzELMAkGA1UECBMCQ0ExEzARBgNVBAcTCkxvc0FuZ2VsZXMxIDAeBgNV
BAoTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMSAwHgYDVQQLExdQcml2YXRlIElu
dGVybmV0IEFjY2VzczEgMB4GA1UEAxMXUHJpdmF0ZSBJbnRlcm5ldCBBY2Nlc3Mx
IDAeBgNVBCkTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMS8wLQYJKoZIhvcNAQkB
FiBzZWN1cmVAcHJpdmF0ZWludGVybmV0YWNjZXNzLmNvbTAeFw0xNDA0MTcxNzQw
MzNaFw0zNDA0MTIxNzQwMzNaMIHoMQswCQYDVQQGEwJVUzELMAkGA1UECBMCQ0Ex
EzARBgNVBAcTCkxvc0FuZ2VsZXMxIDAeBgNVBAoTF1ByaXZhdGUgSW50ZXJuZXQg
QWNjZXNzMSAwHgYDVQQLExdQcml2YXRlIEludGVybmV0IEFjY2VzczEgMB4GA1UE
AxMXUHJpdmF0ZSBJbnRlcm5ldCBBY2Nlc3MxIDAeBgNVBCkTF1ByaXZhdGUgSW50
ZXJuZXQgQWNjZXNzMS8wLQYJKoZIhvcNAQkBFiBzZWN1cmVAcHJpdmF0ZWludGVy
bmV0YWNjZXNzLmNvbTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBALVk
hjumaqBbL8aSgj6xbX1QPTfTd1qHsAZd2B97m8Vw31c/2yQgZNf5qZY0+jOIHULN
De4R9TIvyBEbvnAg/OkPw8n/+ScgYOeH876VUXzjLDBnDb8DLr/+w9oVsuDeFJ9K
V2UFM1OYX0SnkHnrYAN2QLF98ESK4NCSU01h5zkcgmQ+qKSfA9Ny0/UpsKPBFqsQ
25NvjDWFhCpeqCHKUJ4Be27CDbSl7lAkBuHMPHJs8f8xPgAbHRXZOxVCpayZ2SND
fCwsnGWpWFoMGvdMbygngCn6jA/W1VSFOlRlfLuuGe7QFfDwA0jaLCxuWt/BgZyl
p7tAzYKR8lnWmtUCPm4+BtjyVDYtDCiGBD9Z4P13RFWvJHw5aapx/5W/CuvVyI7p
Kwvc2IT+KPxCUhH1XI8ca5RN3C9NoPJJf6qpg4g0rJH3aaWkoMRrYvQ+5PXXYUzj
tRHImghRGd/ydERYoAZXuGSbPkm9Y/p2X8unLcW+F0xpJD98+ZI+tzSsI99Zs5wi
jSUGYr9/j18KHFTMQ8n+1jauc5bCCegN27dPeKXNSZ5riXFL2XX6BkY68y58UaNz
meGMiUL9BOV1iV+PMb7B7PYs7oFLjAhh0EdyvfHkrh/ZV9BEhtFa7yXp8XR0J6vz
1YV9R6DYJmLjOEbhU8N0gc3tZm4Qz39lIIG6w3FDAgMBAAGjggFUMIIBUDAdBgNV
HQ4EFgQUrsRtyWJftjpdRM0+925Y6Cl08SUwggEfBgNVHSMEggEWMIIBEoAUrsRt
yWJftjpdRM0+925Y6Cl08SWhge6kgeswgegxCzAJBgNVBAYTAlVTMQswCQYDVQQI
EwJDQTETMBEGA1UEBxMKTG9zQW5nZWxlczEgMB4GA1UEChMXUHJpdmF0ZSBJbnRl
cm5ldCBBY2Nlc3MxIDAeBgNVBAsTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMSAw
HgYDVQQDExdQcml2YXRlIEludGVybmV0IEFjY2VzczEgMB4GA1UEKRMXUHJpdmF0
ZSBJbnRlcm5ldCBBY2Nlc3MxLzAtBgkqhkiG9w0BCQEWIHNlY3VyZUBwcml2YXRl
aW50ZXJuZXRhY2Nlc3MuY29tggkAnS7684Nkme0wDAYDVR0TBAUwAwEB/zANBgkq
hkiG9w0BAQ0FAAOCAgEAJsfhsPk3r8kLXLxY+v+vHzbr4ufNtqnL9/1Uuf8NrsCt
pXAoyZ0YqfbkWx3NHTZ7OE9ZRhdMP/RqHQE1p4N4Sa1nZKhTKasV6KhHDqSCt/dv
Em89xWm2MVA7nyzQxVlHa9AkcBaemcXEiyT19XdpiXOP4Vhs+J1R5m8zQOxZlV1G
tF9vsXmJqWZpOVPmZ8f35BCsYPvv4yMewnrtAC8PFEK/bOPeYcKN50bol22QYaZu
LfpkHfNiFTnfMh8sl/ablPyNY7DUNiP5DRcMdIwmfGQxR5WEQoHL3yPJ42LkB5zs
6jIm26DGNXfwura/mi105+ENH1CaROtRYwkiHb08U6qLXXJz80mWJkT90nr8Asj3
5xN2cUppg74nG3YVav/38P48T56hG1NHbYF5uOCske19F6wi9maUoto/3vEr0rnX
JUp2KODmKdvBI7co245lHBABWikk8VfejQSlCtDBXn644ZMtAdoxKNfR2WTFVEwJ
iyd1Fzx0yujuiXDROLhISLQDRjVVAvawrAtLZWYK31bY7KlezPlQnl/D9Asxe85l
8jO5+0LdJ6VyOs/Hd4w52alDW/MFySDZSfQHMTIc30hLBJ8OnCEIvluVQQ2UQvoW
+no177N9L2Y+M9TcTA62ZyMXShHQGeh20rb4kK8f+iFX8NxtdHVSkxMEFSfDDyQ=
-----END CERTIFICATE-----
"""
PIA_LIST_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAzLYHwX5Ug/oUObZ5eH5P
rEwmfj4E/YEfSKLgFSsyRGGsVmmjiXBmSbX2s3xbj/ofuvYtkMkP/VPFHy9E/8ox
Y+cRjPzydxz46LPY7jpEw1NHZjOyTeUero5e1nkLhiQqO/cMVYmUnuVcuFfZyZvc
8Apx5fBrIp2oWpF/G9tpUZfUUJaaHiXDtuYP8o8VhYtyjuUu3h7rkQFoMxvuoOFH
6nkc0VQmBsHvCfq4T9v8gyiBtQRy543leapTBMT34mxVIQ4ReGLPVit/6sNLoGLb
gSnGe9Bk/a5V/5vlqeemWF0hgoRtUxMtU1hFbe7e8tSq1j+mu0SHMyKHiHd+OsmU
IQIDAQAB
-----END PUBLIC KEY-----
"""


class _Home(urllib.request.HTTPRedirectHandler):
    """A download may be sent on, to the names that build the tunnel and nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme != "https" or (u.hostname or "").lower() not in sec.SETUP_HOSTS or u.port not in (None, 443):
            raise urllib.error.URLError("sent on to somewhere else")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):                 # a sign-in is never sent on
        return None


class _Named(http.client.HTTPSConnection):
    """To an address of the list, with the certificate checked for the list's name, which is never looked up."""

    def __init__(self, ip: str, port: int, name: str, context, timeout: float):
        super().__init__(name, port, timeout=timeout, context=context)
        self.ip = ip

    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection((self.ip, self.port), self.timeout), server_hostname=self.host)


class Web:
    """What goes out direct to build the tunnel; every call is made under fixer_secure.building_tunnel. The tests put a fake here."""

    def __init__(self, ca: str = PIA_CA):
        self.ca = ca

    def fetch(self, url: str, form: dict | None = None, most: int = 4 << 20, timeout: float = 10) -> tuple[int, bytes]:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay if form is not None else _Home)
        data = None if form is None else urllib.parse.urlencode(form).encode()
        try:
            with opener.open(urllib.request.Request(url, data=data, headers={"User-Agent": "FixerDesktop/1"}), timeout=timeout) as r:
                got = r.read(most + 1)
                return (r.status, got) if len(got) <= most else (0, b"")
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, b""

    def add_key(self, ip: str, name: str, token: str, public: str, timeout: float = 10) -> bytes:
        context = ssl.create_default_context(cadata=self.ca)            # only PIA's authority
        context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)  # its certificate lacks a marking this flag wants
        c = _Named(ip, KEY_PORT, name, context, timeout)
        try:
            c.request("GET", "/addKey?" + urllib.parse.urlencode({"pt": token, "pubkey": public}))
            r = c.getresponse()
            return r.read(65536)
        finally:
            c.close()

    def reach(self, ip: str, port: int, timeout: float) -> float | None:
        began = time.monotonic()
        try:
            socket.create_connection((ip, port), timeout).close()
        except OSError:
            return None
        return time.monotonic() - began


class Servers:
    """PIA's server list, used only when its signature is right. Kept a day in ROOT/vpn/servers.json."""

    def __init__(self, root: str | os.PathLike, web, now=time.time, key: str = PIA_LIST_KEY):
        self.path, self.web, self.now, self.key = Path(root) / "vpn" / "servers.json", web, now, key
        self._kept: tuple = (None, {})

    def verify(self, raw: bytes) -> dict:
        """{id: region} of a list whose signature is PIA's; raises otherwise."""
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        lines = raw.replace(b"\r", b"").split(b"\n")
        key = serialization.load_pem_public_key(self.key.encode())
        key.verify(base64.b64decode(b"".join(lines[2:])), lines[0], padding.PKCS1v15(), hashes.SHA256())
        return {str(r["id"]): r for r in json.loads(lines[0])["regions"] if isinstance(r, dict) and r.get("id")}

    def kept(self) -> dict:
        try:
            st = self.path.stat()
            seen = (st.st_mtime_ns, st.st_size)
            if self._kept[0] != seen:
                self._kept = (seen, self.verify(self.path.read_bytes()))
            return self._kept[1]
        except Exception:                                # noqa: BLE001
            return {}

    def regions(self) -> dict:
        """The list of today, or the last one that was right. Called while building the tunnel."""
        have = self.kept()
        with contextlib.suppress(OSError):
            if have and self.now() - self.path.stat().st_mtime < 86400:
                return have
        try:
            status, raw = self.web.fetch(LIST_URL)
            if status != 200:
                raise OSError("no list")
            got = self.verify(raw)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".new")
            tmp.write_bytes(raw)
            os.replace(tmp, self.path)
            return got
        except Exception:                                # noqa: BLE001 - unreachable or not PIA's: the older one, or nothing
            if have:
                return have
            raise down() from None

    @staticmethod
    def usable(region: dict) -> list[dict]:
        """The region's WireGuard servers that can be used."""
        out = []
        for s in (region.get("servers") or {}).get("wg") or [] if not region.get("offline") else []:
            if sec.address_inside(s.get("ip")) is False and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", str(s.get("cn") or "")):
                out.append(s)
        return out

    def listed(self) -> list[dict]:
        rows = [{"id": i, "name": str(r.get("name") or i)[:60]} for i, r in self.kept().items()
                if re.fullmatch(r"[a-z0-9_-]{2,40}", i) and self.usable(r)]
        return sorted(rows, key=lambda x: x["name"].casefold())


# ---------------------------------------------------------------- the program

PROGRAM_URL = "https://github.com/windtf/wireproxy/releases/download/v1.1.3/wireproxy_windows_amd64.tar.gz"
PROGRAM_SIZE = 4218011
PROGRAM_ARCHIVE_SHA256 = "bce041ea9fe0f8a3351301dcbe29cdf6a523bb25cf9c62f17ebb5699a8051d0f"   # from the release, as the plan gives it
PROGRAM_SHA256 = ""                    # of the .exe inside: set it here once the first real download has shown it
PROGRAM_FILE = "wireproxy-1.1.3.exe"
PROGRAM_MOST = 8 << 20


def _share_read(path: Path) -> int:
    """A file descriptor on the file that lets nobody write, rename or delete it while it is open."""
    if sys.platform != "win32":
        return os.open(path, os.O_RDONLY)
    import ctypes
    import msvcrt
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    h = k.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)        # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING
    if h is None or h == ctypes.c_void_p(-1).value:
        raise FileNotFoundError(ctypes.get_last_error(), "not there")
    return msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)


class Program:
    """wireproxy, in ROOT/vpn (where no program of the chat can write). Downloaded only on an act of the owner's (get), and hashed
    before every start."""

    def __init__(self, root: str | os.PathLike, web, url: str = PROGRAM_URL, size: int = PROGRAM_SIZE, sha: str = PROGRAM_ARCHIVE_SHA256,
                 exe_sha: str = PROGRAM_SHA256):
        folder = Path(root) / "vpn"
        self.path, self.seen = folder / PROGRAM_FILE, folder / "program"
        self.web, self.url, self.size, self.sha, self.exe_sha = web, url, size, sha, exe_sha

    def _check(self, data: bytes) -> None:
        want = sec.read_text(self.seen)
        if not want:
            raise down("Not Installed")
        got = hashlib.sha256(data).hexdigest()
        if got != want.strip() or self.exe_sha and got != self.exe_sha:
            raise down("Wrong File")

    def present(self) -> bool:
        try:
            self._check(self.path.read_bytes())
            return True
        except Exception:                                # noqa: BLE001
            return False

    def get(self) -> None:
        """Downloads it when it is missing or not the right one. Nothing that doesn't match is written, let alone run."""
        if self.present():
            return
        if not self.sha or not self.size:
            raise down("Not Installed")                  # no checksum to hold it to: not fetched, not run
        try:
            with sec.building_tunnel():
                status, data = self.web.fetch(self.url, most=PROGRAM_MOST, timeout=30)
        except OSError:
            raise down() from None
        if status != 200:
            raise down()
        if len(data) != self.size or hashlib.sha256(data).hexdigest() != self.sha:
            raise down("Wrong File")
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
                found = [m for m in archive.getmembers() if m.isfile() and m.name.lower().endswith(".exe")]
                if len(found) != 1 or found[0].size > 8 * PROGRAM_MOST:
                    raise down("Wrong File")
                exe = archive.extractfile(found[0]).read()          # this one member, as bytes: nothing is unpacked by its path
        except tarfile.TarError:
            raise down("Wrong File") from None
        if self.exe_sha and hashlib.sha256(exe).hexdigest() != self.exe_sha:
            raise down("Wrong File")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".new")
        tmp.write_bytes(exe)
        os.replace(tmp, self.path)
        sec.write_text(self.seen, hashlib.sha256(exe).hexdigest())

    @contextlib.contextmanager
    def held(self):
        """The command that starts it, with the file checked and held so that it stays the checked one until it has started."""
        try:
            fd = _share_read(self.path)
        except OSError:
            raise down("Not Installed") from None
        try:
            with os.fdopen(os.dup(fd), "rb") as f:
                self._check(f.read())
            yield [str(self.path)]
        finally:
            os.close(fd)


# ---------------------------------------------------------------- the tunnel

class Link:
    """A proven way out: the program's proxy on 127.0.0.1, good while this serial is the tunnel's and the program lives."""

    host, user = "127.0.0.1", "fixer"

    def __init__(self, tunnel, proc, port: int, password: str, dns: list[str], info: int):
        self.tunnel, self.proc, self.port, self.password, self.dns, self.info = tunnel, proc, port, password, dns, info
        self.serial = tunnel.serial

    def __repr__(self) -> str:
        return "<link>"

    def alive(self) -> bool:
        return self.serial == self.tunnel.serial and self.proc.poll() is None


class Tunnel:
    """One at a time. States: off, resting, connecting, up, failed. need() hands out a proven link or raises Down."""

    LIMIT_S, PROVE_S, AGAIN_S, SIGN_IN_S, BLOCKED_S, STALE_S, EVERY_S = 45, 15, 15, 6 * 3600, 86400, 180, 20

    def __init__(self, root: str | os.PathLike, settings=None, web=None, program=None, servers=None, account=None, clock=time.monotonic,
                 now=time.time, job_add=None, watch: bool = True):
        self.root, self.clock, self.now = Path(root), clock, now
        self.settings = settings or (lambda: ("auto", 5))             # (region, minutes without use until it rests)
        self.web = web or Web()
        self.account = account or Account(root)
        self.program = program or Program(root, self.web)
        self.servers = servers or Servers(root, self.web, now)
        self.job_add, self.watch = job_add or (lambda proc: None), watch
        self.cond = threading.Condition()
        self.link: Link | None = None
        self.serial = self.epoch = self.checking = 0
        self.connecting = False
        self.failure: tuple | None = None                # (clock, label)
        self.note = ""                                   # what the page says until it is opened ("Program Stopped")
        self.auto: tuple | None = None                   # (region id, until)
        self.doh = False
        self.names: dict[str, tuple] = {}
        self.used = 0.0
        self.sent: collections.deque = collections.deque()           # (clock, bytes the program has sent)
        self._watcher: threading.Thread | None = None

    def on(self) -> bool:
        return sec.vpn_on(self.root)

    # ---- asked for

    def need(self) -> Link:
        end = self.clock() + self.LIMIT_S
        with self.cond:
            while True:
                if self.link is not None:
                    if self.link.alive():
                        self.used = self.clock()
                        return self.link
                    self._drop()
                if self.failure and self.clock() - self.failure[0] < self.AGAIN_S:
                    raise down(self.failure[1])
                if not self.connecting:
                    break
                if self.clock() >= end:
                    raise down()
                self.cond.wait(0.2)
            self.connecting, epoch = True, self.epoch
        link, label = None, "Not Connected"
        try:
            link = self._bring_up(epoch, end)
        except Down as e:
            label = e.label or label
        except Exception:                                # noqa: BLE001 - (never the error's words: a token is in an address)
            pass
        with self.cond:
            self.connecting = False
            if link is not None and epoch == self.epoch:
                self.link, self.failure, self.used = link, None, self.clock()
                self.sent.clear()
            elif link is not None:                       # stopped meanwhile
                self._end(link.proc)
                link = None
            elif epoch == self.epoch:
                self.failure = (self.clock(), label)
            self.cond.notify_all()
        if link is None:
            raise down(label)
        self._start_watch()
        return link

    def look_up(self, name: str) -> list[str]:
        kept = self.names.get(name)
        if kept and kept[0] > self.clock() and self.link is not None and self.link.alive():
            return kept[1]
        link = self.need()
        try:
            found = self._ask(link, name)
        except socket.gaierror:
            raise
        except Down:
            raise
        except OSError:
            if not link.alive():
                raise down() from None
            raise socket.gaierror(socket.EAI_AGAIN, "getaddrinfo failed") from None
        self.names[name] = (self.clock() + 60, found)
        return found

    def _ask(self, link, name: str) -> list[str]:
        if self.doh:
            return _ask_https(link, name)
        last: Exception = OSError("no name server")
        for server in link.dns[:2]:
            try:
                return _ask_tcp(link, server, name)
            except socket.gaierror:
                raise
            except OSError as e:
                last = e
        raise last

    def wake(self) -> None:
        """Connects in the background (switch-on, a new region)."""
        def go():
            with contextlib.suppress(Exception):
                self.program.get()
                self.need()
        threading.Thread(target=go, daemon=True, name="vpn-wake").start()

    def check(self) -> str:
        """An act of the owner's: fetch the program if it is needed, connect and prove; also while off, then stop again.
        "" or the label of what went wrong."""
        with self.cond:
            self.checking += 1
            self.failure = None
        try:
            self.program.get()
            self.need()
            return ""
        except Down as e:
            with self.cond:
                self.failure = (self.clock(), e.label)
            return e.label
        except Exception:                                # noqa: BLE001
            return "Not Connected"
        finally:
            with self.cond:
                self.checking -= 1
            if not self.on() and not self.checking:
                failure = self.failure
                self.stop()
                self.failure = failure

    def changed(self) -> None:
        """Another region was chosen."""
        self.auto = None
        busy = self.link is not None or self.connecting
        self.stop()
        if busy and self.on():
            self.wake()

    def stop(self) -> None:
        with self.cond:
            self.epoch += 1
            self._drop()
            self.failure, self.doh = None, False
            self.cond.notify_all()

    def state(self) -> str:
        if not self.on() and not self.checking:
            return "off"
        if self.connecting:
            return "connecting"
        if self.link is not None and self.link.alive():
            return "up"
        return "failed" if self.failure else "resting"

    def status(self) -> dict:
        a, on_ = self.account.read(), self.on()
        label = self.note or (self.failure[1] if self.failure else "")
        if not label and on_:
            label = ("Sign In Needed" if not self.account.signed_in() else "Sign-In Refused" if a.get("refused")
                     else "Try Tomorrow" if a.get("blocked_until", 0) > self.now() else "")
        return {"on": on_, "offer": OFFER, "signed_in": self.account.signed_in(), "state": self.state(), "why": label,
                "region": self.settings()[0], "regions": self.servers.listed()}

    # ---- bringing it up

    def _may_sign(self) -> None:
        a = self.account.read()
        if not self.account.signed_in():
            raise down("Sign In Needed")
        if a.get("refused"):
            raise down("Sign-In Refused")
        if a.get("blocked_until", 0) > self.now():
            raise down("Try Tomorrow")

    def _token(self, anew: bool = False) -> str:
        a = self.account.read()
        if a.get("token") and not anew:
            return a["token"]
        if not a.get("password") or self.now() - a.get("tried_at", 0) < self.SIGN_IN_S:
            raise down()                                 # by itself, one sign-in in six hours
        status, body = self.web.fetch(TOKEN_URL, {"username": a["user"], "password": a["password"]})
        self.account.change(tried_at=self.now())         # (only a sign-in PIA answered counts)
        if status in (401, 403):
            self.account.change(refused=True, token="")
            raise down("Sign-In Refused")
        if status == 429:
            self.account.change(blocked_until=self.now() + self.BLOCKED_S)
            raise down("Try Tomorrow")
        try:
            token = json.loads(body).get("token")
        except (ValueError, AttributeError):
            token = None
        if status != 200 or not isinstance(token, str) or token.strip() in ("", "null"):
            raise down()
        self.account.change(token=token, token_at=self.now())
        return token

    def _region(self) -> dict:
        regions, want = self.servers.regions(), self.settings()[0]
        if want != "auto":
            if want not in regions or not self.servers.usable(regions[want]):
                raise down("Region Not Available")
            return regions[want]
        if self.auto and self.auto[1] > self.now() and self.servers.usable(regions.get(self.auto[0]) or {"offline": True}):
            return regions[self.auto[0]]
        near = [(i, r) for i, r in regions.items() if r.get("auto_region") and not r.get("geo") and self.servers.usable(r)
                and (r.get("servers") or {}).get("meta")]
        times: dict[str, float] = {}
        room, end = threading.Semaphore(16), time.monotonic() + 3

        def time_one(ident: str, ip: str) -> None:
            with room:
                left = end - time.monotonic()
                if left > 0 and sec.address_inside(ip) is False:
                    with sec.building_tunnel([(ip, PING_PORT)]):
                        if (took := self.web.reach(ip, PING_PORT, left)) is not None:
                            times[ident] = took
        threads = [threading.Thread(target=time_one, args=(i, str(r["servers"]["meta"][0].get("ip"))), daemon=True) for i, r in near]
        for t in threads:
            t.start()
        for t in threads:
            t.join(max(0.0, end - time.monotonic()) + 0.5)
        if not times:
            raise down()
        best = min(dict(times), key=times.get)
        self.auto = (best, self.now() + 86400)
        return regions[best]

    def _register(self, region: dict) -> dict:
        """A new key at one of up to three servers of the region: what the program's settings need."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import x25519

        token, signed_anew = self._token(), False
        servers = self.servers.usable(region)[:3]
        i = 0
        while i < len(servers):
            ip, name = servers[i]["ip"], servers[i]["cn"]
            key = x25519.X25519PrivateKey.generate()
            private = base64.b64encode(key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                         serialization.NoEncryption())).decode()
            public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
            try:
                with sec.building_tunnel([(ip, KEY_PORT)]):
                    got = json.loads(self.web.add_key(ip, name, token, public))
            except Exception:                            # noqa: BLE001 - unreachable or not PIA: the next one
                i += 1
                continue
            if not isinstance(got, dict) or got.get("status") != "OK":
                if signed_anew:
                    i += 1
                    continue
                token, signed_anew, i = self._token(anew=True), True, 0      # perhaps the token: one new sign-in
                continue
            try:
                if got["peer_pubkey"] != public:
                    raise ValueError("not our key")
                server_key = base64.b64decode(got["server_key"], validate=True)
                port = int(got["server_port"])
                dns = [str(_v4(x)) for x in got["dns_servers"]][:3]
                if len(server_key) != 32 or not 0 < port < 65536 or not dns:
                    raise ValueError("damaged")
                return {"private": private, "address": str(_v4(got["peer_ip"])), "dns": dns, "port": port,
                        "public": base64.b64encode(server_key).decode(), "ip": str(_v4(ip))}
            except (KeyError, ValueError, TypeError):
                i += 1
        raise down()

    def _start(self, command: list[str], conf: Path, info: int):
        tmp = conf.parent / "tmp"
        tmp.mkdir(exist_ok=True)
        proc = subprocess.Popen([*command, "-s", "-c", str(conf), "-i", f"127.0.0.1:{info}"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(conf.parent),
                                env={"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"), "TEMP": str(tmp), "TMP": str(tmp)},
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.job_add(proc)
        return proc

    def _bring_up(self, epoch: int, end: float) -> Link:
        self._may_sign()
        proc = conf = None
        try:
            with sec.building_tunnel():
                with self.program.held() as command:
                    way = self._register(self._region())
                    if epoch != self.epoch or self.clock() >= end:
                        raise down()
                    port, info, password = _free_port(), _free_port(), secrets.token_urlsafe(32)
                    conf = sec.run_folder(self.root, "vpn") / "c.conf"
                    conf.parent.mkdir(parents=True, exist_ok=True)
                    conf.write_text(f"[Interface]\nPrivateKey = {way['private']}\nAddress = {way['address']}/32\nDNS = {', '.join(way['dns'])}\n"
                                    f"MTU = 1420\n[Peer]\nPublicKey = {way['public']}\nEndpoint = {way['ip']}:{way['port']}\n"
                                    f"AllowedIPs = 0.0.0.0/0\nPersistentKeepalive = 25\n[http]\nBindAddress = 127.0.0.1:{port}\n"
                                    f"Username = fixer\nPassword = {password}\n", encoding="ascii")
                    proc = self._start(command, conf, info)
            link = Link(self, proc, port, password, way["dns"], info)
            self._prove(link, min(end, self.clock() + self.PROVE_S))
            return link
        except BaseException:
            if proc is not None:
                self._end(proc)
            raise
        finally:
            if conf is not None:
                for wait in (0, 0.1, 0.5):
                    time.sleep(wait)
                    with contextlib.suppress(OSError):
                        conf.unlink(missing_ok=True)
                        break

    def _prove(self, link: Link, end: float) -> None:
        """The program lives and owns both ports, refuses a request without the password, a name is answered through the tunnel and
        the server has shaken hands."""
        while not {link.port, link.info} <= _listening(link.proc.pid):
            if link.proc.poll() is not None or self.clock() >= end:
                raise down()
            time.sleep(0.1)
        if _asked(link.port, "CONNECT 192.0.2.1:443 HTTP/1.1\r\nHost: 192.0.2.1:443\r\n\r\n")[0] != 407:
            raise down()
        self.doh = False
        try:
            self._ask(link, "www.privateinternetaccess.com")
        except OSError:
            self.doh = True                              # no answer over TCP 53: DNS over HTTPS, also inside the tunnel
            _ask_https(link, "www.privateinternetaccess.com")
        while not self._metrics(link).get("last_handshake_time_sec", 0):
            if link.proc.poll() is not None or self.clock() >= end:
                raise down()
            time.sleep(0.2)

    def _metrics(self, link: Link) -> dict:
        status, _, body = _asked(link.info, "GET /metrics HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        if status != 200:
            raise OSError("no status")
        rows = (x.partition("=") for x in body.decode("ascii", "replace").split())
        return {k: int(v) for k, sep, v in rows if sep and v.isdigit()}

    def _carried(self, link: Link) -> int:
        """How many connections the program holds open for us."""
        import psutil
        try:
            return sum(1 for c in psutil.Process(link.proc.pid).net_connections(kind="tcp")
                       if c.status == psutil.CONN_ESTABLISHED and c.laddr and c.laddr.port == link.port)
        except psutil.Error:
            return 0

    # ---- ending and watching

    @staticmethod
    def _end(proc) -> None:
        with contextlib.suppress(Exception):
            proc.kill()
            proc.wait(5)

    def _drop(self) -> None:
        """(With the lock held.) Ends the program and forgets its key, password and names."""
        self.serial += 1
        self.names.clear()
        if self.link is not None:
            self._end(self.link.proc)
            self.link = None

    def tick(self) -> None:
        """What the watcher does every 20 s: stop when switched off, connect anew when the program died or the server went quiet,
        rest without use. Resting exposes nothing: the switch stays on, and the next connection waits for the tunnel."""
        with self.cond:
            link = self.link
            if link is None or self.connecting or self.checking:
                return
        if not self.on():
            return self.stop()
        try:
            if link.proc.poll() is not None:
                raise OSError("gone")
            m = self._metrics(link)
        except OSError:
            return self._anew(link)
        sent, shook = m.get("tx_bytes", 0), m.get("last_handshake_time_sec", 0)
        t = self.clock()
        if shook and self.now() - shook > self.STALE_S and self.sent and sent > self.sent[-1][1]:
            return self._anew(link)
        self.sent.append((t, sent))
        while len(self.sent) > 1 and self.sent[1][0] <= t - 60:
            self.sent.popleft()
        if self._carried(link):
            self.used = t
        elif t - self.used >= self.settings()[1] * 60 and sent - self.sent[0][1] < 4096:
            with self.cond:
                if self.link is link:
                    self.epoch += 1
                    self._drop()

    def _anew(self, link: Link) -> None:
        with self.cond:
            if self.link is not link:
                return
            self._drop()
        for again in (True, False):
            try:
                self.need()
                return
            except Down:
                if again:
                    with self.cond:
                        self.failure = None

    def _start_watch(self) -> None:
        if not self.watch or self._watcher is not None:
            return

        def watch():
            while True:
                time.sleep(self.EVERY_S)
                with contextlib.suppress(Exception):
                    self.tick()
        self._watcher = threading.Thread(target=watch, daemon=True, name="vpn-watch")
        self._watcher.start()


def _v4(text):
    ip = sec.literal_address(str(text))
    if ip is None or ip.version != 4:
        raise ValueError("not an IPv4 address")
    return ip


def _listening(pid: int) -> set[int]:
    import psutil
    try:
        return {c.laddr.port for c in psutil.Process(pid).net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN}
    except psutil.Error:
        return set()


# ---------------------------------------------------------------- the switch

def door_key(root: str | os.PathLike) -> str:
    """The key of the VPN search server's door: made once, kept sealed; set_vpn_search.py gives it to that server."""
    p = Path(root) / "vpn" / "door"
    if said := (sec.read_text(p) or "").strip():
        return said
    p.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(32)
    sec.write_text(p, key)
    return key


def write_switch(root: str | os.PathLike, turn_on: bool, change_local) -> None:
    """The mark and local.json's "vpn"; `change_local(how)` changes local.json. On: the mark first, so it holds from then on. Off:
    local.json first, then the mark; if either fails it stays on. Raises what failed."""
    mark = Path(root).joinpath(*sec.VPN_MARK)
    if turn_on:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_bytes(b"on\n")
        change_local(lambda d: d.update(vpn=1))
    else:
        change_local(lambda d: d.update(vpn=0))
        mark.unlink(missing_ok=True)


def _connections() -> list:
    """This process's TCP connections that go out to a public address (not those that came in)."""
    import psutil
    every = psutil.Process().net_connections(kind="tcp")
    ours = {c.laddr.port for c in every if c.status == psutil.CONN_LISTEN and c.laddr}
    return [(c.raddr.ip, c.raddr.port) for c in every
            if c.raddr and c.laddr.port not in ours and not sec.stays_direct(c.raddr.ip)
            and c.status in (psutil.CONN_ESTABLISHED, psutil.CONN_SYN_SENT, psutil.CONN_SYN_RECV)]


def cut_direct(restart=None, wait: float = 5.0, left=_connections) -> int:
    """At switch-on: shuts every public connection this process made direct, found among the sockets that are open now by its peer
    (ssl moves a handle into a new object, so no object is remembered). What is left after `wait` seconds, `restart` deals with.
    How many."""
    cut = 0

    def shut() -> int:
        n = 0
        with _NOTED_LOCK:
            noted = set(_NOTED)
        for sock, peer in _open_sockets():
            if peer in noted and not sec.stays_direct(peer[0]):
                with contextlib.suppress(OSError):
                    socket.socket.shutdown(sock, socket.SHUT_RDWR)       # (an ssl one's own would only forget its ssl part first)
                    n += 1
        return n
    cut += shut()
    end = time.monotonic() + wait
    while left():
        if time.monotonic() >= end:
            if restart:
                restart()
            break
        time.sleep(0.2)
        cut += shut()
    return cut


class Sentry:
    """While on, ends any program below this one that has a public connection. A backstop and an alarm: it is late by up to two
    seconds and sees neither UDP nor a lookup made by Windows' service."""

    EVERY_S = 2

    def __init__(self, on_, skip=lambda: set(), told=lambda: None, programs=None):
        self.on, self.skip, self.told, self.programs = on_, skip, told, programs or self._below
        self._thread = None

    @staticmethod
    def _below() -> list:
        """[(process, [public peers])] of everything this process started."""
        import psutil
        out = []
        for p in psutil.Process().children(recursive=True):
            with contextlib.suppress(psutil.Error):
                out.append((p, [c.raddr.ip for c in p.net_connections(kind="tcp")
                                if c.raddr and not sec.stays_direct(c.raddr.ip)]))
        return out

    def tick(self) -> int:
        if not self.on():
            return 0
        ended, skip = 0, self.skip()
        for p, public in self.programs():
            if public and p.pid not in skip:
                with contextlib.suppress(Exception):
                    for child in p.children(recursive=True):
                        child.kill()
                with contextlib.suppress(Exception):
                    p.kill()
                    ended += 1
        if ended:
            self.told()
        return ended

    def start(self) -> None:
        if self._thread is not None:
            return

        def watch():
            while True:
                time.sleep(self.EVERY_S)
                with contextlib.suppress(Exception):
                    self.tick()
        self._thread = threading.Thread(target=watch, daemon=True, name="vpn-sentry")
        self._thread.start()


# ---------------------------------------------------------------- the gate: the way out of Fixer's own child programs

class Refused(OSError):
    pass


def _auth(key: str) -> bytes:
    return b"Basic " + base64.b64encode(f"fixer:{key}".encode())


class _Way(socketserver.BaseRequestHandler):
    """One connection from a child: CONNECT or a plain request with the key; the name is looked up here, an inside address is
    refused, and the checked address is what is connected to (through the hook, so it goes the way the switch says)."""

    def reply(self, line: str, body: bytes = b"", more: str = "") -> None:
        self.request.sendall(f"HTTP/1.1 {line}\r\n{more}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii") + body)

    def handle(self):
        c, head, gate = self.request, b"", self.server.gate
        c.settimeout(60)
        try:
            if gate.only_from and self.client_address[0] not in gate.only_from:
                return
            while b"\r\n\r\n" not in head:
                more = c.recv(65536)
                if not more or len(head) > 65536:
                    return
                head += more
            head, _, rest = head.partition(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ")
            said = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
            if not hmac.compare_digest(said.get("proxy-authorization", "").encode("latin-1"), _auth(gate.key)):
                return self.reply("407 Proxy Authentication Required", more="Proxy-Authenticate: Basic\r\n")
            if method == "GET" and target.startswith("/"):
                return self.question(target)
            tunnel = method == "CONNECT"
            u = urllib.parse.urlsplit("//" + target if tunnel else target)
            port = u.port or (443 if tunnel else 80)
            if not tunnel and u.scheme != "http" or gate.ports and port not in gate.ports:
                return self.reply("403 Forbidden")
            # A plain request is for one address only: what follows its body would be for whatever host comes next.
            body = None if tunnel or "chunked" in said.get("transfer-encoding", "").lower() else int(said.get("content-length") or 0)
            try:
                up = gate.connect(u.hostname or "", port)
            except Down as e:
                return self.reply("503 Service Unavailable", e.said.encode("utf-8"), f"X-Why: {e.label}\r\n")
            except Refused:
                return self.reply("403 Forbidden")
            except OSError:
                return self.reply("502 Bad Gateway")
            with up:
                if tunnel:
                    c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                else:
                    path = urllib.parse.urlunsplit(("", "", u.path or "/", u.query, ""))
                    keep = [x for x in lines[1:] if x.split(":")[0].strip().lower() not in ("proxy-connection", "proxy-authorization", "connection")]
                    if body is not None:
                        rest, body = rest[:body], body - len(rest[:body])
                    rest = ("\r\n".join([f"{method} {path} {version}", *keep, "Connection: close"]) + "\r\n\r\n").encode("latin-1") + rest
                if rest:
                    up.sendall(rest)
                while True:
                    ready, _, _ = select.select([c, up], [], [], 600)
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
        except (OSError, ValueError):
            return

    def question(self, target: str) -> None:
        """For a hooked child: whether the switch is on, and the addresses of a name."""
        u = urllib.parse.urlsplit(target)
        if u.path == "/on":
            return self.reply("200 OK", json.dumps({"on": on()}).encode())
        name = urllib.parse.parse_qs(u.query).get("h", [""])[0]
        if u.path != "/name" or not name:
            return self.reply("404 Not Found")
        try:
            found = [a[4][0] for a in socket.getaddrinfo(name, None, 0, socket.SOCK_STREAM)]
        except Down as e:
            return self.reply("503 Service Unavailable", more=f"X-Why: {e.label}\r\n")
        except OSError:
            return self.reply("404 Not Found")
        self.reply("200 OK", json.dumps(found).encode())


class _GateServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


class Gate:
    def __init__(self, host: str = "127.0.0.1", port: int = 0, key: str = "", only_from: set | None = None, ports: set | None = None):
        self.key = key or secrets.token_urlsafe(32)                   # new at every start
        self.only_from, self.ports = only_from, ports
        self.server = _GateServer((host, port), _Way)
        self.server.gate = self
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True, name="vpn-gate").start()

    def __repr__(self) -> str:
        return "<gate>"

    def url(self) -> str:
        return f"http://fixer:{self.key}@127.0.0.1:{self.port}"

    def connect(self, host: str, port: int) -> socket.socket:
        h = sec.link_host(host.strip().strip("[]")).rstrip(".").lower()
        if not h or sec.literal_address(h) is None and sec.stays_direct(h):
            raise Refused("inside")
        found = socket.getaddrinfo(h, port, 0, socket.SOCK_STREAM)
        if not found or any(sec.address_inside(a[4][0]) is not False for a in found):
            raise Refused("inside")
        last: Exception = OSError("no address")
        for a in sorted(found, key=lambda a: a[0] != socket.AF_INET):
            try:
                s = socket.create_connection((a[4][0], port), timeout=30)
                s.settimeout(600)
                return s
            except Down:
                raise
            except OSError as e:
                last = e
        raise last

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class _ByGate:
    """What a child program carries with: the server's gate. It never talks to the tunnel program and never builds it."""

    class _Link:
        host, user = "127.0.0.1", "fixer"

        def __init__(self, port: int, key: str):
            self.port, self.password = port, key

        def alive(self) -> bool:
            return True

    def __init__(self, port: int, key: str):
        self.link = self._Link(port, key)

    def need(self):
        return self.link

    def look_up(self, name: str) -> list[str]:
        head = (f"GET /name?{urllib.parse.urlencode({'h': name})} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                f"Proxy-Authorization: {_auth(self.link.password).decode()}\r\n\r\n")
        try:
            status, top, body = _asked(self.link.port, head, timeout=60)
        except OSError:
            raise down() from None
        if status == 200:
            return [str(x) for x in json.loads(body)]
        if said := re.search(rb"X-Why: ([A-Za-z -]{1,40})", top):
            raise down(said.group(1).decode())
        if status == 404:
            raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
        raise down()


def child(port: int, key: str, root: str | os.PathLike | None = None) -> None:
    """In a child program of the server: the hook and the audit wall, carrying through the server's gate. Without a gate (port 0)
    a public connection with the switch on is refused."""
    install(root)
    carry_with(_ByGate(int(port), key) if int(port or 0) else None)
    sec.net_wall(_ROOT[0])
