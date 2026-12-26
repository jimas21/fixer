"""The upscale (12-25): the whole photo goes through the model, one row of tiles at a time, and only the result is
reduced; what is reduced is said. No torch and no card: the "model" repeats pixels 4x.

    python desktop/upscale_test.py
"""
from __future__ import annotations

import base64
import io
import os
import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-upscale-test-")
os.environ["FIXER_HOME"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def big(a, scale=4):
    return np.repeat(np.repeat(a, scale, 0), scale, 1).astype(np.float32)


def photo(w, h):
    y, x = np.mgrid[0:h, 0:w]
    noise = np.random.default_rng(1).integers(0, 40, (h, w))
    return np.stack([(x * 3 + noise) % 256, (y * 2 + noise) % 256, (x + y) % 256], 2).astype(np.uint8)


def plan(w, h, longest=8192, mp=50):
    return fd._upscale_plan(w, h, 4, longest, mp)


def tiles(a, size, tile=64, ov=8, step=lambda d, t: True):
    return fd._upscale_tiles(a, big, 4, size, step, tile=tile, ov=ov)


def differs(a, size, **kw) -> int:
    whole = Image.fromarray(big(a).astype(np.uint8))
    if whole.size != size:
        whole = whole.resize(size, Image.LANCZOS)
    got = tiles(a, size, **kw)
    check(got.size == size, f"size {got.size} is {size}")
    return int(np.abs(np.asarray(got, np.int16) - np.asarray(whole, np.int16)).max())


def case_plan():
    into, out, note = plan(4032, 3024)
    check(into == (4032, 3024), f"twelve_mp_goes_in_whole: {into}")
    check(out == (8192, 6144), f"result_8192: {out}")
    check(note == "Full 4x would be 16128×12096.", f"note_only_when_reduced: {note!r}")
    check(plan(1000, 800) == ((1000, 800), (4000, 3200), ""), f"small_photo_full_4x_no_note: {plan(1000, 800)}")
    into, out, note = plan(9000, 2000)
    check(into == (9000, 2000) and out == (9000, 2000), f"wider_than_8192_never_shrinks: {into} {out}")
    into, out, note = plan(12000, 9000)
    check(into[0] * into[1] <= 50.1e6 and out == (12000, 9000) and note.startswith(f"Made smaller first, to {into[0]}×{into[1]}."),
          f"over_the_limit_is_said: {into} {out} {note!r}")
    check(plan(4032, 3024, mp=3)[0] == (2000, 1500), f"limit_is_the_setting: {plan(4032, 3024, mp=3)[0]}")


def case_tiles():
    a = photo(230, 170)
    for size in ((920, 680), (500, 370), (311, 230)):
        d = differs(a, size)
        check(d <= 1, f"strips_match_the_whole at {size}: {d}")
    check(differs(photo(50, 40), (120, 96)) <= 1, "one_tile_photo")
    check(differs(photo(300, 30), (700, 70)) <= 1, "one_row_photo")
    seen = []
    out = tiles(a, (500, 370), step=lambda d, t: (seen.append((d, t)), d < 3)[1])
    check(out is None and len(seen) == 3, f"stop_between_tiles: {seen}")
    real, most = np.concatenate, [0]

    def count(parts, *x, **k):
        r = real(parts, *x, **k)
        most[0] = max(most[0], r.shape[0])
        return r
    np.concatenate = count
    try:
        tiles(photo(80, 600), (200, 1500))
    finally:
        np.concatenate = real
    check(0 < most[0] < 2 * 64 * 4, f"rows_held_stay_small: {most[0]} of {600 * 4}")


class Tensor:
    def __init__(self, a):
        self.a = a

    def permute(self, *d):
        return Tensor(self.a.transpose(d))

    def unsqueeze(self, i):
        return Tensor(np.expand_dims(self.a, i))

    def to(self, *a):
        return self

    def float(self):
        return self

    def clamp(self, lo, hi):
        return Tensor(self.a.clip(lo, hi))

    def cpu(self):
        return self

    def numpy(self):
        return self.a

    def __mul__(self, k):
        return Tensor(self.a * k)

    def __getitem__(self, i):
        return Tensor(self.a[i])


class Model:
    scale = 4

    def __call__(self, x):
        return Tensor(np.repeat(np.repeat(x.a, 4, 2), 4, 3))


def job(w, h, stop=False, **p):
    """job_upscale with a stand-in for torch and the model; (frames, sizes of the pieces)."""
    import contextlib
    buf = io.BytesIO()
    Image.fromarray(photo(w, h)).save(buf, format="PNG")
    frames, pieces, cancel = [], [], threading.Event()
    if stop:
        cancel.set()
    model = Model()

    def run(x):
        pieces.append(x.a.shape[2:])
        return Model.__call__(model, x)
    torch = types.SimpleNamespace(from_numpy=Tensor, inference_mode=contextlib.nullcontext)
    had, tool = sys.modules.get("torch"), fd.ENGINE.tool
    sys.modules["torch"] = torch
    fd.ENGINE.tool = lambda *a: (type("M", (), {"scale": 4, "__call__": lambda self, x: run(x)})(), "float16")
    try:
        fd.job_upscale({"image": base64.b64encode(buf.getvalue()).decode(), **p}, frames.append, cancel)
    finally:
        fd.ENGINE.tool = tool
        if had is None:
            del sys.modules["torch"]
        else:
            sys.modules["torch"] = had
    return frames, pieces


def case_job():
    frames, pieces = job(600, 520, longest=1200)
    done = frames[-1]
    check(done["t"] == "image" and (done["width"], done["height"]) == (1200, 1040), f"the result: {done.get('width')}")
    check(len(pieces) == 4 and max(pieces) == (512, 512), f"the whole photo goes through the model: {pieces}")
    check(done.get("note") == "Full 4x would be 2400×2080.", f"the job says what was reduced: {done.get('note')!r}")
    check(Image.open(io.BytesIO(base64.b64decode(done["v"]))).size == (1200, 1040), "a JPEG of that size")
    check([f["v"] for f in frames if f["t"] == "progress"][-1] == 1.0, "progress reaches the end")
    held = fd.Job("upscale", {"slot": "make:upscale"}, "p1")
    held.loop = object()                                  # publish is called here, as the loop would
    held.publish(done)
    check(held.results[0].get("note") == done["note"], "and the kept result still says it")
    frames, _ = job(100, 80)
    check("note" not in frames[-1] and frames[-1]["width"] == 400, "a small photo: full 4x, no note")
    frames, pieces = job(100, 80, stop=True)
    check(not pieces and not any(f["t"] == "image" for f in frames), "stopped before the first tile")


if __name__ == "__main__":
    try:
        case_plan()
        case_tiles()
        case_job()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{checks} checks, {failed} failed")
    sys.exit(1 if failed else 0)
