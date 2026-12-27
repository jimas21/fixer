"""Video scan (12-20): watch videos from a link (one video, a playlist or a whole channel) and find what
he asks for, down to small details (the moment a tool is put down, and every frame it appears in after).

The pipeline, per video:
  1. list   - yt-dlp lists the link (a channel's full video list: title, date, description where the site gives them)
  2. fetch  - the video at 720p (knob scan_height), video only, into a private temp folder deleted when the job ends
  3. scenes - a shot starts where the colours of a small copy change sharply (OpenCV)
  4. motion - frame-to-frame change every 0.1 s on a small grey copy, in the same read of the video as the shots
  5. sample - every 1 s where it is still, every 0.3 s at medium motion, every 0.1 s on a spike; every shot start
  6. find   - an open-vocabulary detector (Grounding DINO family, Apache 2.0) looks for each named
              object in every sampled frame, on the whole frame and on zoomed tiles (small objects), and sampling is
              made denser around what it finds
  7. judge  - the local vision brain checks the few candidate moments for an event (a strip of frames around each,
              cropped on the object) or labels the flagged frames when no object was named
  8. report - JSON with title, timestamps, boxes, labels and confidences, a small thumbnail per hit, contact sheets

Nothing here talks to the network except through the yt-dlp class and guard handed in by fixer_desktop (the same
public-address checks as song links). Confidences are named for what they are: `score` is the detector's own score;
`confidence` on an event or a label is the brain's judgement, not a measured probability.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import logging
import math
import os
import re
import shutil
import time
import uuid
from pathlib import Path

log = logging.getLogger("fixer")

# ------------------------------------------------------------------------------------------- the graphics card
# 12-25: all video work uses the graphics card where it can: videos are read with the card's
# decoder and written with its encoder, and the processor takes over whenever the card can't. One knob, gpu_video.
SETTING = None                    # the server hands in a callable that reads the knob; None (a tool, a test) = processor
# NVIDIA's settings for quality where a little delay does not matter
NVENC = {"preset": "p6", "tune": "hq", "rc": "vbr",
         "cq": "19",              # to calibrate against libx264 crf 19: there is no official equivalence
         "spatial-aq": "1", "rc-lookahead": "20", "bf": "3", "b_ref_mode": "middle", "profile": "high"}


def gpu_on() -> bool:
    if os.environ.get("FIXER_GPU_VIDEO") == "0":
        return False
    try:
        return bool(SETTING and SETTING())
    except Exception:                                       # noqa: BLE001  (an unreadable knob: the processor)
        return False


def fell_back(what: str, why: str) -> None:
    """`why` is an error's CLASS NAME or a fixed phrase, never its text: that can carry a path or an address."""
    log.info("video: the graphics card couldn't do the %s (%s); using the processor", what, why)


class Capture:
    """cv2.VideoCapture, decoding on the card (D3D11) when it can. It goes over to the processor, at the same place,
    when the card can't open the video or stops part way (grab() then just says False, which would look like a shorter
    video)."""

    def __init__(self, path):
        import cv2
        self.cv2, self.path, self.pos, self.hw, self.sought = cv2, str(path), 0, False, False
        if not gpu_on():
            self.c = cv2.VideoCapture(self.path)
            return
        why = "not offered for this file"
        try:
            c = cv2.VideoCapture(self.path, cv2.CAP_FFMPEG,
                                 [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_D3D11])
            if c.isOpened() and c.get(cv2.CAP_PROP_HW_ACCELERATION) > 0:
                self.c, self.hw = c, True
                return
            c.release()
        except Exception as e:                              # noqa: BLE001
            why = type(e).__name__
        self.c = cv2.VideoCapture(self.path)
        if self.c.isOpened():                               # a file nothing can open is not the card's doing
            fell_back("video decoding", why)

    def isOpened(self) -> bool:
        return self.c.isOpened()

    def get(self, prop):
        return self.c.get(prop)

    def set(self, prop, value):
        if prop == self.cv2.CAP_PROP_POS_FRAMES:
            self.pos, self.sought = int(value), True
        return self.c.set(prop, value)

    def release(self) -> None:
        self.c.release()

    def _to_processor(self, at: int) -> None:
        self.c.release()
        self.hw = False
        self.c = self.cv2.VideoCapture(self.path)
        self.pos = at
        if self.sought:                                     # the caller reads by seeking: seek, as it would
            self.c.set(self.cv2.CAP_PROP_POS_FRAMES, at)
            return
        for _ in range(at):                                 # read from the start: count on, as a seek by number
            if not self.c.grab():                           # lands elsewhere when the frame rate varies
                break

    def grab(self) -> bool:
        try:
            ok = self.c.grab()
        except Exception:                                   # noqa: BLE001
            if not self.hw:
                raise
            ok = False
        if ok:
            self.pos += 1
            return True
        if not self.hw:
            return False
        total = self.c.get(self.cv2.CAP_PROP_FRAME_COUNT) or 0
        if total > 0 and self.pos >= total - 2:             # the real end (the container's count is near enough)
            return False
        self._to_processor(self.pos)
        if not self.c.grab():
            return False                                    # the processor stops here too: the video really ends
        self.pos += 1
        fell_back("video decoding", "stopped part way")
        return True

    def retrieve(self):
        try:
            ok, frame = self.c.retrieve()
        except Exception:                                   # noqa: BLE001
            if not self.hw:
                raise
            ok, frame = False, None
        if ok or not self.hw:
            return ok, frame
        self._to_processor(self.pos - 1)
        if not self.grab():
            return False, None
        ok, frame = self.c.retrieve()
        if ok:
            fell_back("video decoding", "stopped part way")
        return ok, frame


# 12-25: with NVIDIA's PyNvVideoCodec installed a scan's survey never takes its frames off the card: decoded there,
# measured there, handed to the finder there. Without it, or when it can't, Capture reads them as before.
CARD_BATCH = 8                    # frames asked of the decoder at a time; they are good until the next time it is asked
CARD_SPARE = 2 ** 30              # less card memory free than this: not tried (a full card makes Windows spill, see _room)


# Decoding, layout, colours and the handover to the finder cannot be checked without the card, and a wrong frame or
# colour would be silent: a scan takes this path only on a PC where card_prove() has passed, for these versions.
CARD_CODE = 1                     # raise it when CardCapture, CardPic or nv12_rgb change: the proof is then asked again
PROOF = None                      # the file card_prove() writes; the server hands it in. None (a tool, a test) = never
PROVING = False                   # card_prove() itself is running


class CardUnproved(Exception):
    pass


def card_key() -> dict:
    """What a proof holds for."""
    import importlib.metadata
    import torch
    return {"code": CARD_CODE, "library": importlib.metadata.version("PyNvVideoCodec"), "torch": torch.__version__}


def card_proved() -> bool:
    import json
    try:
        return PROVING or (PROOF is not None and json.loads(Path(PROOF).read_text("utf-8")) == card_key())
    except (OSError, ValueError, ImportError):
        return False


def off_card(why: str) -> None:
    """`why`: as in fell_back."""
    log.info("video: a scan's frames can't stay in card memory (%s); they go through ordinary memory", why)


def _card_queue():
    """(torch's CUDA context, a torch stream of the decoder's own). Handing both to the decoder keeps its frames where
    torch may read them; a stream of its own, so that waiting for a frame never waits for the finder's work."""
    import ctypes
    import torch
    stream = torch.cuda.Stream()
    if torch.cuda.mem_get_info()[0] < CARD_SPARE:
        raise MemoryError
    ctx = ctypes.c_void_p()
    if ctypes.WinDLL("nvcuda.dll").cuDevicePrimaryCtxRetain(ctypes.byref(ctx), 0) or not ctx.value:
        raise OSError
    return ctx.value, stream


def _on(stream):
    """Card work on `stream`; without one (the tests, on the processor) nothing of the card is touched."""
    import contextlib
    import torch
    return torch.cuda.stream(stream) if stream is not None else contextlib.nullcontext()


def nv12_rgb(nv, h: int, kr: float, kb: float, full: bool):
    """A decoder's own picture (all the brightness rows, then the colour rows at half size) as 3 x h x w RGB."""
    import torch
    y, uv = nv[:h].float(), nv[h:].reshape(h // 2, -1, 2).permute(2, 0, 1).float() - 128
    u, v = uv.repeat_interleave(2, 1).repeat_interleave(2, 2)
    if not full:
        y, u, v = (y - 16) * (255 / 219), u * (255 / 224), v * (255 / 224)
    r, b = y + 2 * (1 - kr) * v, y + 2 * (1 - kb) * u
    g = (y - kr * r - kb * b) / (1 - kr - kb)
    return torch.stack([r, g, b]).round_().clamp_(0, 255).to(torch.uint8)


class CardPic:
    """A picture in card memory (`t`: 3 x height x width, RGB bytes) with the parts of a PIL picture the finder's code
    uses. crop() and resize() stay on the card; convert() brings it to ordinary memory as a PIL picture."""

    def __init__(self, t, stream=None):
        self.t, self.stream = t, stream
        self.height, self.width = t.shape[1:]
        self.size = (self.width, self.height)

    def crop(self, box):
        x0, y0, x1, y1 = (int(v) for v in box)
        return CardPic(self.t[:, y0:y1, x0:x1])

    def resize(self, size):
        import torch
        import torch.nn.functional as F
        t = F.interpolate(self.t[None].float(), (size[1], size[0]), mode="bicubic", antialias=True)
        return CardPic(t[0].round_().clamp_(0, 255).to(torch.uint8))

    def convert(self, _mode="RGB"):
        import numpy as np
        from PIL import Image
        return Image.fromarray(np.ascontiguousarray(self.t.permute(1, 2, 0).cpu().numpy()))

    def small(self, grey: bool):
        """_small() on the card: the same steps, with OpenCV's scales (hue 0..180) and rounding."""
        import torch
        import torch.nn.functional as F
        h, w = self.t.shape[1:]
        with _on(self.stream):
            r, g, b = F.interpolate(self.t[None].float(), (max(1, int(192 * h / w)), 192), mode="area")[0].round_()
            v = torch.maximum(torch.maximum(r, g), b)
            d = v - torch.minimum(torch.minimum(r, g), b)
            k = 30 / d.clamp(min=1)
            hue = torch.where(v == r, (g - b) * k, torch.where(v == g, 60 + (b - r) * k, 120 + (r - g) * k))
            hsv = torch.stack([torch.where(hue < 0, hue + 180, hue), d * 255 / v.clamp(min=1), v], -1).round_().short()
            if not grey:
                return hsv, None
            one = torch.tensor([0.25, 0.5, 0.25], device=r.device)
            y = F.pad((0.299 * r + 0.587 * g + 0.114 * b).round_()[None, None], (1, 1, 1, 1), mode="reflect")
            return hsv, (F.conv2d(y, (one[:, None] * one)[None, None])[0, 0] + 0.5).floor_().short()


class CardCapture:
    """Read from the first frame to the last like a Capture, but retrieve() gives a CardPic. Raises when the card can't
    take this video; when it stops part way it becomes a Capture at the same frame. No seeking: read_windows has that."""

    def __init__(self, path):
        import av
        import cv2
        import PyNvVideoCodec as nvc
        if not card_proved():
            raise CardUnproved
        self.path, self.pos, self.nv, self.ready, self.now, self.file = str(path), 0, None, [], None, None
        self.c = cv2.VideoCapture(self.path)                # the frame rate and count, as everywhere else
        try:
            with av.open(self.path) as f:
                st = f.streams.video[0]
                cc, self.total = st.codec_context, st.frames
                self.w, self.h, pix, space = cc.width, cc.height, cc.pix_fmt, int(cc.colorspace)
            self.full = pix == "yuvj420p"
            if (pix not in ("yuv420p", "yuvj420p") or space not in (1, 2, 5, 6) or self.total <= 0
                    or self.w % 2 or self.h % 2 or not self.c.isOpened() or self.c.get(cv2.CAP_PROP_ORIENTATION_META)):
                raise ValueError                            # 10-bit, turned on its side, no frame count: Capture knows how
            self.k = (0.2126, 0.0722) if space == 1 else (0.299, 0.114)          # as OpenCV picks them
            ctx, self.stream = _card_queue()
            self.file = open(self.path, "rb")               # ours to close: the video is deleted right after the scan
            self.nv = nvc.SimpleDecoder(self.file, gpu_id=0, cuda_context=ctx, use_device_memory=True,
                                        cuda_stream=self.stream.cuda_stream if self.stream else 0)
        except Exception:
            self.release()
            raise

    def isOpened(self) -> bool:
        return self.c.isOpened()

    def get(self, prop):
        return self.c.get(prop)

    def _let_go(self) -> None:
        self.nv, self.ready, self.now = None, [], None
        if self.file is not None:
            self.file.close()

    def release(self) -> None:
        self._let_go()
        self.c.release()

    def _leave(self, why: str) -> None:
        import contextlib
        off_card(why)
        if self.stream is not None:
            with contextlib.suppress(Exception):            # the last small copies are complete before anyone reads them
                self.stream.synchronize()
        self.release()
        self.c = Capture(self.path)
        for _ in range(self.pos):
            if not self.c.grab():
                break

    def grab(self) -> bool:
        if self.nv is not None:
            if not self.ready:
                try:
                    self.ready = list(self.nv.get_batch_frames(CARD_BATCH))
                except Exception as e:                      # noqa: BLE001
                    self._leave(type(e).__name__)
            if self.ready:
                self.now = self.ready.pop(0)
                self.pos += 1
                return True
            if self.nv is not None:                         # no more frames: the end, or did it stop early?
                if self.pos >= self.total - 2:
                    return False
                self._leave("stopped part way")
        ok = self.c.grab()
        self.pos += bool(ok)
        return ok

    def retrieve(self):
        if self.nv is None:
            return self.c.retrieve()
        try:
            return True, self._picture(self.now)
        except Exception as e:                              # noqa: BLE001
            self.pos -= 1
            self._leave(type(e).__name__)
        return self.c.retrieve() if self.grab() else (False, None)

    def _picture(self, frame):
        import torch
        with _on(self.stream):
            nv = torch.from_dlpack(frame)
            if nv.dtype != torch.uint8:
                raise TypeError
            t = nv12_rgb(nv.reshape(self.h * 3 // 2, self.w), self.h, *self.k, self.full)
            if self.stream is not None:
                self.stream.synchronize()                   # the decoder uses that memory again for its next frames
                t.record_stream(torch.cuda.default_stream())        # the finder reads it from there
        return CardPic(t, self.stream)


def survey_capture(path):
    if gpu_on():
        try:
            return CardCapture(path)
        except Exception as e:                              # noqa: BLE001
            off_card("not installed" if isinstance(e, ImportError)
                     else "not checked on this card yet" if isinstance(e, CardUnproved) else type(e).__name__)
    return Capture(path)


def _same_hits(a: list, b: list) -> bool:
    """Every clear find (0.4 up) on one side is there on the other, at the same place."""
    def held(x, ys):
        return any(y["phrase"] == x["phrase"] and max(abs(p - q) for p, q in zip(x["box"], y["box"])) < 0.05 for y in ys)
    return all(held(x, b) for x in a if x["score"] >= 0.4) and all(held(y, a) for y in b if y["score"] >= 0.4)


def card_prove(videos, det, find=("person",), need_height: int = 1080, say=print) -> bool:
    """The check that turns the card path on (it USES the card): each video is read on the processor and with its
    frames kept on the card, and the finder `det` is run on both. PROOF is written only when nothing differs."""
    global PROVING, SETTING
    import json
    import threading
    import cv2
    import numpy as np
    Path(PROOF).unlink(missing_ok=True)                     # a failed or interrupted check leaves the path off
    kept, good, tallest = SETTING, bool(videos), 0

    def read(path, on, every_frame):
        global SETTING
        SETTING = lambda: on
        pics: list = []
        out = survey_pass(path, threading.Event(), 1.0, pics.extend, every_frame=every_frame)
        return out, pics

    def rgb(p):
        return np.asarray(p.convert("RGB")).astype(int)
    PROVING = True
    try:
        for path in map(Path, videos):
            c = cv2.VideoCapture(str(path))
            tallest = max(tallest, int(c.get(cv2.CAP_PROP_FRAME_HEIGHT)))
            c.release()
            for every_frame in (False, True):
                a, pa = read(path, False, every_frame)
                b, pb = read(path, True, every_frame)
                checks = {
                    "kept on the card": bool(pb) and all(isinstance(p, CardPic) for _, p in pb),
                    "same times and shots": a[:3] == b[:3] and a[4] == b[4] and [t for t, _ in pa] == [t for t, _ in pb],
                    "same motion": len(a[3]) == len(b[3]) and all(abs(x - y) < 0.002 for x, y in zip(a[3], b[3])),
                    "same pictures": all(rgb(x).shape == rgb(y).shape and np.abs(rgb(x) - rgb(y)).mean() < 3
                                         for (_, x), (_, y) in zip(pa, pb)),
                }
                if not every_frame and checks["kept on the card"]:
                    hits = [[h for k in range(0, len(ps), 8) for h in det.detect([p for _, p in ps[k:k + 8]], list(find))]
                            for ps in (pa, pb)]
                    checks["same finds"] = len(hits[0]) == len(hits[1]) and all(map(_same_hits, *hits))
                failed = [k for k, ok in checks.items() if not ok]
                good = good and not failed
                say(f"video {path.name}, every frame {every_frame}: " + ("FAILED: " + ", ".join(failed) if failed else "ok"))
            try:
                path.rename(path)                           # Windows refuses while anything still holds it
            except OSError:
                good = False
                say(f"video {path.name}: FAILED: still held after reading")
    finally:
        PROVING, SETTING = False, kept
    if tallest < need_height:
        good = False
        say(f"FAILED: none of the videos is {need_height} high")
    if good:
        Path(PROOF).write_text(json.dumps(card_key()), "utf-8")
    say("passed: scans keep their frames on the card" if good else "not passed: scans stay in ordinary memory")
    return good


def _small(fr, grey: bool):
    """(a 192-wide copy as HSV, a slightly blurred grey one or None): what the survey compares from frame to frame."""
    if isinstance(fr, CardPic):
        return fr.small(grey)
    import cv2
    import numpy as np
    h, w = fr.shape[:2]
    small = cv2.resize(fr, (192, max(1, int(192 * h / w))), interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.int16) if grey else None
    return cv2.cvtColor(small, cv2.COLOR_BGR2HSV).astype(np.int16), g


def _change(a, b, fr) -> float:
    """The mean difference of two _small() copies; `fr`: the frame `a` was made from."""
    import numpy as np
    if isinstance(a, np.ndarray) != isinstance(b, np.ndarray):      # the card stopped between these two frames
        a, b = (x if isinstance(x, np.ndarray) else x.cpu().numpy() for x in (a, b))
    if isinstance(a, np.ndarray):
        return float(np.mean(np.abs(a - b)))
    with _on(fr.stream):
        return float((a - b).abs().float().mean())


INTERVALS = {"low": 1.0, "medium": 0.3, "high": 0.1}
STEP = 0.1                                   # motion is measured on this grid (the finest sampling interval)


STEP_LABELS = {"fetch": "Download", "motion": "Find the shots and measure motion",
               "survey": "Survey: motion, shots and a look every second",
               "look": "Look for it in every sampled frame", "closer": "Look closer around each find",
               "verify": "Double-check each find", "moments": "Check the moments", "label": "Look at the busiest moments",
               "deep": "Zoomed search for what the quick look didn't find"}


class Progress:
    """Everything the phone shows while a scan runs.

    Old phones read the one line (`status`) and the 0..1 bar (`bar`). New phones also get `state` frames: every
    video (why it was picked, waiting / working / done / skipped and why), every step of the current video (its
    own timer, counter and a plain line on why it does what it does), running counts (finds, kept, rejected and
    what the rejected ones really were) and the time so far / left. The bar gives each video an equal share; inside
    it the steps have fixed shares (frames dominate). At most one update a second unless forced."""
    SHARES = {"fetch": (0.00, 0.10), "motion": (0.10, 0.16), "look": (0.16, 0.55),
              "closer": (0.55, 0.80), "check": (0.80, 1.00)}

    def __init__(self, status, bar, videos: int = 1, state=None):
        self.status, self.bar, self.videos, self.state_cb = status, bar, max(1, videos), state
        self.t0 = time.monotonic()
        self.video, self.title, self.frac, self.last = 0, "", 0.0, 0.0
        self.list: list[dict] = []            # the picked videos, for the card
        self.not_picked: list[dict] = []
        self.steps: dict[str, dict] = {}       # this video's steps, in order
        self.counts: dict = {}
        self.head: dict = {}                   # what is looked for, where (set by scan)
        self.preview = None                    # callable(find): a new close-up, sent as it is found
        self.finish = None                     # threading.Event: "stop and show me" -> wrap up with what is found
        self.chat_busy = lambda: False         # True while a chat reply is being written (the scan waits)
        self.changes = None                    # queue.Queue of dicts from the chat ("also look for keys", "skip")
        self.apply = lambda: None              # set by scan: takes waiting changes in (called between batches)
        self.skip = False                      # "skip this video": the current one wraps up, the next one starts
        self._last_preview = 0.0
        # 12-21: suspected results are shown while they are identified, so a person can check them by eye:
        # every new sighting goes to the phone as a SUSPECT with an id; a yes or
        # no on it comes back while the scan runs (`verdicts`) and stands in the double-check instead of a brain look.
        self.suspects: dict[str, dict] = {}    # id -> {"video_id", "phrase", "t", "crop"} (memory only, this scan)
        self.learning = False                  # scan() sets it: remember what a thing was mistaken for (off by default)
        self.verdicts: dict[str, bool] = {}    # id -> my yes / no
        self._suspect_at: dict = {}            # (video id, phrase) -> the times of the sightings sent

    def stopping(self) -> bool:
        return bool(self.skip or (self.finish is not None and self.finish.is_set()))

    def found(self, video: dict, f: dict):
        """A frame with a find: counted. A NEW sighting (no suspect of this thing within 12 s of it in this video; a
        live test of two 5-minute videos gave 43 tiles at 6 s, too many to judge) goes to the phone at once as a suspect: its close-up, where and when, and an id for a yes or no."""
        self.counts["finds"] = self.counts.get("finds", 0) + 1
        best = max(f["hits"], key=lambda h: h["score"])
        self.counts["last_find"] = {"t": f["t"], "timestamp": ts(f["t"]), "phrase": best["phrase"],
                                    "score": round(best["score"], 2)}
        key = (str(video.get("id") or ""), best["phrase"])
        sent = self._suspect_at.setdefault(key, [])
        if any(abs(f["t"] - u) <= 12.0 for u in sent):
            return                                          # the same sighting (looks come in any order): one tile for it
        if self.preview and f.get("crop"):
            sent.append(f["t"])
            sid = f"{key[0]}@{f['t']:.2f}@{best['phrase']}"[:120]
            self.suspects[sid] = {"video_id": key[0], "phrase": best["phrase"], "t": f["t"], "crop": f["crop"]}
            self.preview({"id": sid, "video": self.video, "video_id": key[0], "title": str(video.get("title") or "")[:80],
                          "t": f["t"], "timestamp": ts(f["t"]), "link": moment_link(video, f["t"]),
                          "phrase": best["phrase"], "score": round(best["score"], 2), "image": f["crop"]})

    def judged(self, video_id: str, phrase: str) -> list:
        """My yes / no answers on this thing in this video, as [(time, ok)]."""
        out = []
        for sid, ok in list(self.verdicts.items()):
            sp = self.suspects.get(sid)
            if sp and sp["video_id"] == str(video_id) and sp["phrase"] == phrase:
                out.append((sp["t"], ok))
        return out

    # ---- the card's data
    def set_videos(self, picked: list[dict], not_picked: list[dict], keep_states: bool = False):
        old = {v["url"]: v for v in self.list} if keep_states else {}
        self.list = [old.get(v["url"]) or {"title": v["title"], "url": v["url"], "date": v.get("date"),
                                           "duration": v.get("duration"), "why": v.get("why", ""), "state": "waiting",
                                           "note": "", "seconds": None} for v in picked]
        self.not_picked = [{"title": v["title"], "url": v["url"], "why": v.get("why_not", "")} for v in not_picked[:12]]
        self.videos = max(1, len(picked))

    def start_video(self, n: int, total: int, title: str):
        if self.list and 0 <= self.video < len(self.list) and self.list[self.video]["state"] == "working":
            self.list[self.video]["state"] = "done"
        self.video, self.videos, self.title = n - 1, max(1, total), title
        self.steps, self.counts, self.v0 = {}, {}, time.monotonic()
        if 0 <= self.video < len(self.list):
            self.list[self.video]["state"] = "working"

    def video_end(self, state: str, note: str = ""):
        if 0 <= self.video < len(self.list):
            v = self.list[self.video]
            v["state"], v["note"] = state, note
            v["seconds"] = round(time.monotonic() - getattr(self, "v0", self.t0))
        for st in self.steps.values():
            if st["state"] == "working":
                st["state"] = "done" if state == "done" else "stopped"
                st["seconds"] = round(time.monotonic() - st["t0"], 1)
        self.push(force=True)

    def count(self, **kw):
        for k, v in kw.items():
            if isinstance(v, list):
                self.counts.setdefault(k, [])
                self.counts[k] = (self.counts[k] + [x for x in v if x not in self.counts[k]])[-8:]
            else:
                self.counts[k] = v

    def why(self, key: str, text: str):
        """A plain line under a step: what it does and why (zooming into hands because keys are held)."""
        self._open(key)["why"] = text

    def _open(self, key: str) -> dict:
        now = time.monotonic()
        if key not in self.steps:
            for st in self.steps.values():             # the previous step is finished once the next one starts
                if st["state"] == "working":
                    st["state"], st["seconds"] = "done", round(now - st["t0"], 1)
            self.steps[key] = {"key": key, "label": STEP_LABELS.get(key, key), "state": "working", "done": 0,
                               "total": 0, "t0": now, "seconds": None, "why": "", "detail": ""}
        return self.steps[key]

    # ---- one update
    def step(self, name: str, words: str, done: int = 0, total: int = 0, force: bool = False, key: str | None = None,
             detail: str = ""):
        a, b = self.SHARES.get(name, (0.0, 1.0))
        inside = a + (b - a) * (done / total if total else 0.0)
        self.frac = min(0.999, (self.video + inside) / self.videos)
        st = self._open(key or name)
        st["done"], st["total"] = done, total
        if detail:
            st["detail"] = detail
        self.words, self.done_n, self.total_n = words, done, total
        self.push(force)

    def push(self, force: bool = False):
        now = time.monotonic()
        if not force and now - self.last < 1.0:
            return
        self.last = now
        spent = now - self.t0
        rest = spent / self.frac * (1 - self.frac) if self.frac >= 0.05 else None
        left = f", about {_dur(rest)} left" if rest is not None else ""
        head = f"Video {self.video + 1} of {self.videos}: " if self.videos > 1 else ""
        words, done, total = getattr(self, "words", ""), getattr(self, "done_n", 0), getattr(self, "total_n", 0)
        count = f" {done} of {total}" if total else ""
        self.status(f"{head}{words}{count} · {_dur(spent)} so far{left}")
        self.bar(round(self.frac, 3))
        if self.state_cb:
            steps = []
            for st in self.steps.values():
                x = {k: v for k, v in st.items() if k != "t0"}
                if st["state"] == "working":
                    x["seconds"] = round(now - st["t0"], 1)
                steps.append(x)
            self.state_cb({"elapsed": round(spent), "left": None if rest is None else round(rest),
                           "frac": round(self.frac, 3), "head": self.head, "videos": self.list,
                           "not_picked": self.not_picked, "current": self.video, "steps": steps,
                           "counts": self.counts, "line": f"{head}{words}{count}"})


def _dur(sec: float) -> str:
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec} s"
    m, s_ = divmod(sec, 60)
    return f"{m} min {s_:02d} s" if m < 60 else f"{m // 60} h {m % 60:02d} min"


class ScanError(Exception):
    """A plain-words failure the phone can show."""


def moment_link(video: dict, t: float) -> str:
    """A link that opens the video at that second (YouTube), else the video's own link."""
    vid, url = str(video.get("id") or ""), str(video.get("url") or "")
    if re.fullmatch(r"[\w-]{11}", vid) and ("youtu" in url or not url):
        return f"https://youtu.be/{vid}?t={int(max(0, t))}"
    return url


def ts(t: float) -> str:
    t = max(0.0, float(t))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}" if h else f"{int(m)}:{s:04.1f}"


# ----------------------------------------------------------------------------------------------------------- list
def _channel_videos_url(url: str) -> str:
    """A channel's home page lists tabs, not videos: point it at its Videos tab."""
    m = re.match(r"^(https?://(?:www\.|m\.)?youtube\.com/(?:@[^/?#]+|channel/[^/?#]+|c/[^/?#]+|user/[^/?#]+))/?(?:featured)?/?$",
                 url.strip())
    return m.group(1) + "/videos" if m else url.strip()


def _date(d) -> str | None:
    d = str(d or "")
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if re.fullmatch(r"\d{8}", d) else None


def one_video_link(url: str) -> bool:
    """A link that names one video (watch?v=, youtu.be/<id>, /shorts/<id>), even when it also carries &list=."""
    import urllib.parse
    u = urllib.parse.urlparse(url.strip())
    host = (u.hostname or "").lower()
    if host.endswith("youtu.be"):
        return len(u.path.strip("/")) >= 6
    if "youtube" in host:
        return bool(urllib.parse.parse_qs(u.query).get("v")) or u.path.startswith(("/shorts/", "/live/"))
    return False


BY_NAME = re.compile(r"^\s*(channel|search|person|find)\s*:\s*(.+)$", re.I)

QUERY_SYSTEM = (
    "You plan YouTube searches to find videos where something the user wants is clearly shown. Think about which "
    "kinds of videos show it best: clothing and shoes -> try-on hauls, outfit ideas, lookbooks, how to style; a car "
    "-> reviews, walkarounds, test drives; food -> recipes, how to make; a place or scenery -> travel vlogs, tours, "
    "4K walks, drone footage; a product -> reviews, unboxings; an activity -> tutorials, vlogs. Write 3 to 5 short "
    "searches people actually type, most promising first, and the short names of the objects to look for in the "
    "frames. Reply with only JSON: {\"searches\": [\"...\"], \"find\": [\"...\"], \"why\": \"one sentence\"}")

DISCOVER_HINTS = [   # the fallback when the brain can't plan: (words, search suffixes)
    (r"skirt|dress|jeans|pants|top|shirt|blouse|jacket|coat|sweater|hoodie|bikini|swimsuit|lingerie|heels|boots|"
     r"sneakers|shoes|outfit|leggings|shorts", ["try on haul", "outfit ideas", "how to style", "lookbook"]),
    (r"toyota|honda|ford|chevy|tesla|bmw|audi|camry|civic|truck|car|suv|motorcycle", ["review", "walkaround", "test drive"]),
    (r"recipe|cook|bake|soup|cake|taco|pasta|chicken|bread|sauce", ["recipe", "how to make"]),
    (r"lake|pool|beach|river|mountain|waterfall|park|city|island|hotel|resort", ["4k walk", "travel vlog", "drone"]),
]


def plan_searches(want: str, ask_text) -> tuple[list[str], list[str], str]:
    """(searches, things to look for, why) for "find: WANT"."""
    try:
        d = parse_json(ask_text(QUERY_SYSTEM, f"The user wants: {want}") or "") or {}
    except Exception:                                   # noqa: BLE001
        d = {}
    qs = [str(q).strip()[:100] for q in d.get("searches") or [] if str(q).strip()][:5]
    things = [str(q).strip()[:60] for q in d.get("find") or [] if str(q).strip()][:3]
    why = str(d.get("why") or "")[:300]
    if not qs:
        suffix = next((sfx for w, sfx in DISCOVER_HINTS if re.search(r"\b(" + w + r")", want.lower())), ["", "video"])
        qs = [f"{want} {x}".strip() for x in suffix]
        why = why or "searches built from the kind of thing asked for"
    return qs, things or [want], why


@contextlib.contextmanager
def _said():
    """What the VPN said about a failed lookup is what the scan says."""
    try:
        yield
    except Exception as e:                               # noqa: BLE001
        import fixer_tunnel
        if said := fixer_tunnel.why(e):
            raise ScanError(said) from None
        raise


def resolve_name(url: str, ydl_cls, base_opts: dict, want: int) -> tuple[str, dict | None]:
    """"channel: NAME", "person: NAME" or "search: WORDS" -> (a URL yt-dlp can list, what was picked). A channel or
    person is looked up with YouTube's channel search: the result whose name matches exactly (most followers
    first), else the top one. A person with no channel of their own falls back to a video search. Anything else
    is returned as it is."""
    import urllib.parse
    m = BY_NAME.match(url)
    if not m:
        return url, None
    kind, name = m.group(1).lower(), m.group(2).strip()[:120]
    if kind in ("channel", "person"):
        q = ("https://www.youtube.com/results?search_query=" + urllib.parse.quote(name) + "&sp=EgIQAg%253D%253D")
        with _said(), ydl_cls(dict(base_opts, extract_flat="in_playlist", skip_download=True, playlistend=5)) as y:
            info = y.extract_info(q, download=False) or {}
        chans = [e for e in info.get("entries") or [] if isinstance(e, dict) and "/channel/" in str(e.get("url") or "")]
        key = re.sub(r"\W", "", name.lower())
        exact = [e for e in chans if re.sub(r"\W", "", str(e.get("title") or e.get("channel") or "").lower()) == key]
        pick = max(exact, key=lambda e: e.get("channel_follower_count") or 0) if exact else (chans[0] if chans else None)
        if pick:
            title = pick.get("title") or pick.get("channel") or name
            return pick["url"].rstrip("/") + "/videos", {
                "asked": name, "found": "channel", "channel": title, "url": pick["url"],
                "followers": pick.get("channel_follower_count"), "exact_name": bool(exact),
                "others": [{"channel": e.get("title"), "url": e.get("url")} for e in chans if e is not pick][:3]}
        if kind == "channel":
            raise ScanError(f"No YouTube channel called “{name}” was found.")
    return f"ytsearch{max(1, want)}:{name}", {"asked": name, "found": "search", "url":
                                              "https://www.youtube.com/results?search_query=" + urllib.parse.quote(name)}


def list_videos(url: str, ydl_cls, base_opts: dict, limit: int | None, want: int = 1) -> tuple[str, list[dict]]:
    """(name of the channel/playlist/video, entries newest first). One video gives a list of one. A link to one
    video that also carries &list= (what YouTube copies from inside a playlist) is that video unless more than one
    was asked for."""
    opts = dict(base_opts, extract_flat="in_playlist", skip_download=True)
    if want <= 1 and one_video_link(url):
        opts["noplaylist"] = True
    if limit:
        opts["playlistend"] = int(limit)
    with _said(), ydl_cls(opts) as y:
        info = y.extract_info(_channel_videos_url(url), download=False)
    if not isinstance(info, dict):
        raise ScanError("That link didn't give a video or a list of videos.")
    raw = info.get("entries")
    if raw is None:                                         # a single video
        return info.get("title") or "", [_entry(info)]
    out = []
    for e in raw:
        if isinstance(e, dict) and e.get("entries") is not None:   # a tab of tabs (Videos / Shorts / Live)
            out.extend(_entry(x) for x in e["entries"] if isinstance(x, dict))
        elif isinstance(e, dict):
            out.append(_entry(e))
    out = [e for e in out if e["url"]]
    return info.get("channel") or info.get("uploader") or info.get("title") or "", out


def _entry(e: dict) -> dict:
    vid = e.get("id")
    url = e.get("webpage_url") or e.get("original_url") or e.get("url") or ""
    if vid and (not url.startswith("http") or "youtube" in (e.get("ie_key") or e.get("extractor_key") or "").lower()):
        url = f"https://www.youtube.com/watch?v={vid}" if len(str(vid)) == 11 else url
    return {"id": vid, "url": url, "title": e.get("title") or "", "date": _date(e.get("upload_date")),
            "description": (e.get("description") or "")[:5000], "duration": e.get("duration"),
            "views": e.get("view_count")}


# ----------------------------------------------------------------------------------------------------------- pick
def _minutes(e) -> float | None:
    return e["duration"] / 60 if e.get("duration") else None


def _day(text) -> str | None:
    """"2024", "2024-05", "2024-05-02" -> a comparable "YYYY-MM-DD" lower bound."""
    m = re.match(r"^\s*(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", str(text or ""))
    if not m:
        return None
    return f"{m.group(1)}-{int(m.group(2) or 1):02d}-{int(m.group(3) or 1):02d}"


def _day_end(text) -> str | None:
    m = re.match(r"^\s*(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", str(text or ""))
    if not m:
        return None
    return f"{m.group(1)}-{int(m.group(2) or 12):02d}-{int(m.group(3) or 31):02d}"


def pick_videos(listing: list[dict], rules: dict, want: int, kind: str) -> tuple[list[dict], list[dict]]:
    """(picked, not picked), each video with a plain reason ("why" / "why_not"). `rules` (all optional): sort
    newest | oldest | most_viewed | longest | shortest | relevance, since / until ("2024", "2024-05", "2024-05-02"),
    min_minutes / max_minutes, title_has [words] (any), title_not [words]. `kind`: channel | search | playlist |
    video, for the default order's name."""
    sort = str(rules.get("sort") or "").lower().replace(" ", "_")
    since, until = _day(rules.get("since")), _day_end(rules.get("until"))
    def num(x):
        try:
            return float(x) if x is not None and str(x).strip() != "" else None
        except (TypeError, ValueError):
            return None                                 # "ten" from the brain: the rule is left out, not the scan
    lo, hi = num(rules.get("min_minutes")), num(rules.get("max_minutes"))
    has = [str(w).lower() for w in rules.get("title_has") or [] if str(w).strip()]
    hasnt = [str(w).lower() for w in rules.get("title_not") or [] if str(w).strip()]
    keep, out = [], []
    for i, e in enumerate(listing):
        e = dict(e, rank=i + 1)
        title, mins, day = e["title"].lower(), _minutes(e), e.get("date")
        why_not = ""
        if has and not any(w in title for w in has):
            why_not = "title doesn't have " + " / ".join(f"“{w}”" for w in has)
        elif hasnt and any(w in title for w in hasnt):
            why_not = "title has " + " / ".join(f"“{w}”" for w in hasnt if w in title)
        elif lo is not None and mins is not None and mins < float(lo):
            why_not = f"shorter than {lo} min"
        elif hi is not None and mins is not None and mins > float(hi):
            why_not = f"longer than {hi} min"
        elif since and day and day < since:
            why_not = f"before {rules.get('since')}"
        elif until and day and day > until:
            why_not = f"after {rules.get('until')}"
        elif (since or until) and not day:
            why_not = "its date isn't known"
        (out if why_not else keep).append(dict(e, why_not=why_not) if why_not else e)
    order = {"most_viewed": lambda e: -(e.get("views") or 0), "longest": lambda e: -(e.get("duration") or 0),
             "shortest": lambda e: e.get("duration") or 1e9, "oldest": lambda e: -e["rank"]}
    if sort in order:
        keep.sort(key=order[sort])
    picked, rest = keep[:want], keep[want:]
    default = {"channel": "newest on the channel", "search": "top search result", "playlist": "in playlist order",
               "video": "the video you sent"}.get(kind, "first in the list")
    if kind == "discover":                                  # each keeps the search it came from as its reason
        for e in keep[:want]:
            e.setdefault("why", "")
        for e in keep[want:]:
            e["why_not"] = f"only {want} asked for"
        return keep[:want], keep[want:] + out
    for n, e in enumerate(picked, 1):
        bits = []
        if sort == "most_viewed":
            bits.append(f"most viewed #{n}" + (f" ({e['views']:,} views)" if e.get("views") else ""))
        elif sort == "longest":
            bits.append(f"longest #{n}")
        elif sort == "shortest":
            bits.append(f"shortest #{n}")
        elif sort == "oldest":
            bits.append(f"oldest #{n}")
        else:
            bits.append(default + (f" #{e['rank']}" if kind in ("channel", "search") else ""))
        if has:
            bits.append("title has " + " / ".join(f"“{w}”" for w in has if w in e["title"].lower()))
        if since or until:
            bits.append(f"from {e.get('date')}")
        if lo is not None or hi is not None:
            bits.append(f"{_minutes(e) or 0:.0f} min")
        e["why"] = ", ".join(bits)
    for e in rest:
        e["why_not"] = f"only {want} asked for"
    return picked, rest + out


def needs_dates(rules: dict) -> bool:
    return bool(rules.get("since") or rules.get("until"))


def add_dates(listing: list[dict], ydl_cls, base_opts: dict, cap: int, status) -> None:
    """A channel's quick list has no upload dates; a date rule needs them: read them one video at a time (newest
    first, at most `cap`)."""
    todo = [e for e in listing if not e.get("date")][:cap]
    with ydl_cls(dict(base_opts, skip_download=True)) as y:
        for n, e in enumerate(todo, 1):
            status(f"Reading upload dates: {n} of {len(todo)}…")
            try:
                info = y.extract_info(e["url"], download=False, process=False) or {}
                e["date"] = _date(info.get("upload_date")) or e.get("date")
                e["views"] = e.get("views") or info.get("view_count")
            except Exception:                               # noqa: BLE001
                continue


def candidate_thumbs(cands: list[dict], ydl_cls, base_opts: dict) -> None:
    """A small picture per candidate for the checklist, fetched by the computer (the phone never talks to YouTube)."""
    with ydl_cls(dict(base_opts)) as y:
        for e in cands:
            vid = str(e.get("id") or "")
            if not re.fullmatch(r"[\w-]{11}", vid):
                continue
            try:
                data = y.urlopen(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg").read(400_000)
                e["thumb"] = base64.b64encode(data).decode()
            except Exception:                               # noqa: BLE001
                pass


# ---------------------------------------------------------------------------------------------------------- fetch
def fetch(url: str, folder: Path, ydl_cls, base_opts: dict, height: int, max_seconds: int, max_bytes: int, prog=None):
    """(file, full info) for one video, video stream only (no audio, no merge needed), at most `height` lines."""
    stem = "scan_" + uuid.uuid4().hex
    h = int(height)
    fmt = (f"bv*[height<={h}][vcodec^=avc1]/bv*[height<={h}][ext=mp4]/bv*[height<={h}]/"
           f"b[height<={h}][vcodec^=avc1]/b[height<={h}]/wv*/w")

    def too_long(info, *, incomplete):
        if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
            return "a live or upcoming stream"
        d = info.get("duration")
        return "too long" if d and d > max_seconds else None
    def shown(d):
        if prog is None or d.get("status") != "downloading":
            return
        got = d.get("downloaded_bytes") or 0
        tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        sp = d.get("speed") or 0
        prog.step("fetch", "downloading", int(got / 2 ** 20), int(tot / 2 ** 20), key="fetch",
                  detail=f"{got / 2 ** 20:.0f} of {tot / 2 ** 20:.0f} MB" + (f" at {sp / 2 ** 20:.1f} MB/s" if sp else ""))
    opts = dict(base_opts, format=fmt, outtmpl=str(folder / (stem + ".%(ext)s")), noplaylist=True,
                max_filesize=max_bytes, match_filter=too_long,
                progress_hooks=list(base_opts.get("progress_hooks") or []) + [shown])
    info = None
    for attempt in range(3):                            # YouTube refuses some media links at random (HTTP 403):
        try:                                            # a fresh lookup gets fresh links
            with ydl_cls(opts) as y:
                info = y.extract_info(url, download=True)
            break
        except Exception as e:                          # noqa: BLE001
            for f in folder.glob(stem + ".*"):
                f.unlink(missing_ok=True)
            if attempt == 2 or "403" not in str(e):
                with _said():
                    raise
            time.sleep(2 + 3 * attempt)
    files = sorted(folder.glob(stem + ".*"))
    files = [f for f in files if not f.name.endswith((".part", ".ytdl"))]
    if not files:
        raise ScanError("it couldn't be fetched (private, members-only, a live stream, or longer than allowed)")
    return files[0], (info if isinstance(info, dict) else {})


# ------------------------------------------------------------------------------------------------- scenes, motion
def levels(scores: list[float], med: float, high: float, spike: float, med_pct: float = 50, high_pct: float = 90) -> list[str]:
    """low / medium / high per grid point, relative to THIS video (a handheld DIY clip changes 0.02 every 0.1 s at
    rest, a tripod talk 0.002): medium = above the video's `med_pct` percentile, high = above its `high_pct`
    percentile; `med` / `high` are floors so a nearly still video isn't all "high". A spike (`spike` times the local
    median, 2 s either side, while at least medium) is high too, so a sudden move in a calm shot counts."""
    out = []
    n = len(scores)
    if n:
        srt = sorted(scores)
        med = max(med, srt[min(n - 1, int(n * med_pct / 100))])
        high = max(high, srt[min(n - 1, int(n * high_pct / 100))])
    for k, s in enumerate(scores):
        lo, hi = max(0, k - 20), min(n, k + 21)
        win = sorted(scores[lo:hi])
        local = win[len(win) // 2] if win else 0.0
        if s >= high or (s >= med and local > 0 and s >= spike * local):
            out.append("high")
        elif s >= med:
            out.append("medium")
        else:
            out.append("low")
    return out


def sample_times(times: list[float], lv: list[str], starts: list[float], extra: list[float] = ()) -> list[dict]:
    """The sampling plan: every 1 s / 0.3 s / 0.1 s by motion level, plus every shot start and every `extra` time.
    [{"t", "level", "why"}] sorted by time, at most one per grid point."""
    plan: dict[int, dict] = {}
    last = -1e9
    for t, l in zip(times, lv):
        if t - last >= INTERVALS[l] - 1e-6:
            plan[round(t / STEP)] = {"t": t, "level": l, "why": "motion" if l != "low" else "steady"}
            last = t
    grid = {round(t / STEP): (t, l) for t, l in zip(times, lv)}
    for why, ts_ in (("shot", starts), ("near find", extra)):
        for t in ts_:
            k = round(t / STEP)
            if k in grid and k not in plan:
                plan[k] = {"t": grid[k][0], "level": grid[k][1], "why": why}
            elif k in plan and why == "shot":
                plan[k]["why"] = "shot"
    return [plan[k] for k in sorted(plan)]


def survey_pass(path: Path, cancel, every: float, on_batch, batch: int = 8, cut_threshold: float = 30.0,
                prog=None, stop=lambda: False, grid_s: float = STEP, min_gap: float = 1.0, every_frame: bool = False):
    """One decode of the whole video: motion on the 0.1 s grid (small grey copy), shot cuts (mean HSV change of a
    small copy, at least `min_gap` s apart) and a survey frame every `every` s plus the first frame of every shot, handed
    to `on_batch([(t, PIL or CardPic)])` `batch` at a time (the detector runs while this decodes the next ones).
    `grid_s`: how often a frame is taken out for motion and cuts. 0.1 s is needed only for the close looks of a moment;
    measured 12-21 on a 19-minute video it was most of the survey's 71 s, so a plain find passes its look spacing.
    `on_batch` None: shots and motion only, no frames are handed on.
    `every_frame`: a cut is a change between NEIGHBOURING frames (a moving camera changes as much in 0.1 s as a cut
    does); its time is that of the next grid frame, which shows the new shot.
    Returns (fps, duration, times, scores, cut times)."""
    import cv2
    cap = survey_capture(path)
    if not cap.isOpened():
        raise ScanError("The fetched video couldn't be opened.")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if not (1.0 <= fps <= 240.0):
        fps = 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    times, scores, cuts = [], [], [0.0]
    prev_g = prev_h = None
    next_t, next_look, i, pending = 0.0, 0.0, 0, []
    new_shot, last_cut = None, 0.0                          # a cut not yet on the grid; when the last one was
    try:
        while True:
            if not cap.grab():
                break
            t = i / fps
            i += 1
            on_grid = t + 1e-6 >= next_t
            if not on_grid and not every_frame:
                continue
            ok, fr = cap.retrieve()
            if not ok:
                continue
            hsv, g = _small(fr, on_grid)
            if (prev_h is not None and t - last_cut >= min_gap - 1e-6
                    and _change(hsv, prev_h, fr) > cut_threshold):
                new_shot = last_cut = t
            prev_h = hsv
            if not on_grid:
                continue
            scores.append(0.0 if prev_g is None else _change(g, prev_g, fr) / 255.0)
            cut, new_shot = new_shot is not None, None
            if cut:
                cuts.append(round(t, 2))
            prev_g = g
            times.append(round(t, 3))
            next_t += grid_s
            if on_batch is not None and (t + 1e-6 >= next_look or cut):
                pending.append((round(t, 2), to_pil(fr)))
                next_look = t + every
                if len(pending) >= batch:
                    on_batch(pending)
                    pending = []
            if prog is not None and total:
                prog.step("look", "surveying the video", min(i, total), total, key="survey",
                          detail=f"{ts(t)} of {ts(total / fps)}")
            if cancel.is_set():
                raise ScanError("Stopped.")
            if stop():
                break
        if new_shot is not None:                            # in the last frames, after the last grid point
            cuts.append(round(new_shot, 2))
        if pending:
            on_batch(pending)
    finally:
        cap.release()
    return fps, (i / fps if i else 0.0), times, scores, cuts


def read_windows(path: Path, want: list[float], fps: float, cancel, stop=lambda: False):
    """Yields (t, BGR frame) for each wanted time, in order, decoding only around them: wanted times more than 3 s
    apart start a new window, reached by seeking (a keyframe, then decoding up to the window)."""
    import cv2
    want = sorted(set(round(t, 2) for t in want))
    if not want:
        return
    windows, cur = [], [want[0]]
    for t in want[1:]:
        if t - cur[-1] > 3.0:
            windows.append(cur)
            cur = [t]
        else:
            cur.append(t)
    windows.append(cur)
    cap = Capture(path)
    try:
        for win in windows:
            start = max(0, int(win[0] * fps) - 1)
            cap.set(cv2.CAP_PROP_POS_FRAMES, start)
            i = start
            j = 0
            idx = [(max(0, int(round(t * fps))), t) for t in win]
            while j < len(idx):
                if not cap.grab():
                    break
                if i >= idx[j][0]:
                    ok, fr = cap.retrieve()
                    if ok:
                        yield idx[j][1], fr
                    j += 1
                    while j < len(idx) and idx[j][0] <= i:
                        j += 1
                i += 1
                if cancel.is_set():
                    raise ScanError("Stopped.")
                if stop():
                    return
    finally:
        cap.release()


def read_frames(path: Path, want: list[float], fps: float, cancel):
    """Yields (t, BGR frame) for each wanted time, in order, in one sequential pass (no seeking)."""
    idx = sorted({max(0, int(round(t * fps))): t for t in want}.items())
    if not idx:
        return
    cap = Capture(path)
    try:
        j, i = 0, 0
        while j < len(idx):
            if not cap.grab():
                break
            if i == idx[j][0]:
                ok, fr = cap.retrieve()
                if ok:
                    yield idx[j][1], fr
                j += 1
                while j < len(idx) and idx[j][0] <= i:
                    j += 1
            i += 1
            if cancel.is_set():
                raise ScanError("Stopped.")
    finally:
        cap.release()


def even_frames(path: Path, fps: float) -> bool:
    """True when frame number i is shown i / fps seconds in: only then does a seek by frame number land on that frame
    (with a variable frame rate it doesn't). Reads the packets' times, decodes nothing."""
    try:
        import av
        with av.open(str(path)) as c:
            st = c.streams.video[0]
            pts = sorted(p.pts for p in c.demux(st) if p.pts is not None)
            tb = float(st.time_base)
        return bool(pts) and all(abs((p - pts[0]) * tb - i / fps) < 0.5 / fps for i, p in enumerate(pts))
    except Exception:                                       # noqa: BLE001  (not known: read straight through)
        return False


# ------------------------------------------------------------------------------------------------------ detectors
class Detector:
    """Open-vocabulary detection: phrases in, boxes (0..1 of the frame) with the model's own scores out."""
    name = "?"
    th = 1.0                                                # the normal bar; a floor below it gives "maybes"

    def detect(self, images, phrases: list[str], floor: float | None = None) -> list[list[dict]]:
        raise NotImplementedError

    def close(self):
        import gc
        for k in list(vars(self)):
            setattr(self, k, None)
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:                                   # noqa: BLE001
            pass


class GroundingDino(Detector):
    """Measured 12-20 on the RTX 5080 (fp16), per picture: the model 57 ms at 800 pixels (the short side), 40 ms at
    640, 25 ms at 480; preparing a picture on the processor took another 20-25 ms and takes 2-5 ms on the card. One
    look at the whole frame at its native 1080 found NOTHING (the model was trained on 480-800): never go above 800.
    Four or more pictures a call are as fast per picture as sixteen and need a quarter of the memory."""
    name = "Grounding DINO"

    def __init__(self, repo: str, threshold: float, text_threshold: float, device: str, call_mpx: float = 6.0):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        self.proc = AutoProcessor.from_pretrained(repo)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(
            repo, torch_dtype=torch.float16 if device == "cuda" else torch.float32).to(device).eval()
        self.device, self.th, self.tth = device, threshold, text_threshold
        self.px = 800                                       # the short side a picture is searched at, unless told
        self.call_mpx = call_mpx                            # megapixels a call (the chat brain shares this card)
        self.prep = {"device": device} if device == "cuda" else {}     # pictures are resized and normalised on the card
        self.calls, self.images, self.seconds = 0, 0, 0.0   # how much it was asked to do (for the report)
        self.shape = None                                   # the size of the last call's pictures

    def _room(self) -> float:
        """Megapixels one call may hold right now. The chat brain (7.5 GB) and the picture engine share this card,
        and a call that doesn't fit makes Windows spill the card into ordinary memory: measured 12-20, one batch
        then took over two minutes. So the size of a call follows what is really free: about 0.7 GB a megapixel
        (measured), one gigabyte kept spare, never more than scan_call_mpx."""
        if self.device != "cuda":
            return self.call_mpx
        try:
            import torch
            free, _ = torch.cuda.mem_get_info()
            mine = torch.cuda.memory_reserved() - torch.cuda.memory_allocated()      # held by this process, reusable
            return max(0.8, min(self.call_mpx, ((free + mine) / 2 ** 30 - 1.0) / 0.75))
        except Exception:                                   # noqa: BLE001
            return self.call_mpx

    def _calls(self, images, px: int):
        """The pictures in groups the card holds at once: at most eight 640-pixel looks, five 800-pixel ones."""
        room = self._room()
        out, cur, used = [], [], 0.0
        for im in images:
            w, h = im.size
            mp = px * px * min(1.78, max(w, h) / max(1, min(w, h))) / 1e6
            if cur and used + mp > room:
                out.append(cur)
                cur, used = [], 0.0
            cur.append(im)
            used += mp
        return out + ([cur] if cur else [])

    def _read(self, out, input_ids, chunk, phrases, th, tth):
        res = self.proc.post_process_grounded_object_detection(
            out, input_ids, threshold=th, text_threshold=tth, target_sizes=[(im.height, im.width) for im in chunk])
        got = []
        for im, r in zip(chunk, res):
            hits = []
            labels = r.get("text_labels") or r.get("labels") or []
            for box, score, lab in zip(r["boxes"].tolist(), r["scores"].tolist(), labels):
                phrase = _match_phrase(str(lab), phrases)
                if phrase:
                    hits.append({"phrase": phrase, "score": float(score), "box": _norm(box, im)})
            got.append(hits)
        return got

    def detect(self, images, phrases, floor=None, px=None):
        """Hits at the normal bar. With `floor` (below the bar) the boxes scored between the two come back too,
        marked "maybe": worth a closer look, never a find by themselves. `px`: the short side the pictures are
        searched at (the long side follows, up to 16:9); a picture is never searched above 800."""
        import torch
        t0 = time.monotonic()
        px = max(224, min(800, int(px or self.px)))
        size = {"shortest_edge": px, "longest_edge": int(px * 1.78) + 1}
        words = [p.lower().strip().rstrip(".") for p in phrases]
        found = []
        for chunk in self._calls(images, px):
            text = [words] * len(chunk)
            try:
                inputs = self.proc(images=[im.t if isinstance(im, CardPic) else im for im in chunk], text=text,
                                   return_tensors="pt", size=size, **self.prep)
            except (TypeError, ValueError):
                if not self.prep:
                    raise
                self.prep = {}                              # this processor prepares pictures on the CPU only
                inputs = self.proc(images=[im.convert("RGB") for im in chunk], text=text, return_tensors="pt", size=size)
            inputs = inputs.to(self.device)
            if "pixel_values" in inputs and self.device == "cuda":
                inputs["pixel_values"] = inputs["pixel_values"].half()
                shape = tuple(inputs["pixel_values"].shape)
                if shape != self.shape:                     # another size of picture: the last size's memory goes back
                    torch.cuda.empty_cache()                # first, or the two pile up on a card the brain shares
                    self.shape = shape
            with torch.inference_mode():
                out = self.model(**inputs)
            sure = self._read(out, inputs.input_ids, chunk, phrases, self.th, self.tth)
            if floor is not None and 0 < floor < self.th:
                low = self._read(out, inputs.input_ids, chunk, phrases, floor, min(self.tth, floor))
                for hits, faint in zip(sure, low):
                    hits += [dict(h, maybe=True) for h in faint if h["score"] < self.th]
            found += sure
            out = inputs = None
            self.calls += 1
        self.images += len(images)
        self.seconds += time.monotonic() - t0
        return found


def _norm(box, im) -> list[float]:
    x1, y1, x2, y2 = box
    return [round(max(0.0, min(1.0, v)), 4) for v in (x1 / im.width, y1 / im.height, x2 / im.width, y2 / im.height)]


def _match_phrase(label: str, phrases: list[str]) -> str | None:
    """Grounding DINO returns the words of the prompt it matched; map them back to the phrase asked for: the one
    sharing the most words and, between phrases sharing as many ("dog" and "dog collar" for the label "dog"), the
    one closest to the label."""
    label = label.lower().strip()
    if not label:
        return phrases[0] if len(phrases) == 1 else None
    got = set(re.findall(r"\w+", label))
    best, score = None, 0.0
    for p in phrases:
        words = set(re.findall(r"\w+", p.lower()))
        hit = len(words & got)
        if hit and hit + hit / len(words | got) > score:
            best, score = p, hit + hit / len(words | got)
    return best


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def nms(hits: list[dict], thr: float = 0.5) -> list[dict]:
    keep: list[dict] = []
    for h in sorted(hits, key=lambda x: -x["score"]):
        if all(h["phrase"] != k["phrase"] or iou(h["box"], k["box"]) < thr for k in keep):
            keep.append(h)
    return keep


def tiles(im, grid: int, overlap: float = 0.2):
    """(crop, (x0, y0, w, h) in 0..1) for a grid x grid set of overlapping tiles."""
    W, H = im.size
    tw, th = W / grid, H / grid
    out = []
    for gy in range(grid):
        for gx in range(grid):
            x0 = max(0.0, gx * tw - overlap * tw)
            y0 = max(0.0, gy * th - overlap * th)
            x1 = min(W, (gx + 1) * tw + overlap * tw)
            y1 = min(H, (gy + 1) * th + overlap * th)
            out.append((im.crop((int(x0), int(y0), int(x1), int(y1))), (x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H)))
    return out


# --------------------------------------------------------------------------------------- where to look (zoom)
# 12-20: the zoom goes on the thing asked for, the full frame is searched as well, and zooms are not limited:
# ANY thing is looked for in the whole frame, in zoomed tiles of the whole frame, and in a crop around
# every spot where it shows even faintly (see detect_many). On top of that, a thing that is on or in something else
# gets an ANCHOR as a hint: shoes at a person's feet, glasses on a face, keys in a hand, a tag on a dog, a plate on a
# car. The anchor is found in the same detector pass and the right part of it is enlarged and searched. The brain
# names the anchor per scan and may name anything; the word table below is only the fallback when it gives no
# usable answer. An anchor adds a look, it never takes one away.
ANCHOR_PHRASE = {"person": "person", "face": "face", "hand": "hand"}
ANCHOR_RIVALS = {"person": ["person", "arm", "leg", "clothing"], "face": ["face", "skin", "hair"],
                 "hand": ["hand", "arm", "sleeve", "finger"]}
ZOOM_MIN_SCORE = 0.38           # in a crop the bar is higher than on the whole frame (0.30)
ZOOM_MAX_AREA = 0.6             # a find covering more of the crop than this is the anchor itself
REGIONS = {                     # part of a PERSON box, as (top, bottom) fractions of its height; full width
    "head": (0.0, 0.22), "upper body": (0.08, 0.6), "torso": (0.15, 0.62), "arms": (0.15, 0.7),
    "waist": (0.38, 0.68), "legs": (0.45, 1.0), "lower body": (0.48, 1.0), "feet": (0.78, 1.0),
    "whole": (0.0, 1.0)}
PARTS = {                       # part of ANY OTHER anchor's box, as (left, top, right, bottom) fractions
    "whole": (0.0, 0.0, 1.0, 1.0), "top": (0.0, 0.0, 1.0, 0.55), "middle": (0.0, 0.25, 1.0, 0.75),
    "bottom": (0.0, 0.45, 1.0, 1.0), "left": (0.0, 0.0, 0.55, 1.0), "right": (0.45, 0.0, 1.0, 1.0),
    "front": (0.0, 0.0, 1.0, 1.0), "back": (0.0, 0.0, 1.0, 1.0)}
NO_ANCHOR = {"", "none", "no", "nothing", "null", "n/a", "whole", "frame", "picture", "scene", "background",
             "anywhere", "everywhere"}
ANCHOR_SAME = {"hands": "hand", "faces": "face", "people": "person", "persons": "person"}


def anchor_phrase(anchor: str) -> str:
    """The words the detector is asked for to find an anchor: a body anchor's own, or the anchor itself."""
    return ANCHOR_PHRASE.get(anchor, anchor)


def _head_word(words: str) -> str:
    w = (re.findall(r"[a-z]+", words.lower()) or [""])[-1]
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _own_anchor(anchor: str, phrase: str) -> str | None:
    """An anchor the brain named in its own words ("dog" for a collar tag, "car" for a licence plate), cleaned. None
    when it can't be used: not one to three plain words, or the thing itself or a kind of it ("car" for "red car":
    zooming into the thing to find the thing finds only "the anchor")."""
    a = re.sub(r"\s+", " ", str(anchor).lower().strip())
    a = re.sub(r"^(a|an|the|each|every|his|her|their|my|your)\s+", "", a)
    if not re.fullmatch(r"[a-z][a-z' -]{1,30}", a) or len(a.split()) > 3:
        return None
    if _head_word(a) == _head_word(phrase) or a == phrase.lower().strip():
        return None
    return a


def zoom_note(anchor: str, region: str) -> str:
    """Plain words for the card: where the extra zoom for a thing goes."""
    if anchor == "none":
        return "the whole picture, zoomed tiles, and a closer look wherever it shows faintly"
    if anchor == "person":
        return "also zooming into each person" + ("" if region == "whole" else f"'s {region}")
    return f"also zooming into each {anchor}" + ("" if region in ("whole", anchor) else f" ({region})")


ZOOM_WORDS = [                  # (words, anchor, region): first match wins. ONLY the fallback for a brain that gives no plan.
    (r"freckle|mole|scar|wrinkle|eye|eyebrow|eyelash|lip|lipstick|makeup|nose|teeth|tooth|beard|moustache|mustache|"
     r"glasses|sunglasses|earring|ear|piercing|face mask|mask|cheek|chin|forehead|tattoo on (his|her|the) face", "face", "face"),
    (r"hat|cap|beanie|helmet|hair|headband|hijab|headphones|earbuds", "person", "head"),
    (r"shoe|shoes|sneaker|boot|sandal|heel|slipper|sock|shoelace|lace|ankle|foot|feet|toe", "person", "feet"),
    (r"pants|trousers|jeans|shorts|skirt|leggings|tights|knee", "person", "legs"),
    (r"necklace|tie|bow tie|scarf|collar|lanyard|badge|logo", "person", "upper body"),
    (r"shirt|t-shirt|tee|top|blouse|sweater|jumper|hoodie|jacket|coat|vest|dress|bra|bikini top|uniform", "person", "torso"),
    (r"belt|buckle|waistband", "person", "waist"),
    (r"ring|watch|bracelet|glove|nail|fingernail|keys?|phone|wallet|lighter|cigarette|pen|knife|cup|mug|"
     r"bottle|remote|card|coin", "hand", "hand"),
]

ZOOM_SYSTEM = (
    "You plan where a computer should zoom in on video frames to find things, small ones above all. The computer "
    "always searches the whole frame anyway; you add a hint. For each thing listed, name its anchor: the larger "
    "thing it is on, in, held by or part of, which is easier to find first and is then zoomed into. Use what you "
    "know about bodies, clothing, animals, vehicles, rooms, tools and objects. Worn or carried: shoes, socks and "
    "laces are at a person's feet; pants and skirts on the legs; shirts, tops, coats on the torso; ties and necklaces "
    "on the upper body; hats and hair on the head; glasses, earrings, freckles, makeup on the face; rings, watches, "
    "keys and hand tools in a hand. On other things: a collar or a tag is on a dog; a licence plate, wheel or badge "
    "is on a car; a sticker or a key is on a laptop; a knob is on a door or a stove; a label is on a bottle; a "
    "screw is on a switch plate. A thing that stands by itself or is large (a fishing pole on a dock, a car, a dog, "
    "a lake) has no anchor: none. Anchors: person, face, hand, none, or any other thing named in one or two plain "
    "words (never the thing itself or a kind of it). Regions for person: head, upper body, torso, arms, waist, legs, "
    "lower body, feet, whole. For face or hand the region is face or hand. For any other anchor: whole, top, middle, "
    "bottom, left, right. For none it is whole. Reply with only JSON: "
    "{\"thing\": {\"anchor\": \"...\", \"region\": \"...\"}, ...}")


def zoom_table(phrase: str) -> tuple[str, str]:
    for words, anchor, region in ZOOM_WORDS:
        if re.search(r"\b(" + words + r")s?\b", phrase.lower()):
            return anchor, region
    return "none", "whole"


def plan_zoom(phrases: list[str], ask_text) -> dict[str, tuple[str, str]]:
    """{phrase: (anchor, region)}. The brain's plan where it is usable (any anchor it names), the table otherwise."""
    plan = {ph: zoom_table(ph) for ph in phrases}
    try:
        d = parse_json(ask_text(ZOOM_SYSTEM, "Things: " + "; ".join(phrases)) or "") or {}
    except Exception:                                       # noqa: BLE001
        d = {}
    said = {str(k).lower().strip(): v for k, v in d.items() if isinstance(v, dict)}
    for ph in phrases:
        got = said.get(ph.lower().strip())
        if not got:
            continue
        anchor = str(got.get("anchor") or "").lower().strip()
        anchor = ANCHOR_SAME.get(anchor, anchor)
        region = str(got.get("region") or "").lower().strip()
        if anchor == "person":
            if region in REGIONS:
                plan[ph] = ("person", region)
        elif anchor in ("face", "hand"):
            plan[ph] = (anchor, anchor)
        elif anchor in NO_ANCHOR:
            plan[ph] = ("none", "whole")
        else:
            own = _own_anchor(anchor, ph)
            if own:
                plan[ph] = (own, region if region in PARTS else "whole")
    return plan


def _zoom_boxes(anchor_box, anchor: str, region: str, pad: float = 0.15) -> list[float]:
    """The part of an anchor's box to zoom into (0..1 of the frame), padded so an edge case (a shoe half out of the
    person box) still fits."""
    x1, y1, x2, y2 = anchor_box
    w, h = x2 - x1, y2 - y1
    if anchor == "person":
        top, bot = REGIONS.get(region, (0.0, 1.0))
        y1, y2 = y1 + top * h, y1 + bot * h
        h = y2 - y1
    elif anchor not in ANCHOR_PHRASE and region in PARTS:   # any other anchor: a half or the middle of its box
        fx0, fy0, fx1, fy1 = PARTS[region]
        x1, x2 = x1 + fx0 * w, x1 + fx1 * w
        y1, y2 = y1 + fy0 * h, y1 + fy1 * h
        w, h = x2 - x1, y2 - y1
    return [max(0.0, x1 - pad * w), max(0.0, y1 - pad * h), min(1.0, x2 + pad * w), min(1.0, y2 + pad * h)]


def _thing_crop(im, box, k: float = 4.0, min_px: int = 160, out_px: int = 800):
    """A square crop centred on `box` (0..1), `k` times its larger side (so the thing fills about a quarter of it
    each way and its surroundings stay in view), enlarged to `out_px`. (crop, its place in the frame as 0..1)."""
    W, H = im.size
    bw, bh = (box[2] - box[0]) * W, (box[3] - box[1]) * H
    side = min(max(max(bw, bh) * k, min_px), min(W, H))
    if side < 8:
        return None, None
    cx, cy = (box[0] + box[2]) / 2 * W, (box[1] + box[3]) / 2 * H
    x0 = int(min(max(0, cx - side / 2), W - side))
    y0 = int(min(max(0, cy - side / 2), H - side))
    side = int(side)
    crop = im.crop((x0, y0, x0 + side, y0 + side))
    if side < out_px:
        crop = crop.resize((out_px, out_px))
    return crop, [x0 / W, y0 / H, (x0 + side) / W, (y0 + side) / H]


def detect_frame(det: Detector, im, phrases: list[str], grid: int, avoid: list[str] = (),
                 where: dict | None = None, max_anchors: int = 4) -> list[dict]:
    return detect_many(det, [im], phrases, grid, avoid, where, max_anchors)[0]


def _chunks(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _kept(hs: list[dict], phrases: list[str]) -> list[dict]:
    """The finds left once doubles are merged and whatever a look-alike out-scores in the same place is dropped."""
    hs = nms(hs)
    others = [h for h in hs if h["phrase"] not in phrases]
    return [h for h in hs if h["phrase"] in phrases
            and not any(iou(o["box"], h["box"]) > 0.5 and o["score"] >= h["score"] for o in others)]


def detect_many(det: Detector, ims: list, phrases: list[str], grid: int, avoid: list[str] = (),
                where: dict | None = None, max_anchors: int = 2, batch: int = 8, tiles_for_all: bool = True,
                maybe: float = 0.0, max_maybes: int = 3, sure: float = 0.0, whole_px: int = 800,
                tile_ok: list | None = None, prior: list | None = None, weak_out: list | None = None
                ) -> list[list[dict]]:
    """Hits per image. Nothing limits where a thing may be found; the looks go from coarse to fine, and a thing
    already found clearly in a frame (a score of `sure` or better; 0 = never clear enough) gets no finer look in
    that frame, which is what keeps this fast:

    1. Every whole frame at `whole_px` (big and medium things show best small: measured, a 640-pixel look found a
       hand-held screwdriver in more frames than an 800-pixel one, in three quarters of the time), with every
       anchor the plan names asked in the same call.
    2. Anchor zoom, a hint: for a thing the plan puts on or in something (shoes at a person's feet, a tag on a dog),
       the right part of each anchor found is cut out at full resolution, enlarged and searched. In a crop the
       anchor is asked too and wins its own place, the bar is higher, and a "find" filling most of the crop is the
       anchor itself.
    3. Zoomed tiles of the whole frame (grid x grid, overlapping, at the video's own resolution: small things) for
       every thing still open, anchored or not (`tiles_for_all` off: an anchored thing gets tiles only in frames
       where its anchor isn't seen). `tile_ok`: per image, the things that may be tiled (None = all).
    4. Zoom on the thing itself: wherever the whole frame or a tile shows it only faintly (scored between `maybe`
       and the normal bar; at most `max_maybes` spots a frame), a crop around that spot is enlarged and searched
       again, and it counts when the closer look finds it right there.
    0. Following (`prior`: per image, where each thing was seen in the looks just before and after): a crop around
       that place is searched first. A thing found there is done for this frame; a frame where every thing was
       followed gets no other look at all. Lost there: the full search below, as if nothing were known.
    Look-alikes (`avoid`) are asked alongside; a box one out-scores in the same place is dropped. Anchors and
    look-alikes are never returned. `weak_out` (a list): gets, per image, the things that showed only faintly or lost
    their place to a look-alike and were not found: the frames worth a thorough look."""
    where = where or {}
    look = list(phrases) + [a for a in avoid if a not in phrases]
    anchors_needed = sorted({where[p][0] for p in phrases if where.get(p, ("none",))[0] != "none"})
    ask = look + [anchor_phrase(a) for a in anchors_needed if anchor_phrase(a) not in look]
    floor = maybe if 0 < maybe < getattr(det, "th", 0.0) else None
    sized = hasattr(det, "px")                              # a finder that takes the size and the floor per call
    followed: list[set] = [set() for _ in ims]
    follow_hits: list[list[dict]] = [[] for _ in ims]
    if prior is not None and sized:
        track: dict[str, list] = {}                         # phrase -> [(image index, crop, zoom box)]
        for k, im in enumerate(ims):
            for ph, boxes in (prior[k] or {}).items():
                if ph not in phrases or not boxes:
                    continue
                around = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                          max(b[2] for b in boxes), max(b[3] for b in boxes)]
                crop, zb = _thing_crop(im, around, k=2.5, min_px=320)
                if crop is not None:
                    track.setdefault(ph, []).append((k, crop, zb))
        for ph, todo in track.items():
            words = [ph] + [a for a in avoid if a != ph]
            for chunk in _chunks(todo, batch):
                res = det.detect([c for _, c, _ in chunk], words, None, 800)
                for (k, _, zb), got in zip(chunk, res):
                    w, h = zb[2] - zb[0], zb[3] - zb[1]
                    others = [f for f in got if f["phrase"] != ph]
                    for f in sorted((f for f in got if f["phrase"] == ph), key=lambda f: -f["score"]):
                        b = f["box"]
                        if f["score"] < ZOOM_MIN_SCORE or (b[2] - b[0]) * (b[3] - b[1]) > 0.9:
                            continue
                        if any(iou(o["box"], b) > 0.4 and o["score"] >= f["score"] for o in others):
                            continue                        # a look-alike wins that place
                        follow_hits[k].append({"phrase": ph, "score": f["score"], "zoom": "followed",
                                               "box": [round(zb[0] + b[0] * w, 4), round(zb[1] + b[1] * h, 4),
                                                       round(zb[0] + b[2] * w, 4), round(zb[1] + b[3] * h, 4)]})
                        followed[k].add(ph)
                        break

    def see(pics, words, px=None, faint=True):
        if not sized:
            return det.detect(pics, words)
        return det.detect(pics, words, floor if faint else None, px)

    def still_open(k) -> set:
        clear = set(followed[k])
        if sure > 0:
            clear |= {h["phrase"] for h in _kept(hits[k], phrases) if h["score"] >= sure}
        return {ph for ph in phrases if ph not in clear}

    first: list[list[dict]] = [[] for _ in ims]
    todo_whole = [k for k in range(len(ims)) if set(phrases) - followed[k]]     # every thing followed: no other look
    for chunk in _chunks(todo_whole, batch):
        for k, got in zip(chunk, see([ims[k] for k in chunk], ask, whole_px)):
            first[k] = got
    maybes = [[h for h in f if h.get("maybe") and h["phrase"] in phrases and h["phrase"] not in followed[k]]
              for k, f in enumerate(first)]
    first = [[h for h in f if not h.get("maybe")] for f in first]
    hits = [[h for h in f if h["phrase"] in look] + follow_hits[k] for k, f in enumerate(first)]
    found = [{a: sorted([h for h in f if h["phrase"] == anchor_phrase(a) and h["score"] >= 0.3],
                        key=lambda h: -(h["box"][2] - h["box"][0]) * (h["box"][3] - h["box"][1]))[:max_anchors]
              for a in anchors_needed} for f in first]
    open1 = [still_open(k) for k in range(len(ims))]
    tiled: list[set] = [set() for _ in ims]
    for ph in phrases:
        anchor, region = where.get(ph, ("none", "whole"))
        if anchor == "none" or tiles_for_all:
            for k in range(len(ims)):
                tiled[k].add(ph)
        if anchor == "none":
            continue
        crops = []                                          # (image index, crop, zoom box)
        for k, im in enumerate(ims):
            if ph not in open1[k]:
                continue                                    # found clearly in the whole frame already
            mine = []
            for h in found[k].get(anchor, []):
                zb = _zoom_boxes(h["box"], anchor, region)
                W, H = im.size
                px = [int(zb[0] * W), int(zb[1] * H), int(zb[2] * W), int(zb[3] * H)]
                if px[2] - px[0] < 8 or px[3] - px[1] < 8:
                    continue
                crop = im.crop(px)
                scale = max(1.0, 800 / max(crop.size))
                mine.append((k, crop.resize((int(crop.width * scale), int(crop.height * scale))), zb))
            if mine:
                crops += mine
            else:
                tiled[k].add(ph)                            # its anchor isn't in this frame: tiles, whatever the setting
        rivals = ANCHOR_RIVALS.get(anchor, [anchor])        # the anchor itself competes for its own place in the crop
        words = [ph] + [a for a in avoid if a != ph] + [r for r in rivals if r != ph and r not in avoid]
        for chunk in _chunks(crops, batch):
            res = see([c for _, c, _ in chunk], words, 800, faint=False)
            for (k, _, zb), got in zip(chunk, res):
                w, h = zb[2] - zb[0], zb[3] - zb[1]
                others = [f for f in got if f["phrase"] != ph]
                for f in got:
                    b = f["box"]
                    if f["phrase"] == ph:
                        if f["score"] < ZOOM_MIN_SCORE or (b[2] - b[0]) * (b[3] - b[1]) > ZOOM_MAX_AREA:
                            continue
                        if any(iou(o["box"], b) > 0.4 and o["score"] >= f["score"] for o in others):
                            continue
                    elif f["phrase"] not in look:
                        continue
                    hits[k].append(dict(f, box=[round(zb[0] + b[0] * w, 4), round(zb[1] + b[1] * h, 4),
                                                round(zb[0] + b[2] * w, 4), round(zb[1] + b[3] * h, 4)],
                                        zoom=f"{anchor}:{region}"))
    if grid >= 2:
        tile_jobs = []                                      # (image index, tile, where)
        for k, im in enumerate(ims):
            tiled[k] &= still_open(k)                       # found clearly by now: no tiles for it in this frame
            if tile_ok is not None and tile_ok[k] is not None:
                tiled[k] &= set(tile_ok[k])
            if tiled[k]:
                tile_jobs += [(k, c, xywh) for c, xywh in tiles(im, grid)]
        for chunk in _chunks(tile_jobs, batch):
            words = sorted(set().union(*(tiled[k] for k, _, _ in chunk)))
            native = min(min(c.size) for _, c, _ in chunk)  # a tile is searched at the video's own resolution
            res = see([c for _, c, _ in chunk], words + [a for a in avoid if a not in words], native)
            for (k, _, (x0, y0, w, h)), got in zip(chunk, res):
                for f in got:
                    if f["phrase"] not in tiled[k] and (f.get("maybe") or f["phrase"] not in avoid):
                        continue
                    b = f["box"]
                    moved = dict(f, box=[round(x0 + b[0] * w, 4), round(y0 + b[1] * h, 4),
                                         round(x0 + b[2] * w, 4), round(y0 + b[3] * h, 4)], tile=True)
                    (maybes[k] if f.get("maybe") else hits[k]).append(moved)
    if floor:                                               # 4. zoom on the thing itself, wherever it shows faintly
        jobs: dict[str, list] = {}                          # phrase -> [(image index, crop, zoom box, the faint box)]
        for k, im in enumerate(ims):
            there = [h for h in hits[k] if h["phrase"] in phrases]
            picked: list[dict] = []
            for m in sorted(maybes[k], key=lambda h: -h["score"]):
                if len(picked) >= max_maybes:
                    break
                if any(o["phrase"] == m["phrase"] and iou(o["box"], m["box"]) > 0.3 for o in there + picked):
                    continue                                # found there already, or the same spot twice
                crop, zb = _thing_crop(im, m["box"])
                if crop is not None:
                    picked.append(m)
                    jobs.setdefault(m["phrase"], []).append((k, crop, zb, m["box"]))
        for ph, todo in jobs.items():
            words = [ph] + [a for a in avoid if a != ph]
            for chunk in _chunks(todo, batch):
                res = see([c for _, c, _, _ in chunk], words, 800, faint=False)
                for (k, _, zb, spot), got in zip(chunk, res):
                    w, h = zb[2] - zb[0], zb[3] - zb[1]
                    others = [f for f in got if f["phrase"] != ph]
                    for f in got:
                        b = f["box"]
                        if f["phrase"] != ph or f["score"] < ZOOM_MIN_SCORE:
                            continue
                        if (b[2] - b[0]) * (b[3] - b[1]) > ZOOM_MAX_AREA:
                            continue                        # it fills the crop: the surroundings, not the thing
                        if any(iou(o["box"], b) > 0.4 and o["score"] >= f["score"] for o in others):
                            continue                        # a look-alike wins that place
                        box = [round(zb[0] + b[0] * w, 4), round(zb[1] + b[1] * h, 4),
                               round(zb[0] + b[2] * w, 4), round(zb[1] + b[3] * h, 4)]
                        cx, cy = _center(spot)
                        if iou(box, spot) < 0.1 and not (box[0] <= cx <= box[2] and box[1] <= cy <= box[3]):
                            continue                        # something else in the crop, not the faint spot
                        hits[k].append({"phrase": ph, "score": f["score"], "box": box, "zoom": "thing"})
    out = [_kept(hs, phrases) for hs in hits]
    if weak_out is not None:
        for k in range(len(ims)):
            got = {h["phrase"] for h in out[k]}
            weak_out.append(({h["phrase"] for h in hits[k] if h["phrase"] in phrases}
                             | {m["phrase"] for m in maybes[k]}) - got)
    return out


def _detect_tiled(det: Detector, im, phrases: list[str], grid: int) -> list[dict]:
    hits = det.detect([im], phrases)[0]
    if grid >= 2:
        crops = tiles(im, grid)
        res = det.detect([c for c, _ in crops], phrases)
        for (_, (x0, y0, w, h)), found in zip(crops, res):
            for f in found:
                b = f["box"]
                hits.append(dict(f, box=[round(x0 + b[0] * w, 4), round(y0 + b[1] * h, 4),
                                         round(x0 + b[2] * w, 4), round(y0 + b[3] * h, 4)], tile=True))
    return nms(hits)


# ------------------------------------------------------------------------------------------------ tracks, events
def appearances(frames: list[dict], phrase: str, gap: float) -> dict:
    """Where `phrase` is seen: per frame the best box, and the stretches it stays in view (gaps under `gap` s are
    bridged: the frames between were not sampled, or it was briefly hidden)."""
    seen = []
    for f in frames:
        best = max((h for h in f["hits"] if h["phrase"] == phrase), key=lambda h: h["score"], default=None)
        if best:
            seen.append({"t": f["t"], "box": best["box"], "score": round(best["score"], 3)})
    stretches = []
    for s in seen:
        if stretches and s["t"] - stretches[-1][1] <= gap:
            stretches[-1][1] = s["t"]
        else:
            stretches.append([s["t"], s["t"]])
    return {"phrase": phrase, "frames": seen, "stretches": [[round(a, 2), round(b, 2)] for a, b in stretches],
            "first_seen": seen[0]["t"] if seen else None, "last_seen": seen[-1]["t"] if seen else None}


def _center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def event_candidates(app: dict, motion_at, k: int, ordered: bool = False, kind: str = "") -> list[float]:
    """Moments worth showing the brain for an event about this object: where it stops moving (put down), starts
    moving (picked up), appears or disappears, and where the scene moves most near it. Best first, at most k."""
    fr = app["frames"]
    cands: list[tuple[float, float]] = []
    for a, b in app["stretches"]:
        if kind == "down":                                  # put down: where it stops being seen comes before all else,
            after = _stillness(app, b)                      # resting or out of sight afterwards before still carried
            cands.append((0.5, a))
            cands.append((100.0 * {"still": 1.0, "unseen": 0.9, "moving": 0.4}[after], b))
        elif kind == "up":                                  # picked up: where it starts being seen comes first
            cands.append((100.0, a))
            cands.append((0.5, b))
        else:
            cands.append((2.0, a))
            cands.append((1.5, b))
    for i in range(1, len(fr) - 1):
        (x0, y0), (x1, y1), (x2, y2) = _center(fr[i - 1]["box"]), _center(fr[i]["box"]), _center(fr[i + 1]["box"])
        dt1 = max(0.05, fr[i]["t"] - fr[i - 1]["t"])
        dt2 = max(0.05, fr[i + 1]["t"] - fr[i]["t"])
        v_in = math.hypot(x1 - x0, y1 - y0) / dt1
        v_out = math.hypot(x2 - x1, y2 - y1) / dt2
        change = abs(v_in - v_out)
        if change > 0.05:
            cands.append((3.0 * change + motion_at(fr[i]["t"]) * 20, fr[i]["t"]))
    cands.sort(key=lambda c: -c[0])
    out: list[float] = []
    for _, t in cands:
        if all(abs(t - u) > 1.5 for u in out):
            out.append(t)
        if len(out) >= k:
            break
    return out if ordered else sorted(out)


VERIFY_SYSTEM = (
    "You check whether an object is really in a picture. The picture is a close-up cut from a video frame; the "
    "yellow box marks what a detector thinks is the object. Detectors often confuse similar-looking things and "
    "ignore details, so check every detail in the name (colour, pattern, style, brand, whose it is when that shows). "
    "First say exactly what is in the box, then whether it is the named object itself, with those details, not "
    "something that only looks like it. Reply with only JSON: "
    "{\"what_it_is\": \"what is actually in the box\", \"is_it\": true or false, \"confidence\": 0.0 to 1.0}")
# With learning on (off by default, see scan()): the same, plus a short name for what it really is.
VERIFY_NAME_SYSTEM = VERIFY_SYSTEM.replace(
    "{\"what_it_is\": \"what is actually in the box\", ",
    "{\"what_it_is\": \"what is actually in the box\", \"name\": \"its plain name in one to three words\", ")

LOOKALIKE_SYSTEM = (
    "List things a computer vision detector could mistake for the named object in a video. Reply with only a "
    "JSON list of up to 5 short object names, no explanations.")


def lookalikes(phrase: str, ask_text) -> list[str]:
    try:
        raw = ask_text(LOOKALIKE_SYSTEM, f"The object: {phrase}") or ""
        a, b = raw.find("["), raw.rfind("]")
        items = json.loads(raw[a:b + 1]) if 0 <= a < b else []
    except Exception:                                       # noqa: BLE001
        return []
    out = []
    for x in items if isinstance(items, list) else []:
        x = str(x).strip().lower()[:40]
        if x and x != phrase.lower() and phrase.lower() not in x and x not in out:
            out.append(x)
    return out[:5]


def verify_crop(im, box, pad: float = 1.5):
    """The box enlarged `pad` times each way (some context), box drawn, upscaled so a small object is big."""
    from PIL import ImageDraw
    W, H = im.size
    bw, bh = (box[2] - box[0]) * W, (box[3] - box[1]) * H
    cx, cy = (box[0] + box[2]) / 2 * W, (box[1] + box[3]) / 2 * H
    side = max(bw, bh) * (1 + 2 * pad)
    side = max(side, 96)
    x0, y0 = max(0, cx - side / 2), max(0, cy - side / 2)
    x1, y1 = min(W, cx + side / 2), min(H, cy + side / 2)
    crop = im.convert("RGB").crop((int(x0), int(y0), int(x1), int(y1)))
    scale = 768 / max(crop.size)
    crop = crop.resize((max(1, int(crop.width * scale)), max(1, int(crop.height * scale))))
    d = ImageDraw.Draw(crop)
    d.rectangle([(box[0] * W - x0) * scale, (box[1] * H - y0) * scale, (box[2] * W - x0) * scale,
                 (box[3] * H - y0) * scale], outline=(255, 210, 0), width=3)
    return crop


# ------------------------------------------------------------------------------------------------------- pictures
def to_pil(bgr):
    if isinstance(bgr, CardPic):                            # it stays on the card
        return bgr
    from PIL import Image
    return Image.fromarray(bgr[:, :, ::-1].copy())


def jpeg_b64(im, px: int, quality: int = 82) -> str:
    im = im.copy()
    im.thumbnail((px, px))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def draw_boxes(im, hits: list[dict], caption: str = ""):
    from PIL import ImageDraw
    im = im.convert("RGB").copy()
    d = ImageDraw.Draw(im)
    W, H = im.size
    lw = max(2, W // 300)
    for h in hits:
        b = h["box"]
        d.rectangle([b[0] * W, b[1] * H, b[2] * W, b[3] * H], outline=(255, 210, 0), width=lw)
        d.text((b[0] * W + 3, max(0, b[1] * H - 12)), f"{h['phrase']} {h['score']:.2f}", fill=(255, 210, 0))
    if caption:
        d.rectangle([0, 0, W, 16], fill=(0, 0, 0))
        d.text((4, 2), caption, fill=(255, 255, 255))
    return im


def strip(frames: list[tuple[float, object]], crop_box: list[float] | None, cell: int = 512):
    """A row-major grid of frames (time written on each), cropped around `crop_box` (0..1) enlarged so the hands
    and the surface around the object stay in view. One picture, because the brain takes one image per question."""
    from PIL import Image, ImageDraw
    cols = 3
    rows = math.ceil(len(frames) / cols)
    sheet = Image.new("RGB", (cols * cell, rows * cell), (0, 0, 0))
    for n, (t, im) in enumerate(frames):
        im = im.convert("RGB")
        if crop_box:
            W, H = im.size
            cx, cy = (crop_box[0] + crop_box[2]) / 2 * W, (crop_box[1] + crop_box[3]) / 2 * H
            side = max((crop_box[2] - crop_box[0]) * W, (crop_box[3] - crop_box[1]) * H) * 4
            side = min(max(side, 0.35 * min(W, H)), min(W, H))
            x0 = min(max(0, cx - side / 2), W - side)
            y0 = min(max(0, cy - side / 2), H - side)
            im = im.crop((int(x0), int(y0), int(x0 + side), int(y0 + side)))
        im.thumbnail((cell, cell))
        x, y = (n % cols) * cell, (n // cols) * cell
        sheet.paste(im, (x + (cell - im.width) // 2, y + (cell - im.height) // 2))
        d = ImageDraw.Draw(sheet)
        d.rectangle([x, y, x + 110, y + 18], fill=(0, 0, 0))
        d.text((x + 4, y + 3), f"#{n + 1}  {ts(t)}", fill=(255, 255, 255))
    return sheet


def contact_sheet(items: list[tuple[str, object]], cols: int = 4, cell: int = 320):
    from PIL import Image, ImageDraw
    rows = max(1, math.ceil(len(items) / cols))
    sheet = Image.new("RGB", (cols * cell, rows * (cell * 9 // 16 + 18)), (16, 16, 16))
    ch = cell * 9 // 16
    for n, (cap, im) in enumerate(items):
        im = im.convert("RGB").copy()
        im.thumbnail((cell, ch))
        x, y = (n % cols) * cell, (n // cols) * (ch + 18)
        sheet.paste(im, (x + (cell - im.width) // 2, y))
        ImageDraw.Draw(sheet).text((x + 4, y + ch + 3), cap[:52], fill=(230, 230, 230))
    return sheet


# --------------------------------------------------------------------------------------------------------- judge
EVENT_SYSTEM = (
    "You check video frames for one specific moment. You get a grid of frames from a video, numbered #1, #2, ... in "
    "time order (the time is written on each). Decide whether the moment described clearly happens in these frames "
    "and in which frame it happens. Be strict: first describe what the people and the object do in each frame. The "
    "moment counts only when the action itself is visible in the frames (for example: a hand letting go and the "
    "thing resting afterwards for putting down; a hand closing on it and lifting it for picking up). Something that "
    "is only about to happen, or might have happened between frames, is not enough. When unclear, answer false. Reply "
    "with only JSON: {\"frames\": \"one short phrase per frame\", \"match\": true or false, \"frame\": the "
    "number of the frame where it happens (or 0), \"confidence\": 0.0 to 1.0, \"note\": \"what shows it\"}")

LABEL_SYSTEM = (
    "You label single frames of a video. Reply with only JSON: {\"label\": \"a short label\", \"confidence\": 0.0 to "
    "1.0, \"note\": \"a few words on what you see, including small details that matter for the question\"}. When "
    "labels are given, the label must be one of them, or \"none\" when none fits.")


def parse_json(raw: str) -> dict | None:
    a, b = raw.find("{"), raw.rfind("}")
    if not 0 <= a < b:
        return None
    try:
        d = json.loads(raw[a:b + 1], strict=False)
    except Exception:                                       # noqa: BLE001
        return None
    return d if isinstance(d, dict) else None


def clamp01(x) -> float:
    try:
        return round(max(0.0, min(1.0, float(x))), 3)
    except Exception:                                       # noqa: BLE001
        return 0.0


# ----------------------------------------------------------------------------------------------------------- run
def scan(p: dict, *, ydl_cls, ydl_opts: dict, guard, tmp_root: Path, make_detector, ask_image, tune, status,
         emit_video, cancel, bar=lambda v: None, state=None, preview=None, finish=None, emit_candidates=None,
         chat_busy=None, changes=None, memory=None) -> dict:
    """The whole job. Returns the report (thumbnails went out with each video via emit_video).

    `p`: url (a link, or "channel: NAME" / "person: NAME" / "search: WORDS") or urls [links you picked], find
    [phrases], avoid [look-alikes], event, labels, question, videos (how many), pick {rules: see pick_videos},
    choose (true: only list the candidates, with pictures and reasons, for the phone's checklist), height.
    `finish` (threading.Event): "stop and show me": the current video wraps up with what it found, the rest are
    left, and the report covers what was done. `cancel` throws the job away."""
    import concurrent.futures as cf
    url = str(p.get("url") or "").strip()
    urls = [str(u).strip() for u in (p.get("urls") or []) if str(u).strip()][:50]
    if not url and not urls:
        raise ScanError("No link to watch.")
    find = [str(x).strip() for x in (p.get("find") or []) if str(x).strip()][:6]
    event = str(p.get("event") or "").strip()[:400]
    labels = [str(x).strip() for x in (p.get("labels") or []) if str(x).strip()][:24]
    question = str(p.get("question") or "").strip()[:600]
    rules = p.get("pick") if isinstance(p.get("pick"), dict) else {}
    if event and not find:
        raise ScanError("Say which object the moment is about (for example: screwdriver).")
    nonlocal_event = [event]                            # the chat may change the moment while it runs
    want = max(1, min(int(tune("scan_max_videos", 25)), int(p.get("videos") or len(urls) or 1)))
    list_cap = int(tune("scan_list_cap", 500))
    height = int(p.get("height") or (tune("scan_height_find", 1080) if find else tune("scan_height", 720)))
    height = max(h for h in (720, 1080, 1440, 2160) if h <= max(720, height))
    started = time.monotonic()
    prog = Progress(status, bar, 1, state)
    try:                                                # "Look every" on the phone (1, 2 or 3 s); none = Auto
        chosen = float(p.get("survey_s") or 0)
    except (TypeError, ValueError):
        chosen = 0
    paced = {"by_me": 0.5 <= chosen <= 5}                # the phone's "Look every", or "thorough" / "quick" in the chat
    if p.get("deep") is True:                            # "be thorough": the zoomed search in every look, not only at the end
        shallow = tune
        tune = lambda k, d: 1 if k == "scan_deep" else shallow(k, d)  # noqa: E731
    if 0.5 <= chosen <= 5:
        outer = tune
        tune = lambda k, d: chosen if k in ("scan_survey_s", "scan_discover_survey_s") else outer(k, d)  # noqa: E731
    prog.preview, prog.finish = preview, finish
    if chat_busy is not None:
        prog.chat_busy = chat_busy
    prog.changes = changes
    prog.head = {"find": find, "event": event, "question": question, "asked": url or f"{len(urls)} videos you picked"}

    bar(0.0)
    found = None
    if urls:                                            # the phone's checklist: exactly these, in this order
        listing, source, kind = [], "the videos you picked", "picked"
        with guard():
            for u in urls:
                _, one = list_videos(u, ydl_cls, ydl_opts, 1, 1)
                listing += one[:1]
        for e in listing:
            e["why"] = "you picked it"
        picked, not_picked = listing, []
    else:
        discover = BY_NAME.match(url) and BY_NAME.match(url).group(1).lower() == "find"
        if discover:
            want_text = BY_NAME.match(url).group(2).strip()[:120]
            status(f"Working out where “{want_text}” shows up on YouTube…")
            searches, things, why_plan = plan_searches(want_text, lambda sy, tx: ask_image(sy, tx, None))
            if not find:
                find = things
                prog.head["find"] = find
            listing, seen = [], set()
            per = max(4, int(tune("scan_discover_per_search", 8)))
            rows = []
            with guard():
                for q in searches:
                    status(f"Searching YouTube: “{q}”…")
                    try:
                        _, got = list_videos(f"ytsearch{per}:{q}", ydl_cls, ydl_opts, per, per)
                    except Exception:                   # noqa: BLE001
                        got = []
                    rows.append([dict(e, why=f"search “{q}” #{i}") for i, e in enumerate(got, 1)])
            for i in range(max((len(r) for r in rows), default=0)):    # interleave: each search's best first
                for r in rows:
                    if i < len(r) and r[i]["url"] not in seen:
                        seen.add(r[i]["url"])
                        listing.append(r[i])
            if not listing:
                raise ScanError(f"YouTube searches for “{want_text}” found nothing.")
            found = {"asked": want_text, "found": "discover", "searches": searches, "why": why_plan,
                     "url": "https://www.youtube.com/results?search_query=" + re.sub(r"\s+", "+", searches[0])}
            source, kind = f"YouTube searches for “{want_text}”", "discover"
            want = max(want, int(p.get("videos") or tune("scan_discover_videos", 3)))
            want = min(want, int(tune("scan_max_videos", 25)))
            base_tune = tune
            tune = lambda k, d: (base_tune("scan_discover_focus", 0) if k == "scan_focus_on" and not event  # noqa: E731
                                 else base_tune("scan_discover_survey_s", 2.0) if k == "scan_survey_s"
                                 else base_tune(k, d))
        elif BY_NAME.match(url):
            status(f"Looking for “{BY_NAME.match(url).group(2).strip()[:60]}” on YouTube…")
            with guard():
                url_to_list, found = resolve_name(url, ydl_cls, ydl_opts, max(want, 30 if p.get("choose") else want))
            if found and found["found"] == "channel":
                status(f"Found the channel “{found['channel']}”. Listing its videos…")
            kind = "channel" if found and found["found"] == "channel" else "search"
        else:
            url_to_list = url
            kind = "video" if one_video_link(url) and want <= 1 else ("playlist" if "list=" in url else "channel")
            status("Listing the videos at the link…")
        if not discover:
            with guard():
                source, listing = list_videos(url_to_list, ydl_cls, ydl_opts, list_cap, want)
        if not listing:
            raise ScanError("No videos found at that link.")
        if needs_dates(rules):
            with guard():
                add_dates(listing, ydl_cls, ydl_opts, int(tune("scan_date_cap", 60)), status)
        picked, not_picked = pick_videos(listing, rules, want, kind)
        if p.get("choose"):                             # the checklist: candidates, suggested ones ticked
            shown = [dict(e, suggested=True) for e in picked] + [dict(e, suggested=False) for e in not_picked]
            shown = shown[: int(tune("scan_choose_cap", 30))]
            status("Getting a picture of each video…")
            with guard():
                candidate_thumbs(shown, ydl_cls, ydl_opts)
            out = {"source": source, "found": found, "listed": len(listing), "candidates": shown, "rules": rules}
            if emit_candidates:
                emit_candidates(out)
            return dict(out, videos=[], skipped=[], url=url, choose=True)
        if not picked:
            raise ScanError("No video matches: " + (not_picked[0].get("why_not") if not_picked else "nothing listed") + ".")
    prog.set_videos(picked, not_picked)
    if len(picked) > 1 and not (0.5 <= chosen <= 5):   # Auto: several videos are surveyed every 2 s, one every 1 s
        many = tune
        tune = lambda k, d: many("scan_multi_survey_s", 2.0) if k == "scan_survey_s" else many(k, d)  # noqa: E731

    report = {"source": source, "url": url, "listed": len(listing), "find": find, "event": event, "labels": labels,
              "question": question, "listing": listing, "videos": [], "skipped": [], "detector": None,
              "found": found, "rules": rules,
              "picked": [{"title": e["title"], "url": e["url"], "why": e.get("why", "")} for e in picked],
              "not_picked": [{"title": e["title"], "url": e["url"], "why": e.get("why_not", "")} for e in not_picked[:50]],
              "notes": ["score = the detector's own score; confidence on events and labels = the vision brain's "
                        "judgement, not a measured probability."]}
    det = None
    tmp = tmp_root / ("scan-" + uuid.uuid4().hex)
    tmp.mkdir(parents=True, exist_ok=True)
    pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="scan-fetch")

    def get(entry):                                     # runs on the download thread
        with guard():                                   # the network guard is per thread: opened on this one
            return fetch(entry["url"], tmp, ydl_cls, ydl_opts, height, int(tune("scan_max_seconds", 3 * 3600)),
                         int(tune("scan_max_mb", 4000)) * 2 ** 20, None)
    nxt = None
    try:
        nxt = pool.submit(get, picked[0])               # the first download runs while the brain plans and the finder loads
        avoid = [str(x).strip().lower() for x in (p.get("avoid") or []) if str(x).strip()][:8]
        if find and not avoid and tune("scan_lookalikes", 1):
            status("Thinking about what could be mistaken for it…")
            for ph in find:
                avoid += [a for a in lookalikes(ph, lambda sy, tx: ask_image(sy, tx, None)) if a not in avoid]
        # LEARNING IS OFF BY DEFAULT (memory is None unless local.json scan_remember is 1). Measured 12-21 on the
        # test video, both ways of USING what a thing was mistaken for made the result worse: as a look-alike for
        # the finder, "voltage tester" halved the real screwdriver finds (they look alike to it); told to the brain's
        # check ("it has been mistaken for a voltage tester"), the brain rejected real screwdrivers as "a hand
        # tool". With memory on, names are only collected (report["learned"], the memory file): nothing acts on them.
        # Real learning needs pictures compared with pictures (an embedding model), not names.
        mistaken: dict[str, list] = {ph: [] for ph in find}
        prog.learning = memory is not None
        report["avoid"] = avoid
        where = {}
        if find:
            status("Working out where to look for it…")
            where = plan_zoom(find, lambda sy, tx: ask_image(sy, tx, None))
        report["where_to_look"] = {ph: {"anchor": a, "region": r} for ph, (a, r) in where.items()}
        prog.head["where_to_look"] = report["where_to_look"]
        prog.head["avoid"] = avoid
        import threading as _th
        lock = _th.Lock()
        settings = {"survey_s": None}
        report["changes"] = []

        def learn(ph: str, name: str):
            """A thing `ph` was mistaken for: collected (and kept in the memory file when learning is on)."""
            name = re.sub(r"[^a-z0-9' -]", "", str(name or "").lower()).strip()
            if not (2 < len(name) <= 40) or name in [f.lower() for f in find]:
                return
            with lock:
                known = mistaken.setdefault(ph, [])
                if name not in known and len(known) < 12:
                    known.append(name)
                got = report.setdefault("learned", {}).setdefault(ph, [])
                if name not in got:
                    got.append(name)
            if memory is not None:
                memory.add(ph, name)

        def name_it(sid: str):
            """I said no to a suspect: the brain names what it really is (one look, beside the scan)."""
            sp = prog.suspects.get(sid)
            if not sp or not sp.get("crop"):
                return
            try:
                d = parse_json(ask_image(VERIFY_NAME_SYSTEM, f"The object: {sp['phrase']}", sp["crop"]) or "") or {}
                learn(sp["phrase"], d.get("name") or "")
            except Exception:                               # noqa: BLE001 - a name is a bonus, never a failure
                pass

        def apply_changes():
            """Changes asked for in the chat while this runs: what to look for (from the next batch of frames),
            how many videos, skip the current one, survey spacing (from the next video), the moment to find."""
            if prog.changes is None:
                return
            import queue as _q
            while True:
                try:
                    c = prog.changes.get_nowait()
                except _q.Empty:
                    return
                done = []
                v = c.get("verdict") if isinstance(c.get("verdict"), dict) else None
                if v and isinstance(v.get("id"), str) and isinstance(v.get("ok"), bool) and v["id"] in prog.suspects:
                    prog.verdicts[v["id"]] = v["ok"]
                    prog.count(judged=len(prog.verdicts))
                    if not v["ok"] and memory is not None:
                        _th.Thread(target=name_it, args=(v["id"],), daemon=True).start()
                new = [str(x).strip() for x in (c.get("find") or []) if str(x).strip()]
                add = [str(x).strip() for x in (c.get("add_find") or []) if str(x).strip()]
                drop = [str(x).strip().lower() for x in (c.get("remove_find") or []) if str(x).strip()]
                # A thing asked for now is planned like one asked for at the start (where to zoom, what it could be
                # mistaken for). The brain takes a second or two: asked before the lock, so the finder isn't held.
                fresh = [ph for ph in (new or add) if ph not in where][:6]
                planned, alike = {}, []
                if fresh:
                    status("Working out where to look for " + ", ".join(fresh[:3]) + "…")
                    ask_text = lambda sy, tx: ask_image(sy, tx, None)             # noqa: E731
                    try:
                        planned = plan_zoom(fresh, ask_text)
                        if not p.get("avoid") and tune("scan_lookalikes", 1):
                            for ph in fresh:
                                alike += [a for a in lookalikes(ph, ask_text) if a not in alike]
                    except Exception:                       # noqa: BLE001 - a brain that can't answer: the word table
                        pass
                with lock:
                    if new or add or drop:
                        target = new if new else [f for f in find if f.lower() not in drop] + [a for a in add if a not in find]
                        if target:
                            find[:] = target[:6]
                            notes = []
                            for ph in find:
                                if ph not in where:
                                    where[ph] = planned.get(ph) or zoom_table(ph)
                                    report["where_to_look"][ph] = {"anchor": where[ph][0], "region": where[ph][1]}
                                    notes.append(f"{ph}: {zoom_note(*where[ph])}")
                            avoid[:] = [a for a in avoid + [x for x in alike if x not in avoid]
                                        if a not in [f.lower() for f in find]][:12]
                            prog.head["find"] = list(find)
                            done.append("now looking for " + ", ".join(find) + (" (" + "; ".join(notes) + ")" if notes else ""))
                    if "event" in c:
                        nonlocal_event[0] = str(c.get("event") or "").strip()[:400]
                        prog.head["event"] = nonlocal_event[0]
                        done.append(f"the moment: {nonlocal_event[0]}" if nonlocal_event[0] else "no longer looking for a moment")
                    if c.get("videos"):
                        n_want = max(1, min(int(tune("scan_max_videos", 25)), int(c["videos"])))
                        if n_want < len(picked):
                            for left in picked[n_want:]:
                                report["skipped"].append({"title": left["title"], "url": left["url"],
                                                          "why": "you asked for fewer videos"})
                            del picked[n_want:]
                        elif n_want > len(picked):
                            more = [e for e in not_picked if e.get("url") not in {x["url"] for x in picked}]
                            for e in more[: n_want - len(picked)]:
                                e["why"] = (e.get("why") or "") + " (added when you asked for more)"
                                picked.append(e)
                        prog.set_videos(picked, not_picked, keep_states=True)
                        done.append(f"{len(picked)} videos")
                    if c.get("skip"):
                        prog.skip = True
                        done.append("skipping this video")
                    if c.get("survey_s"):
                        try:
                            settings["survey_s"] = max(0.5, min(5.0, float(c["survey_s"])))
                            done.append(f"a look every {settings['survey_s']:g} s from the next video")
                        except (TypeError, ValueError):
                            pass
                if done:
                    report["changes"].append({"at": round(time.monotonic() - started), "did": done})
                    prog.count(changed=done)
                    status("Changed: " + "; ".join(done) + ".")
        prog.apply = apply_changes
        if find:
            status("Loading the object finder…")
            det = make_detector()
            report["detector"] = det.name
        n = 0
        while n < len(picked):
            n += 1
            entry = picked[n - 1]
            if cancel.is_set():
                raise ScanError("Stopped.")
            apply_changes()
            if n > len(picked):                         # the chat asked for fewer videos than this
                break
            prog.skip = False
            if settings["survey_s"]:
                s_now = settings["survey_s"]
                base_t = tune
                tune = lambda k, d, _b=base_t, _s=s_now: _s if k in ("scan_survey_s",) else _b(k, d)  # noqa: E731
                settings["survey_s"] = None
                paced["by_me"] = True
            event = nonlocal_event[0]
            prog.start_video(n, len(picked), entry["title"])
            prog.why("fetch", f"{height}p, picture only (no sound needed); deleted as soon as it has been read"
                     + ("; the next video downloads while this one is watched" if n < len(picked) else ""))
            prog.step("fetch", f"downloading “{entry['title'][:50]}”", force=True, key="fetch")
            cur, nxt = nxt, None
            try:
                path, info = cur.result()
            except Exception as e:                      # noqa: BLE001
                if cancel.is_set():
                    raise ScanError("Stopped.")
                why = str(e) if isinstance(e, ScanError) else "it couldn't be fetched"
                report["skipped"].append({"title": entry["title"], "url": entry["url"], "why": why})
                prog.video_end("skipped", why)
                status(f"Skipping “{entry['title'][:50]}”: {why}.")
                if n < len(picked) and not (prog.finish is not None and prog.finish.is_set()):
                    nxt = pool.submit(get, picked[n])
                continue
            if n < len(picked) and not (prog.finish is not None and prog.finish.is_set()):
                nxt = pool.submit(get, picked[n])       # parallel: video n+1 downloads while video n is watched
            video = {"title": info.get("title") or entry["title"], "url": entry["url"], "id": entry["id"],
                     "date": _date(info.get("upload_date")) or entry["date"],
                     "description": (info.get("description") or entry["description"] or "")[:5000],
                     "duration": info.get("duration") or entry["duration"], "why_picked": entry.get("why", "")}
            v_tune = tune
            if find and not paced["by_me"]:              # Auto: a long video is looked at less often, to stay in minutes
                base_s = float(tune("scan_survey_s", 1.0))
                # many videos share one budget of looks (2,400), so nine videos don't take nine times as long
                looks = max(150.0, min(float(tune("scan_looks_budget", 600)),
                                       float(tune("scan_looks_total", 2400)) / max(1, len(picked))))
                auto_s = pace_for(float(video["duration"] or 0), base_s, looks, float(tune("scan_survey_max_s", 4)))
                if auto_s > base_s:
                    v_tune = lambda k, d, _t=tune, _s=auto_s: _s if k == "scan_survey_s" else _t(k, d)  # noqa: E731
                    video["pace"] = (f"a look every {auto_s:g} s because it is {_dur(float(video['duration']))} long "
                                     f"(say thorough for every second)")
            try:
                result, pictures = scan_one(path, video, find=find, avoid=avoid, where=where, event=event, labels=labels,
                                            question=question,
                                            det=det, ask_image=ask_image, tune=v_tune, prog=prog, cancel=cancel)
            except Exception as e:                      # noqa: BLE001
                if cancel.is_set():
                    raise ScanError("Stopped.")
                why = str(e) if isinstance(e, ScanError) else "something went wrong while watching it"
                report["skipped"].append({"title": video["title"], "url": video["url"], "why": why})
                prog.video_end("skipped", why)
                status(f"Skipping “{video['title'][:50]}”: {why}.")
                continue
            finally:
                path.unlink(missing_ok=True)
            for ph, names in (result.get("learned") or {}).items():    # what the double-check said it really was
                for name in names:
                    learn(ph, name)
            if prog.skip:                                # "skip this video": what it found so far is kept
                result["skipped_by_you"] = True
                result.pop("stopped_early", None)
            report["videos"].append(result)
            prog.video_end("done", "you skipped it: partial" if result.get("skipped_by_you")
                           else "stopped early: partial" if result.get("stopped_early") else "")
            if result.get("skipped_by_you"):
                prog.skip = False
                emit_video(result, pictures)
                continue
            emit_video(result, pictures)                # each video's findings go out the moment it is done
            if prog.finish is not None and prog.finish.is_set():
                report["stopped_early"] = True
                for left in picked[n:]:
                    report["skipped"].append({"title": left["title"], "url": left["url"], "why": "you stopped the scan"})
                break
    finally:
        if nxt is not None:
            nxt.cancel()
        pool.shutdown(wait=True, cancel_futures=True)   # a download in flight finishes (or stops) before cleanup
        shutil.rmtree(tmp, ignore_errors=True)
        if det is not None:
            det.close()
    report["seconds"] = round(time.monotonic() - started, 1)
    titles = {str(v.get("id") or ""): v.get("title") for v in report["videos"]}
    report["your_verdicts"] = [{"video": titles.get(sp["video_id"]) or "", "timestamp": ts(sp["t"]), "phrase": sp["phrase"],
                                "ok": ok} for sid, ok in prog.verdicts.items() for sp in [prog.suspects.get(sid)] if sp]
    if not report["videos"]:
        why = report["skipped"][0]["why"] if report["skipped"] else "nothing could be watched"
        raise ScanError(f"No video could be watched: {why}.")
    bar(1.0)
    status(f"{'Stopped early' if report.get('stopped_early') else 'Done'}: {len(report['videos'])} "
           f"video{'s' if len(report['videos']) != 1 else ''} watched in {_dur(report['seconds'])}.")
    return report


def pace_for(duration: float, base: float, looks: float, longest: float) -> float:
    """Seconds between survey looks so a video of `duration` s gets about `looks` of them at most: `base` for a
    short one, more for a long one (in half seconds), never above `longest`. Measured 12-20: a look costs about
    0.3 s on the card, so 600 looks keep the survey near three minutes whatever the length."""
    if duration <= 0 or looks <= 0:
        return base
    return max(base, min(longest, math.ceil(duration / looks * 2) / 2))


def scan_one(path: Path, video: dict, *, find, avoid=(), where=None, event, labels, question, det, ask_image, tune,
             prog, cancel):
    """(result for one video, {"thumbs": {id: b64}, "sheets": [b64]})."""
    if cancel.is_set():
        raise ScanError("Stopped.")
    thumbs: dict[str, str] = {}
    thumb_px = int(tune("scan_thumb_px", 360))
    result = dict(video, appearances=[], events=[], frames=[])
    if find:
        return _scan_find(path, video, result, thumbs, thumb_px, find=find, avoid=avoid, where=where, event=event,
                          det=det, ask_image=ask_image, tune=tune, prog=prog, cancel=cancel)
    prog.step("motion", "finding the shots and measuring motion", force=True, key="motion")
    # one read of the video for both (cuts at least 0.5 s apart, on the 0.1 s motion grid)
    fps, duration, times, scores, starts = survey_pass(path, cancel, float("inf"), None,
                                                       cut_threshold=float(tune("scan_scene_threshold", 27)),
                                                       grid_s=STEP, min_gap=0.5, every_frame=True)
    if not times:
        raise ScanError("The fetched video has no frames.")
    lv = levels(scores, float(tune("scan_motion_medium", 0.006)), float(tune("scan_motion_high", 0.02)),
                float(tune("scan_motion_spike", 3.0)), float(tune("scan_medium_pct", 50)), float(tune("scan_high_pct", 90)))
    plan = sample_times(times, lv, starts)
    motion = dict(zip((round(t / STEP) for t in times), scores))
    motion_at = lambda t: motion.get(round(t / STEP), 0.0)                       # noqa: E731
    counts = {k: sum(1 for x in plan if x["level"] == k) for k in INTERVALS}
    result.update(fps=round(fps, 2), shots=len(starts), sampled=len(plan), sampled_by_motion=counts,
                  shot_starts=[round(s, 2) for s in starts])
    result["frames"] = _label_pass(path, plan, fps, labels, question, ask_image, tune, prog, cancel,
                                   thumbs, thumb_px, video["id"])
    sheets = _sheets(result, thumbs)
    return result, {"thumbs": thumbs, "sheets": sheets}


def _scan_find(path, video, result, thumbs, thumb_px, *, find, avoid, where, event, det, ask_image, tune, prog,
               cancel):
    """Looking for named things: survey, focus, double-check, moments, pictures."""
    frames, (fps, motion_at) = _find_path(path, video, find, avoid, where, det, ask_image, tune, prog, cancel, result,
                                           moment=bool(event))
    gap = float(tune("scan_gap_s", 2.0))
    for ph in find:
        app = appearances(frames, ph, gap)
        for f in app["frames"]:
            f["timestamp"] = ts(f["t"])
            f["link"] = moment_link(video, f["t"])
        app["first_link"] = moment_link(video, app["first_seen"]) if app["first_seen"] is not None else None
        result["appearances"].append(app)
    if event and not prog.stopping():
        result["events"] = _judge_events(path, fps, result["appearances"], event, motion_at, ask_image, tune,
                                         prog, cancel, thumbs, thumb_px, video["id"],
                                         budget_s=max(float(tune("scan_moments_min_s", 30)),
                                                      float(video.get("duration") or 0) * float(tune("scan_brain_share", 0.05))))
        if result["events"]:                            # "every frame it appears in afterwards"
            t0 = result["events"][0]["t"]
            for app in result["appearances"]:
                app["after_event"] = [f for f in app["frames"] if f["t"] >= t0]
    keep = int(tune("scan_thumbs_per_video", 80))
    hit_frames = [f for f in frames if f["hits"]]
    step = max(1, math.ceil(len(hit_frames) / keep))
    for f in hit_frames[::step]:
        k = f"{video['id']}@{f['t']:.2f}"
        thumbs[k] = f["thumb"]
        thumbs[k + "-crop"] = f["crop"]
    result["frames"] = []
    for f in hit_frames:
        k = f"{video['id']}@{f['t']:.2f}"
        result["frames"].append({"t": f["t"], "timestamp": ts(f["t"]), "link": moment_link(video, f["t"]),
                                 "level": f["level"], "why": f["why"], "hits": f["hits"],
                                 "thumb": k if k in thumbs else None, "crop": k + "-crop" if k in thumbs else None})
    if prog.stopping():
        result["stopped_early"] = True
    sheets = _sheets(result, thumbs)
    return result, {"thumbs": thumbs, "sheets": sheets}


def change_points(frames: list[dict], find: list[str], every: float, move: float) -> list[float]:
    """Where the close look is worth it: for each thing, where it appears or disappears between survey looks, and
    where its box moved more than `move` (of the frame) or changed size a lot between two looks. A miss of one
    look between two finds is the finder flickering, not the thing leaving; a thing sitting still (or wobbling
    with a handheld camera) between two looks needs nothing more than the survey."""
    out: set[float] = set()
    seen_t = sorted(f["t"] for f in frames)
    for ph in find:
        best = {}
        for f in frames:
            hs = [h for h in f["hits"] if h["phrase"] == ph]
            if hs:
                best[f["t"]] = max(hs, key=lambda h: h["score"])["box"]
        present = [t in best for t in seen_t]
        for i in range(1, len(present) - 1):            # one missed look between two finds: still there
            if not present[i] and present[i - 1] and present[i + 1]:
                present[i] = True
        for i in range(1, len(seen_t)):
            t0, t1 = seen_t[i - 1], seen_t[i]
            if present[i] != present[i - 1]:
                out.add(round((t0 + t1) / 2, 2))        # appeared or disappeared between these two looks
            b0, b1 = best.get(t0), best.get(t1)
            if b0 is not None and b1 is not None:
                (x0, y0), (x1, y1) = _center(b0), _center(b1)
                a0 = (b0[2] - b0[0]) * (b0[3] - b0[1])
                a1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
                if math.hypot(x1 - x0, y1 - y0) > move or max(a0, a1) / max(1e-6, min(a0, a1)) > 2.5:
                    out.add(round((t0 + t1) / 2, 2))    # it moved between these two looks
    return sorted(out)


def _find_path(path, video, find, avoid, where, det, ask_image, tune, prog, cancel, result, moment: bool = True):
    """Survey then focus. (frames with their hits, (fps, motion_at, None)).

    1. Survey: ONE decode gives motion, shot cuts and a frame every scan_survey_s (1 s) plus each shot's first
       frame; those go to the finder 8 at a time while the next ones decode.
    2. Focus: only around what the survey found (scan_focus_s either side), frames are sampled by motion (0.3 s
       busy, 0.1 s on a spike) plus every 0.1 s within 1 s of a find, read by jumping to those parts.
    A video where the survey finds nothing is done after the survey. The finder runs on its own thread, so the
    next frames are decoded while it works on the last ones."""
    import queue
    import threading
    grid = int(tune("scan_tiles", 2))
    every = float(tune("scan_survey_s", 1.0))
    tiles_all = bool(tune("scan_tiles_always", 1))          # tiles for anchored things too (0: only without the anchor)
    maybe = float(tune("scan_maybe_threshold", 0.2))        # a faint sighting from this score gets a closer look (0: off)
    max_maybes = int(tune("scan_maybes_per_frame", 3))
    sure = float(tune("scan_sure_score", 0.4))              # found this clearly: no finer look for it in that frame (0: always)
    follow = bool(tune("scan_follow", 1))                   # close looks search first where the survey just saw it
    # 12-20: a scan never takes longer than the video; zooming is for the end or for questionable spots:
    # QUICK FIRST. Every look is one whole-frame picture plus a zoom on each spot where the
    # thing shows faintly. The zoomed search (anchors and tiles, ~6 more pictures a look) runs at the end, and only
    # for a thing the quick looks found in fewer than scan_deep_under of them. scan_deep: -1 = that (default),
    # 1 = the zoomed search in every look (a request's "deep": true does the same), 0 = never.
    deep_knob = float(tune("scan_deep", -1))
    deep_under = int(tune("scan_deep_under", 3))
    # Measured 12-20 on a 19-minute video where the thing hardly appears: the quick passes took 1 min 45 s, the
    # tiled search of every look another 4 min 30 s. Speed matters most, and the zoom runs
    # when and if accuracy needs it (never only on request). So, for a thing the quick passes hardly found:
    # a thing that sits on or in something (held, worn) gets a zoom into each such anchor in every look (two
    # pictures a look); only a thing with no anchor, still hardly found, gets the tiled search of every look, and
    # that one is bounded: scan_deep_share of the video's length (0.15), at least 20 s. scan_deep_auto 1 = no bound.
    deep_auto = bool(tune("scan_deep_auto", 0))
    deep_share = float(tune("scan_deep_share", 0.06))       # of the video's length, for each of the two last-resort passes
    focus_on = float(tune("scan_focus_on", -1))             # close looks: -1 = only with a moment, 1 = always, 0 = never
    closer = bool(focus_on > 0 or (focus_on < 0 and moment))
    deep: set = set(find) if deep_knob > 0 else set()       # the things that get the zoomed search in every look

    def give_way(key: str):
        """The chat brain shares the card: the finder waits while a chat reply is being written (at most 3 min)."""
        waited = 0.0
        while prog.chat_busy() and waited < 180 and not cancel.is_set():
            if waited == 0:
                prog.step("look", "paused while you chat", force=True, key=key)
            time.sleep(0.25)
            waited += 0.25
    seen_at: dict[str, list] = {}                           # thing -> [(survey time, its box)] (set after the survey)

    def prior_at(t: float) -> dict:
        """Where each thing was in the survey looks just before and just after `t` (within reach)."""
        out = {}
        for ph, at in seen_at.items():
            before = [x for x in at if t - reach <= x[0] <= t]
            after = [x for x in at if t < x[0] <= t + reach]
            boxes = ([before[-1][1]] if before else []) + ([after[0][1]] if after else [])
            if boxes:
                out[ph] = boxes
        return out
    whole_px = int(tune("scan_whole_px", 640))              # the whole-frame look's short side (tiles keep full resolution)
    reach = every + 1.0
    tile_near: dict[str, list[float]] = {}                  # thing -> survey times where a TILE found it (set after the survey)

    def tile_things(t: float) -> set:
        """In a close look, tiles only for what tiles found nearby: a thing the whole-frame look sees needs none."""
        return {ph for ph, at in tile_near.items() if any(abs(t - u) <= reach for u in at)}
    work0 = (getattr(det, "calls", 0) or 0, getattr(det, "images", 0) or 0, getattr(det, "seconds", 0.0) or 0.0)
    frames: list[dict] = []

    work: "queue.Queue" = queue.Queue(maxsize=3)
    failed: list = []

    def worker():
        while True:
            item = work.get()
            if item is None:
                return
            try:
                look_now(*item)
            except Exception as e:                          # noqa: BLE001
                failed.append(e)

    def look(batch, level, why):                            # called by the decoder: hand over, keep decoding
        if failed:
            raise failed[0]
        work.put((batch, level, why))

    def drain():
        work.put(None)
        th.join()
        if failed:
            raise failed[0]

    def look_now(batch, level, why):
        if cancel.is_set():                                 # Stop: drop what was queued, let go of the card now
            return
        prog.apply()                                        # "also look for keys" takes effect from this batch
        # 12-20 (the owner: chat sat on "Writing the prompt…" during a scan): the finder waits while a chat reply is
        # being written, and gives memory back after each batch.
        give_way("survey" if why == "survey" else "closer")
        wide = [ph for ph in find if ph in deep]            # the zoomed search, for these only
        dim: list = []
        hs = detect_many(det, [im for _, im in batch], find, grid if wide else 1, avoid,
                         {ph: where[ph] for ph in wide if ph in (where or {})}, tiles_for_all=tiles_all,
                         maybe=maybe, max_maybes=max_maybes, sure=sure, whole_px=whole_px,
                         tile_ok=[set(wide) if why == "survey" else tile_things(t) & set(wide) for t, _ in batch],
                         prior=[prior_at(t) for t, _ in batch] if follow and why != "survey" else None, weak_out=dim)
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:                                   # noqa: BLE001
            pass
        for (t, im), hits, weak in zip(batch, hs, dim):
            best = max(hits, key=lambda h: h["score"]) if hits else None
            f = {"t": round(t, 2), "level": level, "why": why, "hits": hits, "faint": sorted(weak),
                 "thumb": jpeg_b64(draw_boxes(im, hits, ts(t)), 640) if hits else None,
                 "crop": jpeg_b64(verify_crop(im, best["box"], pad=1.0), 400) if best else None}
            frames.append(f)
            if hits:
                prog.found(video, f)
    zoom_words = []
    for ph in find:
        a, r = (where or {}).get(ph, ("none", "whole"))
        zoom_words.append(f"{ph}: " + zoom_note(a, r))
    prog.why("survey", (video.get("pace") + "; " if video.get("pace") else f"one frame every {every:g} s; ")
                       + "every shot's first frame too; "
                       + ("each searched whole, in zoomed tiles and in its anchors: " + "; ".join(zoom_words) if deep else
                          "a quick look at each, zooming in wherever it shows faintly; the zoomed search comes after, "
                          "only for what this doesn't find")
             + (f"; ignoring look-alikes: {', '.join(avoid[:5])}" if avoid else ""))
    th = threading.Thread(target=worker, daemon=True)
    th.start()
    try:
        fps, duration, times, scores, cuts = survey_pass(path, cancel, every, lambda b: look(b, "survey", "survey"),
                                                         batch=8, prog=prog, stop=prog.stopping,
                                                         grid_s=STEP if closer else max(STEP, min(every, 1.0)))
    finally:
        drain()
    if not times:
        raise ScanError("The fetched video has no frames.")
    lv = levels(scores, float(tune("scan_motion_medium", 0.006)), float(tune("scan_motion_high", 0.02)),
                float(tune("scan_motion_spike", 3.0)), float(tune("scan_medium_pct", 50)), float(tune("scan_high_pct", 90)))
    motion = dict(zip((round(t / STEP) for t in times), scores))
    motion_at = lambda t: motion.get(round(t / STEP), 0.0)                       # noqa: E731
    level_at = dict(zip((round(t / STEP) for t in times), lv))
    for f in frames:
        f["level"] = level_at.get(round(f["t"] / STEP), "low")
    hit_ts = [f["t"] for f in frames if f["hits"]]
    counts = {k: sum(1 for x in lv if x == k) for k in INTERVALS}
    result.update(fps=round(fps, 2), shots=len(cuts), shot_starts=cuts, survey_frames=len(frames),
                  motion_profile={k: f"{100 * v / max(1, len(lv)):.0f}%" for k, v in counts.items()})
    prog.count(survey=len(frames))
    looks_with = lambda ph: sum(1 for f in frames if any(h["phrase"] == ph for h in f["hits"]))   # noqa: E731
    by_time = {f["t"]: f for f in frames}
    searched: set = set()                                   # looks that have had the zoomed search

    def zoom_pass(need: dict, words: str, tiled: bool = True, seconds: float = 0.0):
        """The zoomed search of the survey looks in `need` ({time: the things to find there}): their anchors, and
        with `tiled` the whole frame in tiles. `seconds` > 0: only as many looks as that time pays for (measured: a
        tiled look 0.45 s, an anchor look 0.2 s), spread evenly over the video, and it stops when the time is spent.
        Returns the times it got to."""
        todo = sorted(need)
        if seconds > 0:
            afford = max(8, int(seconds / (0.45 if tiled else 0.2)))
            if len(todo) > afford:
                todo = todo[:: math.ceil(len(todo) / afford)]
        batch, done = [], 0
        until = time.monotonic() + seconds if seconds > 0 else None
        reached: list = []

        def zoomed():
            nonlocal batch, done
            prog.apply()
            give_way("deep")
            things = [ph for ph in find if any(ph in need[round(t, 2)] for t, _ in batch)]
            if things:
                hs = detect_many(det, [im for _, im in batch], things, grid if tiled else 1, avoid,
                                 {ph: where[ph] for ph in things if ph in (where or {})}, tiles_for_all=tiles_all,
                                 maybe=maybe, max_maybes=max_maybes, sure=sure, whole_px=whole_px,
                                 tile_ok=[set(need[round(t, 2)]) for t, _ in batch])
                for (t, im), hits in zip(batch, hs):
                    f = by_time.get(round(t, 2))
                    hits = [h for h in hits if h["phrase"] in need[round(t, 2)]]
                    if f is None or not hits:
                        continue
                    f["hits"] = nms(f["hits"] + hits)
                    best = max(f["hits"], key=lambda h: h["score"])
                    f["thumb"] = jpeg_b64(draw_boxes(im, f["hits"], ts(t)), 640)
                    f["crop"] = jpeg_b64(verify_crop(im, best["box"], pad=1.0), 400)
                    prog.found(video, f)
            reached.extend(round(t, 2) for t, _ in batch)
            done += len(batch)
            batch = []
            prog.step("closer", words, done, len(todo), key="deep")
        for t, bgr in read_windows(path, todo, fps, cancel,
                                   stop=lambda: prog.stopping() or (until is not None and time.monotonic() > until)):
            batch.append((t, to_pil(bgr)))
            if len(batch) >= 8:
                zoomed()
        if batch and not prog.stopping():
            zoomed()
        if tiled:
            searched.update(reached)
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:                                   # noqa: BLE001
            pass
        return reached

    if deep_knob < 0 and not prog.stopping():
        # Pass 2, thorough, on the flagged looks only: where a thing showed faintly (or a look-alike took its place),
        # and the looks right beside one that found it (it is probably there too, just smaller or half hidden).
        order = sorted(frames, key=lambda f: f["t"])
        need: dict = {}
        for i, f in enumerate(order):
            beside = [order[j] for j in (i - 1, i + 1) if 0 <= j < len(order)]
            for ph in find:
                if ph in deep or any(h["phrase"] == ph for h in f["hits"]):
                    continue
                if ph in f.get("faint", ()) or any(ph in g.get("faint", ()) or any(h["phrase"] == ph for h in g["hits"])
                                                   for g in beside):
                    need.setdefault(f["t"], set()).add(ph)
        if need:
            prog.why("deep", f"{len(need)} of {len(frames)} looks showed it faintly or sit right beside a find: those get "
                             f"the zoomed search (tiles and anchors); the rest are left alone")
            zoom_pass(need, "zooming in on the questionable looks:")
        # Pass 3, by itself, only for a thing still hardly found. First where it would be: a zoom into each anchor
        # (the hand that would hold it, the face that would wear it) in every look that hasn't been zoomed.
        hard = [ph for ph in find if ph not in deep and looks_with(ph) < deep_under]
        rest = [f["t"] for f in frames if f["t"] not in searched]
        held = [ph for ph in hard if (where or {}).get(ph, ("none", "whole"))[0] != "none"]
        if held and rest and not prog.stopping():
            prog.why("deep", "; ".join(f"{ph} seen in {looks_with(ph)} of {len(frames)} quick looks" for ph in held)
                     + ": " + "; ".join(f"{ph}: {zoom_note(*where[ph])}" for ph in held) + ", in every look")
            got = zoom_pass({t: set(held) for t in rest}, "zooming in where it would be: look", tiled=False,
                            seconds=0.0 if deep_auto else max(15.0, duration * deep_share))
            if len(got) < len(rest):
                result["anchor_zoom_part"] = f"{len(got)} of {len(rest)} looks, spread over the video"
        # Then, for a thing nothing carries (or with scan_deep_auto: any thing) that is still hardly found, the whole
        # frame in tiles, for a bounded time.
        hard = [ph for ph in hard if looks_with(ph) < deep_under]
        loose = hard if deep_auto else [ph for ph in hard if ph not in held]
        rest = [f["t"] for f in frames if f["t"] not in searched]
        if loose and rest and not prog.stopping():
            limit = 0.0 if deep_auto else max(15.0, duration * deep_share)
            prog.why("deep", "; ".join(f"{ph} seen in {looks_with(ph)} of {len(frames)} looks" for ph in loose)
                     + ": every look again in zoomed tiles" + (f", for up to {_dur(limit)}" if limit else ""))
            got = zoom_pass({t: set(loose) for t in rest}, "searching zoomed in: look", seconds=limit)
            if len(got) < len(rest):
                result["zoomed_part"] = f"{len(got)} of {len(rest)} looks, spread over the video" if got else "none"
            else:
                deep.update(loose)                          # close looks (a moment) search these zoomed in too
        left = [ph for ph in find if ph not in deep and looks_with(ph) < deep_under
                and any(f["t"] not in searched for f in frames)]
        if left:
            result["quick_look_only"] = left               # said in the answer: the tiled search did not cover everything
        hit_ts = [f["t"] for f in frames if f["hits"]]
    result["zoomed_search_for"] = sorted(deep)
    # 12-20: a scan comes back within minutes: the close looks were ~45% of a scan and only
    # sharpen a time from the survey's spacing to 0.1 s. That matters for a moment ("when he sets it down"); for a
    # plain "find it" the survey's times and links are the answer. scan_focus_on: -1 = only with a moment (default),
    # 1 = always, 0 = never.
    if hit_ts and not closer and not prog.stopping():
        prog.why("survey", f"found in {len(hit_ts)} looks; no closer look between them, because no moment was asked for "
                           f"(times are good to about {every:g} s)")
    if hit_ts and not prog.stopping() and closer:
        mode = "all" if tune("scan_focus_all", 0) else "changes"   # local.json scan_focus_all: 1 = the old way
        if mode == "all":                               # every find, as before
            span = float(tune("scan_focus_s", 2.0))
            centres, near_s = hit_ts, 1.0
        else:                                           # only where something changes (default)
            span = float(tune("scan_focus_change_s", 1.0))
            centres = change_points(frames, find, every, float(tune("scan_move", 0.12)))
            near_s = 0.5
        inside = lambda t: any(abs(t - h) <= span for h in centres)               # noqa: E731
        win_t = [t for t in times if inside(t)]
        win_lv = [level_at[round(t / STEP)] for t in win_t]
        plan = sample_times(win_t, win_lv, [c for c in cuts if inside(c)],
                            [t for t in win_t if any(abs(t - h) <= near_s for h in centres)])
        have = {round(f["t"] / STEP) for f in frames}
        plan = [x for x in plan if round(x["t"] / STEP) not in have]
        cap = min(int(tune("scan_focus_cap", 600)), max(60, int(duration)))   # at most one close look a second of video
        if len(plan) > cap:
            plan = plan[:: math.ceil(len(plan) / cap)]
        by_t = {round(x["t"] / STEP): x for x in plan}
        for ph in find:                                     # where a tile (not the whole-frame look) found it
            tile_near[ph] = [f["t"] for f in frames if any(h["phrase"] == ph and h.get("tile") for h in f["hits"])]
            seen_at[ph] = sorted((f["t"], max((h for h in f["hits"] if h["phrase"] == ph), key=lambda h: h["score"])["box"])
                                 for f in frames if any(h["phrase"] == ph for h in f["hits"]))
        prog.why("closer", (f"{len(hit_ts)} survey finds, {len(centres)} places where it appears, disappears or moves: "
                            if mode != "all" else f"{len(hit_ts)} survey finds: ")
                 + f"sampling {span:g} s around each by motion (0.3 s busy, 0.1 s fast) and every 0.1 s within "
                   f"{near_s:g} s; {len(plan)} frames (where it sits still, the survey already shows it)")
        th = threading.Thread(target=worker, daemon=True)
        th.start()
        batch, done = [], 0
        try:
            for t, bgr in read_windows(path, [x["t"] for x in plan], fps, cancel, stop=prog.stopping):
                batch.append((t, to_pil(bgr)))
                if len(batch) >= 8:
                    look(batch, "focus", "focus")
                    done += len(batch)
                    batch = []
                    prog.step("closer", "looking closer around what it found: frame", done, len(plan), key="closer")
            if batch:
                look(batch, "focus", "focus")
                done += len(batch)
        finally:
            drain()
        prog.step("closer", "looked closer around what it found: frame", done, len(plan), key="closer", force=True)
        for f in frames:                                    # each focus frame's motion level, for the report
            if f["why"] == "focus":
                f["level"] = level_at.get(round(f["t"] / STEP), "low")
    elif not hit_ts:
        prog.why("survey", f"not seen in {len(frames)} survey frames, so nothing to look closer at")
    frames.sort(key=lambda f: f["t"])
    result["sampled"] = len(frames)
    by = {"whole frame": 0, "tile": 0, "anchor zoom": 0, "zoom on the thing": 0, "followed": 0}
    for f in frames:                                        # which look found it (before the double-check)
        for h in f["hits"]:
            by["zoom on the thing" if h.get("zoom") == "thing" else "followed" if h.get("zoom") == "followed"
               else "anchor zoom" if h.get("zoom") else "tile" if h.get("tile") else "whole frame"] += 1
    result["found_by"] = by
    if getattr(det, "calls", None) is not None:
        result["finder_work"] = {"calls": det.calls - work0[0], "pictures": det.images - work0[1],
                                 "seconds": round(det.seconds - work0[2], 1)}
    if tune("scan_verify", 1) and not prog.stopping():
        _verify_stretches(path, fps, frames, find, float(tune("scan_gap_s", 2.0)), ask_image,
                          int(tune("scan_verify_per_stretch", 3)), prog, cancel, result, int(tune("scan_verify_cap", 16)),
                          strict=bool(tune("scan_verify_strict", 1)),
                          budget_s=max(float(tune("scan_verify_min_s", 15)), duration * float(tune("scan_brain_share", 0.05))),
                          video_id=str(video.get("id") or ""))
    return frames, (fps, motion_at)


def _forms(word: str) -> list[str]:
    """A word and its singular ("keys" -> "key", "boxes" -> "box"): the brain names ONE thing in a close-up."""
    out = [word]
    if len(word) > 4 and re.search(r"(s|x|z|ch|sh)es$", word):
        out.append(word[:-2])
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        out.append(word[:-1])
    return out


def _says_it(d: dict, phrase: str, strict: bool = True) -> bool:
    """The brain's verdict: no when it says no. `strict` (knob scan_verify_strict, on by default): also no when what
    it says is in the box doesn't name the object, in the singular or the plural (it has said yes to a voltage
    tester when asked for a screwdriver). Off: its yes or no stands, which lets a name it would word differently
    through (a "Toyota Camry" it calls "a silver sedan")."""
    if d.get("is_it") is False:
        return False
    if not strict:
        return True
    what = str(d.get("what_it_is") or "").lower()
    head = (re.findall(r"\w+", phrase.lower()) or [""])[-1]       # "red car" -> "car"
    if what and head and not any(w in what for w in _forms(head)):
        return False
    return True


def _verify_stretches(path, fps, frames, find, gap, ask_image, per, prog, cancel, result, cap: int = 16,
                      strict: bool = True, budget_s: float = 0.0, video_id: str = ""):
    """The brain looks at close-ups of up to `per` finds spread through every stretch where a phrase is in view
    (and always the best-scored one). Each find in the stretch then follows the nearest look in time: a stretch
    where the screwdriver was put down and a voltage tester picked up loses only the tester's part. A failed look
    (no answer) counts as yes, so an unavailable brain never empties a result."""
    rejected = []
    until = time.monotonic() + budget_s if budget_s > 0 else None   # a look takes ~5 s: the longest stretches first,
    for ph in find:                                                 # and what the time doesn't reach stays unchecked
        app = appearances(frames, ph, gap)
        todo = []
        for a, b in app["stretches"]:
            inside = [f for f in app["frames"] if a <= f["t"] <= b]
            step = max(1, len(inside) // max(1, per - 1))
            pick = {f["t"] for f in inside[::step][: per - 1]} | {max(inside, key=lambda f: f["score"])["t"]}
            todo.append(((a, b), [f for f in inside if f["t"] in pick]))
        # at most `cap` looks per video: the longest stretches first, the rest stay unchecked (and are kept)
        todo.sort(key=lambda x: -(x[0][1] - x[0][0]))
        kept, n = [], 0
        for item in todo:
            if n + len(item[1]) > cap:
                item = (item[0], item[1][: max(0, cap - n)])
            if item[1]:
                kept.append(item)
                n += len(item[1])
        result.setdefault("unchecked_stretches", 0)
        result["unchecked_stretches"] += len(todo) - len(kept)
        todo = kept                                         # the longest stretches first
        prog.why("verify", f"the brain names what is really in up to {n} close-ups (the longest stretches first) and "
                           f"drops what isn't a {ph}")
        want = sorted({f["t"] for _, fs in todo for f in fs})
        if not want:
            continue
        pics = _grab(path, fps, want, cancel)
        first = [max(fs, key=lambda f: f["score"]) for _, fs in todo]
        votes: dict[int, list] = {n: [] for n in range(len(todo))}
        mine = prog.judged(video_id, ph)                    # my own yes / no on a suspect stands: no brain look there
        for n, ((a, b), _) in enumerate(todo):
            votes[n] = [(t, ok, None if ok else "you said it isn't") for t, ok in mine if a - 1.0 <= t <= b + 1.0]
        plan = [(n, f) for n, f in enumerate(first) if not votes[n]]   # every other stretch once, the longest first,
        plan += [(n, f) for n, (_, fs) in enumerate(todo) for f in fs if f is not first[n] and not votes[n]]   # then more
        for done, (n, f) in enumerate(plan, 1):
            if until is not None and done > 1 and time.monotonic() > until:
                break                                       # out of time: what wasn't looked at stays, said to be unchecked
            prog.step("check", f"double-checking each {ph} it found:", done, len(plan), key="verify")
            im = pics.get(round(f["t"], 2))
            if im is None:
                continue
            raw = ask_image(VERIFY_NAME_SYSTEM if prog.learning else VERIFY_SYSTEM, f"The object: {ph}",
                            jpeg_b64(verify_crop(im, f["box"]), 768, 88))
            d = parse_json(raw or "")
            ok = True if d is None else _says_it(d, ph, strict)
            votes[n].append((f["t"], ok, (d or {}).get("what_it_is")))
            name = re.sub(r"[^a-z0-9' -]", "", str((d or {}).get("name") or "").lower()).strip()
            if not ok and 2 < len(name) <= 40 and name not in result.setdefault("learned", {}).setdefault(ph, []):
                result["learned"][ph].append(name)          # what it really was: the next videos are told to avoid it
        said = [ok for vs_ in votes.values() for _, ok, _ in vs_]
        doubtful = len(said) >= 3 and said.count(False) > said.count(True)     # the finder is mostly wrong about this thing here
        looked = [ab for n, (ab, _) in enumerate(todo) if votes[n]]
        if doubtful:                                        # every stretch nobody looked at goes (also those past the cap)
            for a, b in app["stretches"]:
                if any(a == x and b == y for x, y in looked):
                    continue
                for fr in frames:
                    if a <= fr["t"] <= b:
                        fr["hits"] = [h for h in fr["hits"] if h["phrase"] != ph]
                result["dropped_unchecked"] = result.get("dropped_unchecked", 0) + 1
        for n, ((a, b), _) in enumerate(todo):
            if not votes[n]:
                if not doubtful:
                    result["unchecked_stretches"] += 1
                continue
            for fr in frames:
                if not (a <= fr["t"] <= b):
                    continue
                nearest = min(votes[n], key=lambda v: abs(v[0] - fr["t"]))
                if not nearest[1]:
                    fr["hits"] = [h for h in fr["hits"] if h["phrase"] != ph]
            for t, ok, what in votes[n]:
                if not ok:
                    rejected.append({"phrase": ph, "at": round(t, 2), "timestamp": ts(t), "was": str(what or "")[:80]})
                    prog.count(rejected=len(rejected), rejected_as=[str(what or "?")[:40]])
                else:
                    prog.count(kept=prog.counts.get("kept", 0) + 1)
    result["rejected_by_check"] = rejected


def _grab(path, fps, want, cancel) -> dict[float, object]:
    """A handful of frames by time, by jumping to them (a pass from the start costs the whole video's decode)."""
    return {round(t, 2): to_pil(fr) for t, fr in read_windows(path, want, fps, cancel)}


def _judge_events(path, fps, apps, event, motion_at, ask_image, tune, prog, cancel, thumbs, thumb_px, vid="",
                  budget_s: float = 0.0) -> list[dict]:
    k = int(tune("scan_event_checks", 10))
    cands: list[tuple[float, dict]] = []
    for app in apps:                                        # event_candidates gives each object's best k, best first
        for t in event_candidates(app, motion_at, k, ordered=True,
                                  kind="up" if PICK_UP.search(event) else "down" if PUT_DOWN.search(event) else ""):
            cands.append((t, app))
    cands = cands[: k * 2]                                  # the most promising first: the time may not reach them all
    offsets = (-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 3.0)
    found = []
    until = time.monotonic() + budget_s if budget_s > 0 else None
    kind = "up" if PICK_UP.search(event) else "down" if PUT_DOWN.search(event) else ""
    edges = {round(b if kind == "down" else a, 2) for app in apps for a, b in app["stretches"]} if kind else set()
    cell = int(tune("scan_strip_cell", 384))                # each frame of a strip (512 took the brain ~8 s a strip)
    for i, (t, app) in enumerate(cands, 1):
        if cancel.is_set():
            raise ScanError("Stopped.")
        if until is not None and time.monotonic() > until and i > 3 and (round(t, 2) not in edges or i > k):
            break                                           # out of time (the places it stops or starts being seen are all checked)
        prog.step("check", f"checking moments for “{event[:40]}”:", i, len(cands), force=True, key="moments")
        prog.why("moments", f"the brain looks at strips of frames around where the {app['phrase']} stops, starts, "
                            f"appears or disappears")
        want = [max(0.0, t + o) for o in offsets]
        got = _grab(path, fps, want, cancel)
        seq = [(tt, got[tt]) for tt in sorted(got)]
        near = [f for f in app["frames"] if abs(f["t"] - t) <= 3]
        box = None
        if near:
            box = [min(f["box"][0] for f in near), min(f["box"][1] for f in near),
                   max(f["box"][2] for f in near), max(f["box"][3] for f in near)]
        sheet = strip(seq, box, cell)
        raw = ask_image(EVENT_SYSTEM, f"The moment to find: {event}\nThe object: {app['phrase']}",
                        jpeg_b64(sheet, 3 * cell, 88))
        d = parse_json(raw or "") or {}
        if d.get("match") is True:
            try:
                fno = int(float(str(d.get("frame") or 0).strip().lstrip("#")))
            except (TypeError, ValueError):
                fno = 0
            at = seq[fno - 1][0] if 1 <= fno <= len(seq) else t
            still = _stillness(app, at)
            brain = clamp01(d.get("confidence"))
            weight = {"still": 1.0, "unseen": 0.8, "moving": 0.5}
            if PICK_UP.search(event):                       # picked up: it should move afterwards
                weight = {"still": 0.5, "unseen": 0.8, "moving": 1.0}
            elif not PUT_DOWN.search(event):                # any other moment: what happens after says nothing
                weight = {"still": 1.0, "unseen": 1.0, "moving": 1.0}
            conf = round(brain * weight[still], 3)
            key = f"{vid}-event@{at:.1f}"
            pic = dict(seq).get(at) or seq[len(seq) // 2][1]
            hit = [{"phrase": app["phrase"], "score": f["score"], "box": f["box"]}
                   for f in app["frames"] if abs(f["t"] - at) < 0.35][:1]
            thumbs[key] = jpeg_b64(draw_boxes(pic, hit, f"{ts(at)} {event[:60]}"), 960)
            thumbs[key + "-strip"] = jpeg_b64(sheet, 1280)
            found.append({"t": round(at, 2), "timestamp": ts(at), "link": moment_link({"id": vid, "url": ""}, at),
                          "label": event, "object": app["phrase"],
                          "confidence": conf, "brain_confidence": brain, "after": still,
                          "note": str(d.get("note") or "")[:300], "frames_seen": str(d.get("frames") or "")[:600],
                          "thumb": key, "strip": key + "-strip"})
    found.sort(key=lambda e: (-e["confidence"], e["t"]))
    merged: list[dict] = []                                 # the same moment seen from two candidates: keep one
    for e in found:
        if all(abs(e["t"] - m["t"]) > 1.0 for m in merged):
            merged.append(e)
    if merged:
        merged[0]["rank"] = "most likely"
        for e in merged[1:]:
            e["rank"] = "other possible"
    return merged


PUT_DOWN = re.compile(r"\b(put|puts|putting|set|sets|setting|lay|lays|laid|laying|place[sd]?|placing|drop[s]?|dropped|"
                      r"dropping|leave[s]?|left|leaving|rest[s]?|hang[s]?|hung)\b.*\b(down|on|in|aside|away|off)\b|"
                      r"\b(puts? down|sets? down|drops?|places?)\b", re.I)
PICK_UP = re.compile(r"\b(pick(s|ed|ing)?\s+(\w+\s+){0,3}up|grab(s|bed|bing)?|lift(s|ed|ing)?)\b", re.I)


def _stillness(app: dict, t: float, window: float = 3.0) -> str:
    """What the object does after `t`: "still" (found again and barely moving: put down), "moving" (still carried),
    or "unseen" (not found again in `window` s: put out of view, or covered)."""
    after = [f for f in app["frames"] if t + 0.3 <= f["t"] <= t + window]
    if len(after) < 2:
        return "unseen"
    cs = [_center(f["box"]) for f in after]
    spread = max(math.hypot(x - cs[0][0], y - cs[0][1]) for x, y in cs)
    return "still" if spread < 0.04 else "moving"


def _label_pass(path, plan, fps, labels, question, ask_image, tune, prog, cancel, thumbs, thumb_px, vid):
    """No object named: the flagged frames (shot starts and motion spikes first, then medium motion, then a spread
    of steady ones) are labelled by the brain, up to scan_label_frames."""
    cap = int(tune("scan_label_frames", 40))
    rank = {"shot": 0, "high": 1, "medium": 2, "low": 3}
    flagged = sorted(plan, key=lambda x: (rank["shot"] if x["why"] == "shot" else rank[x["level"]], x["t"]))
    chosen, picked = [], []
    for x in flagged:                                       # no two within 0.5 s: a spike gives one look, not five
        if all(abs(x["t"] - y) >= 0.5 for y in picked):
            chosen.append(x)
            picked.append(x["t"])
        if len(chosen) >= cap:
            break
    chosen.sort(key=lambda x: x["t"])
    ask = ("Question: " + question + "\n" if question else "") + \
          ("Labels: " + ", ".join(labels) + "\n" if labels else "Use your own short label.\n")
    out = []
    read = read_windows if even_frames(path, fps) else read_frames       # seek only where a seek is exact
    for i, (t, bgr) in enumerate(read(path, [x["t"] for x in chosen], fps, cancel), 1):
        prog.step("look", "looking at the busiest moments: frame", i, len(chosen), force=True, key="label")
        im = to_pil(bgr)
        d = parse_json(ask_image(LABEL_SYSTEM, ask + f"Frame at {ts(t)}.", jpeg_b64(im, 1280, 88)) or "") or {}
        x = next((c for c in chosen if abs(c["t"] - t) < STEP / 2), {"level": "?", "why": "?"})
        key = f"{vid}@{t:.1f}"
        thumbs[key] = jpeg_b64(im, thumb_px)
        out.append({"t": round(t, 2), "timestamp": ts(t), "link": moment_link({"id": vid, "url": ""}, t),
                    "level": x["level"], "why": x["why"],
                    "label": str(d.get("label") or "?")[:80], "confidence": clamp01(d.get("confidence")),
                    "note": str(d.get("note") or "")[:300], "thumb": key})
    return out


def _sheets(result: dict, thumbs: dict[str, str], per_sheet: int = 16) -> list[str]:
    """Contact sheets for the chat: events first, then the frames (each captioned with time and label/score)."""
    from PIL import Image
    items = []
    for e in result.get("events", []):
        items.append((f"{e['timestamp']} {e['label'][:30]} {e['confidence']:.2f}", e["thumb"]))
    for f in result.get("frames", []):
        if not f.get("thumb"):
            continue
        if "label" in f:
            cap = f"{f['timestamp']} {f['label']} {f['confidence']:.2f}"
            items.append((cap, f["thumb"]))
        else:
            best = max(f["hits"], key=lambda h: h["score"])
            cap = f"{f['timestamp']} {best['phrase']} {best['score']:.2f}"
            items.append((cap, f.get("crop") if f.get("crop") in thumbs else f["thumb"]))
    sheets = []
    for i in range(0, min(len(items), per_sheet * 4), per_sheet):
        chunk = [(c, Image.open(io.BytesIO(base64.b64decode(thumbs[k])))) for c, k in items[i:i + per_sheet] if k in thumbs]
        if chunk:
            sheets.append(jpeg_b64(contact_sheet(chunk), 1600, 85))
    return sheets


def candidates_text(report: dict) -> str:
    """For the chat brain after a checklist run: what was found and suggested (the phone shows the list itself)."""
    c = report.get("candidates") or []
    sug = [e for e in c if e.get("suggested")]
    L = [f"Listed {report.get('listed', len(c))} videos from {_plain(report.get('source'))}; showing {len(c)} to pick "
         f"from, {len(sug)} suggested:"]
    for e in c[:30]:
        L.append(f"- {'[suggested] ' if e.get('suggested') else ''}“{_plain(e['title'])}” {e.get('date') or ''} "
                 f"{ts(e.get('duration') or 0)} {e['url']}: {_plain(e.get('why') or e.get('why_not') or '')}")
    return "\n".join(L)


def _plain(x) -> str:
    """Text from a video (titles, what the brain read on screen) with nothing that looks like a tool call."""
    return re.sub(r"[{}\[\]<>`]", "", str(x or "")).replace("\n", " ").strip()


def summary_text(report: dict, max_chars: int = 6000) -> str:
    """Plain text for the chat brain to answer from (no pictures, no base64). Titles and notes come from other
    people's videos: braces and brackets are taken out so none of it reads as a tool call."""
    L = [f"Video scan of {report.get('source') or report['url']}: {report['listed']} videos listed, "
         f"{len(report['videos'])} watched in {report.get('seconds', '?')} s."]
    f = report.get("found")
    if f and f.get("found") == "channel":
        L.append(f"Asked for “{_plain(f['asked'])}”: picked the YouTube channel “{_plain(f['channel'])}” {f['url']}"
                 f" ({f.get('followers') or '?'} subscribers{'' if f.get('exact_name') else ', not an exact name match'})."
                 + ("" if not f.get("others") else " Other channels found: "
                    + "; ".join(f"{_plain(o['channel'])} {o['url']}" for o in f["others"])))
    elif f and f.get("found") == "discover":
        L.append(f"Asked to find “{_plain(f['asked'])}”: searched YouTube for "
                 + "; ".join(f"“{_plain(q)}”" for q in f.get("searches", [])) + f". Why those: {_plain(f.get('why'))}"
                 + " Videos were surveyed one frame a second, so each answer says whether and where it shows up.")
    elif f:
        L.append(f"Asked for “{_plain(f['asked'])}”: no channel of their own was found, so these are the top YouTube "
                 f"search results for that name.")
    if report.get("detector"):
        L.append(f"Object finder: {report['detector']}.")
    if report.get("picked"):
        L.append("Why these videos: " + "; ".join(f"“{_plain(x['title'])[:60]}”: {_plain(x['why'])}"
                                                    for x in report["picked"][:10]))
    if report.get("stopped_early"):
        L.append("You stopped the scan early: these are the findings so far.")
    said = report.get("your_verdicts") or []
    if said:
        yes = [x for x in said if x["ok"]]
        no = [x for x in said if not x["ok"]]
        if yes:
            L.append("I looked at these myself and said YES, that is it: " + "; ".join(
                f"{_plain(x['phrase'])} at {x['timestamp']} in “{_plain(x['video'])[:50]}”" for x in yes[:12]) + ".")
        if no:
            L.append("I looked at these myself and said NO, that is not it (leave them out of the answer): " + "; ".join(
                f"{_plain(x['phrase'])} at {x['timestamp']} in “{_plain(x['video'])[:50]}”" for x in no[:12]) + ".")
    for ph, names in (report.get("learned") or {}).items():
        L.append(f"Learned during this scan: what looked like {_plain(ph)} was really " + ", ".join(_plain(n) for n in names[:8])
                 + "; those are now told apart.")
    for c in (report.get("changes") or [])[:8]:
        L.append(f"Changed while it ran, {_dur(c.get('at', 0))} in: " + "; ".join(_plain(x) for x in c.get("did", []))
                 + ". Anything added was only looked for from then on.")
    for v in report["videos"]:
        how = v.get("sampled_by_motion") or v.get("motion_profile") or {}      # label scans / find scans
        L.append(f"\n“{_plain(v['title'])}” {v.get('url', '')} ({v.get('date') or 'no date'}, {ts(v.get('duration') or 0)}, "
                 f"{v.get('shots', '?')} shots, {v.get('sampled', '?')} frames looked at"
                 + (f", motion {how}" if how else "") + ")"
                 + (" You skipped this video part-way: partial." if v.get("skipped_by_you") else ""))
        for e in v.get("events", [])[:5]:
            after = {"still": "it stays put afterwards", "moving": "it still moves afterwards (weak)",
                     "unseen": "it isn't seen right afterwards"}.get(e.get("after"), "")
            L.append(f"- {e.get('rank', 'moment')}: {_plain(e['label'])} at {e['timestamp']} (confidence "
                     f"{e['confidence']}; {after}) {e.get('link', '')} : {_plain(e['note'])}")
        if report.get("event") and not v.get("events"):
            L.append("- the moment was not found")
        if v.get("dropped_unchecked"):
            L.append(f"- The double-check rejected most of what it looked at, so {v['dropped_unchecked']} other stretches "
                     f"the finder reported were dropped without a look (they were most likely the same mistake).")
        elif v.get("unchecked_stretches"):
            L.append(f"- {v['unchecked_stretches']} of the stretches below were not double-checked (out of time): likely, "
                     f"not certain.")
        quick = v.get("quick_look_only") or []
        if quick:
            L.append("- Hardly seen: " + ", ".join(_plain(x) for x in quick) + ". Every step was looked at whole, zoomed "
                     "in wherever it showed faintly and into whatever would carry it"
                     + (f"; the tiled search of the whole frame covered {v['zoomed_part']}" if v.get("zoomed_part") else
                        "; the tiled search of every whole frame was not run")
                     + ". If I ask to look closer or harder, run the scan again with \"deep\": true (a few minutes).")
        for a in v.get("appearances", []):
            if not a["frames"]:
                L.append(f"- {a['phrase']}: not seen" + (" in the quick look" if a["phrase"] in quick else ""))
                continue
            spans = ", ".join(f"{ts(x)}-{ts(y)}" for x, y in a["stretches"][:12])
            L.append(f"- {a['phrase']}: in {len(a['frames'])} sampled frames, first {ts(a['first_seen'])} "
                     f"({a.get('first_link') or ''}), last "
                     f"{ts(a['last_seen'])}; in view {spans}" + (f"; {len(a['after_event'])} frames after the moment"
                                                                 if "after_event" in a else ""))
        for f in [f for f in v.get("frames", []) if "label" in f][:30]:
            L.append(f"- {f['timestamp']}: {_plain(f['label'])} ({f['confidence']}) {_plain(f['note'])}")
    for sk in report.get("skipped", []):
        L.append(f"- skipped “{_plain(sk['title'])}”: {_plain(sk['why'])}")
    text = "\n".join(L)
    if len(text) > max_chars:
        text = text[:max_chars].rsplit("\n", 1)[0] + "\n(more in the report)"
    return text


def _prove_here(videos) -> int:
    """`python video_scan.py --prove-card VIDEO [VIDEO...]`, in the install: card_prove() with the installed finder."""
    global PROOF
    import fixer_secure
    home = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
    os.environ.update(HF_HOME=str(fixer_secure.at(home, "models")), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    # The newest folder of the finder as it is on this computer: Fixer fetches only the files it uses, so the hub's
    # own "is it all here" check refuses it (12-25, the first real run).
    snaps = Path(os.environ["HF_HOME"]) / "hub" / "models--IDEA-Research--grounding-dino-base" / "snapshots"
    here = sorted((d for d in snaps.glob("*") if d.is_dir()), key=lambda d: d.stat().st_mtime)
    finder = os.environ.get("FIXER_SCAN_FINDER") or (str(here[-1]) if here else "")
    if not finder:
        sys.exit("The object finder is not on this computer yet: run one video search first.")
    PROOF = home / "card_frames.json"
    return 0 if card_prove(videos, GroundingDino(finder, 0.30, 0.25, "cuda")) else 1


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] != ["--prove-card"] or not sys.argv[2:]:
        sys.exit("usage: video_scan.py --prove-card VIDEO [VIDEO...]")
    logging.basicConfig(level=logging.INFO)
    sys.exit(_prove_here(sys.argv[2:]))
