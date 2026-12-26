"""Checks of videos on the graphics card (12-25): the reading wrapper, the made-video writer, cut clips and label scans.
The card is only ever a FAKE here: no hardware decoder or encoder is opened. The processor paths are real (OpenCV and
PyAV on small clips made here).

    python desktop\\gpu_video_test.py        (the install's venv: needs numpy, opencv, av, Pillow, torch, transformers)
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import logging
import os
import json
import shutil
import struct
import sys
import tempfile
import threading
import types
from fractions import Fraction
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer_gpu_video_test_")
os.environ["FIXER_HOME"] = TMP
os.environ["FIXER_COMFY"] = "0"
os.environ["FIXER_GPU_VIDEO"] = "0"                    # tests never open the card; the cases below use fakes
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.modules["PyNvVideoCodec"] = None                   # where it is installed too: a test never opens a hardware session
import av  # noqa: E402
import av.codec.hwaccel  # noqa: E402,F401
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

import fixer_desktop as fd  # noqa: E402
import brain_files as bf  # noqa: E402
import video_scan as vs  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
MARK = "PRIVATE-PATH-AND-TEXT"                         # must never reach a log line
LINES: list[str] = []
REAL_OPEN, REAL_CAPTURE = av.open, cv2.VideoCapture


class Keep(logging.Handler):
    def emit(self, record):
        LINES.append(record.getMessage())


logging.getLogger("fixer").addHandler(Keep())


def check(cond, msg: str):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


def card(on: bool):
    """The knob for one case. Only ever turned on around fakes."""
    if on:
        os.environ.pop("FIXER_GPU_VIDEO", None)
        vs.SETTING = lambda: True
    else:
        os.environ["FIXER_GPU_VIDEO"] = "0"


def logged() -> list[str]:
    out = [x for x in LINES if x.startswith("video:")]
    check(not any(MARK in x or TMP in x for x in LINES), f"nothing private in the log {out}")
    LINES.clear()
    return out


# ------------------------------------------------------------------------------------------------- reading frames
class FakeCap:
    """A cv2 capture of `total` frames whose pictures are their own numbers. The hardware one can stop or go bad."""
    opened: list = []

    def __init__(self, path, *args, total=100, hw_ok=True, grab_fails_at=None, retrieve_fails_at=None):
        self.hw = bool(args)
        self.total, self.hw_ok, self.pos, self.seeks = total, hw_ok, 0, []
        self.grab_fails_at, self.retrieve_fails_at = grab_fails_at, retrieve_fails_at
        FakeCap.opened.append(self)

    def isOpened(self):
        return True

    def get(self, prop):
        if prop == cv2.CAP_PROP_HW_ACCELERATION:
            return 2.0 if self.hw and self.hw_ok else 0.0
        return float(self.total) if prop == cv2.CAP_PROP_FRAME_COUNT else 30.0

    def set(self, prop, value):
        if prop == cv2.CAP_PROP_POS_FRAMES:
            self.pos = int(value)
            self.seeks.append(self.pos)

    def grab(self):
        if self.pos >= self.total or (self.hw and self.pos == self.grab_fails_at):
            return False
        self.pos += 1
        return True

    def retrieve(self):
        if self.hw and self.pos - 1 == self.retrieve_fails_at:
            return False, None
        return True, self.pos - 1

    def release(self):
        pass


def read_all(**kw) -> list[int]:
    FakeCap.opened = []
    cv2.VideoCapture = lambda path, *a: FakeCap(path, *a, **kw)
    got = []
    try:
        c = vs.Capture(Path(TMP) / f"{MARK}.mp4")
        while c.grab():
            ok, frame = c.retrieve()
            if ok:
                got.append(frame)
        c.release()
    finally:
        cv2.VideoCapture = REAL_CAPTURE
    return got


def case_capture():
    card(True)
    check(read_all() == list(range(100)) and len(FakeCap.opened) == 1 and FakeCap.opened[0].hw, "the card reads it all")
    check(logged() == [], "the real end is no fallback")
    got = read_all(hw_ok=False)
    check(got == list(range(100)) and not FakeCap.opened[-1].hw, "not offered: the processor reads it")
    check(len(logged()) == 1, "not offered: one line")
    got = read_all(grab_fails_at=40)
    check(got == list(range(100)), f"stopped part way: every frame still arrives once ({len(got)})")
    check(FakeCap.opened[-1].seeks == [] and not FakeCap.opened[-1].hw,
          "the processor counts on to frame 40: no seek by number in a video read from the start")
    check(len(logged()) == 1, "stopped part way: one line")
    got = read_all(retrieve_fails_at=40)
    check(got == list(range(100)) and FakeCap.opened[-1].seeks == [], "a bad picture: the processor takes that frame")
    check(len(logged()) == 1, "a bad picture: one line")
    FakeCap.opened = []
    cv2.VideoCapture = lambda path, *a: FakeCap(path, *a, grab_fails_at=40)
    try:
        c = vs.Capture("x")
        c.set(cv2.CAP_PROP_POS_FRAMES, 30)
        got = [c.retrieve()[1] for _ in range(20) if c.grab()]
    finally:
        cv2.VideoCapture = REAL_CAPTURE
    check(got == list(range(30, 50)) and FakeCap.opened[-1].seeks == [40], "read by seeking: the processor seeks too")
    check(len(logged()) == 1, "read by seeking: one line")
    got = read_all(grab_fails_at=0)
    check(got == list(range(100)) and len(logged()) == 1, "a card that never gives a frame")

    def broken(path, *a):
        if a:
            raise RuntimeError(MARK)
        return FakeCap(path)
    cv2.VideoCapture = broken
    try:
        check(vs.Capture("x").grab(), "an error opening on the card: the processor opens it")
    finally:
        cv2.VideoCapture = REAL_CAPTURE
    check(len(logged()) == 1, "an error opening: one line, no error text")


def case_knob():
    for how in ("env", "knob", "no server"):
        card(True)
        if how == "env":
            os.environ["FIXER_GPU_VIDEO"] = "0"
        else:
            vs.SETTING = (lambda: False) if how == "knob" else None
        check(read_all() == list(range(100)) and not any(c.hw for c in FakeCap.opened), f"{how}: the card is not tried")
    check(logged() == [], "off is not a fallback")
    card(False)
    real = fd._local_config
    try:
        fd._local_config = lambda: {"gpu_video": 0}
        check(fd._tune("gpu_video", 1) == 0, "local.json gpu_video 0 is read")
        fd._local_config = lambda: {}
        os.environ["FIXER_GPU_VIDEO"] = "0"
        check(fd._tune("gpu_video", 1) == 0, "FIXER_GPU_VIDEO=0 is read")
        del os.environ["FIXER_GPU_VIDEO"]
        check(fd._tune("gpu_video", 1) == 1, "on by default")
    finally:
        fd._local_config = real
        card(False)


# ------------------------------------------------------------------------------------------------- writing videos
class CardStream:
    """Stands in for an h264_nvenc stream: really libx264 underneath, failing where a case says so."""

    def __init__(self, real, options, fail_open=False, fail_at=None, fail_flush=False):
        self.__dict__.update(real=real, options=options, fail_open=fail_open, fail_at=fail_at, fail_flush=fail_flush,
                             n=0, opened=False)
        self.__dict__["codec_context"] = types.SimpleNamespace(open=self._open)

    def _open(self):
        if self.fail_open:
            raise OSError(MARK)
        self.__dict__["opened"] = True

    def __setattr__(self, name, value):
        setattr(self.real, name, value)

    def __getattr__(self, name):
        return getattr(self.__dict__["real"], name)

    def encode(self, frame=None):
        if frame is None:
            if self.fail_flush:
                raise OSError(MARK)
        else:
            if self.n == self.fail_at:
                raise OSError(MARK)
            self.__dict__["n"] = self.n + 1
        return self.real.encode(frame)


class Out:
    def __init__(self, real, made, how):
        self.real, self.made, self.how = real, made, how

    def add_stream(self, codec, rate=None, options=None, **kw):
        self.made.append((codec, dict(options or {}), rate))
        if "nvenc" in codec:                               # never the real one
            st = CardStream(self.real.add_stream("libx264", rate=rate, options={"preset": "veryfast"}), options, **self.how)
            self.made.append(st)
            return st
        return self.real.add_stream(codec, rate=rate, options=options, **kw)

    def __getattr__(self, name):
        return getattr(self.real, name)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.real.close()


def fake_av(made: list, opened: list | None = None, **how):
    """av.open with the card faked: no nvenc stream and no hardware decoder ever reaches PyAV."""
    def open_(file, *a, **kw):
        hw = kw.pop("hwaccel", None)
        if hw is not None and opened is not None:
            opened.append(hw)
        real = REAL_OPEN(file, *a, **kw)
        return Out(real, made, how) if "w" in (a[0] if a else kw.get("mode", "r")) else real
    return open_


def frames_in(data: bytes) -> tuple[int, str, str]:
    with REAL_OPEN(io.BytesIO(data)) as c:
        s = c.streams.video[0]
        return sum(1 for _ in c.decode(s)), s.codec_context.name, s.codec_context.pix_fmt


def write(n=12, png_from=0, **how):
    made: list = []
    av.open = fake_av(made, **how)
    try:
        wr = fd._Mp4Writer(16)
        wr.open(64, 48)
        for k in range(n):
            fr = np.full((48, 64, 3), k * 15, np.uint8)
            png = None
            if k >= png_from:
                from PIL import Image
                b = io.BytesIO()
                Image.fromarray(fr).save(b, "PNG")
                png = b.getvalue()
            wr.add(fr, png=png)
        return wr.finish(), made
    finally:
        av.open = REAL_OPEN


def case_writer():
    card(True)
    data, made = write()
    codecs = [m[0] for m in made if isinstance(m, tuple)]
    check(codecs == ["h264_nvenc"], f"the card encodes, one stream for open() and add() {codecs}")
    o = made[0][1]
    check(o == vs.NVENC and o["preset"] == "p6" and o["tune"] == "hq" and o["rc"] == "vbr" and o["cq"] == "19"
          and "spatial-aq" in o and "crf" not in o, f"the card's settings {o}")
    check(made[1].opened, "the session is opened before the first frame")
    check(frames_in(data)[0] == 12 and logged() == [], "12 frames, no line")
    for name, how in (("won't open", {"fail_open": True}), ("fails on frame 7", {"fail_at": 7}),
                      ("fails on the first frame", {"fail_at": 0}), ("fails at the end", {"fail_flush": True})):
        data, made = write(png_from=3, **how)
        codecs = [m[0] for m in made if isinstance(m, tuple)]
        check(codecs == ["h264_nvenc", "libx264"], f"{name}: the processor takes over {codecs}")
        check(made[-1][1] == {"crf": "19", "preset": "medium"}, f"{name}: today's settings {made[-1]}")
        n, codec, fmt = frames_in(data)
        check(n == 12 and codec == "h264" and fmt == "yuv420p", f"{name}: a whole playable file ({n} {codec} {fmt})")
        check(len(logged()) == 1, f"{name}: one line")
    card(False)
    data, made = write()
    check([m[0] for m in made] == ["libx264"] and frames_in(data)[0] == 12 and logged() == [], "off: the processor only")
    wr = fd._Mp4Writer(16)
    wr.open(64, 48)
    check(wr.finish() == b"", "opened but never fed: nothing")
    wr = fd._Mp4Writer(16)
    wr.open(128, 96)
    wr.add(np.zeros((48, 64, 3), np.uint8))
    with REAL_OPEN(io.BytesIO(wr.finish())) as c:
        check(c.streams.video[0].codec_context.width == 64, "frames of another size than asked: the frames decide")


# ------------------------------------------------------------------------------------------------- clips, scans
COLOURS = ((200, 30, 30), (30, 180, 40), (40, 50, 210), (220, 210, 60), (30, 30, 30))


def make_clip(path: Path, secs=(2.0, 1.2, 0.8, 2.5, 1.5), fps=30) -> list[float]:
    """Shots of one colour each with a small square moving over them; returns where each shot starts."""
    starts, t = [], 0.0
    with REAL_OPEN(str(path), "w") as out:
        st = out.add_stream("libx264", rate=fps, options={"preset": "veryfast"})
        st.width, st.height, st.pix_fmt = 320, 180, "yuv420p"
        k = 0
        for sec, colour in zip(secs, COLOURS):
            starts.append(round(t, 2))
            t += sec
            for i in range(int(round(sec * fps))):
                fr = np.full((180, 320, 3), colour, np.uint8)
                fr[60:90, 10 + i * 3 % 280:40 + i * 3 % 280] = 255 - np.array(colour, np.uint8)
                for p in st.encode(av.VideoFrame.from_ndarray(fr, format="rgb24")):
                    out.mux(p)
                k += 1
        for p in st.encode():
            out.mux(p)
    return starts


def case_shots_and_scan():
    card(False)
    path = Path(TMP) / "shots.mp4"
    starts = make_clip(path)
    fps, duration, times, scores, cuts = vs.survey_pass(path, threading.Event(), float("inf"), None,
                                                        cut_threshold=27, grid_s=vs.STEP, min_gap=0.5)
    check(len(cuts) == len(starts) and all(abs(a - b) <= 0.15 for a, b in zip(cuts, starts)),
          f"the shots are found where they are {cuts} {starts}")
    check(abs(duration - 8.0) < 0.1 and len(times) == len(scores) and 75 <= len(times) <= 81,
          f"motion on the 0.1 s grid {len(times)} {duration}")
    old = old_shots(path)
    cuts = label_shots(path)
    check(len(cuts) == len(starts) and all(abs(a - b) <= 0.15 for a, b in zip(cuts, starts)),
          f"the shots are found from frame to frame too {cuts} {starts}")
    check(old is None or (len(old) == len(cuts) and all(abs(a - b) <= 0.15 for a, b in zip(old, cuts))),
          f"the same shot list as scenedetect's {old} {cuts}")

    made = []

    class Counting(vs.Capture):
        def __init__(self, p):
            made.append(self)
            super().__init__(p)
    real = vs.Capture
    vs.Capture = Counting
    try:
        asked = []

        def ask(system, text, image):
            asked.append(text)
            return '{"label": "a square", "confidence": 0.5}'
        prog = vs.Progress(lambda s: None, lambda v: None)
        result, pictures = vs.scan_one(path, {"id": "v"}, find=[], event="", labels=[], question="", det=None,
                                       ask_image=ask, tune=lambda k, d: d, prog=prog, cancel=threading.Event())
    finally:
        vs.Capture = real
    check(len(made) == 2, f"a label scan reads the video once, then seeks for its label frames ({len(made)})")
    check(result["shots"] == len(starts), f"shots in the report {result['shots']}")
    check(result["frames"] and len(result["frames"]) == len(asked) == len(pictures["thumbs"]), "every chosen frame labelled")
    check(logged() == [], "no card, no line")


def old_shots(path: Path) -> list[float] | None:
    """scenedetect's shot list, which the scan's own must stay close to."""
    try:
        from scenedetect import ContentDetector, detect
    except ImportError:
        print("(scenedetect is not here: no comparison with it)")
        return None
    return sorted({0.0, *(round(s[0].get_seconds(), 2) for s in detect(str(path), ContentDetector(threshold=27)))})


def label_shots(path: Path) -> list[float]:
    return vs.survey_pass(path, threading.Event(), float("inf"), None, cut_threshold=27, grid_s=vs.STEP,
                          min_gap=0.5, every_frame=True)[4]


def case_pan():
    """One shot, the camera moving: much changes in 0.1 s, little from one frame to the next."""
    card(False)
    blocks = np.random.default_rng(3).integers(0, 256, (3, 16, 3), np.uint8)
    wide = np.repeat(np.repeat(blocks, 120, 0), 160, 1)                      # 360 x 2560
    for step in (8, 16, 24):
        path = Path(TMP) / f"pan{step}.mp4"
        with REAL_OPEN(str(path), "w") as out:
            st = out.add_stream("libx264", rate=30, options={"preset": "veryfast"})
            st.width, st.height, st.pix_fmt = 640, 360, "yuv420p"
            for k in range(150):
                fr = np.ascontiguousarray(np.roll(wide, -k * step, 1)[:, :640])
                for p in st.encode(av.VideoFrame.from_ndarray(fr, format="rgb24")):
                    out.mux(p)
            for p in st.encode():
                out.mux(p)
        cuts = label_shots(path)
        check(cuts == [0.0], f"a pan of {step} px a frame is one shot {cuts}")
        old = old_shots(path)
        check(old is None or len(old) == len(cuts), f"as scenedetect has it {old} {cuts}")


def case_variable_rate():
    """Label frames of a video whose frame rate varies: the picture asked for, by number."""
    card(False)
    shade = lambda k: k % 8 * 32 + 16                                        # noqa: E731
    path = Path(TMP) / "vfr.mp4"
    with REAL_OPEN(str(path), "w") as out:
        st = out.add_stream("libx264", rate=30, options={"preset": "veryfast", "bf": "0"})
        st.width, st.height, st.pix_fmt = 64, 48, "yuv420p"
        st.codec_context.time_base = Fraction(1, 600)
        at = 0
        for k in range(90):
            fr = av.VideoFrame.from_ndarray(np.full((48, 64, 3), shade(k), np.uint8), format="rgb24")
            fr.pts, fr.time_base = at, Fraction(1, 600)
            at += 100 if 20 <= k < 40 else 20
            for p in st.encode(fr):
                out.mux(p)
        for p in st.encode():
            out.mux(p)
    fps = vs.survey_pass(path, threading.Event(), float("inf"), None)[0]
    check(not vs.even_frames(path, fps), "a varying rate is seen")
    wanted = (0, 40, 75)
    plan = [{"t": k / fps, "level": "low", "why": "steady"} for k in wanted]
    thumbs: dict = {}
    out_ = vs._label_pass(path, plan, fps, [], "", lambda *a: "{}", lambda k, d: d,
                          vs.Progress(lambda s: None, lambda v: None), threading.Event(), thumbs, 64, "v")
    from PIL import Image
    got = [float(np.asarray(Image.open(io.BytesIO(base64.b64decode(thumbs[f["thumb"]])))).mean()) for f in out_]
    check(len(got) == 3 and all(abs(g - shade(k)) < 10 for g, k in zip(got, wanted)),
          f"each label frame is the one asked for {got} {[shade(k) for k in wanted]}")
    make_clip(Path(TMP) / "even.mp4")
    check(vs.even_frames(Path(TMP) / "even.mp4", 30.0), "a constant rate is seen")


def case_clip():
    path = Path(TMP) / "source.mp4"
    make_clip(path)
    folder = Path(TMP)
    left = lambda: list(folder.glob("clip_*.mp4"))                       # noqa: E731
    real_hw = sys.modules["av.codec.hwaccel"]
    sys.modules["av.codec.hwaccel"] = types.SimpleNamespace(HWAccel=lambda *a, **k: ("card", a, k))
    try:
        card(True)
        made, hw = [], []
        av.open = fake_av(made, hw)
        data = bf.cut_clip(path, None, 1.0, 4.0, threading.Event())
        o = made[0][1]
        check(made[0][0] == "h264_nvenc" and len(hw) == 1 and hw[0][1] == ("cuda",), "the card decodes and encodes")
        check("cq" not in o and o["maxrate"] == "5000000" and o["bufsize"] == "10000000", f"held to the size budget {o}")
        check(85 <= frames_in(data)[0] <= 92 and left() == [], "the clip is there, the file is not")
        check(len(logged()) == 1, "the fake decoder isn't on the card: one line for that")
        for name, how in (("won't encode", {"fail_at": 0}), ("fails part way", {"fail_at": 20})):
            made, hw = [], []
            av.open = fake_av(made, hw, **how)
            data = bf.cut_clip(path, None, 1.0, 4.0, threading.Event())
            codecs = [m[0] for m in made if isinstance(m, tuple)]
            check(codecs == ["h264_nvenc", "libx264"] and made[-1][1] == {"preset": "veryfast"},
                  f"{name}: the processor's way again {codecs}")
            check(85 <= frames_in(data)[0] <= 92 and left() == [], f"{name}: a whole clip, no part file")
            check(any("the clip" in x and "OSError" in x for x in logged()), f"{name}: said once, by the error's name")

        stop = threading.Event()
        stop.set()
        made = []
        av.open = fake_av(made)
        try:
            bf.cut_clip(path, None, 1.0, 4.0, stop)
            check(False, "a stop raises")
        except bf.Trouble as e:
            check(str(e) == "stopped", "stopped")
        check(len([m for m in made if isinstance(m, tuple)]) == 1 and left() == [], "a stop is not tried again")
        LINES.clear()
        card(False)
        made, hw = [], []
        av.open = fake_av(made, hw)
        bf.cut_clip(path, None, 1.0, 4.0, threading.Event())
        check([m[0] for m in made] == ["libx264"] and hw == [] and logged() == [], "off: the processor only")
    finally:
        av.open = REAL_OPEN
        sys.modules["av.codec.hwaccel"] = real_hw


# ------------------------------------------------------------------ a made video's frames without the PNG step

class FakeComfy:
    """The three pages of ComfyUI that _comfy_run uses, on a free port of this process, running the REAL source of
    Fixer's node (with stand-ins for ComfyUI's own modules) on `images` when the workflow asks for it."""

    def __init__(self, images, spoil=None):
        self.images, self.spoil, self.asked, self.sockets = images, spoil, [], {}
        self.keys, self.stops = set(), 0
        mm = types.ModuleType("comfy.model_management")
        mm.throw_exception_if_processing_interrupted = lambda: setattr(self, "stops", self.stops + 1)
        comfy = types.ModuleType("comfy")
        comfy.model_management = mm
        server = types.ModuleType("server")
        server.PromptServer = types.SimpleNamespace(instance=self)
        old = {k: sys.modules.get(k) for k in ("comfy", "comfy.model_management", "server")}
        sys.modules.update({"comfy": comfy, "comfy.model_management": mm, "server": server})
        try:
            space: dict = {}
            exec(compile(fd.FRAMES_SOURCE, "fixer_frames.py", "exec"), space)
        finally:
            for k, v in old.items():
                sys.modules.pop(k) if v is None else sys.modules.__setitem__(k, v)
        self.node = space["NODE_CLASS_MAPPINGS"]
        self.client_id, self.sent = None, []

    def send_sync(self, event, data, sid=None):
        self.sent.append((struct.pack(">I", event) + data, sid))          # as ComfyUI's encode_bytes does

    async def ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.keys.add(request.headers.get("X-Fixer-Key"))
        self.sockets[request.query["clientId"]] = ws
        async for _ in ws:
            pass
        return ws

    async def prompt(self, request):
        body = await request.json()
        kind, cid = body["prompt"]["16"]["class_type"], body["client_id"]
        self.asked.append(kind)
        if kind == fd.FRAMES_NODE and self.spoil == "refuse":
            return web.json_response({"error": "unknown node"}, status=400)
        asyncio.ensure_future(self.play(kind, self.sockets[cid], cid))
        return web.json_response({"prompt_id": "p1"})

    async def play(self, kind, ws, cid):
        say = lambda t, **d: ws.send_json({"type": t, "data": {"prompt_id": "p1", **d}})  # noqa: E731
        await say("progress", value=1, max=2, node="13")
        if kind == fd.FRAMES_NODE:
            if self.spoil == "raise":
                await say("execution_error", node_id="16", exception_type="RuntimeError", exception_message=MARK)
                return
            self.client_id, self.sent = cid, []
            self.node[kind]().send([types.SimpleNamespace(cpu=lambda x=x: types.SimpleNamespace(numpy=lambda: x))
                                    for x in self.images])
            sent = [m for m, sid in self.sent if sid == cid]
            if self.spoil == "short":
                sent = sent[:-1]
            if self.spoil == "cut":
                sent[1] = sent[1][:-5]
            for m in sent:
                await ws.send_bytes(m)
        else:
            for x in self.images:                      # ComfyUI's SaveImageWebsocket
                b = io.BytesIO()
                Image.fromarray(np.clip(255. * x, 0, 255).astype(np.uint8)).save(b, format="PNG", compress_level=1)
                await ws.send_bytes(struct.pack(">II", 1, 2) + b.getvalue())
        await say("executing", node=None)

    @contextlib.contextmanager
    def up(self):
        loop, ready = asyncio.new_event_loop(), threading.Event()

        async def start():
            app = web.Application()
            app.router.add_get("/ws", self.ws)
            app.router.add_post("/prompt", self.prompt)
            app.router.add_post("/history", lambda r: asyncio.sleep(0, web.Response()))
            self.runner = web.AppRunner(app, shutdown_timeout=0.1)
            await self.runner.setup()
            site = web.TCPSite(self.runner, "127.0.0.1", 0)
            await site.start()
            self.port = site._server.sockets[0].getsockname()[1]
            ready.set()

        t = threading.Thread(target=lambda: (loop.run_until_complete(start()), loop.run_forever()), daemon=True)
        t.start()
        check(ready.wait(10), "the stand-in ComfyUI is up")
        old, fd.COMFY_PORT = fd.COMFY_PORT, self.port
        try:
            yield self
        finally:
            fd.COMFY_PORT = old
            asyncio.run_coroutine_threadsafe(self.runner.cleanup(), loop).result(10)
            loop.call_soon_threadsafe(loop.stop)
            t.join(10)
            loop.close()


def case_plain_frames():
    rng = np.random.default_rng(3)
    images = [rng.uniform(-0.1, 1.1, (32, 48, 3)).astype(np.float32) for _ in range(5)]
    want = [np.clip(255. * x, 0, 255).astype(np.uint8) for x in images]
    wf = {"13": {"class_type": "KSamplerAdvanced", "inputs": {}},
          "16": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["15", 0]}}}
    fd.COMFY.key = "k" * 64
    asks = []
    real_get, real_running = fd.COMFY._get, fd.COMFY.running
    fd.COMFY.running = lambda: True
    has = [{fd.FRAMES_NODE: {}}]

    def get(path, timeout=3):
        asks.append(path)
        return has[0]
    fd.COMFY._get = get

    def part(spoil=None):
        LINES.clear()
        with FakeComfy(images, spoil).up() as c:
            got = fd._part_frames(wf, lambda o: None, threading.Event(), "Creating video…")
        check(len(got) == 5 and all(np.array_equal(
            np.asarray(Image.open(io.BytesIO(g)).convert("RGB")) if isinstance(g, bytes) else g, w)
            for g, w in zip(got, want)), f"{spoil}: every pixel as ComfyUI's own PNG gives it")
        return c, got, [x for x in LINES if "come as PNG" in x]
    try:
        fd.COMFY.frames_ok = None
        c, got, said = part()
        check(all(isinstance(g, np.ndarray) for g in got) and c.asked == [fd.FRAMES_NODE] and said == [],
              f"plain frames, one run, nothing to report {c.asked} {said}")
        check(c.stops == 5 and c.keys == {"k" * 64}, "the node looks for a stop at every frame; the socket carries the key")
        check(wf["16"]["class_type"] == "SaveImageWebsocket", "the caller's workflow is not changed")
        part()
        check(asks == [f"/object_info/{fd.FRAMES_NODE}"], f"ComfyUI is asked once per start {asks}")
        for spoil in ("refuse", "raise", "short", "cut"):
            fd.COMFY.frames_ok = None
            c, got, said = part(spoil)
            check(c.asked == [fd.FRAMES_NODE, "SaveImageWebsocket"] and all(isinstance(g, bytes) for g in got),
                  f"{spoil}: asked again as PNG {c.asked}")
            check(len(said) == 1 and MARK not in said[0], f"{spoil}: one log line, no text of ComfyUI's {said}")
            c, got, said = part(spoil)
            check(c.asked == ["SaveImageWebsocket"] and said == [], f"{spoil}: PNG until ComfyUI's next start")
        fd.COMFY.frames_ok, has[0] = None, {}
        c, _, said = part()
        check(c.asked == ["SaveImageWebsocket"] and len(said) == 1, "no such node there: PNG, one log line")
        fd.COMFY.frames_ok, has[0] = None, {fd.FRAMES_NODE: {}}
        os.environ["FIXER_VIDEO_RAW_FRAMES"] = "0"
        c, _, said = part()
        check(c.asked == ["SaveImageWebsocket"] and said == [], "video_raw_frames 0: PNG")
        c = FakeComfy(images)
        try:
            c.node[fd.FRAMES_NODE]().send([])
            check(False, "the node must refuse to send without a client")
        except RuntimeError:
            check(c.sent == [], "without a client nothing is sent to anybody")
    finally:
        os.environ.pop("FIXER_VIDEO_RAW_FRAMES", None)
        fd.COMFY._get, fd.COMFY.running, fd.COMFY.frames_ok, fd.COMFY.key = real_get, real_running, None, ""


def case_frames_node_file():
    folder = fd.COMFY_DIR / "custom_nodes"
    check(str(folder).startswith(TMP), "inside the throwaway folder")
    LINES.clear()
    fd._put_frames_node()
    check(any("couldn't be written" in x for x in LINES) and not folder.exists(), "no ComfyUI folder: said, nothing made")
    folder.mkdir(parents=True)
    try:
        fd._put_frames_node()
        f = folder / "fixer_frames.py"
        check([p.name for p in folder.iterdir()] == ["fixer_frames.py"] and f.read_bytes() == fd.FRAMES_SOURCE.encode(),
              "the node's file, nothing beside it")
        os.utime(f, (1, 1))
        fd._put_frames_node()
        check(f.stat().st_mtime == 1, "the same file is left alone")
        f.write_text("something else")
        fd._put_frames_node()
        check(f.read_bytes() == fd.FRAMES_SOURCE.encode(), "a changed file is put right")
    finally:
        shutil.rmtree(fd.COMFY_DIR, ignore_errors=True)


# ------------------------------------------------------------------------------------- frames kept in card memory
class FakeDecoder:
    """Stands in for PyNvVideoCodec.SimpleDecoder: PyAV's own frames as NV12 in ordinary memory. Every batch is handed
    out in the SAME memory, as the real one does, so a frame that wasn't copied shows up as a wrong picture."""
    made: list = []
    how: dict = {}

    def __init__(self, file, **kw):
        if self.how.get("wont_open"):
            raise RuntimeError(MARK)
        self.kw, self.file, self.n, self.asked = kw, file, 0, 0
        self.c = REAL_OPEN(file)
        self.frames = self.c.decode(video=0)
        self.pool: list = []
        FakeDecoder.made.append(self)

    def get_batch_frames(self, size):
        out = []
        for k in range(size):
            if self.n == self.how.get("raises_at"):
                raise RuntimeError(MARK)
            fr = None if self.n == self.how.get("ends_at") else next(self.frames, None)
            if fr is None:
                break
            nv = fr.reformat(format="nv12").to_ndarray()
            if len(self.pool) <= k:
                self.pool.append(nv.copy())
            self.pool[k][:] = nv
            bad = self.n == self.how.get("bad_at")
            out.append(torch.from_numpy(self.pool[k][:-2] if bad else self.pool[k]))
            self.n += 1
        return out


@contextlib.contextmanager
def card_memory(installed=True, **how):
    """The survey with the card's decoder faked. OpenCV reads on the processor whatever it is asked."""
    FakeDecoder.made, FakeDecoder.how = [], how
    kept = sys.modules["PyNvVideoCodec"], vs._card_queue, vs.PROOF, vs.card_key
    vs.card_key = lambda: {"code": vs.CARD_CODE, "library": "fake", "torch": "fake"}
    vs.PROOF = Path(TMP) / "card_frames.json"
    vs.PROOF.write_text(json.dumps(vs.card_key()), "utf-8")
    sys.modules["PyNvVideoCodec"] = types.SimpleNamespace(SimpleDecoder=FakeDecoder) if installed else None
    vs._card_queue = lambda: (7, None)
    cv2.VideoCapture = lambda path, *a: REAL_CAPTURE(path)
    card(True)
    try:
        yield
    finally:
        card(False)
        cv2.VideoCapture = REAL_CAPTURE
        vs._card_queue = kept[1]
        sys.modules["PyNvVideoCodec"] = kept[0]
        vs.PROOF, vs.card_key = kept[2], kept[3]


def survey(path, every=1.0, **kw):
    pics: list = []
    out = vs.survey_pass(path, threading.Event(), every, pics.extend, batch=3, **kw)
    return out, pics


def picture_gap(a, b) -> float:
    a, b = (np.asarray(x.convert("RGB")).astype(int) for x in (a, b))
    return float(np.abs(a - b).mean()) if a.shape == b.shape else 999.0


def same(got, want, what: str, kinds=None):
    (fps, dur, times, scores, cuts), pics = got
    (fps0, dur0, times0, scores0, cuts0), pics0 = want
    check(fps == fps0 and dur == dur0 and times == times0 and cuts == cuts0, f"{what}: the same times and shots {cuts} {cuts0}")
    gap = max(abs(a - b) for a, b in zip(scores, scores0))
    check(gap < 0.002, f"{what}: the same motion ({gap:.4f})")
    check([t for t, _ in pics] == [t for t, _ in pics0], f"{what}: the same looks")
    gaps = [picture_gap(a, b) for (_, a), (_, b) in zip(pics, pics0)]
    check(max(gaps) < 3, f"{what}: every look shows its own frame {max(gaps):.2f}")
    if kinds is not None:
        check({isinstance(p, vs.CardPic) for _, p in pics} == kinds, f"{what}: where the looks are kept")


def make_scene(path: Path, w=640, h=360, space=1, n=150):
    """Three shots of blurry colour patches, the camera moving; tagged BT.709 (space 1) like most online video."""
    rng = np.random.default_rng(5)
    with REAL_OPEN(str(path), "w") as out:
        st = out.add_stream("libx264", rate=30, options={"preset": "veryfast"})
        st.width, st.height, st.pix_fmt = w, h, "yuv420p"
        st.codec_context.colorspace = space
        for shot in range(3):
            wide = cv2.resize(rng.integers(0, 256, (9, 32, 3), np.uint8), (w * 2, h), interpolation=cv2.INTER_CUBIC)
            for k in range(n // 3):
                fr = av.VideoFrame.from_ndarray(np.ascontiguousarray(wide[:, k * shot * 2:][:, :w]), format="rgb24")
                fr.colorspace = space
                for p in st.encode(fr):
                    out.mux(p)
        for p in st.encode():
            out.mux(p)


def case_card_survey():
    LINES.clear()
    path = Path(TMP) / f"{MARK}-scene.mp4"
    for space in (1, 5):
        make_scene(path, space=space)
        for every_frame in (False, True):
            card(False)
            want = survey(path, every_frame=every_frame)
            with card_memory():
                got = survey(path, every_frame=every_frame)
            same(got, want, f"kept on the card, colours {space}, every frame {every_frame}", {True})
            dec = FakeDecoder.made[0]
            check(len(FakeDecoder.made) == 1 and dec.kw["cuda_context"] == 7 and dec.kw["use_device_memory"],
                  "one decoder, in torch's context")
            check(dec.file.closed, "the file is let go of: it is deleted next")
            check(logged() == [], "the real end is no fallback, no line")
    check(len(want[0][4]) == 3, f"three shots {want[0][4]}")
    for what, how, kinds in (("stops part way", {"ends_at": 70}, {True, False}), ("fails part way", {"raises_at": 72}, {True, False}),
                             ("a frame of another size", {"bad_at": 70}, {True, False}),
                             ("won't open", {"wont_open": True}, {False}), ("not installed", {"installed": False}, {False})):
        with card_memory(**how):
            got = survey(path, every_frame=True)
        same(got, want, what, kinds)
        lines = logged()
        check(sum("card memory" in x for x in lines) == 1, f"{what}: one line {lines}")
        check(all(d.file.closed for d in FakeDecoder.made), f"{what}: the file is let go of")
    card(False)
    with card_memory():
        os.environ["FIXER_GPU_VIDEO"] = "0"
        survey(path)
        check(FakeDecoder.made == [] and logged() == [], "gpu_video off: not tried, no line")
    path.unlink()                                          # nothing holds it


def case_card_scan():
    """A whole search for a thing: the finder is handed the survey's own frames, and the report comes out the same."""
    path = Path(TMP) / "scan.mp4"
    make_scene(path)

    class Finder:
        name = "fake"

        def __init__(self):
            self.kinds = set()

        def detect(self, images, phrases):
            self.kinds |= {type(im) for im in images}
            return [[{"phrase": "thing", "score": 0.9, "box": [0.2, 0.2, 0.5, 0.6]}] for _ in images]
    results = []
    for kept in (False, True):
        card(False)
        finder = Finder()
        with (card_memory() if kept else contextlib.nullcontext()):
            result, pictures = vs.scan_one(
                path, {"id": "v"}, find=["thing"], event="", labels=[], question="", det=finder,
                ask_image=lambda *a: '{"is_it": true, "confidence": 0.9}', tune=lambda k, d: d,
                prog=vs.Progress(lambda s: None, lambda v: None), cancel=threading.Event())
        results.append((finder.kinds, [(f["t"], f["hits"]) for f in result["frames"]], sorted(pictures["thumbs"])))
        LINES.clear()                                      # (jumping back to a find is still Capture's)
    (k0, *plain), (k1, *kept) = results
    check(k0 == {Image.Image} and k1 == {vs.CardPic}, f"the finder gets the survey's frames where they are {k0} {k1}")
    check(plain == kept and plain[0] and plain[1], "the same finds and thumbnails")


def case_card_declines():
    """What the card path leaves to Capture: a video turned on its side, 10-bit, no room on the card."""
    path = Path(TMP) / "plain.mp4"
    make_scene(path, n=30)
    real = vs._card_queue

    def full():
        raise MemoryError(MARK)
    with card_memory():
        vs._card_queue = full
        c = vs.survey_capture(path)
        check(isinstance(c, vs.Capture) and FakeDecoder.made == [], "a full card is not tried")
        c.release()

        class Turned:
            def __init__(self, p, *a):
                self.c = REAL_CAPTURE(p)

            def get(self, prop):
                return 90.0 if prop == cv2.CAP_PROP_ORIENTATION_META else self.c.get(prop)

            def __getattr__(self, name):
                return getattr(self.c, name)
        vs._card_queue = lambda: (7, None)
        cv2.VideoCapture = Turned
        c = vs.survey_capture(path)
        check(isinstance(c, vs.Capture) and FakeDecoder.made == [], "a turned video: Capture turns it upright")
        c.release()
    check(vs._card_queue is real, "put back")
    logged()


def case_card_unproved():
    """The card path stays off until card_prove() has passed here, and a difference keeps it off."""
    path = Path(TMP) / "prove.mp4"
    make_scene(path, n=60)

    class Finder:
        def __init__(self, off=False):
            self.off, self.kinds = off, set()

        def detect(self, images, phrases):
            self.kinds |= {type(im) for im in images}
            at = 0.6 if self.off and isinstance(images[0], vs.CardPic) else 0.2
            return [[{"phrase": "person", "score": 0.9, "box": [at, 0.2, 0.7, 0.6]}] for _ in images]
    LINES.clear()
    with card_memory():
        def tried():
            FakeDecoder.made.clear()
            survey(path)
            return bool(FakeDecoder.made)

        def prove(det, **kw):
            return vs.card_prove([path], det, say=said.append, **{"need_height": 360, **kw})
        said: list = []
        vs.PROOF.unlink()
        check(not tried() and any("not checked" in x for x in logged()), "no proof: not tried, one line")
        finder = Finder()
        check(prove(finder) and vs.PROOF.is_file() and finder.kinds == {Image.Image, vs.CardPic},
              f"a passed check, finder included, writes the proof {said}")
        check(tried(), "proved: the card path is taken")
        key = vs.card_key()
        vs.card_key = lambda: dict(key, library="newer")
        check(not tried(), "another version: checked again first")
        vs.card_key = lambda: key
        for what, det, kw, how in (("finds differ", Finder(off=True), {}, {}), ("not 1080", Finder(), {"need_height": 1080}, {}),
                                   ("frames lost to the processor", Finder(), {}, {"ends_at": 20})):
            said.clear()
            vs.PROOF.write_text(json.dumps(key), "utf-8")
            FakeDecoder.how = how
            check(not prove(det, **kw) and not vs.PROOF.exists() and any("FAILED" in x for x in said),
                  f"{what}: no proof left {said}")
            FakeDecoder.how = {}
        real = vs.nv12_rgb
        vs.nv12_rgb = lambda *a: real(*a).flip(0)
        check(not prove(Finder()) and not vs.PROOF.exists(), "wrong colours: no proof")
        vs.nv12_rgb = real
        check(vs.PROVING is False and vs.gpu_on(), "put back")
    check(vs.PROOF == fd.ROOT / "card_frames.json", "the server's own place put back")
    logged()


def case_card_picture():
    """The finder's own cuts and enlargements, on a CardPic and on the same picture in ordinary memory."""
    rng = np.random.default_rng(2)
    a = cv2.resize(rng.integers(0, 256, (12, 20, 3), np.uint8), (640, 360), interpolation=cv2.INTER_CUBIC)
    pil, pic = Image.fromarray(a), vs.CardPic(torch.from_numpy(a.copy()).permute(2, 0, 1))
    check(pic.size == pil.size and picture_gap(pic, pil) == 0, "the same picture")
    for box in ([0.1, 0.1, 0.2, 0.3], [0.9, 0.8, 1.0, 1.0], [0.4, 0.4, 0.41, 0.41]):
        (c1, z1), (c2, z2) = vs._thing_crop(pic, box), vs._thing_crop(pil, box)
        check(isinstance(c1, vs.CardPic) and z1 == z2 and c1.size == c2.size and picture_gap(c1, c2) < 1, f"enlarged {box}")
    pairs = list(zip(vs.tiles(pic, 2), vs.tiles(pil, 2)))
    check(all(w1 == w2 and picture_gap(c1, c2) == 0 for (c1, w1), (c2, w2) in pairs), "tiles")
    hit = [{"phrase": "x", "score": 0.5, "box": [0.2, 0.2, 0.5, 0.6]}]
    check(picture_gap(vs.draw_boxes(pic, hit), vs.draw_boxes(pil, hit)) == 0
          and picture_gap(vs.verify_crop(pic, hit[0]["box"]), vs.verify_crop(pil, hit[0]["box"])) == 0, "thumbnails")
    check(vs.to_pil(pic) is pic, "it stays where it is")

    from transformers import GroundingDinoImageProcessor
    prepare, seen = GroundingDinoImageProcessor(), []

    class Proc:
        """The real picture part of the finder's processor; the words and the model are not needed here."""
        def __call__(self, images, text, return_tensors, size, **kw):
            if refuse and kw:
                raise TypeError
            seen.append(prepare(images=images, return_tensors="pt", size=size)["pixel_values"])
            raise EOFError
    for refuse in (False, True):                            # the second: a processor that takes no device
        seen.clear()
        for im in (pic, pil):
            det = vs.GroundingDino.__new__(vs.GroundingDino)
            det.proc, det.device, det.th, det.tth, det.px, det.call_mpx = Proc(), "cpu", 0.3, 0.25, 800, 6.0
            det.prep = {"device": "cpu"}
            try:
                det.detect([im, im], ["thing"], px=640)
            except EOFError:
                pass
        check(len(seen) == 2 and torch.equal(*seen), f"the finder gets exactly the same numbers either way ({refuse})")
    check(not torch.cuda.is_initialized(), "nothing in these tests opened the card")


def main():
    check(vs.SETTING is not None and fd.video_scan is vs, "the server hands the knob to the video code")
    check(vs.PROOF == fd.ROOT / "card_frames.json", "and where the card's proof is")
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            case()


if __name__ == "__main__":
    try:
        main()
    finally:
        card(False)
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{CHECKS} checks, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
