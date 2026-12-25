"""Checks of fixer_probe.py (12-23) against the real server code, booted on a free port in a throwaway folder with a fake
chat model. No GPU, no engine, no network beyond this PC; the live install and port 8765 are never touched.

    python desktop/run_tests.py probe          (or this file alone, with the install's venv)

The probe runs as it does in an install: with -I, from a folder holding only it, pair.py and fixer_secure.py. The test
server listens on 127.0.0.1 only (nothing is opened to the network), so the home-network step is checked both ways:
with the real pair.lan_ip it must FAIL, and with a copy of pair.py whose lan_ip is 127.0.0.1 it must pass.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="fixer-probe-test-"))
HOME = TMP / "home"
HOME.mkdir()
os.environ["FIXER_HOME"] = str(HOME)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fixer_secure as sec  # noqa: E402
import pair  # noqa: E402

KEYS = HOME / "keys.json"
MODE = TMP / "mode.txt"
checks = failed = 0

DRIVER = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import fixer_desktop as fd

mode = lambda: Path(sys.argv[2]).read_text()
real_unseal = fd.unseal

def model(p, emit, cancel, port):
    if mode() == "boom":
        raise RuntimeError("fake model failure")
    if mode() == "hang":
        cancel.wait(30)
    words = "" if mode() == "silent" else "OK"
    emit({"t": "text", "v": words})
    return words, []

def unseal(key, blob, aad):
    if mode() == "refuse":
        raise ValueError("refused")
    return real_unseal(key, blob, aad)

fd.gguf_choice = lambda repo: ([], "fake", None)
fd.LLAMA.ensure = lambda repo, choice, status, epoch=None: 1
fd._chat_llama_once = model
fd.unseal = unseal
fd.main()
"""


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def free_port() -> int:
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port != 8765:
            return port


def frozen(name: str, loopback_lan: bool) -> Path:
    """A folder like the install's frozen one: the probe and the two files it imports, nothing else."""
    d = TMP / name
    d.mkdir()
    for f in ("fixer_probe.py", "pair.py", "fixer_secure.py"):
        shutil.copy(HERE / f, d / f)
    if loopback_lan:
        text = (d / "pair.py").read_text(encoding="utf-8")
        mark = 'if __name__ == "__main__":'
        (d / "pair.py").write_text(text.replace(mark, 'def lan_ip():\n    return "127.0.0.1"\n\n\n' + mark), encoding="utf-8")
    return d


def command(folder: Path, port: int, *more: str) -> list[str]:
    return [sys.executable, "-I", str(folder / "fixer_probe.py"), "--home", str(HOME), "--port", str(port), *more]


def only_the_owner(what: str) -> None:
    check(list(pair.load(strict=True)["phones"]) == ["owner"], f"{what}: only the owner's phone is left in keys.json")
    check(sec.is_sealed(KEYS), f"{what}: keys.json is still sealed")


def probe(folder: Path, port: int, *more: str):
    t = time.monotonic()
    r = subprocess.run(command(folder, port, *more), capture_output=True, text=True, timeout=60, cwd=str(HOME))
    took = time.monotonic() - t
    lines = r.stdout.strip().splitlines()
    try:
        got = json.loads(lines[-1])
    except (IndexError, ValueError):
        got = {}
    name = " ".join(more) or "plain"
    check(len(lines) == 1 and set(got) == {"ok", "why", "steps"}, f"{name}: one JSON line ({r.stdout!r} {r.stderr[-400:]!r})")
    check((r.returncode == 0) == (got.get("ok") is True), f"{name}: exit 0 only when ok ({r.returncode}, {got})")
    check(got.get("steps", {}).get("phone_removed") is True, f"{name}: says the test phone is gone ({got})")
    only_the_owner(name)
    return got, took


def main() -> None:
    sec.write_text(KEYS, json.dumps({"phones": {"owner": {"name": "owner", "key": "A" * 43}}}))
    loop, real = frozen("kernel_loopback", True), frozen("kernel", False)
    port = free_port()

    got, took = probe(real, port, "--no-lan", "--seconds", "20")
    check(got.get("ok") is False and got["steps"].get("status") is False and "no answer" in got["why"],
          f"server not running: not ok, with a why ({got})")
    check(took < 10, f"server not running: says so quickly ({took:.1f} s)")

    MODE.write_text("ok")
    driver = TMP / "driver.py"
    driver.write_text(textwrap.dedent(DRIVER), encoding="utf-8")
    env = {**os.environ, "FIXER_PORT": str(port), "FIXER_HOST": "127.0.0.1", "FIXER_COMFY": "0",
           "FIXER_COMFY_PORT": str(free_port()), "PYTHONDONTWRITEBYTECODE": "1"}
    log = open(TMP / "server.log", "wb")
    server = subprocess.Popen([sys.executable, "-u", str(driver), str(HERE), str(MODE)], env=env, cwd=str(TMP),
                              stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    try:
        end, up = time.monotonic() + 40, False
        while not up and time.monotonic() < end and server.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                up = True
            except OSError:
                time.sleep(0.2)
        check(up, "the server booted")
        if not up:
            return

        got, _ = probe(loop, port)
        check(got.get("ok") is True and all(got["steps"].get(s) is True for s in ("status", "lan", "chat", "agent")),
              f"healthy: status, home network and an agent chat all pass ({got})")

        lan = pair.lan_ip()
        if lan.startswith("127."):
            print("skipped: this PC has no network address, so the loopback-only case can't be told apart")
        else:
            got, _ = probe(real, port, "--no-chat")
            check(got.get("ok") is False and got["steps"].get("lan") is False and "home network" in got["why"],
                  f"a server on loopback only locks the phone out ({got})")

        MODE.write_text("boom")
        got, _ = probe(loop, port)
        check(got.get("ok") is False and got["steps"].get("chat") is False and "chat failed" in got["why"],
              f"the chat model raises: not ok, with the server's words ({got})")
        got, _ = probe(loop, port, "--no-chat")
        check(got.get("ok") is True and "chat" not in got["steps"], f"--no-chat passes without a model ({got})")

        MODE.write_text("silent")
        got, _ = probe(loop, port)
        check(got.get("ok") is False and "without any words" in got["why"], f"an empty answer is not an answer ({got})")

        MODE.write_text("refuse")
        got, _ = probe(loop, port)
        check(got.get("ok") is False and "401" in got["why"], f"sealed requests refused: not ok ({got})")

        MODE.write_text("hang")
        got, took = probe(loop, port, "--seconds", "6")
        check(got.get("ok") is False and "6 s" in got["why"] and took < 15, f"a chat that hangs ends at the limit ({took:.1f} s, {got})")

        interrupt(loop, port)
    finally:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True)
        else:
            server.kill()
        server.wait(timeout=10)
        log.close()
        if failed:
            print((TMP / "server.log").read_text(errors="replace")[-2000:])


def interrupt(folder: Path, port: int) -> None:
    """Ctrl+Break while a chat hangs: the test phone still goes."""
    if sys.platform != "win32":
        return
    p = subprocess.Popen(command(folder, port), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(HOME),
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        end = time.monotonic() + 10
        while len(pair.load()["phones"]) < 2 and time.monotonic() < end:
            time.sleep(0.05)
        check(len(pair.load()["phones"]) == 2, "while it runs, the test phone is in keys.json")
        entry = next((v for k, v in pair.load()["phones"].items() if k != "owner"), {})
        check(entry.get("expires", 0) > time.time(), "and it expires by itself if the probe is ever killed")
        time.sleep(1.5)                                  # into the hanging chat
        p.send_signal(signal.CTRL_BREAK_EVENT)
        out, _ = p.communicate(timeout=15)
        check("interrupted" in out and p.returncode == 1, f"interrupted: says so ({p.returncode}, {out!r})")
        only_the_owner("interrupted")
    finally:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            p.wait(timeout=10)


if __name__ == "__main__":
    started = time.monotonic()
    try:
        main()
    except Exception as e:                               # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"stopped: {e.__class__.__name__}")
    finally:
        import fixer_secure
        fixer_secure.show_names(HOME / "run")           # the server hides its job folder: shown, so it can go
        shutil.rmtree(TMP, ignore_errors=True)
    check(not TMP.exists(), "the throwaway folder is gone")
    print(f"{checks} checks, {failed} failed ({time.monotonic() - started:.0f} s)")
    sys.exit(1 if failed else 0)
