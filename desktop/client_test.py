"""Speaks the phone's protocol to a running Fixer Desktop, for testing from the PC itself.

    python client_test.py status
    python client_test.py chat "Describe this photo" --image some.jpg
    python client_test.py make "a red fox in snow, photo" --out fox.png   (nothing is written without --out)
    python client_test.py edit "make it night" --image some.jpg
    python client_test.py video "the dog runs" --image some.jpg --out clip.mp4   (no --image: from the words)
    python client_test.py song "upbeat summer pop about a road trip" --seconds 60 --out song.mp3
    python client_test.py scan "https://youtu.be/..." --find screwdriver --event "he sets the screwdriver down" --out dir
    python client_test.py scan "<link>" --find screwdriver --slot test:scan --change '40:{"add_find": ["light switch"]}'
        (--change SECONDS:JSON, repeatable: that long after the scan starts, the change is sent the way the phone's
        chat sends it, queue action "update"; the first by job id, the others by place, so both roads are tried)

Uses a throwaway test phone that it adds to keys.json and removes again when it finishes.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import struct
import sys
import threading
import time
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).parent))
import pair  # noqa: E402


def call(url: str, phone: str, key: bytes, op: str, payload: dict, stamp: int | None = None):
    stamp = stamp or int(time.time())
    aad = f"fixer1|{op}|{phone}|{stamp}"
    nonce = os.urandom(12)
    body = nonce + AESGCM(key).encrypt(nonce, json.dumps(payload).encode(), aad.encode())
    req = urllib.request.Request(f"{url}/v1/{op}", data=body, method="POST",
                                 headers={"X-Fixer-Phone": phone, "X-Fixer-Time": str(stamp),
                                          # Cloudflare (the away address) blocks Python's default User-Agent: 1010
                                          "User-Agent": "FixerTest/1"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        seq = 0
        while True:
            head = r.read(4)
            if len(head) < 4:
                return
            n = struct.unpack(">I", head)[0]
            frame = r.read(n)
            obj = json.loads(AESGCM(key).decrypt(frame[:12], frame[12:], f"{aad}|{seq}".encode()))
            seq += 1
            yield obj
            if obj["t"] in ("done", "error"):
                return


class TestPhone:
    def __enter__(self):
        self.id = "test-" + secrets.token_hex(4)
        self.key = secrets.token_bytes(32)
        entry = {"name": "client_test", "key": base64.urlsafe_b64encode(self.key).decode().rstrip("=")}
        pair.update(lambda d: d["phones"].__setitem__(self.id, entry))   # locked, from a fresh read
        time.sleep(0.05)
        return self

    def __exit__(self, *a):
        pair.update(lambda d: d["phones"].pop(self.id, None))


def b64file(p: str) -> str:
    return base64.b64encode(Path(p).read_bytes()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["status", "chat", "make", "edit", "video", "song", "album", "write", "scan"])
    ap.add_argument("text", nargs="?", default="")
    ap.add_argument("--image")
    ap.add_argument("--model")
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--lyrics", default="")
    ap.add_argument("--instrumental", action="store_true")
    ap.add_argument("--tracks", type=int, default=3, help="album: how many tracks")
    ap.add_argument("--tags", default="", help="song/album: the chosen sound")
    ap.add_argument("--ref", help="song: a recording to start from (cover mode)")
    ap.add_argument("--link", help="song: a link to a recording (YouTube, SoundCloud…)")
    ap.add_argument("--artist", action="append", help="song/album: an artist it should sound like (repeatable)")
    ap.add_argument("--match", help="song with a recording: start | voice | both")
    ap.add_argument("--keep", help="song with a recording: loose | balanced | close")
    ap.add_argument("--asis", action="store_true", help="song: sing --tags and --lyrics as given (no writing)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--revoice", type=float)
    ap.add_argument("--keepv", type=float, help="song with a recording: an exact keep 0.1-0.8")
    ap.add_argument("--find", action="append", help="scan: an object to find (repeatable)")
    ap.add_argument("--event", default="", help="scan: the moment to find")
    ap.add_argument("--question", default="", help="scan: what to look for when no object is named")
    ap.add_argument("--videos", type=int, default=1, help="scan: how many videos at a channel link")
    ap.add_argument("--slot", help="scan: the place it runs for (the phone sends chat:<conversation>:scan)")
    ap.add_argument("--judge", choices=["yes", "no"], help="scan: answer the first suspect it shows, as the phone's ✓ / ✗ do")
    ap.add_argument("--pick", help="scan: how to choose the videos, as JSON ({\"min_minutes\": 18, \"max_minutes\": 25})")
    ap.add_argument("--change", action="append", help="scan: SECONDS:JSON, a change sent while it runs (repeatable)")
    ap.add_argument("--out", help="save the image here (default: nothing is written)")
    ap.add_argument("--url", default=f"http://127.0.0.1:{pair.PORT}")
    a = ap.parse_args()

    if a.op == "status":
        op, payload = "status", {}
    elif a.op == "chat":
        m = {"role": "user", "text": a.text}
        if a.image:
            m["image"] = b64file(a.image)
        op, payload = "chat", {"messages": [m], "model": a.model, "temperature": 0.6, "max_tokens": 400}
    elif a.op == "video":
        op, payload = "video", {"prompt": a.text, "model": a.model, "seconds": 5}
        if a.image:
            payload["image"] = b64file(a.image)
    elif a.op == "scan":
        op, payload = "video_scan", {"url": a.text, "find": a.find or [], "event": a.event, "question": a.question,
                                     "videos": a.videos}
        if a.slot:
            payload["slot"] = a.slot
        if a.pick:
            payload["pick"] = json.loads(a.pick)
    elif a.op == "write":
        op, payload = "song_write", {"prompt": a.text, "seconds": 0, "lyrics": a.lyrics,
                                     "instrumental": a.instrumental}
    elif a.op in ("song", "album"):
        op, payload = a.op, {"prompt": a.text, "seconds": a.seconds, "lyrics": a.lyrics,
                             "instrumental": a.instrumental, "tracks": a.tracks, "tags": a.tags}
        if a.ref:
            payload["reference"] = b64file(a.ref)
            payload["reference_ext"] = Path(a.ref).suffix.lstrip(".")
        if a.link:
            payload["reference_url"] = a.link
        if a.artist:
            payload["artists"] = [{"name": x} for x in a.artist]
        if a.match:
            payload["reference_match"] = a.match
        if a.keep:
            payload["reference_keep"] = a.keep
        if a.asis:
            payload["write"] = False
        if a.seed:
            payload["seed"] = a.seed
        if a.revoice:
            payload["revoice"] = a.revoice
        if a.keepv is not None:
            payload["reference_keep_value"] = a.keepv
    else:
        op, payload = "image", {"prompt": a.text, "model": a.model, "steps": a.steps, "guidance": 1.0}
        if a.model:
            payload["model_choice"] = a.model           # the picture / edit jobs pick their model from this
        if a.op == "edit":
            payload["image"] = b64file(a.image)

    t0 = time.time()
    changes = []
    for c in a.change or []:
        at, _, body = c.partition(":")
        changes.append((float(at), json.loads(body)))
    seen = {"head": None, "changed": None, "video": None}

    def send_changes(ph, job_id):
        """Each change at its time, as the phone's chat sends it; what the computer answers is printed."""
        for n, (at, change) in enumerate(sorted(changes, key=lambda x: x[0])):
            time.sleep(max(0.0, t0 + at - time.time()))
            how = {"id": job_id} if n == 0 or not a.slot else {"slot": a.slot}
            try:
                for g in call(a.url, ph.id, ph.key, "queue", {"action": "update", "change": change, **how}):
                    if g["t"] == "info":
                        print(f"\n[update at {time.time() - t0:.0f} s by {'id' if 'id' in how else 'place'}] "
                              f"{json.dumps(change)} -> updated {g.get('updated')}", flush=True)
            except Exception as e:                           # noqa: BLE001
                print(f"\n[update failed] {type(e).__name__}: {e}", flush=True)

    with TestPhone() as ph:
        for f in call(a.url, ph.id, ph.key, op, payload):
            if f["t"] == "queued":
                print(f"[queued] job {f.get('id')} slot {f.get('slot')}", flush=True)
                seen["job"] = f.get("id")
                if changes and seen.get("sender") is None:
                    seen["sender"] = threading.Thread(target=send_changes, args=(ph, f.get("id")), daemon=True)
                    seen["sender"].start()
            elif f["t"] == "scan_state":                   # only what changed: what is looked for, changes, the video
                head = (f.get("head") or {})
                now = (tuple(head.get("find") or []), head.get("event"))
                if now != seen["head"]:
                    seen["head"] = now
                    print(f"\n[state at {f.get('elapsed')} s] looking for {list(now[0])}; moment: {now[1]!r}; "
                          f"where: {json.dumps(head.get('where_to_look'))}", flush=True)
                ch = (f.get("counts") or {}).get("changed")
                if ch and ch != seen["changed"]:
                    seen["changed"] = ch
                    print(f"\n[state at {f.get('elapsed')} s] changed: {ch}", flush=True)
                vids = [(v.get("state"), v.get("note")) for v in f.get("videos") or []]
                if vids != seen["video"]:
                    seen["video"] = vids
                    print(f"\n[state at {f.get('elapsed')} s] videos: {vids}", flush=True)
            elif f["t"] == "scan_find":
                print(f"\n[suspect] {f.get('phrase')} at {f.get('timestamp')} ({f.get('score')}) id {f.get('id')}", end="", flush=True)
                if a.judge and f.get("id") and not seen.get("judged"):
                    seen["judged"] = True
                    verdict = {"id": f["id"], "ok": a.judge == "yes"}

                    def say(v=verdict, job=seen.get("job")):
                        for g in call(a.url, ph.id, ph.key, "queue", {"action": "update", "id": job, "change": {"verdict": v}}):
                            if g["t"] == "info":
                                print(f"\n[verdict {a.judge} on {v['id']}] -> updated {g.get('updated')}", flush=True)
                    threading.Thread(target=say, daemon=True).start()
            elif f["t"] == "text":
                print(f["v"], end="", flush=True)
            elif f["t"] == "image":
                data = base64.b64decode(f["v"])
                print(f"\n[image {len(data) // 1024} KB, seed {f.get('seed')}]")
                if a.out:
                    Path(a.out).write_bytes(data)
            elif f["t"] == "video":
                data = base64.b64decode(f["v"])
                print(f"\n[video {len(data) // 1024} KB, {f.get('width')}x{f.get('height')}, {f.get('seconds')} s, seed {f.get('seed')}]")
                if a.out:
                    Path(a.out).write_bytes(data)
            elif f["t"] == "audio":
                data = base64.b64decode(f["v"])
                meta = {k: v for k, v in f.items() if k not in ("t", "v")}
                print(f"\n[audio {len(data) // 1024} KB] {json.dumps(meta)}")
                if a.out:
                    Path(a.out).write_bytes(data)
            elif f["t"] == "status":
                print(f"\n[status] {f['v']}", end="", flush=True)
            elif f["t"] in ("scan_video", "file"):
                if a.out:
                    out = Path(a.out)
                    out.mkdir(parents=True, exist_ok=True)
                    if f["t"] == "file":
                        (out / f["name"]).write_bytes(base64.b64decode(f["v"]))
                    for i, sh in enumerate(f.get("sheets", [])):
                        (out / f"sheet-{f['video'].get('id')}-{i}.jpg").write_bytes(base64.b64decode(sh))
                v = f.get("video") or {}
                print(f"\n[{f['t']}] {v.get('title', f.get('name'))}: events {json.dumps(v.get('events', []))[:600]}")
            elif f["t"] == "info" and "scan" in f:
                print("\n" + f["scan"])
            elif f["t"] == "progress":
                print(f"\r{int(f['v'] * 100)}%", end="", flush=True)
            else:
                print(f"\n[{f['t']}] {json.dumps({k: v for k, v in f.items() if k not in ('t', 'v') or f['t'] in ('text', 'status', 'note', 'error')})[:400]}")
    print(f"({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
