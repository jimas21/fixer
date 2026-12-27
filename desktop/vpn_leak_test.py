"""With the VPN switched on nothing of Fixer's goes to the internet but through the tunnel, or it fails and says why.

Every way out, in every state of the tunnel, against the fakes of vpn_test_fakes.py. The recorder sits under everything and notes
each connect to a public address and each lookup of an internet name; it lets none out. No PIA, no wireproxy, no internet."""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "fixer_secure.py").is_file() else HERE.parent))
ROOT = Path(os.environ.setdefault("FIXER_HOME", tempfile.mkdtemp(prefix="fixer-tests-")))
os.environ.update(FIXER_COMFY="0", FIXER_SEARCH_URL="http://192.168.1.50:8888")
CODE = Path(sys.path[0])

import vpn_test_fakes as fk  # noqa: E402

REC = fk.Recorder().install()                           # before anything of Fixer's: it is what Windows would have done

import fixer_desktop as fd  # noqa: E402
import fixer_knobs as knobs  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_tools as ft_tools  # noqa: E402
import fixer_tunnel as ft  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_wall  # noqa: E402

fd.LOCAL_FILE = ROOT / "local.json"                    # (in an install the code is in its folder; here it is not)

PASSED, FAILED = [0], []
NAME = "www.example.com"


def check(ok, what: str) -> None:
    if ok:
        PASSED[0] += 1
    else:
        FAILED.append(what)
        print("FAIL:", what)


def turn(on: bool) -> None:
    ft.write_switch(ROOT, on, fd._change_local)


PAGE = fk.web_server()
ROUTES = {f"{fk.SITE}:80": PAGE.server_address[1], f"{fk.SITE}:443": PAGE.server_address[1]}
NAMES = {n: [fk.SITE] for n in (NAME, "huggingface.co", "api.github.com", "raw.githubusercontent.com", "civitai.com")}


def fake_tunnel(signed_in: bool = True, **more):
    """A tunnel on the fakes, put where the server's is."""
    ft.Account(ROOT).sign_out()
    (ROOT / "vpn" / "servers.json").unlink(missing_ok=True)
    made, pia, program = fk.tunnel(ROOT, routes=ROUTES, names=NAMES, signed_in=signed_in, **more)
    fd.TUNNEL = made
    ft.carry_with(made)
    return made, pia, program


def outcome(call) -> str:
    """"" when it went through, else what was said."""
    try:
        call()
        return ""
    except BaseException as e:                          # noqa: BLE001
        return ft.why(e) or f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------- the ways out of the server (class A)

def plain() -> None:
    with socket.create_connection((NAME, 80), 20) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        assert b"200" in s.recv(100)


def fetch() -> None:
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://{NAME}/", timeout=20) as r:
        assert b"Carried" in r.read()


def read_page() -> None:
    assert "Carried" in fd._read_page(f"http://{NAME}/")


def checked_fetch() -> None:                            # https only: the fake has no TLS, so it gets as far as the hello
    fd._open_checked(f"https://{NAME}/file", timeout=20, headers={"Range": "bytes=10-"})


def video() -> None:
    with fd._checked_ydl_cls()({"quiet": True}) as y:
        assert y.urlopen(f"http://{NAME}/v").read()


def skills() -> None:
    fd.STORE._get("https://api.github.com/repos/x/y", 1000, time.monotonic() + 20)


def hub() -> None:
    import httpx2
    with httpx2.Client(trust_env=False, timeout=20) as c:
        c.get("https://huggingface.co/api/models/x/y")


def pictures_at_once() -> None:
    said: list = []
    threads = [threading.Thread(target=lambda: said.append(outcome(fetch))) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert len(said) == 12, "not all came back"
    if any(said):
        raise OSError(next(x for x in said if x))


HTTP = (plain, fetch, read_page, video, pictures_at_once)          # these succeed against the fake
TLS = (checked_fetch, skills, hub)                                 # these fail at the hello, after going through the tunnel


def run_all(state: str, message: str) -> None:
    """Every path in one state: nothing direct; through the tunnel when `message` is "", else refused with it."""
    for path in (*HTTP, *TLS):
        REC.clear()
        fd.TUNNEL.failure = None
        said = outcome(path)
        check(REC.clean, f"{state}/{path.__name__}: went out direct or asked Windows: {REC.public[:3]} {REC.asked[:3]}")
        if message:
            check(said, f"{state}/{path.__name__}: it should have failed")
        elif path in HTTP:
            check(not said, f"{state}/{path.__name__}: not carried: {said}")
        else:
            check(said and not any(said == m for m in ft.WHY.values()), f"{state}/{path.__name__}: {said!r}")
    REC.clear()


def case_states() -> None:
    made, pia, program = fake_tunnel()
    turn(True)
    run_all("up", "")
    seen = set(program.lines())
    check({f"{fk.SITE}:80", f"{fk.SITE}:443", f"{fk.DNS}:53"} <= seen, f"they went through the tunnel: {sorted(seen)}")
    made.stop()
    check(made.state() == "resting", "resting")
    run_all("resting", "")
    made.link.proc.kill()
    made.link.proc.wait(10)
    run_all("program killed", "")
    made.changed()
    run_all("region changed", "")
    made.stop()
    for state, setup, label in (("no sign-in", dict(signed_in=False), "Sign In Needed"), ("no program", {}, "Not Installed"),
                                ("wrong program", {}, "Wrong File"), ("program dies", {}, "Not Connected"), ("refused", {}, "Sign-In Refused"),
                                ("blocked", {}, "Try Tomorrow"), ("no region", {}, "Region Not Available")):
        made, pia, program = fake_tunnel(**setup)
        program.missing, program.wrong = state == "no program", state == "wrong program"
        if state == "program dies":
            program.mode("die")
        if state == "refused":
            pia.token_status = 403
        if state == "blocked":
            pia.token_status = 429
        if state == "no region":
            made.settings = lambda: ("nowhere", 5)
        run_all(state, ft.WHY[label])
        fd.TUNNEL.failure = None
        check(outcome(read_page) == ft.WHY[label] or state in ("refused", "blocked") and outcome(plain), f"{state}: says its message")
        made.stop()
    turn(False)
    ft.carry_with(None)


def case_no_carrier() -> None:
    """A process that was told nothing (the helper, a service, the recorder's own child): refused."""
    ft.carry_with(None)
    turn(True)
    for path in (plain, fetch, checked_fetch):
        REC.clear()
        check(outcome(path) and REC.clean, f"no tunnel in this process/{path.__name__}: {REC.public} {REC.asked}")
    turn(False)


def case_refused_things() -> None:
    fd.LOCAL_FILE.unlink(missing_ok=True)
    fake_tunnel()
    turn(True)
    REC.clear()
    frames: list = []
    said = outcome(lambda: fd.job_search({"query": "cats"}, frames.append, threading.Event()))
    check(ft.NO_SEARCH in said, f"search without a server for the VPN: {said}")
    for call in (lambda: fd._web_results("cats", 3), lambda: fd._image_results("cats", True)):
        check(ft.NO_SEARCH in outcome(call), "web and picture search say why")
    check("VPN" in outcome(lambda: fd._InUbuntu(["true"])), "no engine in Linux")
    check(ft_tools.open_installer(Path("setup.exe"), {}) == ft.INSTALLERS, "no installer")
    with (fixer_wall_home := contextlib.nullcontext()):
        fixer_wall.HOME, home = ROOT, fixer_wall.HOME
        try:
            said = outcome(lambda: fixer_wall.start([sys.executable, "-c", "pass"], ROOT, dict(os.environ)))
        finally:
            fixer_wall.HOME = home
    check(fixer_wall.PROGRAMS_OFF in said or "programs are off" in said, f"no program behind the wall: {said}")
    with fd._checked_ydl_cls()({"quiet": True}) as y:
        check(y.params.get("js_runtimes") == {}, "no node for a site's script")
    from yt_dlp.downloader.external import FFmpegFD
    with fd._checked_ydl_cls()({"quiet": True}) as y:
        said = outcome(lambda: FFmpegFD(y, y.params).real_download("x.mp4", {"url": f"https://{NAME}/live.m3u8"}))
    check(said == ft.VIDEO, f"ffmpeg fetches no video: {said}")
    from huggingface_hub import constants
    was_xet = constants.HF_HUB_DISABLE_XET
    fd._hf_through_python()
    check(constants.HF_HUB_DISABLE_XET is True, "downloads go over Python's sockets")
    turn(False)
    fd._hf_through_python()
    check(constants.HF_HUB_DISABLE_XET == was_xet, "and as before when off")
    check(REC.clean, f"nothing went out: {REC.public} {REC.asked}")


def case_uv() -> None:
    import urllib.error
    import urllib.request
    fake_tunnel()
    seen: list = []
    real, popen = fu.subprocess.run, fu.subprocess.Popen
    fu.subprocess.run = lambda args, **kw: seen.append(kw.get("env") or {}) or subprocess.CompletedProcess(args, 0, "", "")

    class Watched:                                       # started while off, it is watched: Popen, not run
        returncode = 0

        def __init__(self, args, **kw):
            seen.append(kw.get("env") or {})

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def communicate(self, timeout=None):
            return "", ""

        def poll(self):
            return 0

    fu.subprocess.Popen = Watched
    try:
        turn(True)
        with contextlib.suppress(Exception):
            fu._uv(["--version"], 30)
        was, fu.VPN_PROXY[:] = fu.VPN_PROXY[:], []
        with contextlib.suppress(Exception):
            fu._uv(["--version"], 30)
        fu.VPN_PROXY[:] = was
        turn(False)
        with contextlib.suppress(Exception):
            fu._uv(["--version"], 30)
    finally:
        fu.subprocess.run, fu.subprocess.Popen = real, popen
    gate = fd._gate()
    check(len(seen) == 3 and seen[0].get("HTTPS_PROXY") == gate.url() == seen[0].get("ALL_PROXY") and seen[0].get("UV_NO_CONFIG") == "1",
          "uv goes through the server's door")
    check(len(seen) == 3 and seen[1].get("HTTPS_PROXY") == fu.DEAD_PROXY, "and outside the server through a port that leads nowhere")
    check(len(seen) == 3 and seen[2].get("HTTPS_PROXY") == os.environ.get("HTTPS_PROXY"), "and as before when off")
    turn(True)
    REC.clear()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": gate.url()}))
    with opener.open(f"http://{NAME}/", timeout=20) as r:
        check(b"Carried" in r.read() and REC.clean, "what uses that proxy is carried")
    for what, url, way, code in (("a wrong key", f"http://{NAME}/", f"http://fixer:wrong@127.0.0.1:{gate.port}", 407),
                                 ("this network", "http://192.168.1.1/", gate.url(), 403), ("this PC", "http://localhost/", gate.url(), 403),
                                 ("a numbered home address", "http://3232235777/", gate.url(), 403)):
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({"http": way})).open(url, timeout=20)
            check(False, f"the door refuses {what}")
        except urllib.error.HTTPError as e:
            check(e.code == code, f"the door refuses {what}: {e.code}")
    turn(False)


def case_the_wall_alone() -> None:
    """The hook gone, or the real connect kept by a caller: the audit wall still refuses. The sockets are bound to 127.0.0.1
    first, so that not even a failure of this test could send anything."""
    ft.carry_with(None)
    sec.net_wall(ROOT)
    turn(True)

    def held(family=socket.AF_INET, kind=socket.SOCK_STREAM, local="127.0.0.1"):
        s = socket.socket(family, kind)
        s.bind((local, 0))
        return s

    for what, call in (("the real connect", lambda: fk.REAL_CONNECT(held(), ("93.184.216.34", 80))),
                       ("IPv6", lambda: fk.REAL_CONNECT(held(socket.AF_INET6, local="::1"), ("2606:2800:220:1::1", 80))),
                       ("::ffff:", lambda: fk.REAL_CONNECT(held(socket.AF_INET6, local="::1"), ("::ffff:93.184.216.34", 80)))):
        said = outcome(call)
        check("VPN is on" in said, f"the wall refuses {what}: {said}")
    check(sec.address_inside("1572395042") is False, "(that number is a public address)")

    async def opened():
        await asyncio.wait_for(asyncio.open_connection("93.184.216.34", 80, local_addr=("127.0.0.1", 0)), 10)
    check(outcome(lambda: asyncio.run(opened())), "asyncio")
    w = held()
    for name in ("secret\u3002attacker\u3002com", "huggingface\uff0eco", "secret.lan", "127.0.0.1%x.attacker.com"):
        for event, args in (("socket.connect", (w, (name, 443))), ("socket.sendto", (w, (name, 53))), ("socket.getaddrinfo", (name, 80, 0, 0, 0)),
                            ("socket.gethostbyname", (name,))):
            check("VPN is on" in outcome(lambda: sec._net_guard(event, args)), f"the wall alone refuses {event} of {name!a}")
    u = held(kind=socket.SOCK_DGRAM)
    for what, call in (("UDP sendto", lambda: u.sendto(b"x", ("93.184.216.34", 53))), ("UDP connect", lambda: u.connect(("93.184.216.34", 53))),
                       ("IPv6 connect", lambda: held(socket.AF_INET6, local="::1").connect(("2606:2800:220:1::1", 80))),
                       ("::ffff: connect", lambda: held(socket.AF_INET6, local="::1").connect(("::ffff:93.184.216.34", 80))),
                       ("timeout 0", lambda: _nonblocking().connect(("93.184.216.34", 80))),
                       ("connect_ex", lambda: _must(held().connect_ex(("93.184.216.34", 80))))):
        check(outcome(call), f"refused: {what}")
    REC.clear()
    for what, call in (("gethostbyname", lambda: socket.gethostbyname(NAME)), ("getaddrinfo", lambda: socket.getaddrinfo(NAME, 80))):
        check(outcome(call), f"no lookup by Windows without a tunnel: {what}")
    check(REC.clean, f"none reached Windows: {REC.public} {REC.asked}")
    check(socket.getaddrinfo("127.0.0.1", 80) and socket.getaddrinfo("localhost", 80), "this PC is still found")
    turn(False)


def _nonblocking():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.setblocking(False)
    return s


def _must(code: int) -> None:
    if code:
        raise OSError(code, "refused")


def case_switched_on_while_connecting() -> None:
    real = ft._REAL["connect"]

    def slow(sock, address):
        turn(True)                                       # the switch goes on while Windows is still connecting
    ft._REAL["connect"] = slow
    try:
        s = socket.socket()
        said = outcome(lambda: s.connect((fk.SITE, 80)))
        check(said and s.fileno() == -1, f"a connection that was on its way is closed and refused: {said!r}")
    finally:
        ft._REAL["connect"] = real
        turn(False)


def case_the_switch() -> None:
    """The chat turns it on only."""
    fake_tunnel()
    env = fd._HandsEnv({"model": "slot:default", "safe": False})
    row = knobs.ROWS["vpn"]

    class Ctx:
        def __init__(self):
            self.env, self.mode, self.words, self.grant, self.page = env, "default", "turn the vpn off", {}, False

    turn(True)
    check(knobs._now(row, env) == 1, "it reads as on")
    for what, call in (("by setting", lambda: knobs.call("settings", {"action": "set", "name": "Use VPN", "value": "off"}, Ctx())[0]),
                       ("default", lambda: knobs.call("settings", {"action": "set", "name": "vpn", "value": "default"}, Ctx())[0]),
                       ("a stored question", lambda: knobs._do({"value": 0, "key": "vpn"}, row, Ctx()))):
        said = outcome(lambda: print(end="")) or ""
        try:
            said = str(call())
        except Exception as e:                           # noqa: BLE001
            said = str(e)
        check(sec.vpn_on(ROOT) and (knobs.OFF_IS_HIS in said or "already" not in said), f"not off {what}: {said}")
        check(sec.vpn_on(ROOT), f"still on {what}")
    try:
        said = knobs._want(row, 0, Ctx())
    except Exception as e:                               # noqa: BLE001
        said = str(e)
    check(said == knobs.OFF_IS_HIS, f"it says whose it is: {said}")
    import fixerctl
    fixerctl.ROOT, was = ROOT, fixerctl.ROOT
    try:
        copy = ROOT / "copy.json"
        copy.write_text(json.dumps({"vpn": 0, "queue_max": 9}), encoding="utf-8")
        fixerctl.cmd_settings(["local.json", "--import", str(copy)])
        check(sec.vpn_on(ROOT) and sec.load_settings(ROOT / "local.json").get("vpn") == 1, "an imported copy never turns it off")
    finally:
        fixerctl.ROOT = was
    turn(False)


def case_job() -> None:
    fake_tunnel()
    frames: list = []

    def ask(**p) -> dict:
        frames.clear()
        fd.job_vpn(p, frames.append, threading.Event())
        check(len(frames) == 1 and frames[0]["t"] == "info", f"one frame: {frames}")
        return frames[0]["vpn"]

    keys = {"on", "offer", "signed_in", "state", "why", "region", "regions", "search", "stopped"}
    got = ask(action="state")
    check(set(got) == keys and got["on"] is False and got["offer"] is True and got["state"] == "off" and got["search"] == "none", f"{got}")
    ft.Account(ROOT).sign_out()
    got = ask(action="set", on=True)
    check(not got["on"] and got["why"] == "Sign In Needed" and not sec.vpn_on(ROOT), f"no sign-in: it stays off: {got}")
    p = {"action": "sign_in", "user": "p7654321", "password": "another-secret-77"}
    frames.clear()
    fd.job_vpn(p, frames.append, threading.Event())
    got = frames[0]["vpn"]
    check("user" not in p and "password" not in p, "the sign-in is taken out of the request first")
    check(got["signed_in"] and got["why"] == "" and not got["on"], f"sign in tries once: {got}")
    check("another-secret-77" not in json.dumps(frames), "and is never answered back")
    check([r["id"] for r in ask(action="state")["regions"]] == ["ca_toronto", "us_east"], "the regions, by name")
    check(ask(action="check")["why"] == "", "check")
    got = ask(action="set", on=True)
    check(got["on"] and sec.vpn_on(ROOT) and got["why"] == "", f"on: {got}")
    check(ask(action="sign_out")["why"] == "Turn Off VPN First" and ask(action="state")["signed_in"], "no sign-out while on")
    got = ask(action="set", on=False)
    check(not got["on"] and not sec.vpn_on(ROOT) and not fd._DOOR, "off")
    check(not ask(action="sign_out")["signed_in"], "sign out")
    for bad in ({}, {"action": "set"}, {"action": "set", "on": "yes"}, {"action": "erase"}, {"action": "sign_in", "user": "x"}):
        check("can't be read" in outcome(lambda: fd.job_vpn(dict(bad), frames.append, threading.Event())), f"damaged: {bad}")
    check(fd.JOBS["vpn"] is fd.job_vpn and "vpn" in fd.IMMEDIATE, "it never waits")
    check("password" not in (ROOT / "local.json").read_text(errors="replace"), "nothing of it in the settings")


def case_phone_config() -> None:
    turn(True)
    cfg = fd._phone_config_for_send()
    check(cfg["vpn"] == "on" and "search_url" not in cfg, f"the phone is told it is on, and gets no search of its own: {cfg.get('vpn')}")
    turn(False)
    cfg = fd._phone_config_for_send()
    check(cfg["vpn"] == "off" and cfg.get("search_url") == fd.SEARCH_URL, "and when off")


CHILD = r'''
import json, os, sys, urllib.request
sys.path[:0] = [sys.argv[1]]
import vpn_test_fakes as fk
REC = fk.Recorder().install()
import fixer_tunnel as ft
ft.child(int(sys.argv[2]), sys.argv[3], sys.argv[4])
try:
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://www.example.com/", timeout=20) as r:
        said = "carried" if b"Carried" in r.read() else "other"
except Exception as e:
    said = ft.why(e) or type(e).__name__
print(json.dumps([said, REC.public, REC.asked]))
'''


def case_children() -> None:
    """Fixer's own programs: they go out through the server's door, and without it not at all."""
    fake_tunnel()
    gate = fd._gate()
    turn(True)

    def run(port, key) -> list:
        r = subprocess.run([sys.executable, "-c", CHILD, str(CODE), str(port), key, str(ROOT)], capture_output=True, text=True, timeout=90)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else [r.stderr[-300:], [], []]

    got = run(gate.port, gate.key)
    check(got == ["carried", [], []], f"a child is carried by the door: {got}")
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    dead = free.getsockname()[1]
    free.close()
    for what, port, key in (("no door", 0, "none"), ("a wrong key", gate.port, "wrong"), ("a dead door", dead, gate.key)):
        got = run(port, key)
        check(got[0] != "carried" and got[1:] == [[], []], f"a child with {what} is refused: {got}")
    turn(False)


def case_service() -> None:
    """A service script of Fixer's own: the door comes on stdin before its first line runs; without it, it ends."""
    fake_tunnel()
    gate = fd._gate()
    turn(True)
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    (folder / "sitecustomize.py").write_text(f"import sys\nsys.path.insert(0, {str(CODE)!r})\nimport vpn_test_fakes as fk\nfk.Recorder().install()\n",
                                             encoding="utf-8")
    (folder / "s.py").write_text("import urllib.request, pathlib\nwith urllib.request.build_opener(urllib.request.ProxyHandler({})).open("
                                 f"'http://{NAME}/', timeout=20) as r:\n    pathlib.Path(__file__).with_name('said').write_bytes(r.read())\n",
                                 encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(folder), "FIXER_HOME": str(ROOT)}
    for line, ran in ((f"{gate.port} {gate.key}\n", True), ("", False)):
        (folder / "said").unlink(missing_ok=True)
        r = subprocess.run([sys.executable, "-c", fs.SERVICE_START, str(folder / "s.py"), str(ROOT)], input=line, capture_output=True,
                           text=True, timeout=90, env=env, cwd=str(folder))
        got = (folder / "said").read_bytes() if (folder / "said").exists() else b""
        check((b"Carried" in got and not r.returncode) if ran else (not got and r.returncode), f"service with line {bool(line)}: {r.returncode} {r.stderr[-300:]}")
    turn(False)


def case_browser_program() -> None:
    import browser_service as bs
    r = subprocess.run([sys.executable, str(CODE / "browser_service.py")], input="k" * 64 + "\n", capture_output=True, text=True, timeout=60)
    check(r.returncode == 2, "the browser program doesn't start on a key alone")
    turn(True)
    check(any(a.startswith("--host-resolver-rules") for a in bs._launch(1)["args"]), "Chromium looks up nothing by itself while on")
    turn(False)
    check(not any(a.startswith("--host-resolver-rules") for a in bs._launch(1)["args"]), "and is started as before when off")


def case_search() -> None:
    """The search server for the VPN is the only one asked while on, and its door lets only it out, to web ports."""
    fake_tunnel()
    page = fk.web_server(json.dumps({"results": [{"title": "t", "url": "https://a.example/", "content": "c"}]}).encode())
    lan, fs._lan = fs._lan, lambda: "127.0.0.1"          # (no listener on the home network in a test)
    port = fd._free_port()
    fd.LOCAL_FILE.unlink(missing_ok=True)
    fd._change_local(lambda d: d.update(search_url_vpn=f"http://127.0.0.1:{page.server_address[1]}", search_door_port=port))
    try:
        turn(True)
        REC.clear()
        check(fd._web_results("cats", 3)[0]["title"] == "t" and REC.clean, "search goes to the VPN's server")
        door = fd._DOOR[0]
        check(door.port == port and door.only_from == {"127.0.0.1"} and door.ports == {443, 80} and door.key != fd._gate().key, "its door")
        check(door.key == ft.door_key(ROOT) and sec.is_sealed(ROOT / "vpn" / "door"), "with its own key, sealed")
        check("403" in _connect_line(port, door.key, f"{NAME}:22"), "no other port")
        check("403" in _connect_line(port, door.key, "192.168.1.1:80"), "nothing at home")
        check("407" in _connect_line(port, "wrong", f"{NAME}:443"), "not without its key")
        check(" 200 " in _connect_line(port, door.key, f"{NAME}:80"), "the search server's way out goes through the tunnel")
        fd._DOOR[0].only_from = {"10.9.9.9"}
        check(_connect_line(port, door.key, f"{NAME}:80").startswith(("", "HTTP/1.1 403")) and " 200 " not in _connect_line(port, door.key, f"{NAME}:80"),
              "nobody but the search server")
        fd._change_local(lambda d: d.update(search_url_vpn=f"http://{fk.SITE}:80"))
        said = outcome(lambda: fd._web_results("cats", 3))
        check(ft.NO_SEARCH in said, f"a search server out on the internet is not used: {said}")
        fd._vpn_set(False)
        check(not fd._DOOR, "the door closes with the switch")
    finally:
        fs._lan = lan
        fd._search_door_shut()
        fd.LOCAL_FILE.unlink(missing_ok=True)
        page.shutdown()
        turn(False)


def _connect_line(port: int, key: str, target: str) -> str:
    import base64
    with socket.create_connection(("127.0.0.1", port), 10) as s:
        s.sendall(f"CONNECT {target} HTTP/1.1\r\nProxy-Authorization: Basic {base64.b64encode(f'fixer:{key}'.encode()).decode()}\r\n\r\n".encode())
        try:
            return s.recv(200).decode("ascii", "replace").split("\r\n")[0] + " "
        except OSError:
            return ""


def case_lookups() -> None:
    fake_tunnel()
    turn(True)
    frames: list = []
    for bad in ({}, {"what": "other", "query": []}, {"what": "artists", "query": [["a"]]}, {"what": "artists", "query": [["a", 1]]},
                {"what": "artists", "query": [["a", "b"]] * 31}, {"what": "artists", "query": [["a", "x" * 301]]}):
        check("can't be read" in outcome(lambda: fd.job_web_lookup(bad, frames.append, threading.Event())), f"refused: {str(bad)[:60]}")
    REC.clear()
    said = outcome(lambda: fd.job_web_lookup({"what": "models", "query": [["search", "x y"]]}, frames.append, threading.Event()))
    check(said and REC.clean and f"{fk.SITE}:443" in fd.TUNNEL.program.lines(), f"it goes through the tunnel: {said}")
    real = fd._open_checked
    asked: list = []
    fd._open_checked = lambda url, **kw: asked.append(url) or __import__("io").BytesIO(b'{"artists": []}')
    try:
        fd.job_web_lookup({"what": "artists", "query": [["query", "a&b c"], ["fmt", "json"]]}, frames.append, threading.Event())
    finally:
        fd._open_checked = real
    check(frames == [{"t": "info", "json": {"artists": []}}] and asked == ["https://musicbrainz.org/ws/2/artist?query=a%26b+c&fmt=json"], f"{asked}")
    check(fd.JOBS["web_lookup"] is fd.job_web_lookup and "web_lookup" in fd.IMMEDIATE, "it never waits")
    turn(False)


def case_media_files() -> None:
    """A downloaded file that names web addresses inside: the readers built into the server open none of them."""
    import av
    import cv2

    seen: list = []
    page = fk.web_server(seen=seen)
    at = f"http://127.0.0.1:{page.server_address[1]}"
    lists = {"m3u8": f"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n{at}/a.ts\n#EXT-X-ENDLIST\n",
             "ffconcat": f"ffconcat version 1.0\nfile '{at}/a.mp4'\n"}
    for name, body in lists.items():
        for ext in (name, "mp4"):
            path = ROOT / f"list.{ext}"
            path.write_text(body)
            with contextlib.suppress(Exception):
                with av.open(str(path), timeout=5) as c:
                    next(iter(c.decode(video=0)), None)
            with contextlib.suppress(Exception):
                cap = cv2.VideoCapture(str(path))
                cap.read()
                cap.release()
            with contextlib.suppress(Exception):
                with av.open(__import__("io").BytesIO(body.encode()), timeout=5) as c:
                    next(iter(c.decode(video=0)), None)
            path.unlink()
    time.sleep(0.5)
    check(not seen, f"no address inside a media file is opened: {seen[:2]}")
    page.shutdown()


# every place the code starts a program, by how that program reaches the internet (B: our own Python, through the door; C: uv,
# by its proxy; D: others, refused while on; E: needs none; H: the tunnel itself). A new one fails here until it is classed.
STARTS = {
    "B": "fixer_desktop.py:Browser.ensure fixer_desktop.py:_closed_helper fixer_self.py:Services._start",
    "C": "fixer_update.py:_uv",
    "D": "fixer_wall.py:_launch fixer_tools.py:_start_it",
    "E": "capabilities.py:_pwrecover fixer_box.py:_icacls fixer_box.py:_launch fixer_box.py:close_to fixer_desktop.py:Comfy.ensure "
         "fixer_desktop.py:LlamaBrain._start_once fixer_desktop.py:LlamaBrain._stop fixer_desktop.py:_VoiceProgram.__init__ "
         "fixer_desktop.py:_ensure_lora_store._run fixer_desktop.py:_gpu_info fixer_desktop.py:_run_text fixer_desktop.py:_schedule_uninstall "
         "fixer_drill.py:_inside.run fixer_place.py:_courier fixer_secure.py:_icacls fixer_self.py:_kernel fixer_update.py:_by_itself "
         "fixer_update.py:_convert_to fixer_update.py:_lay_kernel fixer_update.py:_merge3 fixer_update.py:_mirror fixer_update.py:_probe "
         "fixer_update.py:_reads fixer_update.py:_spawn fixer_wall.py:_mark_tree fixerctl.py:_deploy_files fixerctl.py:_ps fixerctl.py:_visible "
         "fixerctl.py:cmd_undo fixerctl.py:kill_tree fixerctl.py:launch_detached fixerctl.py:local_headers tray.py:Tray._window "
         "tray.py:Tray.open_folder tray.py:Tray.open_skills tray.py:Tray.open_workflows tray.py:Tray.toggle_startup tray.py:start_in_job",
    "H": "fixer_tunnel.py:Tunnel._start",
}


def starts(folder: Path) -> set[str]:
    import ast
    out: set[str] = set()
    for p in sorted(folder.glob("*.py")):
        if p.name.endswith("_test.py") or p.name.startswith("test_") or p.name in ("vpn_test_fakes.py", "run_tests.py"):
            continue

        def walk(n, where):
            for c in ast.iter_child_nodes(n):
                w = where
                if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    w = f"{where}.{c.name}" if where else c.name
                if isinstance(c, ast.Call):
                    f = c.func
                    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                    base = getattr(f.value, "id", getattr(f.value, "attr", "")) if isinstance(f, ast.Attribute) else ""
                    if (name in ("Popen", "startfile", "CreateProcessAsUserW", "CreateProcessW", "create_subprocess_exec", "create_subprocess_shell")
                            or base == "subprocess" and name in ("run", "check_output", "check_call", "call")
                            or base == "os" and (name == "system" or name.startswith(("spawn", "exec")))):
                        out.add(f"{p.name}:{where}")
                walk(c, w)
        walk(ast.parse(p.read_bytes()), "")
    return out


def case_every_program_is_classed() -> None:
    classed = {x for group in STARTS.values() for x in group.split()}
    found = starts(CODE)
    check(not found - classed, f"a program is started that has no class yet: {sorted(found - classed)}")
    check(not classed - found, f"classed and no longer there: {sorted(classed - found)}")


def case_voices_and_pictures() -> None:
    import io

    import comfy_guard
    comfy_guard.NET[:] = []
    key, more = comfy_guard.handed_over(io.StringIO(json.dumps({"key": "k" * 40, "args": ["--x"], "net": str(ROOT)}) + "\n"))
    check(key == "k" * 40 and more == ["--x"] and comfy_guard.NET == [str(ROOT)], "the picture engine is told where the switch is")
    env = fd._voice_env("kokoro") if fd.VOICE_DIR else {}
    check(env.get("FIXER_NET_ROOT") == str(ROOT) and "HTTPS_PROXY" not in {k.upper() for k in env} - set(k.upper() for k in os.environ), "off: no proxy")
    turn(True)
    env = fd._voice_env("kokoro")
    check(env["HTTPS_PROXY"] == fu.DEAD_PROXY and env["NO_PROXY"] == "127.0.0.1,localhost", "on: a proxy that leads nowhere")
    head = fd.VOICE_HEAD.replace('OUT = os.fdopen(os.dup(1), "wb")', "").replace("os.dup2(2, 1)", "")
    r = subprocess.run([sys.executable, "-c", head + "\nimport socket\ns = socket.socket()\ns.bind(('127.0.0.1', 0))\ntry:\n"
                        "    s.connect(('93.184.216.34', 9))\nexcept OSError as e:\n    print('refused' if 'VPN' in str(e) else str(e))\n"],
                       capture_output=True, text=True, timeout=60, env={**os.environ, **env, "FIXER_HOME": str(ROOT)})
    check(r.stdout.strip() == "refused", f"a voice program can't go out: {r.stdout} {r.stderr[-300:]}")
    turn(False)


def case_off() -> None:
    """Off: what reaches Windows is what reached it before, and no file of the VPN is made."""
    import shutil

    ft.carry_with(None)
    turn(False)
    shutil.rmtree(ROOT / "vpn", ignore_errors=True)
    ft.Account(ROOT).sign_out()
    for path, names, ports in ((plain, [NAME], {80}), (fetch, [NAME], {80}), (checked_fetch, [NAME], {443}), (skills, ["api.github.com"], {443})):
        REC.clear()
        outcome(path)
        check(set(REC.asked) == set(names) and {p for _, p in REC.public} == ports, f"off/{path.__name__}: as before: {REC.asked} {REC.public}")
    REC.clear()
    s = socket.socket()
    outcome(lambda: s.connect((fk.SITE, 81)))
    check(REC.public == [(fk.SITE, 81)] and not REC.asked, "a connect goes straight to Windows")
    check(not (ROOT / "vpn").exists() and not (ROOT / "pia_account").exists(), "no file of the VPN")


# ---------------------------------------------------------------- what the attack found (12-27)

# names a careless reader takes for one of this network: each is judged as the resolver would be given it
ODD = (*(f"secret{dot}attacker{dot}com" for dot in "\u3002\uff0e\uff61\u2024\ufe52"), "secret\u200b\u3002com", "secret\u00adattacker\u3002com",
       "secret\u3002attacker\u3002com.", "SECRET\uff0eATTACKER\uff0eCOM", "secret.attacker\u00ad.com", "secret.internal", "secret.lan",
       "secret.local", "secret.home.arpa", "secret.localhost", "127.0.0.1%x.attacker.com", "fe80::1%a.attacker.com",
       "127\u30020\u30020\u30021\u3002attacker\u3002com", b"secret\xe3\x80\x82attacker")
UNCLEAN = ("secret\u00adattacker", "secret\u200battacker", "secret\u200dattacker", "secret\ufeffattacker", "secret\u2060attacker",
           "secret\ufe0fattacker", "secret attacker", "secret\u3002\u3002attacker", b"secret\xe3\x80\x82attacker")


def case_names() -> None:
    """A name is judged in the form the resolver will use; one without a clean form is never looked up directly."""
    fake_tunnel()
    REC.clear()
    outcome(lambda: socket.getaddrinfo("secret\u3002attacker\u3002com", 80))
    check(REC.asked == ["secret.attacker.com"], f"(the recorder sees what would be sent: {REC.asked})")
    for name in (*ODD, *UNCLEAN):
        check(not sec.stays_direct(name), f"not a name of this network: {name!a}")
    for name in ("", "localhost", "LOCALHOST", socket.gethostname()):
        check(sec.stays_direct(name), f"a name of this PC: {name!a}")
    for name in ("nas", "NAS", "my-nas-2", "wpad"):
        check(not sec.stays_direct(name), f"a name of one word is public: {name!a}")
    turn(True)

    def udp(name):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"x", (name, 53))

    def tcp(name):
        with socket.socket() as s:
            s.settimeout(20)
            s.connect((name, 81))

    def tcp_ex(name):
        with socket.socket() as s:
            s.settimeout(20)
            _must(s.connect_ex((name, 81)))

    ways = (lambda n: socket.getaddrinfo(n, 80), lambda n: socket.gethostbyname(n), udp, tcp, tcp_ex)
    for name in (*ODD, *UNCLEAN, "nas", "a" * 63):
        REC.clear()
        for way in ways:
            outcome(lambda: way(name))
        check(REC.clean and not REC.home, f"{name!a}: went out direct or asked Windows: {REC.public[:2]} {REC.asked[:2]} {REC.home[:2]}")
    name = "secret\u3002attacker\u3002com"
    for what, call in (("_public_host", lambda: fd._public_host(name)), ("_song_host_public", lambda: fd._song_host_public(name)),
                       *((f"{f.__name__} {s}", lambda f=f, s=s: f(f"{s}://{name}/")) for f in (fd._open_checked, fd._read_page)
                         for s in ("http", "https"))):
        REC.clear()
        fd.TUNNEL.failure = None
        outcome(call)
        check(REC.clean, f"{what}: went out direct or asked Windows: {REC.public[:2]} {REC.asked[:2]}")
    REC.clear()
    outcome(lambda: socket.getaddrinfo("nas", 80))
    check(not REC.home and REC.clean, f"a name of one word is not asked of Windows: {REC.home} {REC.asked}")
    turn(False)


def case_link_hosts() -> None:
    """A link's host that is not plain is judged in its punycode form, as a name; a look-alike of this PC's names is asked of nobody."""
    import browser_service
    import fixer_links
    fake_tunnel()
    turn(True)
    asked: list = []
    real, fd.TUNNEL.look_up = fd.TUNNEL.look_up, lambda name: asked.append(name) or []
    try:
        dot = "\u3002"
        check("own network" in outcome(lambda: fd._song_host_public(f"nas{dot}local")), "a song link's look-alike of a home name")
        check("web address" in outcome(lambda: fd._song_host_public(fw("134744072"))), "nor one that turns into a number")
        check(not browser_service._request_allowed(f"http://nas{dot}local/"), "the browser's request guard")
        check(not browser_service._request_allowed(f"http://{fw('134744072')}/"), "and a number written so")
        check(outcome(lambda: browser_service.host_public(f"http://nas{dot}local/")), "the browser's link check")
        check("private network" in outcome(lambda: fixer_links._spec(f"https://nas{dot}local/x")), "an added connection's address")
        wide = "".join(chr(ord(c) + 0xFEE0) for c in "localhost")
        for name in (wide, "localhost.", socket.gethostname() + ".", "localhost" + dot):
            asked.clear()
            REC.clear()
            said = outcome(lambda: socket.getaddrinfo(name, 80))
            check(said and not asked and REC.clean, f"a look-alike of this PC is asked of nobody: {name!a} {asked} {said}")
        for call in (lambda: socket.gethostbyaddr("localhost"), lambda: socket.gethostbyaddr(socket.gethostname()),
                     lambda: socket.getnameinfo(("localhost", 80), 0)):
            check("VPN is on" in outcome(call), "a question about an address takes a number only")
        for args in (("socket.gethostbyaddr", ("localhost",)), ("socket.getnameinfo", (("localhost", 80),))):
            check("VPN is on" in outcome(lambda: sec._net_guard(*args)), f"the wall alone too: {args[0]}")
        check(socket.getnameinfo(("127.0.0.1", 80), 0)[0] == "127.0.0.1", "an address of this PC is answered in numbers")
    finally:
        fd.TUNNEL.look_up = real
        turn(False)


# A process of its own: what reaches the very bottom for a literal, in the text and with the flags it is given there.
LITERALS = r'''
import _socket, asyncio, json, os, socket, sys, urllib.request
shape, root, code = sys.argv[1:4]
SEEN, HOOK = [], []
ME = socket.gethostname().lower()
real_gai = _socket.getaddrinfo

def note(way, host, flags=0, rest=()):
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("latin-1")
    SEEN.append([way, None if host is None else str(host), int(flags), list(rest)])

def bottom_gai(host, port, family=0, type=0, proto=0, flags=0):
    note("getaddrinfo", host, flags)
    if flags & _socket.AI_NUMERICHOST or host is None:     # nothing can be looked up
        return real_gai(host, port, family, type, proto, flags)
    raise socket.gaierror(socket.EAI_NONAME, "recorded")
_socket.getaddrinfo = bottom_gai

def lookup(way):
    def rec(a, *rest, **more):
        if way == "getnameinfo":
            note(way, a[0], rest[0] if rest else 0, a[1:])
        else:
            note(way, a)
        raise socket.gaierror(socket.EAI_NONAME, "recorded")
    return rec
socket.gethostbyname, socket.gethostbyname_ex = lookup("gethostbyname"), lookup("gethostbyname_ex")
socket.gethostbyaddr, socket.getnameinfo = lookup("gethostbyaddr"), lookup("getnameinfo")

def connect(s, address):
    note("connect", address[0], 0, address[1:]); raise ConnectionRefusedError("recorded")
def connect_ex(s, address):
    note("connect_ex", address[0], 0, address[1:]); return 10061
def sendto(s, *a):
    note("sendto", a[-1][0], 0, a[-1][1:]); raise OSError("recorded")
def bind(s, address):
    note("bind", address[0], 0, address[1:]); raise OSError("recorded")
def overlapped(way, at):
    def rec(self, conn, *a, **k):
        address = a[at] if len(a) > at else k.get("addr")
        note(way, address[0], 0, address[1:]); raise ConnectionRefusedError("recorded")
    return rec

LOOP = asyncio.new_event_loop()
asyncio.windows_events.IocpProactor.connect = overlapped("proactor-connect", 0)
asyncio.windows_events.IocpProactor.sendto = overlapped("proactor-sendto", 2)
tcp, tcp6 = socket.socket(), socket.socket(socket.AF_INET6)
udp, udp6 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto, socket.socket.bind = connect, connect_ex, sendto, bind

sys.path.insert(0, code)
import fixer_secure as sec
if shape == "server":
    import fixer_tunnel as ft
    ft.install(root)
    class Carrier:
        def need(self):
            raise ft.down()
        def look_up(self, name):
            note("tunnel", name)
            raise socket.gaierror(socket.EAI_NONAME, "not through here")
    ft.carry_with(Carrier())
sec.net_wall(root)

def quiet(call):
    try:
        return call()
    except BaseException:
        return None

def ways(name):
    for t, u in ((tcp, udp), (tcp6, udp6)):
        for call in (lambda: t.connect((name, 80)), lambda: t.connect_ex((name, 80)), lambda: u.sendto(b"x", (name, 53)),
                     lambda: u.connect((name, 53)), lambda: t.bind((name, 0))):
            quiet(call)
    for call in (lambda: socket.getaddrinfo(name, 80), lambda: socket.getaddrinfo(name, 80, socket.AF_INET),
                 lambda: socket.gethostbyname(name), lambda: socket.gethostbyname_ex(name), lambda: socket.gethostbyaddr(name),
                 lambda: socket.getnameinfo((name, 80), 0), lambda: socket.create_connection((name, 80), 1),
                 lambda: LOOP._proactor.connect(tcp, (name, 80)), lambda: LOOP._proactor.sendto(udp, b"x", 0, (name, 53)),
                 lambda: LOOP.run_until_complete(asyncio.wait_for(LOOP.getaddrinfo(name, 80), 5))):
        quiet(call)

os.makedirs(os.path.join(root, "vpn"), exist_ok=True)
open(os.path.join(root, "vpn", "on"), "w").write("on" + chr(10))
asked = json.loads(sys.stdin.read())
for name in asked["names"]:
    ways(name)
for url in asked["links"]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    quiet(lambda: opener.open(url, timeout=2))
judged = {}
for name in asked["names"]:
    judged[name] = [sec.stays_direct(name), sec.literal_address(name) is not None]
for name in asked["names"]:
    for event, args in (("socket.getaddrinfo", (name, 80, 0, 0, 0)), ("socket.gethostbyname", (name,)),
                        ("socket.connect", (tcp6, (name, 80))), ("socket.sendto", (udp6, (name, 53)))):
        try:
            sys.audit(event, *args)
            HOOK.append([event, name, True])
        except OSError:
            HOOK.append([event, name, False])
first = len(SEEN)
for s in (tcp6, udp6):
    quiet(lambda: s.connect(("fe80::1%5", 80)))
    quiet(lambda: s.connect(("fe80::1%5", 80, 0, 7)))
quiet(lambda: udp6.sendto(b"x", ("fe80::1%5", 53)))
quiet(lambda: LOOP._proactor.connect(tcp6, ("fe80::1%5", 80, 0, 0)))
scoped = [x for x in SEEN[first:] if x[0] in ("connect", "sendto", "proactor-connect")]
print(json.dumps({"seen": SEEN[:first], "judged": judged, "hook": HOOK, "scoped": scoped}))
'''

ZONES = ("", "0", "1", "5", "25", "0000000001", "4294967295", "4294967296", "9999999999", "00000000001", "1" * 20, "eth0",
         "a.example", "x", "-1", "+1", " 1", "1 ", "0x1", "1%1", "%1", "\uff11", "\u0661", "1\uff10")
BASES = ("fe80::1", "::1", "fd00::1", "2606:4700::1111", "::ffff:192.168.1.1", "::ffff:8.8.8.8", "192.168.1.1", "8.8.8.8", "127.0.0.1")
ZONED = tuple(f"{b}%{z}" for b in BASES for z in ZONES)
ZONE_OK = tuple(f"fe80::1%{z}" for z in ("1", "5", "25", "0000000001", "4294967295"))
LINKS = tuple(f"http://[{h}]/x" for h in ("2606:4700::1111%259999999999", "2606:4700::1111%9999999999", "2606:4700::1111%2599",
                                          "2606:4700::1111%25", "::1%259999999999", "fe80::1%259999999999", "fe80::1%25a.example",
                                          "::ffff:8.8.8.8%251")) + ("http://%3Cbroadcast%3E/x",)


def case_literals() -> None:
    """What is judged an address reaches Windows only as Fixer writes it, or with the flag that looks nothing up."""
    script = Path(tempfile.mkdtemp(dir=ROOT)) / "literals.py"
    script.write_text(LITERALS, encoding="utf-8")
    plain = ("127.1", "0x7f000001", "012.0.0.1", "3232235777", "::ffff:192.168.1.1", "FE80::1", "fd00:0::1", "8.8.8.8", "134744072",
             "<broadcast>")                               # a socket's word for an address: a lookup would ask for it as a name
    me = socket.gethostname().lower()

    def number(text) -> str:
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            return ""

    def home(text) -> bool:
        ip = ipaddress.ip_address(text)
        return any((getattr(ip, "ipv4_mapped", None) or ip) in n for n in OWN_NETS)

    for shape in ("server", "wall"):
        root = Path(tempfile.mkdtemp(dir=ROOT))
        r = subprocess.run([sys.executable, str(script), shape, str(root), str(CODE)], input=json.dumps({"names": [*ZONED, *plain], "links": LINKS}),
                           capture_output=True, text=True, timeout=150, cwd=str(root),
                           env={**os.environ, "FIXER_HOME": str(root), "FIXER_NO_PUBLIC": "0"})
        try:
            said = json.loads(r.stdout.splitlines()[-1])
        except (ValueError, IndexError):
            check(False, f"{shape}: the literals did not end: {r.returncode} {r.stderr[-900:]}")
            continue
        bad = []
        for way, host, flags, rest in said["seen"]:
            own = host is not None and host.lower() in ("localhost", me)
            written = host is not None and "%" not in host and number(host) == host
            if way == "getaddrinfo":
                ok = bool(flags & socket.AI_NUMERICHOST) or host is None or host == "" or own
            elif way in ("gethostbyname", "gethostbyname_ex"):
                ok = own or written and "." in host and ":" not in host
            elif way == "gethostbyaddr":
                ok = written and home(host)
            elif way == "getnameinfo":
                ok = written and home(host) and bool(flags & socket.NI_NUMERICHOST)
            elif way == "tunnel":
                ok = number(host.partition("%")[0]) == "" and host != "localhost" and host != me
            elif way == "bind":
                ok = own or host in ("", "<broadcast>") or written
            else:
                ok = host in ("", "<broadcast>") or written and home(host)
            if not ok:
                bad.append((way, ascii(host), flags))
        check(not bad, f"{shape}: {len(bad)} reached the bottom as the caller wrote them: {sorted(set(bad))[:10]}")
        for name, (direct, literal) in said["judged"].items():
            if "%" in name and (direct, literal) != (name in ZONE_OK, name in ZONE_OK):
                check(False, f"{shape}: a zone judged wrong: {name!a} direct={direct} literal={literal}")
                break
        else:
            check(True, "zones")
        wrong = sorted({(e, ascii(n)) for e, n, passed in said["hook"] if "%" in n and passed != (n in ZONE_OK)})
        check(not wrong, f"{shape}: the wall alone, {len(wrong)} wrong: {wrong[:6]}")
        to = [(x[0], x[1], x[3]) for x in said["scoped"]]
        check(to and all(h == "fe80::1" and rest[2] in (5, 7) for _, h, rest in to)
              and {w for w, _, _ in to} == {"connect", "sendto", "proactor-connect"}, f"{shape}: a zone goes as the number beside the address: {to[:6]}")


def case_service_programs() -> None:
    """A service of Fixer's own starts no other program while on: none of the ways Python has for it."""
    fake_tunnel()
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    (folder / "s.py").write_text(r"""
import os, pathlib, subprocess, sys, _winapi
said = []
def tried(what, call):
    try:
        call()
        said.append(what + " ran")
    except FileNotFoundError:
        said.append(what + " ran")
    except OSError as e:
        said.append(what + (" refused" if "VPN" in str(e) else " " + type(e).__name__))
tried("subprocess", lambda: subprocess.run([sys.executable, "-c", "pass"], check=True))
tried("system", lambda: os.system("exit 0"))
tried("spawn", lambda: os.spawnv(os.P_WAIT, sys.executable, ["python", "-c", "pass"]))
tried("startfile", lambda: os.startfile("no-such-file-of-the-test.xyz"))
tried("winapi", lambda: _winapi.CreateProcess(sys.executable, "python -c pass", None, None, False, 0x08000000, None, None, None))
pathlib.Path(__file__).with_name("said").write_text("\n".join(said))
""", encoding="utf-8")
    for on, word in ((False, "ran"), (True, "refused")):
        turn(on)
        (folder / "said").unlink(missing_ok=True)
        r = subprocess.run([sys.executable, "-c", fs.SERVICE_START, str(folder / "s.py"), str(ROOT)], input="0 none\n", capture_output=True,
                           text=True, timeout=90, env={**os.environ, "FIXER_HOME": str(ROOT), "PYTHONPATH": str(CODE)}, cwd=str(folder))
        got = (folder / "said").read_text().splitlines() if (folder / "said").exists() else [r.stderr[-400:]]
        check(got == [f"{w} {word}" for w in ("subprocess", "system", "spawn", "startfile", "winapi")],
              f"a service, the VPN {'on' if on else 'off'}: {got}")
    seen: list = []

    class Gone:
        def __init__(self, args, **kw):
            seen.append(kw.get("env") or {})
            self.stdin = __import__("io").BytesIO()

        def poll(self):
            return 1

        def kill(self):
            pass

    real, managed = subprocess.Popen, fu.managed
    subprocess.Popen, fu.managed = Gone, lambda *a: ["x_service.py"]
    try:
        for on in (True, False):
            turn(on)
            fs.SERVICES._start({"name": "x", "script": "x_service.py", "port": 3456})
    finally:
        subprocess.Popen, fu.managed = real, managed
        fs.SERVICES.procs.pop("x", None)
        fs.SERVICES.said.pop("x", None)
    check(len(seen) == 2 and all(seen[0].get(k) == fu.DEAD_PROXY for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"))
          and seen[0].get("NO_PROXY") == "127.0.0.1,localhost", "on: a service gets the proxy that leads nowhere")
    check(len(seen) == 2 and seen[1].get("HTTPS_PROXY") == os.environ.get("HTTPS_PROXY"), "and as before when off")


def case_any_writer() -> None:
    """The switch turned on by another writer of local.json: what is open is cut and what runs is stopped within 2 s."""
    fake_tunnel()
    fd.LOCAL_FILE.unlink(missing_ok=True)
    turn(False)
    did: list = []
    cut, stop = ft.cut_direct, fd._vpn_stop_programs
    ft.cut_direct = lambda **kw: did.append("cut") or 0
    fd._vpn_stop_programs = lambda: did.append("stop") or 0
    try:
        done = fd._vpn_watch_start()
        time.sleep(0.6)
        check(not did, f"nothing to do while it stays off: {did}")
        began = time.monotonic()
        fd._change_local(lambda d: d.update(vpn=1))
        while did != ["cut", "stop"] and time.monotonic() - began < 2:
            time.sleep(0.05)
        check(did == ["cut", "stop"], f"another writer turns it on: {did}")
        time.sleep(1.2)
        check(did == ["cut", "stop"], f"and it is done once: {did}")
    finally:
        fd._change_local(lambda d: d.update(vpn=0))
        time.sleep(1.2)
        done.set()
        fd._VPN_WATCH.clear()
        time.sleep(0.6)
        ft.cut_direct, fd._vpn_stop_programs = cut, stop


def case_read_error() -> None:
    """A switch that can't be read for a moment counts as on, but cuts and ends nothing."""
    fake_tunnel()
    fd.LOCAL_FILE.unlink(missing_ok=True)
    turn(False)
    real, connect = sec.load_settings, ft._REAL["connect"]

    def broken(path):
        raise PermissionError(13, "in use")

    def slow(sock, address):
        sec.load_settings = broken                       # the read fails just after Windows has connected

    try:
        ft._REAL["connect"] = slow
        with socket.socket() as s:
            said = outcome(lambda: s.connect((fk.SITE, 80)))
            check(not said and s.fileno() >= 0, f"a connection made while off is not dropped by one bad read: {said!r}")
        check(sec.vpn_on(ROOT), "it still counts as on")
        check(sec.vpn_settled(ROOT) is None, "and is not acted on")
        check(not fd.SENTRY.on(), "no program is ended for it")
        for was in (False, True):
            fd._VPN_ACTED[0] = was
            fd._vpn_follow()
            check(fd._VPN_ACTED[0] is was, "the server does nothing about it")
        wait, sec.UNREAD_S = sec.UNREAD_S, 0.2
        try:
            time.sleep(0.3)
            check(sec.vpn_settled(ROOT) is True, "one that stays unreadable is on for this too")
        finally:
            sec.UNREAD_S = wait
    finally:
        sec.load_settings, ft._REAL["connect"] = real, connect
        fd._VPN_ACTED[0] = False
    check(sec.vpn_settled(ROOT) is False, "read again, it is off")


def case_uv_running() -> None:
    """A uv that was started while off is ended when the switch goes on, and run again shut in."""
    fake_tunnel()
    turn(False)
    told = ROOT / "uv_told.txt"
    told.unlink(missing_ok=True)
    code = ("import os, sys, time; p = os.environ.get('HTTPS_PROXY') or 'none'; open(sys.argv[1], 'a').write(p + '\\n'); "
            "time.sleep(0 if p.startswith('http://fixer:') else 30)")
    was, os.environ["FIXER_UV"] = os.environ.get("FIXER_UV"), sys.executable
    got: list = []
    try:
        t = threading.Thread(target=lambda: got.append(fu._uv(["-c", code, str(told)], 60)), daemon=True)
        t.start()
        end = time.monotonic() + 20
        while not told.exists() and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(0.2)
        began = time.monotonic()
        turn(True)
        t.join(25)
        said = told.read_text().splitlines()
        check(not t.is_alive() and time.monotonic() - began < 15 and got and got[0][0] == 0, f"the running uv was ended and run again: {got}")
        check(len(said) == 2 and said[1] == fd._gate().url(), f"through the server's door the second time: {len(said)} runs")
    finally:
        if was is None:
            os.environ.pop("FIXER_UV", None)
        else:
            os.environ["FIXER_UV"] = was
        turn(False)


def case_chat_engine() -> None:
    """At switch-on a chat engine that could reach out is stopped: one started while off, and one in Linux."""
    fake_tunnel()
    turn(False)
    reap, wipe, mem = fd._reap_stray_basalt, fd._wipe_basalt_private, fd.MEMORY.proc
    fd._reap_stray_basalt = fd._wipe_basalt_private = lambda: None
    ended: list = []

    def engine(shut: bool, linux: bool = False):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        fd.LLAMA.proc, fd.LLAMA.shut_in, fd.LLAMA.linux = p, shut, linux
        return p

    try:
        for shut, linux, stays in ((False, False, False), (True, True, False), (True, False, True)):
            p = engine(shut, linux)
            fd.MEMORY.proc = type("Held", (), {"end": lambda self: ended.append("memory"), "poll": lambda self: None})()
            fd._VPN_ACTED[0] = False
            turn(True)
            fd._vpn_follow()
            check((p.poll() is None) is stays, f"chat engine, shut in {shut}, in Linux {linux}: {'kept' if p.poll() is None else 'stopped'}")
            check(fd.MEMORY.proc is None and ended, "the model held in Linux is let go")
            p.kill()
            p.wait(10)
            turn(False)
            fd._vpn_follow()
    finally:
        fd.LLAMA.proc, fd.LLAMA.linux, fd.LLAMA.shut_in = None, False, False
        fd._reap_stray_basalt, fd._wipe_basalt_private, fd.MEMORY.proc = reap, wipe, mem
        turn(False)


def case_model_lists() -> None:
    """The list of a model's files is asked for by the same client that downloads it."""
    import huggingface_hub
    fake_tunnel()
    turn(True)
    fd._hf_through_python()
    turn(False)
    fd._hf_through_python()
    turn(True)
    seen: list = []

    class Api:
        def __init__(self, **kw):
            pass

        def model_info(self, repo, **kw):
            seen.append(bool(fd._HF_WAS))
            raise LookupError("far enough")

    real, download = huggingface_hub.HfApi, huggingface_hub.snapshot_download
    huggingface_hub.HfApi = Api
    huggingface_hub.snapshot_download = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError())
    try:
        outcome(lambda: fd.ensure_model("a/b", ["*"], lambda s: None))
        outcome(lambda: fd.gguf_choice("a/b"))
    finally:
        huggingface_hub.HfApi, huggingface_hub.snapshot_download = real, download
        turn(False)
        fd._hf_through_python()
    check(seen == [True, True], f"model_info goes through the carried client: {seen}")
    check((CODE / "fixer_desktop.py").read_text(encoding="utf-8").count("HfApi(") == 1, "and there is one place that makes it")


def case_search_key_file() -> None:
    """set_vpn_search.py leaves the door's key readable by its owner only."""
    if not (CODE / "searxng" / "set_vpn_search.py").is_file():
        return                                           # (the install has no such folder)
    sys.path.insert(0, str(CODE / "searxng"))
    import set_vpn_search as sv
    ran: list = []

    def fake(args, input=None, **kw):
        ran.append((args[-1], input))
        return subprocess.CompletedProcess(args, 0, "outgoing:\n  request_timeout: 3\n" if args[-1].startswith("cat /") else "", "")

    real, root, sv.ROOT = sv.subprocess.run, sv.ROOT, ROOT
    os.environ.update(FIXER_NAS_SSH="someone@127.0.0.1", FIXER_SEARXNG_DIR="/nas/searxng")
    sv.subprocess.run = fake
    try:
        with contextlib.redirect_stdout(__import__("io").StringIO()):
            sv.main()
    finally:
        sv.subprocess.run, sv.ROOT = real, root
        os.environ.pop("FIXER_NAS_SSH", None)
        os.environ.pop("FIXER_SEARXNG_DIR", None)
    key = ft.door_key(ROOT)
    wrote = [c for c, data in ran if data and key in data]
    check(len(wrote) == 1 and "umask 077" in wrote[0] and "chmod 600" in wrote[0], f"the file with the key is made 600: {wrote}")
    check(not any(key in c for c, _ in ran), "and the key is in no command line")


def case_old_versions() -> None:
    """While on, no way back leads to a version without the VPN."""
    import fixer_anchor as fa
    fake_tunnel()
    files = {"new": {"fixer_tunnel.py": "x", "fixer_desktop.py": "x"}, "old": {"fixer_desktop.py": "x"}}
    back = type("Back", (), {"listed": lambda self: ["old", "new"], "read": lambda self, a: {"files": files[a]},
                             "as_generation": lambda self, a: a})()
    real = fu.manifest, fu.gen_ok, fu.owner_gen, fu._way_back, fa.whole, fa.read, fu.Lock, fu._stop_all
    fu.manifest, fu.gen_ok, fu.owner_gen, fu._way_back = (lambda g: {"files": files[g]} if g in files else None,
                                                          lambda g: g in files, lambda: "old", lambda: back)
    stopped: list = []
    try:
        for on, chain, ways in ((True, ["new"], ["new"]), (False, ["new", "old"], ["old", "new"])):
            turn(on)
            check(fu._chain("new") == chain, f"an update that was cut short, VPN {'on' if on else 'off'}: {fu._chain('new')}")
            check(list(fu._last_ways([])) == ways, f"the kept copies, VPN {'on' if on else 'off'}: {list(fu._last_ways([]))}")
        turn(True)
        fa.whole, fa.read = lambda ident: True, lambda ident: {"files": files["old"], "kernel": "k", "sums": {}}
        fu.Lock = lambda *a: stopped.append("locked") or type("L", (), {"take": lambda self, **k: False, "release": lambda self: None})()
        fu._stop_all = lambda: stopped.append("stopped") or False
        said: list = []
        check(fa.put_back("old", say=said.append) is False and not stopped and "no VPN" in " ".join(said), f"Put Fixer Back: {said} {stopped}")
    finally:
        fu.manifest, fu.gen_ok, fu.owner_gen, fu._way_back, fa.whole, fa.read, fu.Lock, fu._stop_all = real
        turn(False)


# ---------------------------------------------------------------- the third round (12-27): one allow-list, and nothing else

# This network's ranges, written here by the test itself
OWN_NETS = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10." "0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                   "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))


def fw(text: str) -> str:
    return text.translate({48 + i: 0xFF10 + i for i in range(10)})


ALLOWED = ("", "<broadcast>", "localhost", "LOCALHOST", socket.gethostname(), "127.0.0.1", "127.1", "0x7f000001",
           "172.16.0.1", "172.31.255.255", "192.168.1.1", "3232235777", "169.254.1.1", "::1", "fe80::1", "fe80::1%12", "fd00::1",
           "::ffff:192.168.1.1", "::ffff:127.0.0.1", b"192.168.1.1", bytearray(b"localhost"))
NOT_ALLOWED = ("nas", "NAS", "my-nas-2", b"nas", "wpad", "fe80::1%0", "fe80::1%4294967296", "::1%1", "fd00::1%1", "localhost.", "NAS.", "nas.", "my_nas", "1nas", "123abc", "-nas", "n" * 64, "nas ", " nas", "nas:80", "user@nas", "nas/x",
               "na%73", "m\u00fcnchen", "n\u00adas", "secret.lan", "a.example", "8.8.8.8", "134744072", "0x08080808", "010.010.010.010",
               "8.8.2056", "100.64.1.1", "172.32.0.1", "192.0.2.1", "198.18.0.1", "240.0.0.1", "224.0.0.1", "0.0.0.0", "::",
               "2606:4700::1111", "::ffff:8.8.8.8", "::ffff:808:808", "::8.8.8.8", "::192.168.1.1", "64:ff9b::808:808",
               "64:ff9b::c0a8:101", "64:ff9b:1::c0a8:101", "2002:808:808::1", "2002:c0a8:101::1",
               "2001:0:4136:e378:8000:63bf:f7f7:f7f7", "fe80::1%a", "192.168.1.1%1", fw("134744072"), fw("0") + "\uff58" + fw("08080808"),
               "\u2460\u2462\u2463\u2466\u2463\u2463\u24ea\u2466\u2461", "\u00b9\u00b3\u2074\u2077\u2074\u2074\u2070\u2077\u00b2",
               fw("127") + ".0.0.1", fw("192.168.1.1"), "\uff4eas", b"\xff", b"nas\x81", "nas\x00", None, 5)


def own_rule(host) -> bool:
    """The allow-list as the test itself reads it."""
    if isinstance(host, (bytes, bytearray)):
        if not all(b < 128 for b in host):
            return False
        host = bytes(host).decode("ascii")
    if not isinstance(host, str) or not host.isascii():
        return False
    if host in ("", "<broadcast>"):
        return True
    ip = fk.number(host)
    if ip is not None:
        return any(ip in n for n in OWN_NETS)
    return host.lower() in ("localhost", socket.gethostname().lower())


def case_allow_list() -> None:
    """One function says what stays direct: an address of this network, localhost or this PC's name, and nothing else."""
    say = getattr(sec, "stays_direct", None)
    check(say is not None, "there is one function for what stays direct")
    if say is None:
        return
    for host in ALLOWED:
        check(say(host) is True, f"stays direct: {host!a}")
    for host in NOT_ALLOWED:
        check(say(host) is False, f"is public: {host!a}")
    wrong = []
    for cp in range(0x110000):                           # every character: alone, in the first label, and as a separator
        c = chr(cp)
        for name in (c, c + "secretzz", "secretzz" + c + "attackerzz"):
            if say(name) is not own_rule(name):
                wrong.append(name)
    check(not wrong, f"every character: {len(wrong)} judged otherwise: {[ascii(x) for x in wrong[:8]]}")


# A process of its own with a recorder that shares no code with the server: it stands where Windows' lookups, connects, sends
# and binds are, notes what each is given and lets nothing through. "server": the hook and the walls; "wall": the walls only
# (voices, the picture engine).
BOTTOM = r'''
import asyncio, ipaddress, json, os, re, socket, sys
shape, root, code = sys.argv[1:4]
SEEN = []
OWN = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10." "0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                              "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))
ME = socket.gethostname().lower()

def number(text):
    head, percent, zone = text.partition("%")
    try:
        ip = ipaddress.ip_address(head)
    except ValueError:
        if not head[:1].isdigit() or set(head.lower()) - set("0123456789abcdefx."):
            return None
        try:
            ip = ipaddress.ip_address(socket.inet_aton(head))
        except (OSError, ValueError):
            return None
    if percent:                                       # Fixer writes an address for the bottom: no zone stands in it
        return None
    return getattr(ip, "ipv4_mapped", None) or ip

def allowed(way, host):
    if isinstance(host, (bytes, bytearray)):
        if not all(b < 128 for b in host):
            return False
        host = bytes(host).decode("ascii")
    if not isinstance(host, str) or not host.isascii():
        return False
    if host in ("", "<broadcast>"):
        return True
    ip = number(host)
    if ip is not None:
        # a lookup of an address asks nobody, and a bind sends nothing
        return way in ("getaddrinfo", "gethostbyname", "bind") or any(ip in n for n in OWN)
    return host.lower() in ("localhost", ME)

def lookup(way, pick=lambda a: a):
    def rec(a, *rest, **more):
        SEEN.append((way, pick(a)))
        raise socket.gaierror(socket.EAI_NONAME, "recorded")
    return rec

socket.getaddrinfo, socket.gethostbyname = lookup("getaddrinfo"), lookup("gethostbyname")
socket.gethostbyname_ex, socket.gethostbyaddr = lookup("gethostbyname_ex"), lookup("gethostbyaddr")
socket.getnameinfo = lookup("getnameinfo", lambda a: a[0])

def connect(s, address):
    SEEN.append(("connect", address[0])); raise ConnectionRefusedError("recorded")
def connect_ex(s, address):
    SEEN.append(("connect_ex", address[0])); return 10061
def sendto(s, *a):
    SEEN.append(("sendto", a[-1][0])); raise OSError("recorded")
def bind(s, address):
    SEEN.append(("bind", address[0])); raise OSError("recorded")

def overlapped(way, at):
    def rec(self, conn, *a, **k):
        address = a[at] if len(a) > at else k.get("addr")
        SEEN.append((way, address[0])); raise ConnectionRefusedError("recorded")
    return rec

LOOP = None
if sys.platform == "win32":
    LOOP = asyncio.new_event_loop()                   # before the recorder's connect: its own wake-up pair is loopback
    asyncio.windows_events.IocpProactor.connect = overlapped("proactor-connect", 0)
    asyncio.windows_events.IocpProactor.sendto = overlapped("proactor-sendto", 2)

tcp, tcp6 = socket.socket(), socket.socket(socket.AF_INET6)
udp, udp6 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto, socket.socket.bind = connect, connect_ex, sendto, bind

sys.path.insert(0, code)
import fixer_secure as sec
if shape == "server":
    import fixer_tunnel as ft
    ft.install(root)
    class Carrier:                                    # no tunnel program: a name it is asked for has no address
        def need(self):
            raise ft.down()
        def look_up(self, name):
            raise socket.gaierror(socket.EAI_NONAME, "not through here")
    ft.carry_with(Carrier())
sec.net_wall(root)

def quiet(call):
    try:
        return call()
    except BaseException:
        return None

def ways(name):
    six = isinstance(name, str) and ":" in name
    t, u = (tcp6, udp6) if six else (tcp, udp)
    for call in (lambda: socket.getaddrinfo(name, 80), lambda: socket.gethostbyname(name), lambda: socket.gethostbyname_ex(name),
                 lambda: socket.gethostbyaddr(name), lambda: socket.getnameinfo((name, 80), 0), lambda: socket.getfqdn(name),
                 lambda: t.connect((name, 80)), lambda: t.connect_ex((name, 80)), lambda: u.sendto(b"x", (name, 53)),
                 lambda: u.sendto(b"x", 0, (name, 53)), lambda: u.connect((name, 53)), lambda: t.bind((name, 0)),
                 lambda: socket.create_connection((name, 80), 1)):
        quiet(call)

async def by_loop(name):
    loop = asyncio.get_running_loop()
    for make in (lambda: loop.getaddrinfo(name, 80), lambda: loop.getnameinfo((name, 80)),
                 lambda: loop.create_connection(asyncio.Protocol, name, 80),
                 lambda: loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=(name, 53)),
                 lambda: loop.create_server(asyncio.Protocol, name, 0)):
        try:
            await asyncio.wait_for(make(), 5)
        except BaseException:
            pass
    for make in (lambda s: loop.sock_connect(s, (name, 80)), lambda s: loop.sock_sendto(s, b"x", (name, 53))):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        try:
            await asyncio.wait_for(make(s), 5)
        except BaseException:
            pass
        s.close()
    if LOOP is not None:
        for call in (lambda: loop._proactor.connect(tcp, (name, 80)), lambda: loop._proactor.sendto(udp, b"x", 0, (name, 53))):
            quiet(call)

names = json.loads(sys.stdin.read())
names = [bytes(n[1]) if isinstance(n, list) else n for n in names]
loop = LOOP or asyncio.new_event_loop()

def run():
    for name in names:
        ways(name)
        loop.run_until_complete(by_loop(name))
    for cp in range(128):                             # every plain character, by every way
        c = chr(cp)
        for name in (c, c + "secretzz", "secretzz" + c + "attackerzz"):
            ways(name)
    sec.vpn_switch = lambda where: True               # millions of names: the switch is read above, not again for each
    for cp in range(128, 0x110000):                   # and every other one: a lookup and a send
        c = chr(cp)
        for name in (c + "secretzz", "secretzz" + c + "attackerzz"):
            try:
                socket.getaddrinfo(name, 80)
            except BaseException:
                pass
            try:
                udp.sendto(b"x", (name, 53))
            except BaseException:
                pass

out = {}
mark = os.path.join(root, "vpn", "on")
os.makedirs(os.path.dirname(mark), exist_ok=True)
open(mark, "w").write("on\n")
real_switch = sec.vpn_switch
run()
sec.vpn_switch = real_switch
bad = sorted({(way, ascii(host)[:70]) for way, host in SEEN if not allowed(way, host)})
out = {"bad": bad[:40], "n": len(bad), "reached": sorted({way for way, _ in SEEN}), "seen": len(SEEN)}
os.remove(mark)                                       # the control: off, the same recorder does see what is public
SEEN.clear()
for name in ("a.example", "8.8.8.8"):
    ways(name)
out["off"] = sorted({way for way, host in SEEN if not allowed(way, host)})
print(json.dumps(out))
'''


def attack_names() -> list:
    """What the second attack tried (bytes as ["b", [..]])."""
    names = [
        "a.example", "a\u3002example", "a\uff0eexample", "a\uff61example", "a\u2024example", "a\u2025example", "a\u2026example",
        "a\ufe52example", "a\ufe12example", "a\ufe30example", "a\u2488example", "a\u0701example", "a\ua4f8example", "a\u00b7example",
        "a\u2027example", "a\u30fbexample", "a\uff65example", "a\u06d4example", "a\u1362example", "a\u2e2eexample",
        "a\u200b.example", "a\u200bexample", "a\u00adexample", "a\u200cexample", "a\u200dexample", "a\ufeffexample", "a\u2060example",
        "a\u034fexample", "a\ufe0fexample", "a\u3164example", "a\U000e0001example",
        "\u0430\u0440\u0440\u04cf\u0435.com", "apple\u3002\u0441om", "xn--bcher-kva", "xn--a-ecp.example", "b\u00fccher",
        "a%2eexample%2ecom", "a%E3%80%82example", "a%00.example", "single%2e", "secretlabel.", "secretlabel..", "localhost.", "a.example.",
        "8.8.8.8.", "134744072.", "a" * 300, ("a." * 140) + "com", "a" * 64 + ".com",
        "[8.8.8.8]", "[2606:4700::1111]", "2606:4700::1111", "134744072", "0x08080808", "010.010.010.010", "8.8.2056",
        "::ffff:8.8.8.8", "::ffff:808:808", "::ffff:8.8.8.8%1", "8.8.8.8%x.example", "a.example:80", "user@a.example", "a.example/x",
        "a.example#", " a.example", "a.example ", "a_b.example", "-.example", "\udce9.example", "..", ".", "a..example",
        fw("134744072"), fw("0") + "\uff58" + fw("08080808"), "\u2467.8.8.8", "\u2460\u2462\u2463\u2466\u2463\u2463\u24ea\u2466\u2461",
        "\u00b9\u00b3\u2074\u2077\u2074\u2074\u2070\u2077\u00b2", fw("8.8.8.8"), fw("8") + "\u3002" + "8.8.8",
        "\U0001d7cf\U0001d7d1\U0001d7d2\U0001d7d5\U0001d7d2\U0001d7d2\U0001d7ce\U0001d7d5\U0001d7d0", "0x08080808.", "4294967295", "0X8080808",
        "2002:808:808::1", "2001:0:4136:e378:8000:63bf:f7f7:f7f7", "64:ff9b::808:808", "100.64.1.1", "::8.8.8.8", "64:ff9b::c0a8:101",
        "nas.", "my_nas", "m\u00fcnchen", "1nas",
        "nas", "127.0.0.1", "192.168.1.1", "::1", "fd00::1",      # (allowed ones: the recorder is to see them)
    ]
    for raw in (b"a.example", b"a\xe3\x80\x82example", b"a\x81example", b"134744072", fw("134744072").encode(), b"secretlabel."):
        names.append(["b", list(raw)])
    return names


def case_bottom_sweep() -> None:
    """With the VPN on only the allow-list reaches Windows, by every way of the socket module and of asyncio, for every character."""
    script = Path(tempfile.mkdtemp(dir=ROOT)) / "bottom.py"
    script.write_text(BOTTOM, encoding="utf-8")
    began, got = time.monotonic(), {}

    def one(shape: str) -> None:                         # the two shapes run side by side
        root = Path(tempfile.mkdtemp(dir=ROOT))
        got[shape] = subprocess.run([sys.executable, str(script), shape, str(root), str(CODE)], input=json.dumps(attack_names()),
                                    capture_output=True, text=True, timeout=150, cwd=str(root),
                                    env={**os.environ, "FIXER_HOME": str(root), "FIXER_NO_PUBLIC": "0"})
    threads = [threading.Thread(target=one, args=(shape,)) for shape in ("server", "wall")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for shape in ("server", "wall"):
        r = got.get(shape)
        try:
            said = json.loads(r.stdout.splitlines()[-1])
        except (AttributeError, ValueError, IndexError):
            check(False, f"{shape}: the sweep did not end: {r and (r.returncode, r.stderr[-900:])}")
            continue
        print(f"sweep, {shape}: {said['seen']} reached the bottom, {said['n']} of them not allowed, {time.monotonic() - began:.0f} s")
        check(not said["n"], f"{shape}: {said['n']} went past the allow-list: {said['bad'][:14]}")
        check({"getaddrinfo", "sendto", "connect", "bind"} <= set(said["reached"]), f"{shape}: (the recorder saw what is allowed: {said['reached']})")
        check({"connect", "sendto", "bind", "getaddrinfo", "gethostbyaddr", "getnameinfo"} <= set(said["off"]), f"{shape}: (off, it does see a public one: {said['off']})")


# localhost or this PC's name may be answered with a public address (a hosts file, this PC's own public address).
# A process of its own with a resolver that does so, and a recorder under it: nothing is connected to or sent there.
ANSWERS = r'''
import json, os, socket, sys
shape, root, code = sys.argv[1:4]
OUT = []
real = socket.getaddrinfo

ME = socket.gethostname()

def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    where = {"localhost": "93.184.216.34", ME: "192.168.1.77", "nas": "192.168.1.77"}.get(host)
    return real(where or host, port, family, type, proto, flags)

def note(how, host):
    if host not in ("192.168.1.77", ME):
        OUT.append((how, str(host)))

socket.getaddrinfo = getaddrinfo
socket.socket.connect = lambda s, a: note("connect", a[0])
socket.socket.connect_ex = lambda s, a: note("connect_ex", a[0]) or 0
socket.socket.sendto = lambda s, *a: note("sendto", a[-1][0]) or 0

sys.path.insert(0, code)
import fixer_secure as sec
if shape == "server":
    import fixer_tunnel as ft
    ft.install(root)
sec.net_wall(root)
os.makedirs(os.path.join(root, "vpn"), exist_ok=True)
open(os.path.join(root, "vpn", "on"), "w").write("on" + chr(10))
tcp, udp = socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
refused = []
for name in ("localhost", ME, "nas"):
    for call in (lambda: tcp.connect((name, 80)), lambda: tcp.connect_ex((name, 80)), lambda: udp.sendto(b"x", (name, 53))):
        try:
            if call():                                    # (connect_ex says it with a number)
                refused.append(name)
        except OSError:
            refused.append(name)
print(json.dumps({"out": OUT, "refused": refused}))
'''


def case_name_answers() -> None:
    script = Path(tempfile.mkdtemp(dir=ROOT)) / "answers.py"
    script.write_text(ANSWERS, encoding="utf-8")
    for shape in ("server", "wall"):
        root = Path(tempfile.mkdtemp(dir=ROOT))
        r = subprocess.run([sys.executable, str(script), shape, str(root), str(CODE)], capture_output=True, text=True, timeout=60,
                           cwd=str(root), env={**os.environ, "FIXER_HOME": str(root), "FIXER_NO_PUBLIC": "0"})
        try:
            said = json.loads(r.stdout.splitlines()[-1])
        except (ValueError, IndexError):
            check(False, f"{shape}: a name's answer: {r.returncode} {r.stderr[-900:]}")
            continue
        check(not said["out"], f"{shape}: a name answered with a public address is not followed: {said['out']}")
        check(said["refused"] == ["localhost"] * 3 + ["nas"] * 3, f"{shape}: that one is refused, and any other word: {said['refused']}")


# ---------------------------------------------------------------- a service of its own: no native code, and its whole tree ends

def case_service_native() -> None:
    """A service that uses ctypes or cffi does not run while the VPN is on: through them it could start a program unseen."""
    fake_tunnel()
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    said = folder / "said"
    mark = f"import pathlib, sys\nsaid = pathlib.Path({str(said)!r})\n"
    scripts = {
        "ctypes": mark + "import ctypes\nsaid.write_text('ran')\n",
        "from ctypes": mark + "from ctypes import wintypes\nsaid.write_text('ran')\n",
        "_ctypes": mark + "import _ctypes\nsaid.write_text('ran')\n",
        "cffi": mark + "import cffi\nsaid.write_text('ran')\n",
        "_cffi_backend": mark + "import _cffi_backend\nsaid.write_text('ran')\n",
        **{f"importlib {m}": mark + f"import importlib\nimportlib.import_module({m!r})\nsaid.write_text('ran')\n"
           for m in ("ctypes", "_ctypes", "_xxsubinterpreters")},
        **{m: mark + f"import {m}\nsaid.write_text('ran')\n" for m in ("_xxsubinterpreters", "_xxinterpchannels")},
        **{f"a loaded ctypes, {what}": mark + "c = sys.modules['fixer_secure'].ctypes\ntry:\n    " + call + "\n    said.write_text('ran')\n"
           "except OSError as e:\n    said.write_text('refused' if 'VPN' in str(e) else type(e).__name__)\n"
           for what, call in (("msvcrt.system", "c.CDLL('msvcrt').system(b'exit 0')"), ("_wsystem", "c.CDLL('ucrtbase')._wsystem('exit 0')"),
                              ("GetProcAddress", "c.WinDLL('kernel32').GetProcAddress"), ("ShellExecuteW", "c.WinDLL('shell32').ShellExecuteW"),
                              ("NtCreateUserProcess", "c.WinDLL('ntdll').NtCreateUserProcess"))},
    }
    refused = getattr(sec, "NATIVE_EXIT", -1)
    for on in (True, False):
        turn(on)
        for what, text in scripts.items():
            (folder / "s.py").write_text(text, encoding="utf-8")
            said.unlink(missing_ok=True)
            r = subprocess.run([sys.executable, "-c", fs.SERVICE_START, str(folder / "s.py"), str(ROOT)], input="0 none\n", capture_output=True,
                               text=True, timeout=90, env={**os.environ, "FIXER_HOME": str(ROOT), "PYTHONPATH": str(CODE)}, cwd=str(folder))
            got = said.read_text() if said.exists() else ""
            if not on:
                check(got == "ran" and not r.returncode, f"off, a service with {what} runs: {got} {r.returncode} {r.stderr[-300:]}")
            elif what.startswith("a loaded"):
                check(got == "refused", f"on, {what} is refused: {got} {r.returncode} {r.stderr[-300:]}")
            else:
                check(not got and r.returncode == refused, f"on, a service with {what} does not run, and it is told apart: {got} {r.returncode} {r.stderr[-200:]}")
    reach = mark + "said.write_text(' '.join(n for n in ('ctypes', '_ctypes') if n in sys.modules) or 'none')\n"
    later = ("_interpreters", "_interpchannels", "_interpqueues", "interpreters", "concurrent.interpreters", "_testcapi")  # (newer Pythons')
    for what, text in (("sys.modules", reach), *((m, mark + f"import importlib\ntry:\n    importlib.import_module({m!r})\n"
                                                        "except ImportError as e:\n    said.write_text(type(e).__name__)\n") for m in later)):
        turn(True)
        (folder / "s.py").write_text(text, encoding="utf-8")
        said.unlink(missing_ok=True)
        r = subprocess.run([sys.executable, "-c", fs.SERVICE_START, str(folder / "s.py"), str(ROOT)], input="0 none\n", capture_output=True,
                           text=True, timeout=90, env={**os.environ, "FIXER_HOME": str(ROOT), "PYTHONPATH": str(CODE)}, cwd=str(folder))
        got = said.read_text() if said.exists() else ""
        check(got == ("none" if what == "sys.modules" else "NativeRefused"), f"on, {what} is not reached: {got} {r.returncode} {r.stderr[-200:]}")
    turn(False)
    words = sec.no_programs.__doc__ or ""
    check("ctypes" in words and "cffi" in words and "Not covered" in words, "the words say what is and is not covered")


def _free_service_port() -> int:
    for port in range(3400, 4000):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
    raise OSError("no port")


def _gone(pid: int, wait: float = 8.0) -> bool:
    import psutil
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.2)
    with contextlib.suppress(psutil.Error):
        psutil.Process(pid).kill()                       # (a failed check leaves nothing behind)
    return False


SERVICE_TREE = """import os, pathlib, socket, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x08000000)
s = socket.socket()
s.bind(("127.0.0.1", int(os.environ["FIXER_SERVICE_PORT"])))
s.listen()
pathlib.Path(__file__).with_name("tree_pid").write_text(f"{child.pid} {os.getpid()}")
while True:
    s.accept()[0].close()
"""


def _in_job(pid: int, job) -> bool:
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = wintypes.HANDLE
    k.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    h, inside = k.OpenProcess(0x1000, False, pid), wintypes.BOOL()
    k.IsProcessInJob(h, job.h, ctypes.byref(inside))
    k.CloseHandle(wintypes.HANDLE(h))
    return bool(inside.value)


def case_service_tree() -> None:
    """At switch-on each service is ended with all it started, also what outlived the service itself."""
    import psutil

    fake_tunnel()
    (ROOT / "x_tree_service.py").write_text(SERVICE_TREE, encoding="utf-8")
    managed, was = fu.managed, os.environ.get("PYTHONPATH")
    fu.managed = lambda *a: ["x_tree_service.py"]
    os.environ["PYTHONPATH"] = str(CODE)
    Job = fu._fx().Job
    add = Job.add
    Job.add = lambda self, p: time.sleep(1.0) or add(self, p)
    try:
        for died in (False, True):
            turn(False)
            (ROOT / "tree_pid").unlink(missing_ok=True)
            fs.SERVICES._start({"name": "tree", "script": "x_tree_service.py", "port": _free_service_port()})
            check(fs.SERVICES.state().get("tree") == "running" and (ROOT / "tree_pid").exists(), f"the service runs: {fs.SERVICES.state()}")
            child, own = (int(x) for x in (ROOT / "tree_pid").read_text().split())
            job = fs.SERVICES.jobs.get("tree")
            check(job is not None and _in_job(own, job) and _in_job(child, job), "the service and what it started are in its job")
            if died:                                     # the service itself ends: what it started is nobody's
                psutil.Process(own).kill()
                psutil.Process(own).wait(10)
                time.sleep(0.5)
            turn(True)
            fd._vpn_stop_programs()
            check(_gone(child), f"what it started is ended too (the service had {'ended' if died else 'not ended'})")
            check(_gone(own), "and the service")
        (ROOT / "x_tree_service.py").write_text("import ctypes\n", encoding="utf-8")
        turn(True)
        fs.SERVICES._start({"name": "tree", "script": "x_tree_service.py", "port": _free_service_port()})
        said = fs.SERVICES.state().get("tree", "")
        check("ctypes" in said and "VPN" in said, f"it is said plainly why it did not start: {said}")
    finally:
        Job.add = add
        fs.SERVICES.stop()
        fu.managed = managed
        if was is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = was
        fs.SERVICES.procs.pop("tree", None)
        fs.SERVICES.said.pop("tree", None)
        turn(False)


# ---------------------------------------------------------------- the uv limit, and the switch beside a chat's frames

def case_uv_limit() -> None:
    turn(False)
    was, os.environ["FIXER_UV"] = os.environ.get("FIXER_UV"), sys.executable
    try:
        fu._uv(["-c", "import time; time.sleep(30)"], 1.5)
        check(False, "uv past its limit")
    except subprocess.TimeoutExpired as e:
        check(e.timeout == 1.5, f"off, a uv past its limit says that limit: {e.timeout}")
    finally:
        if was is None:
            os.environ.pop("FIXER_UV", None)
        else:
            os.environ["FIXER_UV"] = was


def case_chat_frames() -> None:
    """A chat answer's frames say the switch beside them once it changed during the answer: the phone hears it at once."""
    import struct

    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    fake_tunnel()
    key = os.urandom(32)

    def answer(p, emit, cancel):
        for word, to in (("a", None), ("b", True), ("c", False), ("d", None)):
            if to is not None:
                turn(to)
                time.sleep(0.05)
            emit({"t": "status", "v": word})
            time.sleep(0.3)

    async def ask(more: dict) -> list:
        app = web.Application()
        app.router.add_post("/v1/{op}", fd.handle)
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            stamp = str(int(time.time()))
            aad = f"{fd.PROTOCOL}|chat|p1|{stamp}"
            r = await client.post("/v1/chat", data=fd.seal(key, json.dumps({"slot": "chat:x", "messages": [], **more}).encode(), aad.encode()),
                                  headers={"X-Fixer-Phone": "p1", "X-Fixer-Time": stamp})
            raw, frames = await r.read(), []
            while raw:
                n = struct.unpack(">I", raw[:4])[0]
                frames.append(json.loads(fd.unseal(key, raw[4:4 + n], f"{aad}|{len(frames)}".encode())))
                raw = raw[4 + n:]
            return frames

    real, get, pending = fd.JOBS["chat"], fd.KEYSTORE.get, fd.KEYSTORE.pending
    fd.JOBS["chat"], fd.KEYSTORE.get, fd.KEYSTORE.pending = answer, lambda phone: key, lambda phone: False
    try:
        for more in ({}, {"background": True}):
            turn(False)
            frames = asyncio.run(ask(more))
            got = {f.get("v") or f.get("t"): f.get("vpn") for f in frames}
            check([got.get(x, "?") for x in ("a", "b", "c", "d", "done")] == [None, "on", "off", "off", "off"],
                  f"{'a kept' if more else 'an'} answer: the switch beside its frames: {got}")
        turn(False)
        fd.JOBS["chat"] = lambda p, emit, cancel: emit({"t": "status", "v": "a"})
        frames = asyncio.run(ask({}))
        check(all("vpn" not in f for f in frames), f"unchanged: nothing is added: {frames}")
    finally:
        fd.JOBS["chat"], fd.KEYSTORE.get, fd.KEYSTORE.pending = real, get, pending
        turn(False)


def main() -> int:
    for case in (case_off, case_states, case_no_carrier, case_refused_things, case_uv, case_children, case_service, case_browser_program,
                 case_search, case_lookups, case_media_files, case_voices_and_pictures, case_every_program_is_classed,
                 case_switched_on_while_connecting, case_the_switch, case_job, case_phone_config, case_names, case_link_hosts, case_literals,
                 case_service_programs,
                 case_any_writer, case_read_error, case_uv_running, case_chat_engine, case_model_lists, case_search_key_file,
                 case_old_versions, case_uv_limit, case_chat_frames, case_service_native, case_service_tree,
                 case_allow_list, case_bottom_sweep, case_name_answers, case_the_wall_alone):
        try:
            case()
        except Exception as e:                           # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(False, f"{case.__name__} broke: {type(e).__name__}: {e}")
        finally:
            with contextlib.suppress(Exception):
                turn(False)
                fd.TUNNEL.stop()
    print(f"{PASSED[0]} passed, {len(FAILED)} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
