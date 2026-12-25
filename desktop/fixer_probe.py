"""Proves that the phone can still reach Fixer Desktop: a real sealed request through /v1, the way the app sends it.

    python -I fixer_probe.py --home <install folder> --port <port> [--seconds N] [--no-lan] [--no-chat]

An update Fixer makes to itself is kept only if this passes. It runs from a frozen folder beside copies of pair.py and
fixer_secure.py, which the update cannot change, so it takes nothing from the server's code: it speaks the protocol
itself. Its last line is one JSON object {"ok", "why", "steps"}; it exits 0 only when ok.

It adds a throwaway phone to keys.json and always takes it out again. The entry also carries "expires", so one left
behind by a killed probe stops working and the server deletes it. Keys are never printed or returned.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import signal
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

PHONE_NAME = "fixer_probe"
PROMPT = "Reply with the single word OK. Do not use any tools."
GAVE_UP = "I went round in circles"                      # brain_agent.py says this when the model gave no words at all


class Failed(Exception):
    """A step failed; the words are for the owner."""


def request(host: str, port: int, phone: str, key: bytes, op: str, payload: dict, deadline: float):
    """One sealed request; yields the reply's frames up to "done" or "error". Raises Failed otherwise."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    stamp = int(time.time())
    aad = f"fixer1|{op}|{phone}|{stamp}"
    nonce = os.urandom(12)
    body = nonce + AESGCM(key).encrypt(nonce, json.dumps(payload).encode(), aad.encode())
    req = urllib.request.Request(f"http://{host}:{port}/v1/{op}", data=body, method="POST",
                                 headers={"X-Fixer-Phone": phone, "X-Fixer-Time": str(stamp),
                                          "Content-Type": "application/octet-stream", "User-Agent": "FixerProbe/1"})
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))       # never through a system proxy
    try:
        with direct.open(req, timeout=max(1.0, deadline - time.monotonic()) + 5) as reply:  # main() ends first
            seq = 0
            while True:
                head = reply.read(4)
                if len(head) < 4:
                    raise Failed("the connection closed before the answer was finished")
                size = struct.unpack(">I", head)[0]
                frame = reply.read(size)
                if len(frame) < size:
                    raise Failed("the connection closed in the middle of the answer")
                got = json.loads(AESGCM(key).decrypt(frame[:12], frame[12:], f"{aad}|{seq}".encode()))
                seq += 1
                yield got
                if got.get("t") in ("done", "error"):
                    return
    except Failed:
        raise
    except urllib.error.HTTPError as e:
        raise Failed("the computer refused the sealed request (401)" if e.code == 401
                     else f"the computer answered with HTTP {e.code}") from None
    except Exception as e:                               # noqa: BLE001 - only the kind: never anything sent or keyed
        kind = type(getattr(e, "reason", e)).__name__
        raise Failed(f"no answer from {host}:{port} ({kind})") from None


def check_status(host: str, port: int, phone: str, key: bytes, deadline: float) -> None:
    info = False
    for f in request(host, port, phone, key, "status", {}, min(deadline, time.monotonic() + 60)):
        if f.get("t") == "error":
            raise Failed(f"status failed: {str(f.get('v'))[:200]}")
        info = info or f.get("t") == "info"
    if not info:
        raise Failed("status came back empty")


def check_chat(host: str, port: int, phone: str, key: bytes, deadline: float, steps: dict) -> None:
    """The fields the phone sends (Desktop.swift), so the reply takes the agent path. Not "background": the frames
    come back on this connection."""
    payload = {"messages": [{"role": "user", "text": PROMPT}], "agent_text": PROMPT, "caps": ["queue", "agent", "files"],
               "instructions": "", "personality": "", "temperature": 0.2, "max_tokens": 200, "think": False,
               "scan": False, "extra_photos": 0, "attached": False, "safe": True, "slot": PHONE_NAME}
    answered = False
    for f in request(host, port, phone, key, "chat", payload, deadline):
        kind = f.get("t")
        if kind == "error":
            raise Failed(f"the chat failed: {str(f.get('v'))[:200]}")
        if kind == "agent":
            steps["agent"] = True
        if kind == "plan" or (kind == "text" and str(f.get("v") or "").strip()
                               and not str(f["v"]).startswith(GAVE_UP)):
            answered = True
        if time.monotonic() > deadline:
            raise Failed("the chat did not finish in time")
    if not answered:
        raise Failed("the chat finished without any words")


def run_steps(a, lan_ip, phone: str, key: bytes, deadline: float, steps: dict, result: dict) -> None:
    now = "status"
    try:
        check_status("127.0.0.1", a.port, phone, key, deadline)
        steps["status"] = True
        if not a.no_lan:
            now = "lan"
            try:
                address = lan_ip()
            except OSError:
                raise Failed("this computer has no network address") from None
            try:
                check_status(address, a.port, phone, key, deadline)
            except Failed as e:
                raise Failed(f"the phone can't reach it on the home network: {e}") from None
            steps["lan"] = True
        if not a.no_chat:
            now = "chat"
            check_chat("127.0.0.1", a.port, phone, key, deadline, steps)
            steps["chat"] = True
        result["ok"] = True
    except Failed as e:
        steps[now] = False
        result["why"] = str(e)
    except Exception as e:                               # noqa: BLE001
        steps[now] = False
        result["why"] = f"the {now} check broke ({type(e).__name__})"


def remove_phone(pair, phone: str) -> bool:
    """Takes the throwaway phone out and reads the file back to be sure."""
    for attempt in range(3):
        try:
            pair.update(lambda d: d["phones"].pop(phone, None) is not None)
            return phone not in pair.load(strict=True)["phones"]
        except Exception:                                # noqa: BLE001 - busy or held for a moment: try again
            time.sleep(0.5 * (attempt + 1))
    return False


def interrupted(*_):
    raise KeyboardInterrupt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--no-lan", action="store_true")
    ap.add_argument("--no-chat", action="store_true")
    a = ap.parse_args()
    try:
        limit = a.seconds if a.seconds is not None else float(os.environ.get("FIXER_PROBE_S") or 420)
    except ValueError:
        limit = 420.0
    deadline = time.monotonic() + limit

    steps: dict = {}
    result = {"ok": False, "why": "the check did not finish"}
    stops = [s for s in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", None)) if s is not None]
    pair, phone = None, "probe-" + secrets.token_hex(6)
    try:
        for s in stops:
            signal.signal(s, interrupted)
        os.environ["FIXER_HOME"] = str(Path(a.home).resolve())   # pair.py reads it when it is imported
        sys.dont_write_bytecode = True                            # nothing is added to the frozen folder
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script's folder out
        import pair as pair_module
        pair = pair_module
        if not Path(a.home).is_dir():
            raise Failed("there is no install folder at --home")
        key = secrets.token_bytes(32)
        entry = {"name": PHONE_NAME, "key": base64.urlsafe_b64encode(key).decode().rstrip("="),
                 "expires": int(time.time() + limit + 120)}
        pair.update(lambda d: d["phones"].__setitem__(phone, entry))
        steps["phone_added"] = True
        time.sleep(0.05)
        # in a thread, so the time limit holds however the connection hangs and the phone is still removed
        work = threading.Thread(target=run_steps, args=(a, pair.lan_ip, phone, key, deadline, steps, result), daemon=True)
        work.start()
        while work.is_alive() and time.monotonic() < deadline:
            work.join(0.2)
        if work.is_alive():
            result = {"ok": False, "why": f"no finished answer within {limit:.0f} s"}
    except KeyboardInterrupt:
        result = {"ok": False, "why": "the check was interrupted"}
    except Failed as e:
        result = {"ok": False, "why": str(e)}
    except Exception as e:                               # noqa: BLE001
        result = {"ok": False, "why": f"the check could not start ({type(e).__name__}: keys.json or its folder)"}
    finally:
        for s in stops:
            signal.signal(s, signal.SIG_IGN)             # a second interrupt must not stop the clean-up
        if pair is not None:
            steps["phone_removed"] = remove_phone(pair, phone)
            if not steps["phone_removed"]:
                result = {"ok": False, "why": "the test phone could not be removed from keys.json; " + result["why"]}

    why = "the phone's requests work" if result["ok"] else result["why"]
    print(json.dumps({"ok": result["ok"], "why": why, "steps": dict(steps)}), flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
