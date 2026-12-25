"""Video scan, end to end on this PC WITHOUT the server: real YouTube, real object finder, a stand-in brain.

    python video_scan_e2e.py                      # the 3-minute light-switch video, "screwdriver" + a moment
    python video_scan_e2e.py "find: denim skirt"  # find mode (plans searches, scans the best few)

Run it with Fixer's own Python (C:\\FixerDesktop\\venv\\Scripts\\python.exe) and PYTHONIOENCODING=utf-8 (titles have
emoji). Free the graphics card first (Fixer's ComfyUI keeps models loaded; a real scan frees it, this does not):
the "free_memory" op through client_test, or the tray's Free graphics memory. A test that shares the card with a
running Fixer job crawls and its timings mean nothing. Temporary files go to ./e2e-tmp (deleted by the scan).
The stand-in brain says yes to every check, so double-check and moment results are not meaningful here: only
timings, steps, links and crashes are.

Environment, all optional:
    SCAN_TUNE='{"scan_maybe_threshold": 0, "scan_tiles_always": 0, "scan_sure_score": 0}'   knobs, as local.json has them
    SCAN_DETECTOR=iSEE-Laboratory/llmdet_base     another object finder (must be on this PC already)
    SCAN_OUT=e2e-out/run1                         keep each video's contact sheets and the report there, to look at
"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import yt_dlp  # noqa: E402

import video_scan as vs  # noqa: E402


def stand_in_brain(system: str, text: str, image):
    if "List things" in system:
        return '["voltage tester", "pen"]'
    if "plan where" in system:
        return '{"screwdriver": {"anchor": "hand", "region": "hand"}}'
    if "check whether" in system:
        return '{"what_it_is": "a screwdriver", "is_it": true}'
    if "specific moment" in system:
        return '{"match": true, "frame": 4, "confidence": 0.9, "note": "stand-in"}'
    return ""                                            # plan_searches falls back to its built-in hints


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/watch?v=8i0GJ6-cG8k"
    req = {"url": url, "videos": 2} if url.lower().startswith("find:") else \
        {"url": url, "find": ["screwdriver"], "event": "he sets the screwdriver down"}
    tmp = Path("e2e-tmp")
    tmp.mkdir(exist_ok=True)
    states, finds, last = [], [], [0.0]
    knobs = json.loads(os.environ.get("SCAN_TUNE") or "{}")
    repo = os.environ.get("SCAN_DETECTOR") or "IDEA-Research/grounding-dino-base"
    out = Path(os.environ["SCAN_OUT"]) if os.environ.get("SCAN_OUT") else None
    print("knobs:", knobs, "| finder:", repo, flush=True)

    def video_done(r, p):
        print("video done:", r["title"], len(p["sheets"]), "sheets", flush=True)
        if out:
            out.mkdir(parents=True, exist_ok=True)
            for i, sh in enumerate(p["sheets"]):
                (out / f"sheet-{r['id']}-{i}.jpg").write_bytes(base64.b64decode(sh))

    def status(m):
        if time.time() - last[0] > 15:
            print(time.strftime("%H:%M:%S"), m, flush=True)
            last[0] = time.time()
    t0 = time.time()
    rep = vs.scan(req, ydl_cls=yt_dlp.YoutubeDL,
                  ydl_opts={"quiet": True, "no_warnings": True, "noprogress": True, "cachedir": False,
                            "socket_timeout": 20, "retries": 2, "js_runtimes": {"node": {}}, "proxy": ""},
                  guard=contextlib.nullcontext, tmp_root=tmp,
                  make_detector=lambda: vs.GroundingDino(repo, 0.3, 0.25, "cuda"),
                  ask_image=stand_in_brain, tune=lambda k, d: knobs.get(k, d), status=status,
                  emit_video=video_done,
                  cancel=threading.Event(), state=states.append, preview=finds.append)
    print("TOTAL", round(time.time() - t0), "s; found", rep.get("found"))
    for v in rep["videos"]:
        print("video:", v["title"], "| survey", v.get("survey_frames"), "| sampled", v.get("sampled"))
        print("  seen:", [(a["phrase"], len(a["frames"]), a["stretches"][:8]) for a in v["appearances"]])
        print("  found by:", v.get("found_by"), "| finder work:", v.get("finder_work"))
        print("  moments:", [(e["timestamp"], e["confidence"], e.get("after")) for e in v.get("events", [])[:4]])
    print("where to look:", rep.get("where_to_look"))
    if out:
        slim = dict(rep, videos=[{k: x for k, x in v.items() if k != "frames"} for v in rep["videos"]], listing=None)
        (out / "report.json").write_text(json.dumps(slim, indent=1, ensure_ascii=False), encoding="utf-8")
    if states:
        print("steps:", [(x["label"], x["state"], x["seconds"]) for x in states[-1]["steps"]])
    print("live close-ups sent:", len(finds), "| state frames:", len(states))


if __name__ == "__main__":
    main()
