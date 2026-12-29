"""Lock a roleplay character's face. Fixer draws each photo of a character fresh on their pinned create recipe (full
quality, every maker) and then, here, swaps the character's one stored reference face onto it, so the face is identical
in every photo and never drifts. This is the InsightFace `inswapper_128` model — the same model the ComfyUI "ReActor"
node wraps — run in Fixer's own Python instead of a third-party ComfyUI node (which would run with full user rights).

It locks the FACE, not the body/outfit/hair-length; those stay consistent through the fixed prompt descriptors + seed.

Everything stays inside D:\\FixerDesktop: the swap model is `models\\face\\inswapper_128.onnx`, and InsightFace's own
detector pack (buffalo_l) is kept under `models\\face` too (root=FACE_DIR), never in the user's home. The heavy deps
(insightface, onnxruntime, opencv) are imported lazily inside the functions, so importing this module never fails and
`ready()` is a cheap presence check; when they or the model are missing, the caller falls back to the old path and
nothing breaks. Licence note: InsightFace's models are research / non-commercial — fine for private use.
"""
from __future__ import annotations
import base64
import importlib.util
import io
import os
import threading
from pathlib import Path

ROOT = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
FACE_DIR = ROOT / "models" / "face"
MODEL_FILE = FACE_DIR / "inswapper_128.onnx"
DET_PACK = FACE_DIR / "models" / "buffalo_l"      # InsightFace puts the detector here when root=FACE_DIR

_DEPS = ("insightface", "onnxruntime", "cv2", "numpy")
_lock = threading.Lock()
_app = None                                        # InsightFace FaceAnalysis (detect + embed), built once
_swapper = None                                    # the inswapper model, built once


def have_deps() -> bool:
    """Every heavy dependency is importable (cheap: no import runs)."""
    return all(importlib.util.find_spec(m) is not None for m in _DEPS)


def ready() -> bool:
    """The swap can run: the deps are installed and the swap model is on disk. The detector pack auto-downloads on first
    use if absent, so it is not required here (an offline first run fails gracefully in swap())."""
    return have_deps() and MODEL_FILE.is_file()


def _providers():
    import onnxruntime
    av = set(onnxruntime.get_available_providers())
    # CUDA when the GPU build is here, else CPU; TensorRT is skipped (slow to build its engine for a one-off swap).
    return [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in av] or ["CPUExecutionProvider"]


def _models():
    """Build the detector and the swapper once, under the lock, and keep them."""
    global _app, _swapper
    if _app is not None and _swapper is not None:
        return _app, _swapper
    with _lock:
        if _app is None or _swapper is None:
            import insightface
            FACE_DIR.mkdir(parents=True, exist_ok=True)
            prov = _providers()
            app = insightface.app.FaceAnalysis(name="buffalo_l", root=str(FACE_DIR), providers=prov)
            app.prepare(ctx_id=0 if "CUDAExecutionProvider" in prov else -1, det_size=(640, 640))
            _app = app
            _swapper = insightface.model_zoo.get_model(str(MODEL_FILE), providers=prov)
    return _app, _swapper


def warm() -> bool:
    """Build the models ahead of the first photo so that one isn't slow. True if they are ready."""
    if not ready():
        return False
    try:
        _models()
        return True
    except Exception:
        return False


def _to_bgr(b64: str):
    import numpy as np
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(b64)))).convert("RGB")
    return np.array(img)[:, :, ::-1].copy()        # RGB -> BGR for cv2 / insightface


def _to_b64(bgr) -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(bgr[:, :, ::-1]).save(buf, "PNG")   # BGR -> RGB
    return base64.b64encode(buf.getvalue()).decode()


def _biggest(faces):
    return max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])) if faces else None


def swap(target_b64: str, source_b64: str, only_one: bool = False) -> str | None:
    """Put the face from `source_b64` (the character's stored reference photo) onto the person in `target_b64` (the
    freshly drawn photo). Both are base64 PNG/JPEG, as the chat sends and keeps them. Returns a base64 PNG, or None when
    the swap can't be done (deps/model/detector missing, or no face found in either) — the caller then keeps the drawn
    photo unchanged, so a character photo is never lost to a swap failure. Swaps the single most prominent face only."""
    if not ready():
        return None
    try:
        app, swapper = _models()
        tgt, src = _to_bgr(target_b64), _to_bgr(source_b64)
        src_faces, tgt_faces = app.get(src), app.get(tgt)
        if only_one and (len(src_faces) != 1 or len(tgt_faces) != 1):
            return None
        src_face, tgt_face = _biggest(src_faces), _biggest(tgt_faces)
        if src_face is None or tgt_face is None:
            return None
        out = swapper.get(tgt, tgt_face, src_face, paste_back=True)
        return _to_b64(out)
    except Exception:
        return None
