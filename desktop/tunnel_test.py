"""Fixer's own VPN, part by part (fixer_tunnel.py and the switch in fixer_secure.py), against the fakes of vpn_test_fakes.py:
no PIA, no wireproxy, no internet."""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import logging
import os
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "fixer_secure.py").is_file() else HERE.parent))
ROOT = Path(os.environ.setdefault("FIXER_HOME", tempfile.mkdtemp(prefix="fixer-tests-")))

import vpn_test_fakes as fk  # noqa: E402

REC = fk.Recorder().install()                           # under everything, before the hook

import fixer_secure as sec  # noqa: E402
import fixer_tunnel as ft  # noqa: E402

ft.install(ROOT)

PASSED, FAILED = [0], []


def check(ok, what: str) -> None:
    if ok:
        PASSED[0] += 1
    else:
        FAILED.append(what)
        print("FAIL:", what)


def refused(call, label: str = "") -> bool:
    try:
        call()
    except ft.Down as e:
        return not label or e.label == label
    return False


def fresh(signed_in: bool = True, **more):
    ft.Account(ROOT).sign_out()
    for p in (ROOT / "vpn" / "on", ROOT / "local.json", ROOT / "vpn" / "servers.json"):
        p.unlink(missing_ok=True)
    REC.clear()
    return fk.tunnel(ROOT, signed_in=signed_in, **more)


def change_local(how) -> None:
    p = ROOT / "local.json"
    try:
        d = sec.load_settings(p)
    except FileNotFoundError:
        d = {}
    how(d)
    sec.save_settings(p, json.dumps(d), ROOT)


def turn(on: bool) -> None:
    ft.write_switch(ROOT, on, change_local)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ---------------------------------------------------------------- the switch

def case_switch() -> None:
    fresh()
    check(not sec.vpn_on(ROOT), "nothing says on: off")
    turn(True)
    check(sec.vpn_on(ROOT) and (ROOT / "vpn" / "on").is_file() and sec.load_settings(ROOT / "local.json")["vpn"] == 1, "on: the mark and local.json")
    (ROOT / "local.json").unlink()
    check(sec.vpn_on(ROOT), "local.json gone, the mark stays: on")
    change_local(lambda d: d.update(vpn=0))
    check(sec.vpn_on(ROOT), "vpn 0 with the mark: on")
    change_local(lambda d: d.pop("vpn"))
    check(sec.vpn_on(ROOT), "vpn taken out with the mark: on")
    (ROOT / "vpn" / "on").unlink()
    check(not sec.vpn_on(ROOT), "neither: off")
    change_local(lambda d: d.update(vpn=1))
    check(sec.vpn_on(ROOT), "local.json alone: on")
    change_local(lambda d: d.update(vpn="maybe"))
    check(sec.vpn_on(ROOT), "a value that can't be read: on")
    (ROOT / "local.json").write_bytes(b"{ damaged")
    check(sec.vpn_on(ROOT), "a damaged local.json: on")
    (ROOT / "local.json").write_bytes(b"[1]")
    check(sec.vpn_on(ROOT), "local.json that is no object: on")
    (ROOT / "local.json").unlink()
    real = os.stat
    try:
        def stat(p, *a, **k):
            if str(p).endswith(os.path.join("vpn", "on")):
                raise PermissionError(13, "no")
            return real(p, *a, **k)
        os.stat = stat
        check(sec.vpn_on(ROOT), "a mark that can't be looked at: on")
    finally:
        os.stat = real
    os.environ["FIXER_VPN"] = "1"
    check(not sec.vpn_on(ROOT), "no environment variable turns it on or off")
    turn(True)

    def broken(how):
        raise OSError("disk")
    try:
        ft.write_switch(ROOT, False, broken)
        check(False, "off with a setting that can't be written raises")
    except OSError:
        check(sec.vpn_on(ROOT) and (ROOT / "vpn" / "on").is_file(), "and it stays on")
    turn(False)
    check(not sec.vpn_on(ROOT) and not (ROOT / "vpn" / "on").exists(), "off: both cleared")


# ---------------------------------------------------------------- sign-in, list, key, program

def case_account_sealed() -> None:
    fresh()
    path = ROOT / "pia_account"
    check(sec.is_sealed(path) and b"secret-password" not in path.read_bytes(), "the sign-in is sealed on the disk")
    check(repr(ft.Account(ROOT)) == "<account>", "and says nothing about itself")


def case_list() -> None:
    t, pia, _ = fresh()
    s = t.servers
    check(set(s.regions()) == {"ca_toronto", "us_east"}, "a signed list is read")
    check([r["name"] for r in s.listed()] == ["CA Toronto", "US East"], "listed by name")
    pia.bad_signature = True
    os.utime(s.path, (time.time() - 90000,) * 2)
    check(set(s.regions()) == {"ca_toronto", "us_east"}, "a list with a wrong signature is not taken; the older one stands")
    s.path.unlink()
    check(refused(s.regions, "Not Connected"), "and with none before it, nothing is used")
    s.path.parent.mkdir(exist_ok=True)
    s.path.write_bytes(pia.signed())
    check(s.kept() == {} and s.listed() == [], "a kept copy is checked again when read")
    check(ft.Servers.usable({"offline": True, "servers": {"wg": [{"ip": fk.SERVER, "cn": "a"}]}}) == [], "offline: not used")
    check(ft.Servers.usable({"servers": {"wg": [{"ip": "10.1.2.3", "cn": "a"}, {"ip": fk.SERVER, "cn": "a b"}]}}) == [], "an inside address or odd name: not used")


def case_certificate() -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.x509.oid import NameOID

    c = x509.load_pem_x509_certificate(ft.PIA_CA.encode())
    c.public_key().verify(c.signature, c.tbs_certificate_bytes, padding.PKCS1v15(), c.signature_hash_algorithm)
    check(c.subject == c.issuer and c.public_key().key_size == 4096 and c.not_valid_after_utc.year == 2034, "PIA's authority: self-signed RSA 4096 to 2034")
    check(serialization.load_pem_public_key(ft.PIA_LIST_KEY.encode()).key_size == 2048, "the list's key is RSA 2048")

    # a throwaway authority and a server that names itself in the common name only, as PIA's do
    def cert(name, key, issuer, signer, ca):
        now = datetime.datetime.now(datetime.timezone.utc)
        b = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer).public_key(key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1)))
        b = b.add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=False)
        return b.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    keys = [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]
    authority = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test authority")])
    server = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "server401")])
    ca = cert(authority, keys[0], authority, keys[0], True)
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    (folder / "s.pem").write_bytes(cert(server, keys[1], authority, keys[0], False) + keys[1].private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "s.pem")
    asked: list = []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)

    def answer():
        while True:
            try:
                c, _ = listener.accept()
                with context.wrap_socket(c, server_side=True) as s:
                    asked.append(s.recv(4096))
                    s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
            except OSError:
                if listener.fileno() < 0:
                    return
    threading.Thread(target=answer, daemon=True).start()
    real, ft.KEY_PORT = ft.KEY_PORT, listener.getsockname()[1]
    try:
        web = ft.Web(ca=ca.decode())
        check(web.add_key("127.0.0.1", "server401", "tok", "pub") == b"{}" and b"/addKey?pt=tok&pubkey=pub" in asked[-1], "the key is asked with only that authority")
        for bad in (lambda: ft.Web().add_key("127.0.0.1", "server401", "tok", "pub"), lambda: web.add_key("127.0.0.1", "other", "tok", "pub")):
            try:
                bad()
                check(False, "another authority or another name is refused")
            except ssl.SSLError:
                check(True, "")
        check(len(asked) == 1, "the token is never sent to a server that did not prove itself")
    finally:
        ft.KEY_PORT = real
        listener.close()


def archive(*members) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


class Release:
    def __init__(self, data):
        self.data, self.fetches = data, 0

    def fetch(self, url, form=None, most=0, timeout=0):
        self.fetches += 1
        return 200, self.data


def case_program() -> None:
    fresh()
    good = archive(("README.md", b"text"), ("wireproxy.exe", b"MZ the program"))
    sha = hashlib.sha256(good).hexdigest()
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    check(ft.PROGRAM_SIZE == 4218011 and len(ft.PROGRAM_ARCHIVE_SHA256) == 64 and "v1.1.3" in ft.PROGRAM_URL, "the release is pinned")
    p = ft.Program(folder, Release(good + b"x"), size=len(good), sha=sha)
    check(refused(p.get, "Wrong File") and not p.path.exists(), "another size: nothing written")
    p = ft.Program(folder, Release(good[:-1] + bytes([good[-1] ^ 1])), size=len(good), sha=sha)
    check(refused(p.get, "Wrong File") and not p.path.exists(), "another checksum: nothing written")
    web = Release(good)
    p = ft.Program(folder, web, size=len(good), sha="")
    check(refused(p.get, "Not Installed") and not web.fetches, "no pinned checksum: not even fetched")

    def held(pr):
        with pr.held() as command:
            return command
    p = ft.Program(folder, web, size=len(good), sha=sha)
    check(refused(lambda: held(p), "Not Installed"), "not there: not run")
    p.get()
    p.get()
    check(web.fetches == 1 and p.path.read_bytes() == b"MZ the program" and sec.is_sealed(p.seen), "installed once, its own checksum kept sealed")
    with p.held() as command:
        check(command == [str(p.path)], "it is what is started")
        if sys.platform == "win32":
            try:
                p.path.write_bytes(b"other")
                check(False, "nothing can swap it while it is held")
            except PermissionError:
                check(True, "")
    p.path.write_bytes(b"MZ other program")
    check(refused(lambda: held(p), "Wrong File") and not p.present(), "a changed file is not started")
    p = ft.Program(folder, web, size=len(good), sha=sha, exe_sha="0" * 64)
    check(refused(p.get, "Wrong File"), "a pinned .exe checksum counts too")
    for bad in (archive(("a.exe", b"1"), ("b.exe", b"2")), archive(("notes.txt", b"1")), b"no archive"):
        q = ft.Program(Path(tempfile.mkdtemp(dir=ROOT)), Release(bad), size=len(bad), sha=hashlib.sha256(bad).hexdigest())
        check(refused(q.get, "Wrong File") and not q.path.exists(), "not one program inside: refused")


# ---------------------------------------------------------------- the tunnel

def closed(t) -> None:
    t.stop()
    check(not list((ROOT / "run").rglob("c.conf")), "no settings file with the key stays")


def case_up() -> None:
    t, pia, program = fresh(routes={})
    link = t.need()
    check(t.link is link and link.alive() and link.dns == [fk.DNS] and t.state() == "off", "proven (the switch is off: shown as off)")
    turn(True)
    check(t.state() == "up" and t.status()["why"] == "", f"up: {t.status()}")
    check(not list((ROOT / "run").rglob("c.conf")), "the settings file is gone once it answers")
    check(f"{fk.DNS}:53" in program.lines(), "a name was looked up through it")
    check(pia.tokens == 1 and ft.Account(ROOT).read()["token"] == pia.token, "one sign-in, the token kept")
    key = program.lines("START")[0]
    t.stop()
    check(t.state() == "resting" and not link.alive(), "stopped: resting")
    t.need()
    check(program.lines("START")[-1].split("key=")[1] != key.split("key=")[1] and pia.tokens == 1, "a new key every time, no new sign-in")
    closed(t)
    turn(False)


def failing(label: str, setup, what: str, signed_in: bool = True):
    t, pia, program = fresh(signed_in=signed_in)
    setup(t, pia, program)
    check(refused(t.need, label), f"{what}: {label}")
    check(t.link is None, f"{what}: no link")
    turn(True)
    check(t.state() == "failed" and t.status()["why"] in (label, "Sign In Needed"), f"{what}: the page says it: {t.status()}")
    closed(t)
    turn(False)
    return t, pia, program


def case_failures() -> None:
    failing("Sign In Needed", lambda *a: None, "no sign-in", signed_in=False)
    failing("Not Installed", lambda t, p, g: setattr(g, "missing", True), "no program")
    failing("Wrong File", lambda t, p, g: setattr(g, "wrong", True), "another program")
    failing("Region Not Available", lambda t, p, g: setattr(t, "settings", lambda: ("nowhere", 5)), "a region that is gone")
    failing("Not Connected", lambda t, p, g: setattr(p, "down_list", True), "no list")
    failing("Not Connected", lambda t, p, g: setattr(p, "key_wrong_peer", True), "another key answered")
    failing("Not Connected", lambda t, p, g: g.mode("die"), "the program dies")
    failing("Not Connected", lambda t, p, g: g.mode("nopass"), "it lets anyone in")
    failing("Not Connected", lambda t, p, g: (g.mode("noshake"), setattr(t, "PROVE_S", 3)), "no handshake")
    failing("Not Connected", lambda t, p, g: (g.mode("hang"), setattr(t, "PROVE_S", 2)), "it never listens")
    failing("Not Connected", lambda t, p, g: setattr(p, "token_body", b'{"token": "null"}'), "a token that says null")
    t, pia, _ = failing("Sign-In Refused", lambda t, p, g: setattr(p, "token_status", 401), "PIA refuses the sign-in")
    t.failure = None
    check(refused(t.need, "Sign-In Refused") and pia.tokens == 1, "and is not asked again")
    t, pia, _ = failing("Try Tomorrow", lambda t, p, g: setattr(p, "token_status", 429), "too many sign-ins")
    again, pia2, _ = fk.tunnel(ROOT, signed_in=False)
    check(refused(again.need, "Try Tomorrow") and not pia2.tokens, "still after a restart")
    ft.Account(ROOT).sign_in("p1234567", "another")
    again.failure = None
    check(refused(again.need, "Try Tomorrow") and not pia2.tokens, "and after a new sign-in: the block is PIA's")


def case_one_sign_in() -> None:
    t, pia, _ = fresh()
    pia.key_status = "ERROR"
    check(refused(t.need, "Not Connected"), "a refused key: not connected")
    check(pia.tokens == 1, f"one sign-in only: {pia.tokens}")
    ft.Account(ROOT).change(token="old-token", tried_at=time.time() - 7 * 3600)
    t.failure = None
    pia.calls.clear()
    check(refused(t.need, "Not Connected") and pia.tokens == 2, "a token refused after six hours: one new sign-in")
    t.failure = None
    check(refused(t.need) and pia.tokens == 2, "and no second one")


def case_many_and_again() -> None:
    clock = Clock()
    t, _, program = fresh()
    got: list = []
    threads = [threading.Thread(target=lambda: got.append(t.need())) for _ in range(20)]
    for x in threads:
        x.start()
    for x in threads:
        x.join(30)
    check(len(got) == 20 and len(set(map(id, got))) == 1 and program.starts == 1, f"20 threads, one start: {program.starts}")
    closed(t)
    t, _, program = fresh(clock=clock)
    program.missing = True
    check(refused(t.need, "Not Installed"), "fails")
    program.missing = False
    clock.t += 10
    check(refused(t.need, "Not Installed") and not program.starts, "the same reason for 15 s, without a new try")
    clock.t += 6
    t.need()
    check(program.starts == 1, "then it tries again")
    closed(t)


def case_rest_and_stale() -> None:
    clock = Clock()
    seen: list = []
    page = fk.web_server(seen=seen)
    t, _, program = fresh(clock=clock, routes={f"{fk.SITE}:80": page.server_address[1]})
    ft.carry_with(t)
    turn(True)
    link = t.need()
    s = socket.create_connection((fk.SITE, 80), 10)              # an open carried connection
    try:
        t.tick()
        clock.t += 600
        t.tick()
        check(t.link is link, "no rest while a connection is open")
    finally:
        s.close()
    time.sleep(0.5)
    clock.t += 200
    t.tick()
    clock.t += 400
    t.tick()
    check(t.link is None and t.state() == "resting" and sec.vpn_on(ROOT), "rests without use; the switch stays on")
    with socket.create_connection((fk.SITE, 80), 10) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        check(b"200 OK" in s.recv(1000), "the next connection waits for it and is carried")
    old = program.lines("START")[-1]
    program.mode("stale")
    t.tick()
    t.tick()
    check(t.link is None or program.lines("START")[-1] != old, "a quiet server: a new tunnel")
    program.mode("")
    t.failure = None
    link = t.need()
    link.proc.kill()
    link.proc.wait(5)
    check(not link.alive(), "a dead program is no link")
    thief = socket.socket()                                       # another program takes its port
    thief.bind(("127.0.0.1", link.port))
    thief.listen(5)
    thief.settimeout(2)
    probe = socket.socket()
    try:
        check(refused(lambda: ft._through(probe, link, f"{fk.SITE}:80")), "the dead link is refused")
        try:
            c, _ = thief.accept()
            c.settimeout(2)
            check(not c.recv(1000), "and the listener never gets the password")
        except OSError:
            check(True, "")
    finally:
        thief.close()
        probe.close()
    closed(t)
    turn(False)
    ft.carry_with(None)
    page.shutdown()
    check(REC.clean, f"nothing went out direct: {REC.public} {REC.asked}")


def case_off_during_and_states() -> None:
    t, _, _ = fresh()
    ft.carry_with(t)
    turn(True)
    t.need()
    turn(False)
    t.tick()
    check(t.link is None and t.state() == "off", "switched off: the program is stopped at the next look")
    check(t.check() == "" and t.link is None, "Check while off connects, proves and stops again")
    t.program.missing = True
    check(t.check() == "Not Installed" and t.status()["why"] == "Not Installed", "and says what went wrong")
    t.stop()
    ft.carry_with(None)


def case_property() -> None:
    """need() never gives anything but a proven, living link, whatever happens in which order."""
    import random

    fresh()
    turn(True)
    clock = Clock()

    class Proc:
        pid = 0

        def __init__(self):
            self.dead = False

        def poll(self):
            return 0 if self.dead else None

        def kill(self):
            self.dead = True

        def wait(self, s=None):
            return 0

    class Fake(ft.Tunnel):
        fails = False
        proven: set = set()

        def _bring_up(self, epoch, end):
            if self.fails:
                raise ft.down()
            link = ft.Link(self, Proc(), 1, "p", [fk.DNS], 2)
            self.proven.add(id(link))
            self.made.append(link)
            return link

        def _metrics(self, link):
            if self.broken:
                raise OSError
            return {"tx_bytes": int(clock.t) if self.old else 1, "last_handshake_time_sec": 1 if self.old else int(time.time())}

        def _carried(self, link):
            return self.open

    t = Fake(ROOT, clock=clock, watch=False, program=fk.Program(ROOT / "fake-tunnel"))
    t.made, t.old, t.broken, t.open = [], False, False, 0
    t.wake = lambda: None
    random.seed(7)
    bad = 0
    for _ in range(2000):
        e = random.choice(["need", "need", "die", "stale", "fresh", "broken", "open", "fail", "work", "region", "tick", "stop", "off", "on", "wait"])
        if e == "need":
            try:
                link = t.need()
                bad += not (id(link) in t.proven and link.alive() and link is t.link)
            except ft.Down:
                pass
        elif e == "die" and t.link:
            t.link.proc.kill()
        elif e in ("stale", "fresh"):
            t.old = e == "stale"
        elif e == "broken":
            t.broken = not t.broken
        elif e == "open":
            t.open = 1 - t.open
        elif e in ("fail", "work"):
            t.fails = e == "fail"
        elif e == "region":
            t.changed()
        elif e == "tick":
            t.tick()
        elif e == "stop":
            t.stop()
        elif e in ("off", "on"):
            turn(e == "on")
        else:
            clock.t += random.choice([1, 16, 90, 700])
    alive = [x for x in t.made if x.alive()]
    check(not bad and len(alive) <= 1, f"2000 events: {bad} wrong links, {len(alive)} alive")
    check(all(x.proc.dead or x is t.link for x in t.made), "every dropped program was ended")
    turn(False)


# ---------------------------------------------------------------- secrets

def case_secrets() -> None:
    lines: list = []

    class Keep(logging.Handler):
        def emit(self, r):
            lines.append(r.getMessage())
    logging.getLogger().addHandler(Keep())
    t, pia, program = fresh()
    started: list = []
    real = ft.subprocess.Popen

    class Seen(real):
        def __init__(self, args, **kw):
            started.append(json.dumps([args, kw.get("env")]))
            super().__init__(args, **kw)
    ft.subprocess.Popen = Seen
    try:
        link = t.need()
    finally:
        ft.subprocess.Popen = real
    private = program.lines("START")[-1].split("key=")[1]
    secrets_ = ["p1234567", "secret-password-9d2e", pia.token, private, link.password]
    said = json.dumps(t.status()) + repr(link) + repr(t.account) + "".join(started) + "".join(lines)
    t.stop()
    pia.key_wrong_peer = True
    try:
        t.need()
    except ft.Down as e:
        said += str(e) + repr(e) + ft.why(e)
    files = [p for p in ROOT.rglob("*") if p.is_file() and "fake-tunnel" not in p.parts]
    check(not [s for s in secrets_ if s in said], "no secret in a status, an error, a command line, an environment or a log")
    check(not [p.name for p in files if any(s.encode() in p.read_bytes() for s in secrets_)], "nor readable in any file")
    closed(t)


# ---------------------------------------------------------------- the guards

def case_guards() -> None:
    import subprocess

    code = ("import socket, sys; sys.path.insert(0, sys.argv[1]); import fixer_tunnel as ft\n"
            "def connect(s, a): pass\nconnect._fixer_song_guard = True; socket.socket.connect = connect\n"
            "try:\n    ft.install(sys.argv[2])\nexcept RuntimeError:\n    print('refused')")
    r = subprocess.run([sys.executable, "-c", code, str(Path(ft.__file__).parent), str(ROOT)], capture_output=True, text=True, timeout=60)
    check("refused" in r.stdout, "the hook refuses to go in above the link guard")


def why_cases() -> None:
    inner = ft.down("Wrong File")
    outer = RuntimeError("x")
    outer.__cause__ = OSError("y")
    outer.__cause__.__context__ = inner
    import urllib.error
    check(ft.why(outer) == ft.WHY["Wrong File"] and ft.why(urllib.error.URLError(inner)) == ft.WHY["Wrong File"] and ft.why(ValueError("z")) == "",
          "the reason is found behind other errors")


def names() -> None:
    ident, q = ft._question("www.example.org")
    good = fk._dns_answer(q, {"www.example.org": [fk.SITE]})
    check(ft._answer(good, ident, "www.example.org") == [fk.SITE], "an answer is read")
    for bad in (good[:-3], b"\0" * 4, fk._dns_answer(ft._question("other.org")[1], {"other.org": [fk.SITE]})):
        try:
            ft._answer(bad, ident, "www.example.org")
            check(False, "a damaged or foreign answer is refused")
        except OSError:
            check(True, "")
    try:
        ft._answer(fk._dns_answer(q, {}), ident, "www.example.org")
        check(False, "no such name")
    except socket.gaierror:
        check(True, "")


def case_cut() -> None:
    """A connection made direct while off is shut at switch-on, also one ssl moved into a new object."""
    fresh()
    real = sec.stays_direct
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    port = listener.getsockname()[1]
    try:
        sec.stays_direct = lambda h: False if h == "127.0.0.1" else real(h)       # as if it were public
        ft._NOTED.clear()
        plain = socket.socket()
        plain.settimeout(5)
        ft._note(plain, ("127.0.0.1", port))
        fk.REAL_CONNECT(plain, ("127.0.0.1", port))
        ft._note(plain, plain.getpeername())
        a, _ = listener.accept()
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        wrapped = context.wrap_socket(plain, do_handshake_on_connect=False)       # the handle is the new object's now
        check(plain.fileno() == -1, "(ssl took the handle over)")
        turn(True)
        check(ft.cut_direct(left=lambda: []) == 1, "found by its handle and shut")
        a.settimeout(5)
        check(a.recv(100) == b"", "the other side sees it closed")
        restarted: list = []
        ft.cut_direct(restart=lambda: restarted.append(1), wait=0.3, left=lambda: [("93.184.216.34", 443)])
        check(restarted == [1], "what can't be closed restarts Fixer")
        wrapped.close()
        a.close()
    finally:
        sec.stays_direct = real
        listener.close()
        turn(False)


def case_reused_handle() -> None:
    """12-27, 21:50: the number of a connection closed long ago had gone to the pipe an engine is read by, and asking Windows whether
    that is a socket froze the whole server. In a process of its own, as nothing in a frozen one can say so."""
    code = """
import _winapi, faulthandler, msvcrt, os, socket, sys, threading, time
sys.path.insert(0, sys.argv[1])
import fixer_secure as sec, fixer_tunnel as ft
faulthandler.dump_traceback_later(15, exit=True)
ft.install(sys.argv[2])
listener = socket.create_server(("127.0.0.1", 0))
sec.stays_direct = lambda host: False
old = [socket.socket() for _ in range(20)]
for s in old:
    ft._direct(s, listener.getsockname(), ft._REAL["connect"]); listener.accept()[0].close()
numbers = {s.fileno() for s in old}
for s in old:
    s.close()
reused = 0
for _ in range(40):
    r, w = _winapi.CreatePipe(None, 0)
    reused += r in numbers
    f = msvcrt.open_osfhandle(r, os.O_RDONLY)
    threading.Thread(target=os.read, args=(f, 1), daemon=True).start()
time.sleep(0.5)
mine = socket.socket(); ft._direct(mine, listener.getsockname(), ft._REAL["connect"]); other = listener.accept()[0]
cut = ft.cut_direct(left=lambda: [])
other.settimeout(5)
print("reused" if reused else "none reused", "cut" if cut and other.recv(1) == b"" else "open", flush=True)
os._exit(0)
"""
    with tempfile.TemporaryDirectory(prefix="fixer-freeze-") as home:
        said = subprocess.run([sys.executable, "-B", "-c", code, str(Path(ft.__file__).parent), home], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "FIXER_HOME": home}, creationflags=0x08000000).stdout.strip()
    check(said == "reused cut", f"a number that is a pipe by now is not touched, and what is open is shut: {said!r}")


def main() -> int:
    for case in (case_switch, case_account_sealed, case_list, case_certificate, case_program, case_up, case_failures, case_one_sign_in,
                 case_many_and_again, case_rest_and_stale, case_off_during_and_states, case_property, case_secrets, case_guards, why_cases,
                 names, case_cut, case_reused_handle):
        try:
            case()
        except Exception as e:                           # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(False, f"{case.__name__} broke: {type(e).__name__}: {e}")
        finally:
            with __import__("contextlib").suppress(Exception):
                turn(False)
    check(REC.clean, f"nothing left the PC: {REC.public} {REC.asked}")
    print(f"{PASSED[0]} passed, {len(FAILED)} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
