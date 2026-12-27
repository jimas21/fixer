"""With the VPN switched on nothing of Fixer's goes to the internet but through the tunnel, or it fails and says why.

Every way out, in every state of the tunnel, against the fakes of vpn_test_fakes.py. The recorder sits under everything and notes
each connect to a public address and each lookup of an internet name; it lets none out. No PIA, no wireproxy, no internet."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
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
    real = fu.subprocess.run
    fu.subprocess.run = lambda args, **kw: seen.append(kw.get("env") or {}) or subprocess.CompletedProcess(args, 0, "", "")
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
        fu.subprocess.run = real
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
         "tray.py:Tray.open_folder tray.py:Tray.open_skills tray.py:Tray.toggle_startup tray.py:start_in_job",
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


def main() -> int:
    for case in (case_off, case_states, case_no_carrier, case_refused_things, case_uv, case_children, case_service, case_browser_program,
                 case_search, case_lookups, case_media_files, case_voices_and_pictures, case_every_program_is_classed,
                 case_switched_on_while_connecting, case_the_switch, case_job, case_phone_config, case_the_wall_alone):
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
