"""At-rest encryption for the server's small config files — keys.json (the pairing keys), macros.json (the owner's
macros) and library.json (the LoRA catalog).

These are persistent config, so they can't live only in RAM like request content does; they must sit on disk. This
module seals them with Windows DPAPI (CryptProtectData, **user scope**) through ctypes — no third-party dependency,
and, crucially, **no app-managed key file**: the decryption capability is held by the OS and bound to the Windows
account the server runs as. So there is no "secret zero" plaintext key sitting next to the data (which is exactly the
trap that made encrypting one file while keys.json stayed plaintext pointless).

Design notes:
  * User scope (not machine): an offline-disk attacker needs the Windows account's secret (its password) to decrypt;
    another local user can't read it. The server and pair.py both run as that user, and DPAPI user-scope blobs
    decrypt across processes of the same user (verified).
  * A sealed file begins with a short MAGIC marker so a legacy *plaintext* file is told apart from a sealed blob and
    read transparently — the migration is seamless and reads never break.
  * write_text verifies it can decrypt what it just sealed BEFORE replacing the file, so a config is never left in a
    state this machine can't read back.
  * If DPAPI ever can't decrypt (e.g. a full Windows password *reset*, not a change — rare), keys.json becomes
    unreadable and the only consequence is re-pairing the phone from the QR. No silent data loss. Writers refuse
    to touch an unreadable file; the way out is set_aside() (`python pair.py --reset keys` / `--reset library`),
    which renames the file and keeps it.

This module stays dependency-free and import-light so pair.py (tkinter/qrcode only) can use it without pulling in the
heavy server module.
"""
from __future__ import annotations

import base64
import contextlib
import ctypes
import errno
import ipaddress
import json
import os
import re
import shutil
import _socket
import socket
import stringprep
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

try:                                     # Windows: the cross-process lock; absent elsewhere
    import msvcrt
except ImportError:                      # pragma: no cover
    msvcrt = None
try:                                     # POSIX fallback (the server only ever runs on Windows)
    import fcntl
except ImportError:
    fcntl = None

_UI_FORBIDDEN = 0x1
MAGIC = b"FXDP1\n"                       # marks our sealed blob; plaintext JSON never starts with this

# Windows-only (DPAPI). Guarded so a non-Windows import of the server never crashes here; sealing/unsealing then
# raises if actually used off-Windows (the server only ever runs on Windows).
try:
    import ctypes.wintypes as wt

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _AVAILABLE = True
except Exception:                        # noqa: BLE001  (non-Windows: wintypes/windll absent)
    _AVAILABLE = False


def _in(data: bytes) -> _BLOB:
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _protect(data: bytes) -> bytes:
    if not _AVAILABLE:
        raise RuntimeError("DPAPI is only available on Windows")
    inp, out = _in(data), _BLOB()
    if not _crypt32.CryptProtectData(ctypes.byref(inp), ctypes.c_wchar_p("fixer-cfg"),
                                     None, None, None, _UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


def _unprotect(data: bytes) -> bytes:
    if not _AVAILABLE:
        raise RuntimeError("DPAPI is only available on Windows")
    inp, out = _in(data), _BLOB()
    if not _crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None,
                                       _UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


# ---- staying inside (12-24: Fixer is confined, secure and encrypted)
# The install folder is encrypted by Windows (EFS) and closed to other accounts; the Windows Temp folder, Documents and the
# rest of the disk are not. So temporary files go to a folder inside the install, and Fixer's own code cannot write anywhere
# else. A change to this file always asks the owner, and fixer_self.health() fails an update that runs without the guard.
_OUTER: Path | None = None                 # the Windows Temp folder, remembered when temp_inside() moves away from it
_INSIDE: str | None = None                # the folder this process may write in, once confine() has run
_UNINSTALLER = re.compile(r"(fixer-uninstall|fxu)-[0-9a-f]{8}[.]ps1")   # must sit outside: it deletes the install
_KEPT = ("self/anchor", "Put Fixer Back.cmd")   # in the install, and still not this process's: the way back (fixer_anchor.py)
_WRITES = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def _norm(path) -> str:
    p = os.path.normcase(os.path.abspath(os.fsdecode(path)))
    return p[4:] if p.startswith("\\\\?\\") and p[5:6] == ":" else p


def _within(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def windows_temp(root: str | os.PathLike) -> Path:
    """The user's ordinary Temp folder (unencrypted), also when this process was started with its own inside `root`.
    Only the uninstaller belongs there."""
    if _OUTER is not None:
        return _OUTER
    t = os.environ.get("TEMP") or tempfile.gettempdir()
    if _within(_norm(t), _norm(root)) and os.environ.get("LOCALAPPDATA"):
        t = os.path.join(os.environ["LOCALAPPDATA"], "Temp")
    return Path(t)


def temp_inside(root: str | os.PathLike, empty: bool = False, folder: str | os.PathLike | None = None) -> Path:
    """Temporary files of this process and of every program it starts (the browser's profile too) go to `root`/tmp, or to
    `folder` inside it. empty=True clears what an earlier run left there."""
    global _OUTER
    _OUTER = windows_temp(root)
    now = os.environ.get("TEMP") or ""
    if folder is None and not empty and _within(_norm(now or root), _norm(Path(root) / "run")):
        folder = now                       # started by a server that keeps its files in the hidden folder: there too
    d = Path(folder) if folder else Path(root) / "tmp"
    if empty:
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = tempfile.tempdir = str(d)
    return d


def _may_write(path) -> bool:
    if isinstance(path, int) or path is None:            # already open
        return True
    p = _norm(path)
    if _within(p, _INSIDE) or p == os.path.normcase(os.devnull):
        kept = [os.path.join(_INSIDE, os.path.normcase(x)) for x in _KEPT]
        return not any(_within(p, k) for k in kept)
    if p.startswith("\\\\.\\") and p[5:6] != ":":          # a device (NUL, a pipe), not a disk by its device name
        return True
    return bool(_UNINSTALLER.fullmatch(os.path.basename(p))) and os.path.dirname(p) == _norm(windows_temp(_INSIDE))


def _holds_none(path) -> bool:
    """No folder that has the way back in it: moved or deleted, that would go along."""
    return isinstance(path, int) or not any(_within(k, _norm(path)) and os.path.lexists(k) for k in (os.path.join(_INSIDE, os.path.normcase(x)) for x in _KEPT))


# Rights and ways of opening by which _winapi.CreateFile changes something: any right to write, delete or re-mark (also "all I may"),
# or making, emptying or deleting-on-close.
_WIN_WRITES = 0x40000000 | 0x10000000 | 0x02000000 | 0x10000 | 0x40000 | 0x80000 | 0x2 | 0x4 | 0x10 | 0x40 | 0x100
_WIN_MAKES, _DELETE_ON_CLOSE = (1, 2, 4, 5), 0x04000000


def _database(name) -> str | None:
    """The file sqlite3.connect may write, or None: in memory, or opened for reading only."""
    name = os.fsdecode(name)
    if name in ("", ":memory:"):
        return None
    if not name.startswith("file:"):
        return name
    path, _, query = name[5:].partition("#")[0].partition("?")
    if re.search(r"(?:^|&)(?:mode=(?:ro|memory)|immutable=1)(?:&|$)", query):
        return None
    if path.startswith("//"):                            # file://authority/path
        path = "/" + path[2:].partition("/")[2]
    path = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), path)
    return None if path == ":memory:" else path.lstrip("/") if path[2:3] == ":" else path


def _guard(event: str, args) -> None:
    if event == "open":
        path, mode, flags = args
        if not (set(mode) & set("wax+") if isinstance(mode, str) else (flags or 0) & _WRITES):
            return
    elif event in ("os.rename", "os.link", "os.symlink"):   # (os.replace raises os.rename) from, to
        path = args[1]
        if event == "os.rename" and not (_may_write(args[0]) and _holds_none(args[0])):     # moved away is deleted where it was
            raise PermissionError(13, "Fixer only changes files inside its own folder", os.fsdecode(args[0]))
    elif event == "_winapi.CopyFile2":                    # (shutil.copy2) from, to
        path = args[1]
    elif event == "_winapi.CreateFile":
        path, access, _, disposition, flags = args[:5]
        if not (access & _WIN_WRITES or disposition in _WIN_MAKES or flags & _DELETE_ON_CLOSE):
            return
    elif event == "_winapi.CreateJunction":               # what it leads to, where it lies: both inside, or one writes through it
        path = args[1]
        if not _may_write(args[0]):
            raise PermissionError(13, "Fixer only writes inside its own folder", os.fsdecode(args[0]))
    elif event == "sqlite3.connect":
        if (path := _database(args[0])) is None:
            return
    elif event in ("os.mkdir", "os.remove", "os.rmdir", "os.truncate", "os.chmod", "os.chown", "os.utime", "shutil.rmtree"):
        # 12-25: deleting, emptying and re-marking count as writing. Before, only making and opening were stopped, so
        # code here could delete or empty a file anywhere on the computer. (os.unlink raises os.remove; a file that is
        # already open, given as a number, passed the check when it was opened.)
        path = args[0]
    else:
        return
    if not _may_write(path) or (event == "shutil.rmtree" and not _holds_none(path)):
        raise PermissionError(13, "Fixer only writes inside its own folder", os.fsdecode(path))


def confine(root: str | os.PathLike) -> None:
    """From here on this process's Python code can only write inside `root`; anything else is refused with a
    PermissionError. It cannot be taken off again. It covers Python code, not the programs it starts (those get their
    folders inside `root` by their own settings and temp_inside)."""
    global _INSIDE
    if _INSIDE is None:
        _INSIDE = _norm(root)
        sys.addaudithook(_guard)


def confined() -> bool:
    """Is the guard on? Tried, not assumed: a write beside the install must be refused (nothing is created if it isn't:
    the folder in the path does not exist)."""
    if _INSIDE is None:
        return False
    try:
        open(os.path.join(os.path.dirname(_INSIDE), "fixer-no-such-folder", "x"), "w").close()
    except PermissionError:
        return True
    except OSError:
        pass
    return False


# ---- Fixer's own VPN (12-27): the switch, and the wall under every public connection
# The switch alone says whether a public connection may go direct; the tunnel's state never does. fixer_tunnel.py carries the
# connections; this file holds what must be true without it: what "on" means, and an audit hook that can't be taken off.
VPN_MARK = ("vpn", "on")                   # beside local.json's "vpn": either of the two says on
# what is asked for, by these names and no others, while the tunnel itself is built (PIA's two, and GitHub for the program)
SETUP_HOSTS = ("serverlist.piaservers.net", "www.privateinternetaccess.com", "github.com", "objects.githubusercontent.com",
               "release-assets.githubusercontent.com")
_NET_EVENTS = frozenset(("socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo", "socket.gethostbyname",
                         "socket.gethostbyaddr", "socket.getnameinfo"))
_VPN = threading.local()                   # .setup: the marks of the thread that builds the tunnel; .inside
_NET: list = []                            # [root] once net_wall has run
_SOCKS: list = []                          # [root] once the socket functions are walled (wall_sockets)
_PINNED: list = []                         # [True] in a service that was started with the VPN on (no_programs)


class VpnDown(OSError):
    """A public connection that is refused because of the VPN. `said`: the words for the chat; `label`: for the app's page."""

    def __init__(self, said: str, label: str = ""):
        super().__init__(errno.ENETDOWN, said)
        self.said, self.label = said, label

    def __str__(self) -> str:
        return self.said


def vpn_switch(root: str | os.PathLike) -> bool | None:
    """What the switch says: the mark, or "vpn" in local.json. None: it can't be read (tried a few times: a file that is being
    written is soon whole). Only a missing file says nothing. No environment variable is asked."""
    if _PINNED:                                            # a service started while on: it is stopped when the switch changes
        return True
    for again in (0.02, 0.05, None):
        try:
            try:
                os.stat(os.path.join(root, *VPN_MARK))
                return True
            except FileNotFoundError:
                pass
            try:
                v = load_settings(os.path.join(root, "local.json"))
            except FileNotFoundError:
                return False
            if not isinstance(v, dict):
                raise ValueError("not a settings file")
            v = v.get("vpn")
            return v not in (None, "") and float(v) >= 1
        except Exception:                                  # noqa: BLE001
            if again is None:
                return None
            time.sleep(again)


def vpn_on(root: str | os.PathLike) -> bool:
    """Is the VPN switched on? What can't be read counts as on: nothing new goes out direct."""
    return vpn_switch(root) is not False


UNREAD_S = 5.0                              # a switch unreadable for this long is taken for on by vpn_settled too
_UNREAD: list = [0.0]                       # since when it can't be read


def vpn_settled(root: str | os.PathLike) -> bool | None:
    """For what would cut a connection or end a program, which one bad read must not do. None: unreadable for the moment, so
    leave what is there as it is."""
    said = vpn_switch(root)
    if said is not None:
        _UNREAD[0] = 0.0
        return said
    _UNREAD[0] = _UNREAD[0] or time.monotonic()
    return True if time.monotonic() - _UNREAD[0] >= UNREAD_S else None


_NUMERIC = re.compile(r"(0x[0-9a-f]+|[0-9]+)([.](0x[0-9a-f]+|[0-9]+)){0,3}", re.I)   # 2130706433, 127.1, 0x8080808 are addresses too


# A zone is an interface's number, 1 to 2^32-1, on fe80::/10 only: with any other ending Windows asks a name server for the whole text
_ZONE = re.compile(r"[0-9]{1,10}")
_LINK_LOCAL = ipaddress.ip_network("fe80::/10")


def literal_address(host: str):
    """The address a text of plain letters stands for without any lookup, or None: it is a name. str() of it is Fixer's own
    writing of it, the only text of it that is handed down."""
    host = str(host)
    if not host.isascii():                                 # full-width and circled digits are a number to the resolver, not here
        return None
    host, percent, zone = host.partition("%")
    if percent and not (_ZONE.fullmatch(zone) and 0 < int(zone) <= 0xFFFFFFFF):
        return None
    ip = None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if _NUMERIC.fullmatch(host):
            try:
                ip = ipaddress.ip_address(socket.inet_aton(host))
            except (OSError, ValueError):
                pass
    if percent:
        return ipaddress.ip_address(f"{ip}%{int(zone)}") if ip is not None and ip in _LINK_LOCAL else None
    return ip


def numeric_only(host) -> bool:
    """Does Windows itself read this very text as an address? Asked with the flag under which nothing is looked up."""
    was, _VPN.inside = getattr(_VPN, "inside", False), True      # (this call raises the audit event too)
    try:
        _socket.getaddrinfo(host, None, 0, _socket.SOCK_DGRAM, 0, _socket.AI_NUMERICHOST)
        return True
    except (OSError, ValueError):
        return False
    finally:
        _VPN.inside = was


def link_host(host) -> str:
    """A link's host as it is judged: one with letters that are not plain in its punycode form, and then it is a name. "": it has
    no clean form, or reads as a number there, and is asked of nobody."""
    host = str(host or "")
    if host.isascii():
        return host
    name = resolver_name(host)
    return "" if literal_address(name) is not None else name


def address_inside(host: str) -> bool | None:
    """Is this literal address one that is not public, so that nothing from outside may ask for it (a child at the gate, a page)?
    None: it is no literal address. It says nothing about what goes direct: stays_direct does."""
    ip = literal_address(host)
    if ip is None:
        return None
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified or not ip.is_global)


# This PC and the home network. Nothing else: not the provider's shared range (100.64/10), no range kept for documents or tests.
HOME_NETS = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10." "0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                    "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))
def stays_direct(host) -> bool:
    """With the VPN on: may this be handed to Windows as it is, to look up, connect or send? THE one place that says yes, and only
    for an allow-list, judged on the very text or bytes the resolver and the socket are given:
      - "" and "<broadcast>" (the socket module's words for no address and for the home network's broadcast);
      - an address of HOME_NETS that Windows too reads as a number, however it is written; an IPv4 address inside ::ffff: is
        judged as itself. The other forms that carry one inside (::a.b.c.d, NAT64, 6to4, Teredo) go out over the public IPv6
        network whatever is inside, so none of them is in HOME_NETS;
      - "localhost" and this PC's own name, which Windows answers from itself. No other name: one of a single word is asked of a
        name server too, with the endings Windows adds. A home machine is reached by its address.
    Everything else is public: a letter that is not plain, a dot, a port, a space, bytes that are not ASCII, or anything that
    can't be judged. What is public is carried through the tunnel or refused."""
    try:
        if isinstance(host, (bytes, bytearray)):
            host = bytes(host).decode("ascii")
        if not isinstance(host, str) or not host.isascii():
            return False
        if host in ("", "<broadcast>"):
            return True
        ip = literal_address(host)
        if ip is not None:
            inner = getattr(ip, "ipv4_mapped", None) or ip
            return any(inner in net for net in HOME_NETS) and numeric_only(host)
        return host.lower() in ("localhost", socket.gethostname().lower())
    except Exception:                                      # noqa: BLE001 - what can't be judged is public
        return False


_LABELS = re.compile(r"[a-z0-9_-]+(?:[.][a-z0-9_-]+)*")


def resolver_name(host) -> str:
    """A public name in the form the tunnel is asked for it: its idna form (in which the other full stops are dots too), lower
    case, without the last dot. "": it has no clean form (a character that would be dropped or can't be sent, or one no host
    name holds), and it is asked of nobody. This never says that anything goes direct."""
    try:
        if isinstance(host, (bytes, bytearray)):
            text = bytes(host).decode("ascii")             # bytes go to Windows as they are
        else:
            text = str(host)
            if not text.isascii():
                if any(stringprep.in_table_b1(c) or unicodedata.category(c)[0] in "CZ" for c in text):
                    return ""                              # soft hyphen, zero width and their like
                text = text.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    text = text.lower().removesuffix(".")
    return text if _LABELS.fullmatch(text) else ""


@contextlib.contextmanager
def building_tunnel(allow=()):
    """While open, this thread may look up SETUP_HOSTS and connect to what they answered with (port 443), and to the (ip, port)
    pairs of `allow` (the servers of PIA's signed list)."""
    was = getattr(_VPN, "setup", None)
    _VPN.setup = set(was or ()) | {(str(i), int(p)) for i, p in allow}
    try:
        yield
    finally:
        _VPN.setup = was


def setup_name(host) -> bool:
    """One of SETUP_HOSTS, exactly as written there, asked for by the thread that builds the tunnel."""
    return getattr(_VPN, "setup", None) is not None and isinstance(host, str) and host in SETUP_HOSTS


def setup_found(addresses, port: int = 443) -> None:
    """What one of SETUP_HOSTS answered with: the mark allows these."""
    marks = getattr(_VPN, "setup", None)
    if marks is not None:
        marks.update((str(a), int(port)) for a in addresses)


def setup_allows(host: str, port) -> bool:
    marks = getattr(_VPN, "setup", None)
    return marks is not None and (str(host), port) in marks


def _plain_text(name):
    """Bytes of plain ASCII as text; anything else as it is."""
    if isinstance(name, (bytes, bytearray)) and name.isascii():
        return bytes(name).decode("ascii")
    return name


def _number(host):
    """The address a host (text or bytes) stands for without a lookup, or None."""
    host = _plain_text(host)
    return literal_address(host) if isinstance(host, str) else None


def _may_look_up(name) -> bool:
    """A forward lookup: an address asks nobody, and of names only what stays direct and the tunnel's own."""
    if name is None:
        return True
    name = _plain_text(name)
    if _number(name) is not None:
        return numeric_only(name)
    if name == "<broadcast>":                              # a word for a socket's address only: a lookup would ask for it as a name
        return False
    return stays_direct(name) or setup_name(name)


def _home_number(host) -> bool:
    """For what asks about an address (gethostbyaddr, getnameinfo): a number of this network. A name is looked up first."""
    return _number(host) is not None and stays_direct(host)


def _own_writing(sock, host, ip) -> bool:
    """Is `host` already what may be given to this socket: Fixer's writing, of the socket's own family, with no zone in it?"""
    return host == str(ip) and "%" not in host and (sock.family == socket.AF_INET) == (ip.version == 4)


def _without_zone(address, ip) -> tuple:
    """A socket's address with its host written by Fixer and a zone as the number beside it: no text for Windows to look up."""
    host, _, zone = str(ip).partition("%")
    if not zone:
        return (host, *address[1:])
    port, flow, scope = (*address[1:], 0, 0)[:3]
    return (host, port, flow, scope or int(zone))


def _rewritten(sock, address, ip) -> tuple:
    """For a socket with the VPN on. A number of the other family is refused here: the socket module would ask the resolver."""
    if (sock.family == socket.AF_INET) != (ip.version == 4):
        raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
    return _without_zone(address, ip)


def _may_reach(host, port) -> bool:
    return stays_direct(host) or setup_allows(_plain_text(host), port)


def _net_refuse() -> None:
    raise VpnDown("The VPN is on, and this would have gone out around it, so it was refused.", "Not Connected")


def _net_on() -> bool:
    """For the walls only: also on in a trial of code (FIXER_NO_PUBLIC, which can only add refusals)."""
    return os.environ.get("FIXER_NO_PUBLIC") == "1" or vpn_on((_NET or _SOCKS)[0])


def _net_guard(event: str, args) -> None:
    if event not in _NET_EVENTS or getattr(_VPN, "inside", False):
        return
    _VPN.inside = True
    try:                                                  # (the switch is read only for what would be refused: this runs often)
        if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            sock, address = args[0], args[1]
            if address is None or sock.family not in (socket.AF_INET, socket.AF_INET6) or _may_reach(address[0], address[1]):
                return
        elif event == "socket.gethostbyaddr":              # a reverse lookup of a public address is a question to the outside too
            if _home_number(args[0]):
                return
        elif event == "socket.getnameinfo":
            if _home_number(args[0][0]):
                return
        elif _may_look_up(args[0]):
            return
        if _net_on():
            _net_refuse()
    finally:
        _VPN.inside = False


def _handed(sock, address):
    """An address a socket is about to be given, as it is handed down: a number of this network as Fixer writes it, and with
    the VPN on localhost or this PC's name as the address it was answered with. With the VPN on anything that does not stay
    direct is refused here, before the socket module can look a name up."""
    if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple) or len(address) < 2:
        return address
    host = address[0]
    if stays_direct(host):
        text = _plain_text(host)
        if text in ("", "<broadcast>"):
            return address
        ip = literal_address(text)
        if ip is not None:
            if _own_writing(sock, host, ip):
                return address
            if not _net_on():
                return (str(ip), *address[1:]) if "%" not in text else address
            return _rewritten(sock, address, ip)
        if not _net_on():
            return address
        # looked up here, so that an answer that leads outside (an ending Windows adds, the home name server) is not followed
        found = socket.getaddrinfo(text, address[1], sock.family)
        if found and all(stays_direct(a[4][0]) for a in found):
            return found[0][4]
        _net_refuse()
    if not setup_allows(_plain_text(host), address[1]) and _net_on():
        _net_refuse()
    return address


def wall_sockets(root: str | os.PathLike) -> None:
    """Walls the socket module's own functions, under anything that carries (fixer_tunnel). The audit hook is not enough: connect,
    send and bind look a name up in C before their event, gethostbyaddr's event shows another form than the text that was given,
    and bind has no refusal there at all. It can be undone only on purpose."""
    if _SOCKS:
        return
    _SOCKS.append(os.fspath(root))
    kind = socket.socket
    connect, connect_ex, sendto, bind = kind.connect, kind.connect_ex, kind.sendto, kind.bind

    def walled_connect(self, address):
        return connect(self, _handed(self, address))

    def walled_connect_ex(self, address):
        return connect_ex(self, _handed(self, address))

    def walled_sendto(self, *args):
        if args:
            args = (*args[:-1], _handed(self, args[-1]))
        return sendto(self, *args)

    def walled_bind(self, address):
        # a bind sends nothing: any number may be bound, only a name is looked up
        if self.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple) and address:
            ip = _number(address[0])
            if ip is None:                                # (the socket's own two words are looked up nowhere)
                if _plain_text(address[0]) not in ("", "<broadcast>") and not _may_look_up(address[0]) and _net_on():
                    _net_refuse()
            elif not _own_writing(self, address[0], ip) and _net_on():
                address = _rewritten(self, address, ip)
        return bind(self, address)
    walled_connect._fixer_vpn = True
    kind.connect, kind.connect_ex, kind.sendto, kind.bind = walled_connect, walled_connect_ex, walled_sendto, walled_bind
    if hasattr(kind, "sendmsg"):                           # (not on Windows)
        sendmsg = kind.sendmsg

        def walled_sendmsg(self, buffers, ancdata=(), flags=0, address=None):
            if address is None:
                return sendmsg(self, buffers, ancdata, flags)
            return sendmsg(self, buffers, ancdata, flags, _handed(self, address))
        kind.sendmsg = walled_sendmsg

    getaddrinfo, gethostbyname = socket.getaddrinfo, socket.gethostbyname
    gethostbyname_ex, gethostbyaddr, getnameinfo = socket.gethostbyname_ex, socket.gethostbyaddr, socket.getnameinfo

    def walled_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        ip = _number(host)
        if ip is not None:                                 # never the caller's writing, and as a number only
            if _plain_text(host) == str(ip) or _net_on():
                host, flags = str(ip), flags | socket.AI_NUMERICHOST
        elif not _may_look_up(host) and _net_on():
            _net_refuse()
        return getaddrinfo(host, port, family, type, proto, flags)

    def forward(real, may):
        def call(name):
            ip = _number(name)
            if ip is not None and _net_on():               # no flag to give it: only an IPv4 number is read without the resolver
                if not may(name):
                    _net_refuse()
                if ip.version != 4:
                    raise socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")
                return real(str(ip))
            if ip is None and not may(name) and _net_on():
                _net_refuse()
            return real(name)
        return call

    def walled_gethostbyaddr(host):                        # (getfqdn uses it)
        if _net_on():
            if not _home_number(host):
                _net_refuse()
            host = str(_number(host)).partition("%")[0]    # a zone says nothing about whose address it is
        return gethostbyaddr(host)

    def walled_getnameinfo(address, flags):
        if isinstance(address, tuple) and address and _net_on():
            if not _home_number(address[0]):
                _net_refuse()
            address, flags = _without_zone(address, _number(address[0])), flags | socket.NI_NUMERICHOST
        return getnameinfo(address, flags)

    socket.getaddrinfo = walled_getaddrinfo                # (create_connection uses the module's name)
    socket.gethostbyname = forward(gethostbyname, _may_look_up)
    socket.gethostbyname_ex = forward(gethostbyname_ex, lambda name: stays_direct(name) and _plain_text(name) != "<broadcast>")      # (it asks about an address too)
    socket.gethostbyaddr, socket.getnameinfo = walled_gethostbyaddr, walled_getnameinfo


def _wall_asyncio() -> None:
    """asyncio on Windows connects and sends through calls that raise no audit event."""
    if sys.platform != "win32":
        return
    from asyncio import windows_events

    proactor = windows_events.IocpProactor
    if getattr(proactor.connect, "_fixer_vpn", False):
        return
    connect, sendto = proactor.connect, proactor.sendto

    def check(conn, address):
        """The address as it is handed down."""
        if address is None or conn.family not in (socket.AF_INET, socket.AF_INET6) or not _net_on():
            return address
        if not _may_reach(address[0], address[1]):
            _net_refuse()
        ip = _number(address[0])
        return address if ip is None or _own_writing(conn, address[0], ip) else _rewritten(conn, address, ip)

    def walled_connect(self, conn, address):
        return connect(self, conn, check(conn, address))

    def walled_sendto(self, conn, buf, flags=0, addr=None):
        return sendto(self, conn, buf, flags, check(conn, addr))
    walled_connect._fixer_vpn = True
    proactor.connect, proactor.sendto = walled_connect, walled_sendto


_PROGRAM_EVENTS = ("subprocess.Popen", "_winapi.CreateProcess", "os.system", "os.start", "os.spawn", "os.exec", "os.posix_spawn",
                   "os.fork")                                             # (beginnings of audit events: a file opened by Windows too)
# modules that call Windows or C themselves: through one a program starts, or a connection is made, with no event to see. And
# those that make another interpreter in this process, which has none of this one's hooks
_NATIVE = frozenset(("ctypes", "_ctypes", "cffi", "_cffi_backend", "win32api", "win32process", "win32com", "pythoncom", "pywintypes",
                     "_xxsubinterpreters", "_xxinterpchannels", "_interpreters", "_interpchannels", "_interpqueues", "interpreters",
                     "_testcapi", "_testinternalcapi"))
NATIVE_EXIT = 77                          # how a service ends that asked for one of them


class NativeRefused(ImportError):
    pass


def _native(name: str) -> None:
    if not _NATIVE.isdisjoint(name.split(".")):
        raise NativeRefused("The VPN is on, so a service uses no ctypes or cffi.")


class _NoNative:
    """importlib.import_module raises no audit event, and a built-in module has no file to be seen: asked here first."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        _native(name)


def no_programs(root: str | os.PathLike) -> None:
    """For a service of Fixer's own: while the VPN is on it starts no other program, which would have its own way out.

    Covered: Python's own ways to start one (subprocess, os.system, spawn, exec, startfile, _winapi.CreateProcess and what is
    built on them), each refused while the switch is on. A service started while it is on can also not import ctypes, cffi,
    pywin32 or another interpreter's modules (NativeRefused), by the import statement or by importlib, and any ctypes call that
    is loaded or looked up is refused, so it can't reach the C runtime, CreateProcess, ShellExecute or the like. Such a service
    does not run; one that was started while off is ended with all it started when the switch goes on, and started again under
    these rules. The switch counts as on for its whole life.
    Not covered, because this is a check inside the same process and no wall round it: another extension module with native code
    that starts a program or opens a connection itself, and code that works to get round this on purpose (taking the finder out
    of sys.meta_path for a built-in module, making a module through _imp, reaching a function by its address in memory, native
    code of its own). It can't be taken off."""
    root = os.fspath(root)
    shut = vpn_on(root)
    if shut:
        _PINNED.append(True)
        for name in [n for n in sys.modules if n.partition(".")[0] in _NATIVE]:
            del sys.modules[name]                          # (so that asking for it again is an import, which is seen)

    if shut:
        sys.meta_path.insert(0, _NoNative)

    def guard(event: str, args) -> None:
        if shut and event == "import":
            return _native(str(args[0]))
        if shut and event.startswith("ctypes."):
            raise VpnDown("The VPN is on, so a service calls no native code.", "Not Connected")
        if event.startswith(_PROGRAM_EVENTS) and vpn_on(root):
            raise VpnDown("The VPN is on, so a service starts no other program.", "Not Connected")
    sys.addaudithook(guard)


def net_wall(root: str | os.PathLike) -> None:
    """From here on this process's Python refuses every direct public connection and every lookup of an internet name while the
    VPN is on. It can't be taken off, and it sees the calls of code that kept the original functions. It covers Python code, not
    the programs it starts, and not native code that opens its own connections."""
    if _NET:
        return
    _NET.append(os.fspath(root))
    wall_sockets(root)
    _wall_asyncio()
    sys.addaudithook(_net_guard)


# ---- nothing readable by an ordinary command (12-24: nothing is left as plain text, or visible to a directory listing
# or a search command on the computer)
# EFS opens every file for the owner's own account, so a plain `type`, `findstr` or folder search read Fixer's files like any
# others. What can be sealed is sealed (settings, styles, the log). What must be an ordinary file under its own name (a photo
# ComfyUI opens, a model) sits in a folder with a random name, inside one that refuses to be listed: whoever knows the name
# works in it as usual, everything else sees nothing. This stops commands, searches and browsing. It does not stop a program
# written to get in under the owner's own account: that one can lift the lock or ask Windows to unseal, as Fixer does.
STYLE = 5                                  # 2: this version reads sealed settings and hidden folders. 3: skills have their own.
                                           # 4: an add-on's file has a random name (cover_addons)
                                           # 5: what was fetched is in a hidden folder, and RECORDS are sealed
SETTINGS = ("recipes.json", "recipes.example.json", "prompt_toggles.json", "phone_config.json", "local.json",
            "model_settings.json", "scan_memory.json", "community_skills.json", "wording.json", "picture_models.json")
RECORDS = ("self/outcome.json", "self/ask.json", "self/settings.json")     # small ones that the server and the recovery code share
HIDDEN = ("models", ".fixer-private", "skills", "fetched")   # folders that last (the picture models, the add-ons, my skills, downloads that
                                           # wait to be placed); see tuck()
_SINCE = {"skills": 3, "fetched": 5}       # the STYLE that knows them; the others: 2
SKILLS, SKILLS_BEFORE = "skills/My skills", ".fixer-private/skills"   # where they are, and where STYLE 2 kept them
LOG_MARK = b"FXL1:"
_RUN_NAMES: dict[str, str] = {}


def _icacls(*args) -> bool:
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icacls.exe")
    try:
        return subprocess.run([exe, *map(str, args)], capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def hide_names(folder: str | os.PathLike) -> bool:
    """Windows refuses to list this folder from now on (this folder only, not what is in it). True = tried and refused."""
    if os.name != "nt" or not _icacls(folder, "/deny", "*S-1-1-0:(RD)"):
        return False
    try:
        os.listdir(folder)
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def show_names(folder: str | os.PathLike) -> None:
    if os.name == "nt" and os.path.isdir(folder):
        _icacls(folder, "/remove:d", "*S-1-1-0")


def run_folder(root: str | os.PathLike, what: str = "files") -> Path:
    """Where this process keeps the files of a job while it runs: `root`/run/<a random name>, another at every start and
    for every `what`. Only the name; open_run() makes the place."""
    return Path(root) / "run" / _RUN_NAMES.setdefault(what, os.urandom(8).hex())


def no_list(folder: str | os.PathLike) -> bool:
    """Makes this folder if it is not there and has it refuse to be listed. For files under random names that are found by a sealed
    note, not by looking."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    try:
        os.listdir(folder)
    except PermissionError:
        return True
    return hide_names(folder)


def remove_tree(folder: str | os.PathLike) -> bool:
    """Deletes a folder with all in it, also folders that refuse to be listed (what can't be listed can't be emptied) and read-only
    files. Links are taken away, never followed. True = it is gone."""
    top = str(folder)
    if os.path.islink(top) or os.path.isjunction(top):
        return False
    todo = [top]
    while todo:
        d = todo.pop()
        for tries in range(2):
            try:
                with os.scandir(d) as it:
                    todo += [e.path for e in it if e.is_dir(follow_symlinks=False) and not e.is_junction()]
                break
            except PermissionError:
                if tries == 0:
                    show_names(d)
            except OSError:
                break

    def writable(do, path, _):
        try:
            os.chmod(path, 0o700)
            do(path)
        except OSError:
            pass
    shutil.rmtree(top, onexc=writable)
    return not os.path.lexists(top)


def remove_any(path: str | os.PathLike) -> bool:
    """Deletes what stands under this name: a file, a folder with all in it, or a link (the link only: what it leads to stays).
    True = it is gone."""
    p = str(path)
    try:
        if os.path.isjunction(p):
            os.rmdir(p)
        elif os.path.isdir(p) and not os.path.islink(p):
            remove_tree(p)
        elif os.path.lexists(p):
            try:
                os.unlink(p)
            except PermissionError:                      # a read-only file
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
                os.unlink(p)
    except OSError:
        pass
    return not os.path.lexists(p)


def wipe_work(root: str | os.PathLike) -> bool:
    """When nothing runs any more (the server ends, or the tray finds none): what jobs had while they ran goes, all that is
    in `root`/run and `root`/tmp. The two folders stay as they were, hidden or marked; nothing outside them is touched and
    no link is followed. True = both are empty."""
    fine = True
    for name in ("run", "tmp"):
        d = Path(root) / name
        if os.path.islink(d) or os.path.isjunction(d):   # not a folder of ours: the link goes
            fine = remove_any(d) and fine
            continue
        if not d.is_dir():
            continue
        hidden = False
        try:
            try:
                entries = os.listdir(d)
            except PermissionError:
                hidden = True
                show_names(d)
                entries = os.listdir(d)
            for entry in entries:
                fine = remove_any(d / entry) and fine
        except OSError:
            fine = False
        if hidden:
            hide_names(d)
    return fine


def no_index(folder: str | os.PathLike) -> bool:
    """Windows' search leaves this folder out: it gets the not-content-indexed mark, which what is made in it from now on
    takes over. Nothing else of Windows is changed. False = the mark could not be set."""
    if os.name != "nt":
        return False
    import ctypes
    k = ctypes.windll.kernel32
    now = k.GetFileAttributesW(str(folder))
    if now == -1:
        return False
    return bool(now & 0x2000) or bool(k.SetFileAttributesW(str(folder), now | 0x2000))


def open_run(root: str | os.PathLike) -> bool:
    """At the server's start: what an earlier run left is wiped, and `root`/run refuses to be listed. False = it could not
    be hidden (Fixer still works; the files are only in the encrypted install, as before)."""
    outer = Path(root) / "run"
    show_names(outer)
    shutil.rmtree(outer, ignore_errors=True)
    outer.mkdir(parents=True, exist_ok=True)
    return hide_names(outer)


def recovery_knows(root: str | os.PathLike, need: int = 2) -> bool:
    """May this install seal and hide things? Only when every frozen copy of the recovery code (self/kernel.json) can undo
    it, so going back to an older version never leaves that version with files it cannot read. From STYLE 5 on the kept deploys
    count too (fixer_anchor.py): Put Fixer Back runs their own recovery code."""
    here = Path(root) / "self"
    try:
        k = json.loads((here / "kernel.json").read_text(encoding="utf-8"))
        frozen = [k.get("now"), k.get("before")]
    except FileNotFoundError:
        return True                                        # no recovery code at all (a fresh or test install)
    except Exception:                                      # noqa: BLE001
        return False
    ways = [here / "kernels" / str(d) for d in frozen if d]
    if need >= 5:
        try:
            ways += [here / "anchor" / n / "kernel" for n in (here / "anchor" / "now.txt").read_text(encoding="utf-8").split()]
        except FileNotFoundError:
            pass                                           # no deploy was kept yet
        except (OSError, ValueError):
            return False
    return all(knows_style(d, need) for d in ways)


def knows_style(folder: str | os.PathLike, need: int = 2) -> bool:
    """Is the fixer_secure.py in this folder of this STYLE or a later one?"""
    try:
        m = re.search(r"^STYLE = ([0-9]+)", (Path(folder) / "fixer_secure.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        return False
    return m is not None and int(m[1]) >= need


# -- Windows' own encryption (EFS)
# 12-26: until then it was only taken for granted that the install is encrypted. The folder's mark is what counts: a new file in it is
# encrypted. Left out are models, venv and comfyui (programs and weights, nothing of his). What is in a folder already stays as it is,
# a folder in it too: so those inside that he or the web can put something in are named as well.
ENCRYPTED = ("", "fetched", "Projects", "work", "run", "tmp", "self", "self/undo", "self/handover", "self/blind", "skills", ".fixer-private",
             ".fixer-private/skill-store", "voice", "voice/voices", "tools", "basalt", "browser", "helpers")
_MARKED: set[str] = set()                                  # the folders encrypt() has seen to in this run


def is_encrypted(path: str | os.PathLike) -> bool:
    try:
        return bool(getattr(os.stat(path), "st_file_attributes", 0) & 0x4000)      # FILE_ATTRIBUTE_ENCRYPTED
    except OSError:
        return False


def _encrypt(folder: Path) -> bool:
    """Marks this one folder, nothing below it. Whether it took is looked up, not believed."""
    try:
        refuses = False
        try:
            os.listdir(folder)
        except PermissionError:
            refuses = True
        if refuses:                                        # Windows has to open it for the mark
            show_names(folder)
        try:
            ctypes.windll.advapi32.EncryptFileW(ctypes.c_wchar_p(str(folder)))
        finally:
            hidden = hide_names(folder) if refuses else True
        return hidden and is_encrypted(folder)
    except Exception:                                      # noqa: BLE001
        return False


def encrypt(folder: str | os.PathLike) -> None:
    """Marks one folder that files are about to come into, once in a run: it can be older than the mark of the folder it is in."""
    d = os.path.abspath(folder)
    if _AVAILABLE and d not in _MARKED and os.path.isdir(d):
        _MARKED.add(d)
        if not is_encrypted(d):
            _encrypt(Path(d))


def encrypt_folders(root: str | os.PathLike) -> list[str]:
    """At the server's start: every folder of ENCRYPTED that is there has the mark, also the inner one of a hidden folder. Returns those
    that don't (a disk or a Windows without it); Fixer works all the same."""
    left = []
    for rel in ENCRYPTED if _AVAILABLE else ():
        for d in dict.fromkeys((Path(root) / rel, at(root, rel) if rel else Path(root))):
            if d.is_dir() and not is_encrypted(d) and not _encrypt(d.absolute()) and rel not in left:
                left.append(rel)
    return [rel or "the install folder" for rel in left]


# -- settings
_PLAIN: dict[str, tuple] = {}


def load_settings(path: str | os.PathLike):
    """json.loads of a settings file, sealed or plain; raises as json.loads(path.read_text()) would. The opened text is kept
    while the file stays the same, so a knob read many times a second costs nothing."""
    st = os.stat(path)
    # 12-25: st_ino too. Every save is a new file renamed over the old one, and two saves can share a tick of the clock
    # and a sealed size (sizes are rounded up): the second was on disk and the first was read back, then saved again
    # by the next change, so a setting changed twice in a moment silently went back (163 of 1,500 pairs, measured).
    seen, key = (st.st_ino, st.st_mtime_ns, st.st_size), _norm(path)
    kept = _PLAIN.get(key)
    if kept is None or kept[0] != seen:
        text = read_text(path)
        if text is None:
            raise FileNotFoundError(str(path))
        kept = _PLAIN[key] = (seen, text)
    return json.loads(kept[1])


def save_settings(path: str | os.PathLike, text: str, root: str | os.PathLike) -> None:
    """Writes a settings file, always sealed; what can't be sealed is not written (it raises, and the file stays as it was).
    12-26: until then it was written plain when recovery_knows said no, for recovery code from before STYLE 2, but also when
    kernel.json could not be read for a moment. Such an old version starts on its defaults now; the file stays, and
    `fixerctl.py open-up` lays it open for it."""
    write_text(path, text)


def seals_records(root: str | os.PathLike) -> bool:
    """May RECORDS be sealed? Both sides read them: the version that is installed, and every recovery code that may come. Not while
    Fixer runs on a way of sealing it made itself (self/seal.json): the recovery code in charge may be from before that."""
    try:
        own = json.loads((Path(root) / "self" / "seal.json").read_text(encoding="utf-8")).get("now")
    except FileNotFoundError:
        own = ""
    except Exception:                                      # noqa: BLE001
        return False
    return _AVAILABLE and not own and knows_style(root, 5) and recovery_knows(root, 5)


def save_record(path: str | os.PathLike, text: str, root: str | os.PathLike) -> None:
    """Writes one of RECORDS, sealed as soon as all who read it can open it."""
    if seals_records(root):
        return write_text(path, text)
    p = Path(path)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.new")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def seal_records(root: str | os.PathLike) -> list[str]:
    """At the server's start: what earlier versions wrote plain. Returns what could not be sealed (left exactly as it was)."""
    root, left = Path(root), []
    for rel in RECORDS if seals_records(root) else ():
        try:
            migrate(root / rel)
        except Exception:                                  # noqa: BLE001
            left.append(rel)
    try:
        seal_log(root / "self" / "update.log")
    except Exception:                                      # noqa: BLE001
        left.append("self/update.log")
    return left


def seal_settings(root: str | os.PathLike) -> list[str]:
    """Seals the settings and every dated copy of them, in place, each only after it was read back. Returns what could not be
    (left exactly as it was)."""
    root, left = Path(root), []
    for p in [root / n for n in SETTINGS] + sorted(p for n in SETTINGS for p in root.glob(n + ".bak*")):
        try:
            migrate(p)
        except Exception:                                  # noqa: BLE001
            left.append(p.name)
    return left


def open_settings(root: str | os.PathLike) -> None:
    """For an older version that only reads plain files: the settings and RECORDS in use are laid open again. One that can't be
    stays as it is and does not keep the others closed; then it raises, naming them."""
    left = []
    for n in (*SETTINGS, *RECORDS):
        p = Path(root) / n
        try:
            if is_sealed(p):
                text = read_text(p)
                tmp = p.with_name(p.name + ".open.tmp")
                tmp.write_text(text, encoding="utf-8", newline="")
                if tmp.read_bytes().decode("utf-8") != text:
                    raise RuntimeError("did not read back")
                os.replace(tmp, p)
        except Exception:                                  # noqa: BLE001
            left.append(n)
    if left:
        raise RuntimeError("could not be opened: " + ", ".join(left))


# -- folders that last
def _index(root) -> dict:
    try:
        d = json.loads(read_text(Path(root) / "hidden.json") or "{}")
        return d if isinstance(d, dict) else {}
    except Exception:                                      # noqa: BLE001
        return {}


def at(root: str | os.PathLike, rel: str) -> Path:
    """The real place of `rel` in the install: inside the hidden folder when its first part is one."""
    first, _, rest = rel.replace("\\", "/").partition("/")
    name = _index(root).get(first) if first in HIDDEN else None
    base = Path(root) / first
    if name and (base / name).is_dir():
        base = base / name
    return base / rest if rest else base


def skills_folder(root: str | os.PathLike) -> Path:
    """Where my skills are: a hidden folder of their own (the owner, 12-24), because the tray opens it in Explorer and Windows
    remembers what was opened there; that path must not lead to the add-ons. The old place until they have been moved."""
    before = at(root, SKILLS_BEFORE)
    return before if before.is_dir() else at(root, SKILLS)


def _move_skills(src: Path, dst: Path) -> None:
    """All of them in one rename. Should both places have some, they are brought together; none is written over."""
    if not src.is_dir():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        _move_all(src, dst)
        src.rmdir()
    else:
        os.rename(src, dst)


def _inner_name(folder: Path, known: str | None = None) -> str | None:
    """The hidden folder's inner name read from the disk (its names must be showing), so a lost index loses nothing. Should
    there ever be two, their contents are brought together."""
    found = sorted(d.name for d in folder.iterdir() if d.is_dir() and re.fullmatch(r"fx-[0-9a-f]{16}", d.name))
    if not found:
        return None
    keep = known if known in found else found[0]
    for other in found:
        if other != keep:
            _move_all(folder / other, folder / keep)
            (folder / other).rmdir()
    return keep


def tuck(root: str | os.PathLike) -> list[str]:
    """Moves what is in each HIDDEN folder one level down, into a randomly named one, and hides the names. Only renames on the
    same disk: nothing is copied or rewritten. A folder with something open in it is laid back as it was and tried again at
    the next start. Returns the folders that are not hidden."""
    if not recovery_knows(root) or not any((Path(root) / rel).is_dir() for rel in HIDDEN):
        return [rel for rel in HIDDEN if (Path(root) / rel).is_dir()]
    try:
        with file_lock(Path(root) / "hidden.json", timeout=60):   # two starts at once: one after the other
            return _tuck_locked(root)
    except LockTimeout:
        return list(HIDDEN)


def _tuck_locked(root) -> list[str]:
    left = []
    own = recovery_knows(root, 3)                          # else the skills stay where the frozen recovery code knows them
    known = [rel for rel in HIDDEN if recovery_knows(root, _SINCE.get(rel, 2))]
    if own and at(root, SKILLS_BEFORE).is_dir():
        (Path(root) / "skills").mkdir(exist_ok=True)       # hidden first, then they move in: never a moment in the open
    if "fetched" in known:
        (Path(root) / "fetched").mkdir(exist_ok=True)      # there before the first download
    for rel in known:
        outer = Path(root) / rel
        if not outer.is_dir():
            continue
        try:
            show_names(outer)
            idx = _index(root)
            name = _inner_name(outer, idx.get(rel)) or "fx-" + os.urandom(8).hex()
            inner = outer / name
            inner.mkdir(exist_ok=True)
            if idx.get(rel) != name:                       # the index first: cut off after this, the next start goes on here
                write_text(Path(root) / "hidden.json", json.dumps({**idx, rel: name}))
            _move_all(outer, inner, skip=name)
            if not hide_names(outer):
                left.append(rel)
        except Exception:                                  # noqa: BLE001
            left.append(rel)
            try:
                _untuck_one(root, rel)
            except Exception:                              # noqa: BLE001
                pass                                       # part in, part out: untuck or the next start finishes it
    if own and "skills" not in left:
        try:
            _move_skills(at(root, SKILLS_BEFORE), at(root, SKILLS))
        except Exception:                                  # noqa: BLE001
            left.append("skills")                          # one is open: they stay in the old place until the next start
    return left


def _move_all(src: Path, dst: Path, skip: str = "") -> None:
    """Every entry of src into dst by renaming. One that is there already is merged when both are folders; a file is never
    written over (the arriving one gets another name). All or nothing for plain moves: a failure puts the moved ones back."""
    done = []
    try:
        for e in list(src.iterdir()):
            if e.name == skip:
                continue
            to = dst / e.name
            if to.exists() and e.is_dir() and to.is_dir():
                _move_all(e, to)
                e.rmdir()
                continue
            while to.exists():
                to = to.with_name(f"{to.name}.outside-{os.urandom(3).hex()}")
            os.rename(e, to)
            done.append((e, to))
    except Exception:
        for a, b in reversed(done):
            os.rename(b, a)
        raise


def _untuck_one(root, rel: str) -> None:
    outer = Path(root) / rel
    if not outer.is_dir():
        return
    show_names(outer)
    name = _inner_name(outer)
    if name:
        _move_all(outer / name, outer)
        (outer / name).rmdir()


def open_up(root: str | os.PathLike) -> None:
    """Everything back to how versions before STYLE 2 expect it: folders in their old places, plain settings. Each on its own,
    the folders first: a damaged settings file must never keep the models away. Raises at the end when something could not be
    (still in use, damaged); nothing is lost, and it can be called again."""
    left = []
    with file_lock(Path(root) / "hidden.json", timeout=60):
        try:
            uncover_addons(at(root, ".fixer-private"))
        except Exception:                                  # noqa: BLE001
            left.append("the add-ons' names")
        try:
            _move_skills(at(root, SKILLS), at(root, SKILLS_BEFORE))
        except Exception:                                  # noqa: BLE001
            left.append("my skills")
        for rel in HIDDEN:
            try:
                _untuck_one(root, rel)
            except Exception:                              # noqa: BLE001
                left.append(rel)
        show_names(Path(root) / "self" / "undo")           # (an older version finds its files by name; to clear them it has to see them)
        if not left:
            (Path(root) / "hidden.json").unlink(missing_ok=True)
        try:
            (Path(root) / "skills").rmdir()                # only when empty
        except OSError:
            pass
    try:
        open_settings(root)
    except RuntimeError as e:
        left.append(str(e))
    if left:
        raise RuntimeError("not laid open: " + "; ".join(left))


# -- the add-ons' names (the owner, 12-24: never to be seen as plain text)
# Everything in Fixer and on the phone goes on calling an add-on by its name ("<name>-<sha8>.safetensors"). Only its file is
# called something random; which is which is in names.json beside them, sealed. That is a file of its own, not part of
# library.json, because going back to an earlier version puts an older library.json back. The maker's notes inside a file say
# its name and its training words too: they are blanked, and kept sealed in "<random name>.inside".
ADDON = ".safetensors"
_NOTES_KEPT = ("format", "ss_base_model_version", "modelspec.architecture")   # what tells which model an add-on is for
_HEADER_MAX = 16 * 1024 * 1024


def _addon_names(store: Path) -> dict:
    """{an add-on's name: its file's name}. Raises when the list is there but can't be read, so it is never written over."""
    p = Path(store) / "names.json"
    d = load_settings(p) if p.is_file() else {}
    if not isinstance(d, dict):
        raise ConfigUnreadable("names.json")
    return d


def addon_file(store: str | os.PathLike, name: str) -> Path:
    """Where the add-on called `name` really is. One without a random name (yet) is under its own."""
    store = Path(store)
    try:
        there = _addon_names(store).get(name)
    except Exception:                                      # noqa: BLE001
        there = None
    return store / there if there and (store / there).is_file() else store / name


def addons(store: str | os.PathLike) -> list[str]:
    """The names of the add-ons that are here."""
    store = Path(store)
    if not store.is_dir():
        return []
    try:
        called = {f: n for n, f in _addon_names(store).items()}
    except Exception:                                      # noqa: BLE001
        called = {}
    return sorted({called.get(f.name, f.name) for f in store.glob("*" + ADDON)})


def addon_new(store: str | os.PathLike, name: str) -> Path:
    """The random file name for the add-on `name`, written down before anything is put there."""
    names = Path(store) / "names.json"
    with file_lock(names):
        d = _addon_names(store)
        if name not in d:
            d = {**d, name: os.urandom(16).hex() + ADDON}
            write_text(names, json.dumps(d))
    return Path(store) / d[name]


def addon_gone(store: str | os.PathLike, name: str) -> None:
    """Its file was removed: its name and its notes go too."""
    names = Path(store) / "names.json"
    with file_lock(names):
        d = dict(_addon_names(store))
        there = d.pop(name, None)
        if there and not (Path(store) / there).exists():
            (Path(store) / there).with_suffix(".inside").unlink(missing_ok=True)
            write_text(names, json.dumps(d))


def _header(path: Path) -> bytes:
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if not 0 < n <= _HEADER_MAX:
            raise ValueError("not a safetensors file")
        return f.read(n)


def _put_header(path: Path, head: bytes) -> None:
    with open(path, "r+b") as f:                           # the same length, so nothing after it moves
        if struct.unpack("<Q", f.read(8))[0] != len(head):
            raise ValueError("another length")
        f.write(head)
        f.flush()
        os.fsync(f.fileno())


def blank_notes(path: str | os.PathLike) -> None:
    """Blanks the maker's notes in an add-on's file in place. What was there is kept sealed first, so a stop half-way loses
    nothing (the next call starts from the kept copy) and uncover_addons can put it back."""
    path = Path(path)
    kept = path.with_suffix(".inside")
    was = _header(path)
    try:
        d = json.loads(was)
    except ValueError:
        text = read_text(kept)
        if text is None:
            raise
        was, d = text.encode("utf-8"), json.loads(text)
    notes = d.get("__metadata__")
    if not isinstance(notes, dict) or not set(notes) - set(_NOTES_KEPT):
        return
    head = json.dumps({**d, "__metadata__": {k: v for k, v in notes.items() if k in _NOTES_KEPT}},
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(head) > len(was):
        raise ValueError("it would not fit")
    write_text(kept, was.decode("utf-8"))
    _put_header(path, head.ljust(len(was)))


def cover_addons(store: str | os.PathLike) -> int:
    """Gives every add-on's file a random name and blanks its notes, those put in the folder by hand too. Only while nothing
    has them open (the server's start). Returns how many could not be; they work as they are and are tried again."""
    store, left = Path(store), 0
    if not store.is_dir():
        return 0
    known = set(_addon_names(store).values())              # unreadable: raises, and nothing is touched
    for f in sorted(store.glob("*" + ADDON)):
        try:
            if f.name not in known:
                name, k = f.name, 2
                while addon_file(store, name).exists() and addon_file(store, name) != f:   # another one has this name
                    name, k = f"{f.stem}-{k}{ADDON}", k + 1
                to = addon_new(store, name)
                os.rename(f, to)
                f = to
            blank_notes(f)
        except Exception:                                  # noqa: BLE001
            left += 1
    return left


def uncover_addons(store: str | os.PathLike) -> None:
    """For a version before STYLE 4: every add-on under its own name again, its notes back. Raises when one could not be;
    nothing is lost, and it can be called again."""
    store = Path(store)
    names = store / "names.json"
    if not names.is_file():
        return
    left = 0
    for name, there in _addon_names(store).items():
        f, kept = store / there, (store / there).with_suffix(".inside")
        try:
            if f.is_file():
                text = read_text(kept)
                if text is not None:
                    _put_header(f, text.encode("utf-8"))
                if (store / name).exists():
                    raise FileExistsError
                os.rename(f, store / name)
            kept.unlink(missing_ok=True)
        except Exception:                                  # noqa: BLE001
            left += 1
    if left:
        raise RuntimeError(f"{left} add-ons keep their random names")
    names.unlink()


# -- the key for this PC's own pages, and the log
def local_key(root: str | os.PathLike) -> str:
    """What the tray and the tools show the server on its this-PC-only pages: a sealed file, made on first use."""
    p = Path(root) / "local_key"
    key = read_text(p) if p.is_file() else None
    if not key:
        with file_lock(p):
            key = read_text(p)
            if not key:
                key = os.urandom(32).hex()
                write_text(p, key)
    return key


def local_headers(root: str | os.PathLike) -> dict:
    if not os.path.isdir(root):
        return {}
    try:
        return {"X-Fixer-Key": local_key(root)}
    except Exception:                                      # noqa: BLE001
        return {}


def append_log(path: str | os.PathLike, data: bytes) -> None:
    if data:
        with open(path, "ab") as f:
            f.write(LOG_MARK + base64.b64encode(_protect(data)) + b"\n")


def read_log(path: str | os.PathLike, last: int = 400_000) -> str:
    """The end of the log as text: its sealed lines opened, plain ones (from an older version) as they are."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - last))
            raw = f.read()
    except OSError:
        return ""
    lines = raw.split(b"\n")
    out = []
    for ln in lines[1:] if size > last else lines:         # the first one may be cut
        if ln.startswith(LOG_MARK):
            try:
                ln = _unprotect(base64.b64decode(ln[len(LOG_MARK):]))
            except Exception:                              # noqa: BLE001
                ln = b"(a line that can't be opened)\n"
            out.append(ln.decode("utf-8", "replace"))
        elif ln:
            out.append(ln.decode("utf-8", "replace") + "\n")
    return "".join(out).replace("\r\n", "\n")


def seal_str(text: str) -> str:
    return (LOG_MARK + base64.b64encode(_protect(text.encode("utf-8")))).decode("ascii")


def open_str(text: str) -> str:
    """What seal_str made; any other text as it is; "" when it can't be opened."""
    if not text.startswith(LOG_MARK.decode()):
        return text
    try:
        return _unprotect(base64.b64decode(text[len(LOG_MARK):])).decode("utf-8", "replace")
    except Exception:                                      # noqa: BLE001
        return ""


def seal_log(path: str | os.PathLike) -> None:
    """Rewrites a log that still has plain lines (from an older version) as sealed ones."""
    p = Path(path)
    if not p.is_file():
        return
    raw = p.read_bytes()
    if all(not ln.strip() or ln.startswith(LOG_MARK) for ln in raw.split(b"\n")):
        return
    text = read_log(p, len(raw) + 1)
    tmp = p.with_name(p.name + ".seal.tmp")
    tmp.unlink(missing_ok=True)
    append_log(tmp, text.encode("utf-8"))
    if read_log(tmp, 1 << 40) != text:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("the log did not read back")
    if p.stat().st_size != len(raw):                       # another program wrote a line meanwhile: at the next start
        tmp.unlink(missing_ok=True)
        return
    os.replace(tmp, p)


def is_sealed(path: str | os.PathLike) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def read_text(path: str | os.PathLike) -> str | None:
    """The file's text: decrypted when sealed, returned as-is when it's a legacy plaintext file, None when absent."""
    p = Path(path)
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return None
    if raw.startswith(MAGIC):
        return _unprotect(raw[len(MAGIC):]).decode("utf-8")
    return raw.decode("utf-8-sig")       # legacy plaintext (tolerate a BOM)


# 12-26: whoever can open one of these can speak to the server as his phone, or as this PC's own programs. DPAPI opens a file for
# every program of the owner's, also for one behind the wall; so these can't be read from there at all (fixer_wall.close_file).
# 12-27: nor the VPN's sign-in, which is his PIA account.
PROOF = ("keys.json", "local_key", "pia_account")


def shut(path: str | os.PathLike) -> bool:
    """Programs behind the wall can't open this file, not even to read or to lock it. False: it could not be done."""
    try:
        import fixer_wall
        fixer_wall.close_file(path)
        return True
    except Exception:                                      # noqa: BLE001 - (no Windows, or a disk without its rights)
        return False


def shut_proof(root: str | os.PathLike) -> list[str]:
    """At the server's start: all there is of them, also what earlier versions wrote and the copies kept for going back. Returns what
    could not be shut."""
    root = Path(root)
    there = [p for n in PROOF for place in (root, *root.glob("self/gens/*/sealed"), *root.glob("self/records/*")) for p in place.glob(n + "*")]
    return [str(p.relative_to(root)) for p in there if p.is_file() and not shut(p)]


def sealed(text: str) -> bytes:
    """What a sealed file with this text holds, tried first: it opens again."""
    blob = MAGIC + _protect(text.encode("utf-8"))
    if _unprotect(blob[len(MAGIC):]).decode("utf-8") != text:
        raise RuntimeError("DPAPI round-trip check failed; refusing to write")
    return blob


# 12-26: after an Erase Everything an answer from before it can still be stopping. What it saves in these folders names no chat, so it is
# told by its answer's mark: how many erases had begun when the answer did. The server names the folders and gives each job its mark.
NAMELESS: list[Path] = []
_ERASES = [0]
_MARK = threading.local()


class Erased(RuntimeError):
    """This work is from before an Erase Everything: it saves nothing any more."""


def erase_begins() -> None:
    """Whatever has begun by now is from before this erase."""
    _ERASES[0] += 1


def mark() -> int:
    """The mark of the work this thread does; of work that begins now, when it has none."""
    n = getattr(_MARK, "n", None)
    return _ERASES[0] if n is None else n


def marked(does, n: int | None = None):
    """`does`, with this mark (this thread's, when none is given) in whatever thread it runs."""
    n = mark() if n is None else n

    def run(*args, **more):
        was, _MARK.n = getattr(_MARK, "n", None), n
        try:
            return does(*args, **more)
        finally:
            _MARK.n = was
    return run


def before_erase() -> bool:
    return mark() != _ERASES[0]


def write_text(path: str | os.PathLike, text: str) -> None:
    """Seal `text` and write it atomically. Verifies the round-trip first, so the file is never left unreadable. In a folder of
    NAMELESS nothing of an answer from before an erase stays: Erased, also when the erase began while it was written."""
    p = Path(path)
    own = p.parent in NAMELESS
    if own and before_erase():
        raise Erased("stopped")
    p.parent.mkdir(parents=True, exist_ok=True)
    blob = sealed(text)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.seal.tmp")   # unique per process AND thread
    try:
        if p.name in PROOF:
            tmp.touch()
            shut(tmp)                    # before anything is in it; the mark goes along
        tmp.write_bytes(blob)
        os.replace(tmp, p)
        if own and before_erase():
            p.unlink(missing_ok=True)
            raise Erased("stopped")
    finally:
        try:
            tmp.unlink()                 # only still there when the write or replace failed
        except OSError:
            pass


class LockTimeout(RuntimeError):
    """Another process (or thread) held the lock for the whole wait."""


class ConfigUnreadable(RuntimeError):
    """The file exists but can't be unsealed or parsed. A writer must stop here: writing an empty document over it
    would wipe what is in it. read_failed is True when the bytes couldn't be read or unsealed at all (this can be
    temporary: a virus scanner or backup holding the file, a brief DPAPI error), False when they were read but are
    not valid (parse error, wrong shape), which only a change to the file can fix."""
    read_failed = False


_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_HELD = threading.local()                # lock files this thread already holds (so a nested use does not deadlock)


def _os_lock(fd: int, deadline: float, name: str) -> None:
    if msvcrt is None and fcntl is None:
        return                           # no cross-process lock on this platform: the in-process lock still applies
    delay = 0.01
    while True:
        try:
            if msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)       # byte 0 only; the OS drops it if this process dies
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise LockTimeout(f"{name} is busy (another Fixer process is changing it); try again in a moment.") from None
            time.sleep(delay)
            delay = min(delay * 2, 0.1)


def _os_unlock(fd: int) -> None:
    try:
        if msvcrt is not None:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        elif fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass                             # closing the handle releases it anyway


@contextlib.contextmanager
def file_lock(path: str | os.PathLike, timeout: float = 10.0):
    """Hold an exclusive lock for `path` (a lock file `<name>.lock` beside it) across threads AND processes, for a
    read-modify-write. Waits at most `timeout` seconds, then raises LockTimeout. The OS releases the lock when the
    holder exits or crashes, so there is no stale lock and no pid check. Re-entrant within one thread."""
    p = Path(path)
    lp = p.with_name(p.name + ".lock")
    key = os.path.normcase(os.path.abspath(lp))
    held = getattr(_HELD, "d", None)
    if held is None:
        held = _HELD.d = {}
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    deadline = time.monotonic() + timeout
    with _THREAD_LOCKS_GUARD:
        tl = _THREAD_LOCKS.setdefault(key, threading.Lock())
    if not tl.acquire(timeout=timeout):
        raise LockTimeout(f"{p.name} is busy (another part of Fixer is changing it); try again in a moment.")
    fd = None
    try:
        lp.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lp, os.O_RDWR | os.O_CREAT, 0o600)
        if p.name in PROOF:
            shut(lp)                     # (a lock can be held by whoever may read the file)
        _os_lock(fd, deadline, p.name)
        held[key] = 1
        try:
            yield
        finally:
            held.pop(key, None)
            _os_unlock(fd)
    finally:
        if fd is not None:
            os.close(fd)
        tl.release()


def load_json_object(path: str | os.PathLike) -> dict:
    """The file's JSON object ({} when it is absent or empty). Raises ConfigUnreadable when it exists but can't be
    unsealed / parsed or is not an object, so a read-modify-write never starts from a wrong empty document."""
    name = Path(path).name
    try:
        txt = read_text(path)
    except Exception as e:               # noqa: BLE001  (DPAPI failure, unreadable bytes, locked by AV, ...)
        err = ConfigUnreadable(f"{name} can't be read ({e.__class__.__name__}), so it was left unchanged.")
        err.read_failed = True
        raise err from e
    if txt is None or not txt.strip():
        return {}
    try:
        data = json.loads(txt)
    except ValueError as e:
        raise ConfigUnreadable(f"{name} isn't valid ({e.__class__.__name__}), so it was left unchanged.") from e
    if not isinstance(data, dict):
        raise ConfigUnreadable(f"{name} isn't in the expected form, so it was left unchanged.")
    return data


def update_json(path: str | os.PathLike, mutate, timeout: float = 10.0, indent: int | None = 2) -> bool:
    """Locked read-modify-write of a sealed JSON object file. Under file_lock it re-reads the file, calls
    mutate(data) to change it in place, and writes it back sealed. mutate may return False to say "nothing to
    change" (no write). Raises ConfigUnreadable (never writes) if the current file can't be read, LockTimeout if the
    lock stays busy. Returns True when it wrote."""
    with file_lock(path, timeout):
        data = load_json_object(path)
        if mutate(data) is False:
            return False
        write_text(path, json.dumps(data, indent=indent))
        return True


def set_aside(path: str | os.PathLike, timeout: float = 10.0) -> Path | None:
    """The way out of a config that can't be unsealed or parsed (for example after a Windows password reset): rename
    it to `<name>.unreadable-<date>-<time>` beside itself, so the next write starts a fresh file. It is never
    deleted, and nothing is moved unless the file is still unreadable once the lock is held (a read that failed only
    for a moment is tried again first). Returns the new path, or None when the file is absent or can be read."""
    p = Path(path)
    with file_lock(p, timeout):
        if not p.exists():
            return None
        for attempt in range(3):
            try:
                load_json_object(p)
                return None                      # readable: nothing to move
            except ConfigUnreadable as e:
                if not e.read_failed or attempt == 2:
                    break
                time.sleep(0.2)                  # may only be a scanner holding it: look again
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest, n = p.with_name(f"{p.name}.unreadable-{stamp}"), 1
        while dest.exists():
            n += 1
            dest = p.with_name(f"{p.name}.unreadable-{stamp}-{n}")
        os.replace(p, dest)
        return dest


def migrate(path: str | os.PathLike, json_only: bool = True, lock: bool = False) -> str:
    """Upgrade one legacy plaintext config to a sealed blob, in place, only if it round-trips (and, unless
    json_only is False, is valid JSON: a token file is plain text). Returns 'absent', 'already-sealed', or 'sealed'.
    lock=True holds file_lock(path) for the swap (keys.json: pair.py may be writing it). Raises on a real failure
    (caller logs and keeps going)."""
    p = Path(path)
    if not p.exists():
        return "absent"
    if is_sealed(p):
        return "already-sealed"
    if lock:
        with file_lock(p):
            return migrate(p, json_only)         # re-checked inside the lock: another process may have sealed it
    text = p.read_bytes().decode("utf-8-sig")
    if json_only:
        json.loads(text)                 # never seal garbage
    write_text(p, text)                  # verifies round-trip before replacing
    if read_text(p) != text:             # and confirm what's now on disk reads back identically
        raise RuntimeError("post-migrate verify failed")
    return "sealed"


if os.environ.get("FIXER_NO_PUBLIC") == "1":   # a check of code in the owner's own deploy while the VPN is on (fixer_wall)
    net_wall(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
