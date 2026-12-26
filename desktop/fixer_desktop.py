"""Fixer Desktop: the PC half of Fixer (chat with a bigger vision model, image make/edit on the GPU).

Chat runs on the Basalt engine (basalt.exe serve, under ROOT/basalt/engine, bound to 127.0.0.1 only) with a model
pack (*.basalt in ROOT/basalt/model, chosen by the active mode); it starts on the first chat and stays loaded.
Pictures, video and songs are made by ComfyUI, a process of its own started on demand.
Names here with "llama" or "gguf" in them (LlamaBrain, _llama_request, gguf_choice, MOE_BRAIN...) are from the engine
before Basalt, llama.cpp: read them as "the chat engine" and "the model that answers". Since 12-26 it is a second engine, run
only for a GGUF model that was picked (fixer_engines.py says how each kind is started); its code from before 12-23 still isn't used.

Rules for this file (the owner's, 2026-11-16):
  * Nothing about a request is ever written to disk: no uploads folder, no outputs folder, no content logs,
    no history. Requests and results live in memory only and are dropped when the reply is sent.
  * The owner's rules and settings live on the phone and travel with each request.
  * Every request and every reply frame is AES-256-GCM encrypted with that phone's own key (pair.py).
  * Models live in one folder with a size cap; when a new model would push it over, the least recently used
    model is deleted first. The folder never grows past the cap.

Protocol (version "fixer1"):
  POST /v1/<op>   headers X-Fixer-Phone: <phone id>, X-Fixer-Time: <unix seconds>
                  body    nonce(12) | ciphertext | tag(16) of a JSON object; AAD = "fixer1|<op>|<phone>|<time>"
  reply           a stream of frames: uint32 big-endian length | nonce | ciphertext | tag,
                  AAD = "<request AAD>|<frame number>", each a JSON object:
                  {"t":"text","v":...} {"t":"progress","v":0..1} {"t":"status","v":...}
                  (12-25: a chat that sends the cap "steps" also hears {"t":"step","v":{"id","kind","title","what","link"?,"text"?,
                  "seconds"?,"failed"?}}, brain_agent.Steps; one that sends "code" as well hears more in it (fixer_code.About), and an
                  open question as {"t":"ask","v":{"id","title","text","at","answers"}})
                  {"t":"image","v":<base64 PNG>} {"t":"info",...} {"t":"error","v":...} {"t":"done"}
                  (12-25: an image or mask says "origin": made | redrawn | edited, and "tool": the model that ran)
  11-17 additions (all additive, protocol string unchanged):
  queued          pictures, edits and videos line up. Requests carry "slot" (the place they come from: a new one
                  replaces that place's unfinished job), "label" and "ack"; the first reply frame is
                  {"t":"queued","id","position","kind","slot","label"}, result frames carry "n", a stopped job ends
                  with {"t":"info","stopped":"<reason>"} + an error. Jobs keep going when the phone disconnects; a
                  finished result is held in memory only, up to 30 min, for the phone to collect.
  queue           POST /v1/queue {"action": list | watch | cancel | move | ack, ...}: the line, re-attach, cancel
                  (ids or slot), reorder, acknowledge a collected result. Never waits for the card.
  skills          POST /v1/skills {"action": list (default) | set ("name", "on") | remove ("name")}: the owner's skill
                  folders (brain_skills.py). Replies {"t":"info","skills":[{"name","title","description","size","on",
                  "problem"?,"origin": owner|community,"source","state": ok|update|edited|withdrawn,"id"}],"listed":40,
                  "not_listed":[names]}; "listed" is how many the model is told about, "not_listed" the switched-on ones
                  it isn't. Skills other people wrote (skill_store.py), each answering with one "info" frame ("status"
                  while fetching): skills_search {"q","source": all|official|github,"category","page","refresh"};
                  skills_inspect {"id"} or {"name"}; skills_get {"id","commit","digest"} (my yes: "installed" or, when
                  the text is not what I was shown, "changed"); skills_update {"action": check|preview|apply|skip,
                  "name","digest","replace_edited"}; skills_options {"action": get|set,"values"}.
  casebook        the linked notes of one mode, for the phone's screen: {"action": list|open|undo|remove,"mode","vault",
                  "id","lines","change"}; every one answers {"t":"info","casebook":{"mode","state","entries","changes",
                  "entry","done"}} (job_casebook).
  code            the page of the mode Code, for one chat of Default's room: {"action": state|steps|output|diff|files|file|stop|
                  job_stop|undo|projects|open,"slot","mode","model","vault",...}; each answers {"t":"info","code":{"action",
                  ...}} (job_code, fixer_code.Page). A slot is Code when chat_slots holds it with "kind":"code".
  free_memory     stop everything and unload every model (ComfyUI, the chat model, the helper); reports the figures.
  chat "caps":["queue"] adds the queue tools and a live note of the line to that chat turn.
  chat "caps":["carry"] (with "agent") lets the model ask to see what it makes: the plan then has "back":<id>. Once the
                  result is in the chat the phone sends chat with "messages":[] and "carry":{"turn":id,"outcome":
                  shown|blocked|failed,"why","images":[up to 3 JPEG],"video"} and the same answer goes on; a turn that
                  is no longer there answers {"t":"info","carry":"gone"}.
  chat reply      {"t":"read","v":"Read desktop/pair.py, all 210 lines"}, at most once, near the end: what the computer
                  recorded as read of Fixer's own code for this answer. Absent = nothing was read. Never sent back.
  11-18 additions:
  leave           POST /v1/leave {}: the phone app went to the background. Replies {"t":"info","leaving":true}, done.
                  Once the line is empty and leave_free_minutes (local.json, default 5; 0 = off) have passed with no
                  other request, the PC frees everything (engine, helper, chat model, ComfyUI). The 20-min idle rule
                  stays as the backstop.
  free_after_min  in "leave" and "warm": the owner's choice of how long after he leaves the PC frees itself (1, 3, 5,
                  10, 20, 60 or 0 = never; any number 0..1440). It replaces leave_free_minutes and stretches (never
                  shortens) the 20-min idle rule; 0 turns both off. Absent = the PC's own default.
  video          "seconds": 1..video_max_seconds (default 30; the phone sends 5, 10, 20 or 30). Longer than 5 s is
                  made as 5-second parts, each continuing from the previous part's last frame; the "video" frame's
                  "seconds" is the real length.
  this PC only    GET /local/state (also "pid", "comfy", "llama", "free_after_min", "comfy_guarded", "llama_keyed", "closed"),
                  POST /local/unload,
                  POST /local/quit (needs the header X-Fixer-Local: 1): replies {"quitting": true}, stops every job and child, wipes
                  comfy-private and ends the process (<= 20 s). GET /local/timings: the recent finished jobs' speed
                  numbers (no words). A request carrying an Origin header (a web page in a browser) is refused.
"""
from __future__ import annotations

import asyncio
import base64
import collections
import concurrent.futures
import contextlib
import fnmatch
import gc
import hashlib
import hmac
import inspect
import io
import json
import re
import logging
import os
import secrets
import shutil
import tempfile
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("FIXER_HOME", r"C:\FixerDesktop"))
import fixer_secure as sec  # noqa: E402  (sealing at rest, the hidden folders; standard library only)

SHOWN = []
if __name__ == "__main__" and "--selfcheck" not in sys.argv:
    try:                                                 # there before the hiding, or my skills' names show until next start
        for _d in (".fixer-private", "skills"):
            (ROOT / _d).mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    SHOWN = sec.tuck(ROOT)                               # 12-24: before anything opens a model
MODELS = sec.at(ROOT, "models")
KEYS = ROOT / "keys.json"
CAP_GB = float(os.environ.get("FIXER_MODEL_CAP_GB", "250"))   # the model folder's size limit (12-20: 200 -> 250: it already held 229 GB; room for the video scan's object finder)
PORT = int(os.environ.get("FIXER_PORT", "8765"))
HOST = os.environ.get("FIXER_HOST", "0.0.0.0")
LOCAL_FILE = Path(__file__).resolve().parent / "local.json"


def _local_config() -> dict:
    """local.json beside the server: this home's addresses (search server, away address). Kept out of the public
    repo; see local.example.json."""
    try:
        return sec.load_settings(LOCAL_FILE)
    except Exception:
        return {}


def _change_local(how) -> None:
    """The one place the server writes local.json: `how` changes the settings in place, under the lock fixerctl.py takes for
    its own (settings --import). One that can't be read is left as it is: writing over it would lose every setting."""
    with sec.file_lock(LOCAL_FILE):
        try:
            d = sec.load_settings(LOCAL_FILE)
        except FileNotFoundError:
            d = {}
        except Exception:                                # noqa: BLE001
            d = None
        if not isinstance(d, dict):
            raise UserFacing("Your computer can't read its settings file just now, so nothing was changed.")
        how(d)
        for attempt in range(10):                        # Windows refuses while another thread is reading it
            try:
                return sec.save_settings(LOCAL_FILE, json.dumps(d, indent=2), ROOT)
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)


LOCAL = _local_config()


def _tune(key: str, default: float) -> float:
    """11-17: knobs read fresh from local.json (beside the server, never in git), so they can be tuned without a
    code change: brain args apply on the brain's next start, ComfyUI's on its next start, the rest at once."""
    try:
        return float(_local_config().get(key, os.environ.get("FIXER_" + key.upper(), default)))
    except (TypeError, ValueError):
        return default


def _tune_text(key: str, default: str) -> str:
    """Like _tune, for a string knob: local.json (read fresh), else the FIXER_<KEY> environment variable, else default."""
    try:
        v = _local_config().get(key, os.environ.get("FIXER_" + key.upper(), default))
        return str(v) if v not in (None, "") else default
    except Exception:                                    # noqa: BLE001
        return default


SEARCH_URL = os.environ.get("FIXER_SEARCH_URL") or LOCAL.get("search_url", "")   # SearXNG (LAN)
IDLE_UNLOAD = float(os.environ.get("FIXER_IDLE_MINUTES", "20")) * 60   # give the GPU and RAM back after this

# Must be set before huggingface_hub / transformers / diffusers are imported.
WINDOWS_TEMP = sec.windows_temp(ROOT)                    # only for the uninstaller, which can't sit in what it deletes
try:
    sec.temp_inside(ROOT)                                # 12-24: temp files (the browser's profile too) stay in the encrypted install
except OSError:
    pass                                                 # main() tries again, and there it must work
os.environ["HF_HOME"] = str(MODELS)
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["DISABLE_TELEMETRY"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
# Hugging Face read token (for gated models): first of these that exists. `hf auth login` writes the last one.
for _t in (ROOT / "hf_token", MODELS / "token", Path.home() / ".cache" / "huggingface" / "token"):
    if _t.is_file() and not os.environ.get("HF_TOKEN"):
        try:
            os.environ["HF_TOKEN"] = (sec.read_text(_t) or "").strip()   # ROOT/hf_token may be sealed (DPAPI)
        except Exception:                              # noqa: BLE001  (unreadable token: carry on without one)
            pass

from aiohttp import web  # noqa: E402
import brain_agent  # noqa: E402
import brain_files  # noqa: E402
try:
    import video_scan  # noqa: E402  (standard library only until a video is read)
    video_scan.SETTING = lambda: _tune("gpu_video", 1) != 0   # 12-25: videos on the card; 0 = the processor everywhere
    video_scan.PROOF = ROOT / "card_frames.json"             # written by `video_scan.py --prove-card`
except Exception:                                            # noqa: BLE001  (without it: no scans, processor encoding)
    video_scan = None
import brain_memory  # noqa: E402
import brain_skills  # noqa: E402
import skill_store  # noqa: E402
import capabilities  # noqa: E402
import fixer_self  # noqa: E402
import fixer_work  # noqa: E402
import fixer_yes  # noqa: E402
import fixer_engines as fe  # noqa: E402
import fixer_fetch  # noqa: E402
import fixer_hands  # noqa: E402
import fixer_knobs  # noqa: E402
import fixer_links  # noqa: E402
import fixer_term  # noqa: E402
import fixer_code  # noqa: E402
import fixer_wall  # noqa: E402
import fixer_place  # noqa: E402
brain_memory.RECORDS.disk = brain_memory.Disk(ROOT / "self" / "memory")   # 12-25: chats, sealed under the phone's key
fixer_self.BOOKS = brain_memory.RECORDS
import fixer_update  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

# Warnings only, to the console; never request content.
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fixer")
log.setLevel(logging.INFO)                           # 12-24: the "chat turn" line is information, and was never written

PROTOCOL = "fixer1"
CLOCK_SKEW = 120          # seconds a request's timestamp may be off
# Qwen3.6 27B. The 9B followed instructions loosely. Measured on the 5080 (11-17): Q4_K_M 16.6 GB spills
# (10.6 tok/s); Q3_K_L 14.3 GB with the photo reader in RAM fits the card: 41 tok/s.
# 11-17: Qwen3.6 35B-A3B (mixture of experts, Heretic, MTP head kept). Only ~3B parameters work per token, so the
# expert weights live in system RAM (--cpu-moe) and only attention/shared parts sit on the card (~4-6 GB): ComfyUI
# keeps the rest, and the chat answers while pictures are made.
# 11-17 (slimmer lineup): the dense 27B is gone (its files were deleted); a phone that still asks for it gets the MoE brain.
# 12-19: Qwen4-35B-A3B (SMX4_L + its V2 add-on at 1.5) replaces
# Qwen3.6. Same shape (35B, 3B active, sees photos); measured on the 5080 with 8 expert layers on the card: 138-236
# chars/s vs 125-212, pictures and edits unaffected, better formatting, reasoning and writing. Its 20B n-gram table
# stays on disk (llama.cpp's --lazy-mode auto). MTP with experts in RAM was slower, so it is off.
# 12-23: all of this is from before Basalt. None of these files is downloaded or loaded any more; the ids stay because
# older app builds still send them (the active mode's pack then answers, _chat_model) and the checks name them.
MOE_BRAIN = "synthetic0x/Qwen4-35B-A3B-Heretic-GGUF"
QWEN36_BRAIN = "llmfan46/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-GGUF"   # the brain before 12-19
DENSE_BRAIN = "llmfan46/Qwen3.6-27B-uncensored-heretic-v2-GGUF"    # retired: only the alias below (and the checks) use it
BRAIN_PINS = {MOE_BRAIN: ("smx4_l", "bf16"),      # weights quant, projector: the files already downloaded
              QWEN36_BRAIN: ("q4_k_s", "bf16")}
BRAIN_OPTS_DEFAULT = {MOE_BRAIN: {"lora": "Qwen4-35B-A3B-Heretic-V2-DenseOnly.gguf", "lora_scale": 1.5,
                                  "n_cpu_moe": 32, "mtp": 0, "draft": "mtp-Qwen4-35B-A3B-Heretic-Q8_0.gguf"}}
# 12-19: local.json "brain_pins" {repo: [weights, projector]} picks a brain's exact files (e.g. a dense model to try)
# without a code change. Only the file choice: unlike BRAIN_PINS these do not mark a brain as mixture-of-experts.
BRAIN_FILE_PINS = {**BRAIN_PINS, **{str(k): (str(v[0]).lower(), str(v[1]).lower())
                                    for k, v in (LOCAL.get("brain_pins") or {}).items()
                                    if isinstance(v, (list, tuple)) and len(v) == 2}}
_MOE_NAME = re.compile(r"\d+(\.\d+)?B-A\d+(\.\d+)?B", re.I)


def _is_moe(repo: str | None) -> bool:
    """A mixture-of-experts brain ("35B-A3B": 35B total, 3B active): its experts run from system RAM."""
    return bool(repo) and (repo in BRAIN_PINS or bool(_MOE_NAME.search(repo)))


PAUSED_TEXT = ("The chat is paused while your computer makes a video: it needs the memory for it. "
               "It's back as soon as the video is done.")
# Older phone builds send these repo ids. Whatever id arrives, the active mode's Basalt pack answers (_chat_model).
BRAIN_ALIASES = {
    DENSE_BRAIN: MOE_BRAIN,                  # 11-17: removed from the lineup (files deleted)
    QWEN36_BRAIN: MOE_BRAIN,                 # 12-19: Qwen4 replaced it
    "DavidAU/Qwen3.5-9B-The-Defiant-Fable-Uncensored-Heretic-NEO-IMATRIX-MAX-MTP-GGUF": MOE_BRAIN,   # 11-17 upgrade
    "huihui-ai/Huihui-Qwen3-VL-8B-Instruct-abliterated": MOE_BRAIN,
    "Qwen/Qwen3-VL-8B-Instruct": "Qwen/Qwen3-VL-8B-Instruct-GGUF",
}
LLAMA_SERVER = ROOT / "llama" / "llama-server.exe"      # the engine before Basalt: nothing starts it (only _llama_args, kept for its checks, names it)
GGUF_QUANTS = ("Q5_K_M", "Q4_K_M", "Q6_K", "Q8_0", "Q4_K_S", "Q3_K_L")       # preference order, within the budget below
BRAIN_VRAM_GB = float(os.environ.get("FIXER_BRAIN_VRAM_GB", "15.5"))   # weights + vision projector
BRAIN_CTX = int(os.environ.get("FIXER_BRAIN_CTX", "16384"))
# Picture models that are a single retrained "transformer" file on top of a base diffusers model:
# id -> (base repo, file in the id's repo, diffusers class). Empty now; the name stays (used in the diffusers path).
TRANSFORMER_SWAPS: dict = {}
DEFAULT_VIDEO = "yetter-ai/Wan2.2-TI2V-5B-Turbo-Diffusers"   # 4-step distill; 11-17: only used if already on disk
MAX_BODY = 40 * 1024 * 1024


class UserFacing(RuntimeError):
    """An error whose message is written for the person using the app."""


# ---------------------------------------------------------------- keys and crypto

class Keys:
    """keys.json: {"phones": {"<id>": {"name": "...", "key": "<base64url 32 bytes>", "expires": <unix, optional>}}}.
    Re-read when it changes. A pairing with "expires" (a temporary one, made away from home) stops working then."""

    def __init__(self, path: Path):
        self.path = path
        self.mtime = None
        self.keys: dict[str, bytes] = {}
        self.failed_mtime = None                         # a file version whose bytes couldn't be read (maybe only for a moment)
        self.retry_at = 0.0
        self.warned_mtime = None

    def _load(self, m: float) -> None:
        """Read keys.json for file version m. A file that was read but is invalid counts as no keys for that version
        (cached, read again when the file changes). A file whose bytes couldn't be read at all (a virus scanner or
        backup holding it, a brief DPAPI error) is NOT cached: it is tried 3 times now, and again every 2 s after."""
        err = None
        for attempt in range(3):
            try:
                data = sec.load_json_object(self.path)
                phones = data.get("phones", {})
                keys = {pid: b64d(p["key"]) for pid, p in phones.items()}
                expires = {pid: float(p["expires"]) for pid, p in phones.items() if p.get("expires")}
                # 11-19: a fresh pairing code must be used within 60 s ("pair_by", written by pair.py); the phone's first
                # request confirms it (confirm_pairing removes the deadline). Unused past it: refused, then deleted.
                pair_by = {pid: float(p["pair_by"]) for pid, p in phones.items() if p.get("pair_by")}
                self.keys, self.expires, self.pair_by = keys, expires, pair_by
                self.mtime, self.failed_mtime = m, None
                return
            except Exception as e:                       # noqa: BLE001  (corrupt / truncated / unreadable keys.json)
                err = e
                if not getattr(e, "read_failed", False) or attempt == 2:
                    break
                time.sleep(0.05)
        # No keys for now (every phone is refused). The file is never written from here: the writers refuse to touch a
        # file they can't read, so pairings aren't wiped. Logged once per version of the file.
        if self.warned_mtime != m:
            self.warned_mtime = m
            log.warning("keys.json can't be read, so no phone can connect until it is fixed or reset "
                        "(on the PC: python pair.py --reset keys, then pair each phone again): %s",
                        err if isinstance(err, sec.ConfigUnreadable) else err.__class__.__name__)   # never file content
        self.keys, self.expires, self.pair_by = {}, {}, {}
        if getattr(err, "read_failed", False):
            self.failed_mtime, self.retry_at = m, time.monotonic() + 2.0      # try again soon: it may only be busy
        else:
            self.mtime = m                                                    # invalid contents: wait for the file to change

    def get(self, phone: str) -> bytes | None:
        try:
            m = self.path.stat().st_mtime
        except FileNotFoundError:
            self.keys, self.mtime, self.failed_mtime = {}, None, None
            return None
        if m != self.mtime and not (m == self.failed_mtime and time.monotonic() < self.retry_at):
            self._load(m)
        now = time.time()
        if now > getattr(self, "expires", {}).get(phone, float("inf")):
            return None
        if now > getattr(self, "pair_by", {}).get(phone, float("inf")):
            return None
        return self.keys.get(phone)

    def pending(self, phone: str) -> bool:
        """11-19: True while this phone's pairing code hasn't been used yet (it still has a "pair_by")."""
        return phone in getattr(self, "pair_by", {})


def confirm_pairing(phone: str) -> None:
    """11-19: the phone's first authenticated request: the pairing is complete, so its 60 s deadline goes."""
    def confirm(data: dict):
        entry = data.get("phones", {}).get(phone)
        if not entry or "pair_by" not in entry:
            return False                               # nothing to change (checked on the fresh copy, inside the lock)
        entry.pop("pair_by")
        entry["paired_at"] = int(time.time())

    try:
        # 8: read-change-write under the keys.json lock (shared with pair.py and the expiry sweep), from a fresh read;
        # a file that can't be read is left alone. A short wait; the request handler runs this in the executor.
        if sec.update_json(KEYS, confirm, timeout=3.0):    # sealed at rest (DPAPI)
            log.warning("pairing confirmed for phone %s", phone)
    except Exception as e:                             # noqa: BLE001
        log.warning("couldn't confirm a pairing: %s", e.__class__.__name__)


def b64d(s: str) -> bytes:
    s = s.replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def seal(key: bytes, data: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, aad)


def unseal(key: bytes, blob: bytes, aad: bytes) -> bytes:
    if len(blob) < 28:
        raise ValueError("short")
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad)


class ReplayGuard:
    """Remembers request nonces for the clock-skew window so a captured request can't be sent twice."""

    def __init__(self):
        self.seen: dict[bytes, float] = {}

    def fresh(self, nonce: bytes) -> bool:
        now = time.time()
        if len(self.seen) > 2000:
            self.seen = {n: t for n, t in self.seen.items() if now - t < 2 * CLOCK_SKEW}
        if nonce in self.seen:
            return False
        self.seen[nonce] = now
        return True


# ---------------------------------------------------------------- model folder with a size cap

BRAIN_FILES = ["*.json", "*.safetensors", "*.txt", "*.model", "*.jinja", "*.tiktoken"]
IMAGE_FILES = ["model_index.json", "*/*.json", "*/*.safetensors", "*/*.txt", "*/*.model", "*/*.jinja"]


def wanted(files: list[tuple[str, int]], patterns: list[str]) -> list[tuple[str, int]]:
    picked = [(f, s) for f, s in files if any(fnmatch.fnmatch(f, p) for p in patterns)]
    if patterns is IMAGE_FILES:
        # Diffusers folders sometimes carry both full and half-precision copies; keep one.
        names = {f for f, _ in picked}
        def duplicate(f: str) -> bool:
            if not f.endswith(".safetensors"):
                return False
            if ".fp32." in f:
                return True
            plain = not any(v in f for v in (".fp16.", ".bf16."))
            return plain and (f.replace(".safetensors", ".fp16.safetensors") in names or
                              f.replace(".safetensors", ".bf16.safetensors") in names)
        picked = [(f, s) for f, s in picked if not duplicate(f)]
    return picked


def _complete(path: Path) -> bool:
    """A local copy counts only if it has its weights: for a diffusers model, every part model_index.json lists
    has a folder with files. (Reading just model_index.json, as the edit check does, leaves a snapshot holding
    that one file; on 11-16 Chroma was then "found" locally and failed to load instead of downloading.)"""
    idx = path / "model_index.json"
    if idx.is_file():
        try:
            parts = [k for k, v in json.loads(idx.read_text(encoding="utf-8")).items()
                     if isinstance(v, list) and len(v) == 2 and v[0] is not None]
        except Exception:
            return False
        return all((path / k).is_dir() and any((path / k).iterdir()) and _part_has_weights(path / k) for k in parts)
    return any(path.iterdir())


def _part_has_weights(part: Path) -> bool:
    """A diffusers part that is a model (it has a config.json) counts only once its weights are there too: the small
    json files are linked into the snapshot as they finish, while a big .safetensors is still downloading, so an
    interrupted download leaves a folder with just its config. Parts without a config.json (tokenizer, scheduler)
    hold small files only. With a weights index, every file it names must be present."""
    if not (part / "config.json").is_file():
        return True
    try:
        indexes = list(part.glob("*.index.json"))
        for ix in indexes:
            names = set(json.loads(ix.read_text(encoding="utf-8")).get("weight_map", {}).values())
            if names and all((part / n).is_file() for n in names):
                return True
        if indexes:
            return False
        return any(f.is_file() and f.suffix.lower() in (".safetensors", ".bin", ".pt", ".pth", ".ckpt")
                   for f in part.iterdir())
    except Exception:                                # noqa: BLE001
        return False


def ensure_model(repo: str, patterns: list[str], status, kind: str = "model") -> str:
    """Downloads the files of `repo` matching `patterns` into the capped folder and returns its path."""
    from huggingface_hub import HfApi, snapshot_download

    try:
        path = snapshot_download(repo, allow_patterns=patterns, local_files_only=True)
        if _complete(Path(path)):
            return path
    except Exception:
        pass
    info = HfApi().model_info(repo, files_metadata=True)
    files = wanted([(s.rfilename, s.size or 0) for s in info.siblings], patterns)
    return ensure_files(repo, files, status, kind)


def ensure_files(repo: str, files: list[tuple[str, int]], status, kind: str = "model") -> str:
    """Downloads exactly `files` [(name, size)] of `repo` into the capped folder (evicting least-recently-used
    models first) and returns the snapshot path."""
    from huggingface_hub import scan_cache_dir, snapshot_download

    names = [f for f, _ in files]
    try:
        path = snapshot_download(repo, allow_patterns=names, local_files_only=True)
        if all((Path(path) / n).is_file() for n in names):
            return path
    except Exception:
        pass
    need = sum(s for _, s in files)
    cap = int(CAP_GB * 1024 ** 3)
    if need > cap:
        raise UserFacing(f"This model is too large ({need / 1024 ** 3:.0f} GB; the limit is {CAP_GB:.0f} GB).")
    MODELS.mkdir(parents=True, exist_ok=True)
    # No automatic removal: on 11-16 the oldest-used rule deleted the edit model (FLUX.2 klein 9B, 35 GB), the chat
    # model and the tools to fit a 6.6 GB download. The owner removes models himself (phone: press and hold a model
    # marked "On your computer").
    try:
        cache = scan_cache_dir(MODELS / "hub")
        # Only the requested files that are already on disk come off `used` (`need` counts them); the repo's other
        # files (another quant, a projector) stay counted.
        wanted_names, seen_blobs, here = set(names), set(), 0
        for r in cache.repos:
            if r.repo_id != repo:
                continue
            for rev in r.revisions:
                for f in rev.files:
                    if f.blob_path in seen_blobs:
                        continue
                    if f.file_path.relative_to(rev.snapshot_path).as_posix() in wanted_names:
                        seen_blobs.add(f.blob_path)
                        here += f.size_on_disk
        used = cache.size_on_disk - here
    except Exception:
        used = 0
    used += _tree_size(COMFY_LORAS) + _tree_size(PICTURES_ADDED) + _tree_size(MODELS / "comfy-vae")   # LoRAs and the moved VAE count too
    if used + need > cap:
        def gb(b):
            return max(1, round(b / 1024 ** 3))
        raise UserFacing(f"Not enough room on your computer for this {kind}: it needs {gb(need)} GB and "
                         f"{gb(max(0, cap - used))} of {CAP_GB:.0f} GB are free. Remove a model first: in the model "
                         f"list, press and hold one marked “On your computer”.")
    status(f"Downloading {kind} ({max(1, round(need / 1024 ** 3))} GB)…")
    return snapshot_download(repo, allow_patterns=names)


# ---------------------------------------------------------------- which chat model answers (names from the llama.cpp days)

_GGUF_PICK: dict[str, tuple | None] = {}


def _cached_files(repo: str) -> list[tuple[str, int]]:
    snaps = MODELS / "hub" / ("models--" + repo.replace("/", "--")) / "snapshots"
    out = []
    for snap in snaps.glob("*"):
        for f in snap.rglob("*.gguf"):
            out.append((f.relative_to(snap).as_posix(), f.stat().st_size))
    return out


def gguf_choice(repo: str):
    """What answers for this model id. 12-23: every chat runs on a Basalt pack, whatever model a phone names, and nothing
    is downloaded for it: ([], pack name, pack name). What follows the first lines is the path from before Basalt (a
    GGUF repo's files to download), reached only when there is no Basalt engine or pack at all."""
    found = _basalt_files(repo)
    if found:
        return [], found[1].name, found[1].name
    if repo is None or repo.startswith("basalt/"):       # a chat model of the basalt folder: never asked of Hugging Face
        raise UserFacing(NO_ENGINE if _chat_packs() else NO_CHAT_MODEL)
    if repo in _GGUF_PICK:
        return _GGUF_PICK[repo]
    from huggingface_hub import HfApi
    try:
        info = HfApi().model_info(repo, files_metadata=True)
        files = [(x.rfilename, x.size or 0) for x in info.siblings]
    except Exception:
        files = _cached_files(repo)          # offline: whatever is already on disk
        if not files:
            raise
    ggufs = [(f, z) for f, z in files if f.lower().endswith(".gguf") and "-of-0" not in f]
    if not ggufs:
        _GGUF_PICK[repo] = None
        return None
    projs = [(f, z) for f, z in ggufs if "mmproj" in f.lower()]
    weights = [(f, z) for f, z in ggufs if "mmproj" not in f.lower()]
    proj = None
    for want in ("q8_0", "f16", "bf16"):
        proj = proj or next((x for x in projs if want in x[0].lower()), None)
    proj = proj or (min(projs, key=lambda x: x[1]) if projs else None)
    pin = BRAIN_FILE_PINS.get(repo)
    if pin:
        # 11-17: the MoE file (19 GB) is bigger than the card budget below, which would fall through to the smallest
        # quant and download it; the pinned weights and projector are the files already downloaded.
        pinned = next((x for x in weights if pin[0] in x[0].lower()), None)
        proj = next((x for x in projs if pin[1] in x[0].lower()), proj)
        if pinned:
            choice = ([pinned] + ([proj] if proj else []), pinned[0], proj[0] if proj else None)
            _GGUF_PICK[repo] = choice
            return choice
    if _is_moe(repo):
        budget = _tune("brain_moe_budget_gb", 24) * 1e9      # experts live in RAM: the card budget doesn't apply
    else:
        budget = BRAIN_VRAM_GB * 1e9
    budget -= (proj[1] if proj else 0)
    pick = None
    for q in GGUF_QUANTS:
        pick = pick or next((x for x in weights if q.lower() in x[0].lower() and x[1] <= budget), None)
    pick = pick or min(weights, key=lambda x: x[1])
    choice = ([pick] + ([proj] if proj else []), pick[0], proj[0] if proj else None)
    _GGUF_PICK[repo] = choice
    return choice


class _KillWithMe:
    """A Windows job object: child processes in it die when this server exits, however it exits, so a
    chat engine can never be left holding graphics memory."""

    def __init__(self):
        self.h = None
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_ulonglong * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32.GetCurrentProcess.restype = ctypes.c_void_p
        h = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if h and k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.h = h
        self._k32 = k32
        self.owned = False

    def own(self) -> bool:
        """11-18: puts this server itself in the job, so EVERY child it starts later (the helper process, anything a
        library spawns) is in it too and dies with the server, however the server dies. Called from main() only, so
        importing this file (the checks) changes nothing. Nested jobs (Windows 8+): the venv launcher and the tray each
        already hold the server in a job of their own; adding it to this new, empty one nests it under those. The job
        never allows breakaway, so a child cannot slip out of it."""
        if not self.h or self.owned:
            return self.owned
        try:
            self.owned = bool(self._k32.AssignProcessToJobObject(self.h, self._k32.GetCurrentProcess()))
        except Exception:                                # noqa: BLE001
            self.owned = False
        return self.owned

    def add(self, proc):
        """A child started before own() (or if own() failed). Popen, or a multiprocessing Process (11-18)."""
        if not self.h:
            return
        theirs = getattr(proc, "_handle", None) or getattr(getattr(proc, "_popen", None), "_handle", None)
        if theirs:
            try:
                self._k32.AssignProcessToJobObject(self.h, int(theirs))
            except Exception:                            # noqa: BLE001
                pass


_JOB = _KillWithMe()


# ---- The chat engine: Basalt (12-23) ------------------------------------------------------------------------------
# The switch is permanent. Basalt replaced llama.cpp for the chat model. Measured on the 5080 the same day,
# same questions: 286-300 tokens a second with the whole card against 45-47, a 10,000-token prompt read in 1.5 s against
# 14. It lends most of the card to picture work between messages and takes it back from RAM (0.2 s and 0.5 s), and keeps
# answering meanwhile (82-138 tokens a second). Its own "sleep" needs a driver feature Windows does not have; a build made
# here has one that doesn't, for Muse Glimmer only (12-25: LOCAL_BUILD, LlamaBrain._sleep).
# Files: ROOT/basalt/engine/<release>/bin/basalt.exe (with its .venv beside bin) and ROOT/basalt/model/*.basalt.
BASALT_DIR = ROOT / "basalt"
BASALT_PRIVATE = sec.run_folder(ROOT, "chat")    # its log and temp photos: wiped at every start and stop
BASALT_KEY = sec.run_folder(ROOT, "chat key") / "key"
BASALT_RAM_GB = 21.0                             # measured: experts held in RAM
BASALT_CTX = 65536


NO_CHAT_MODEL = "There is no chat model on your computer. Put a .basalt file in Fixer's basalt/model folder."
NO_ENGINE = "The chat engine isn't installed on your computer."
FIRST_SLOTS = ("Default", "Open", "Private")    # what a new install starts with; the owner renames them as he likes.
MAX_SLOTS = 8
_SLOT_WARNED: set = set()                       # said once in the log, not on every message


# 12-25: an engine built on this computer sits beside the official ones, in a folder of its own that is complete in itself.
# This file in it makes it one, and says which model families the program was built for and which flags it has on top of
# the release's: {"families": ["museglimmer"], "flags": ["--keep-sleep-ram"]}. No such folder: nothing changes.
LOCAL_BUILD = "local-build.json"
ENGINE_OFF: dict[Path, float] = {}               # an engine that did not start -> not used before this time
ENGINE_NEWS: list[str] = []                      # what he is told about that, above the next answer


def _local_build(exe: Path) -> dict | None:
    """What a local build says of itself; None for a release as it was downloaded. Unreadable: it runs no model."""
    try:
        said = json.loads((exe.parent.parent / LOCAL_BUILD).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        said = {}
    said = said if isinstance(said, dict) else {}
    return {k: said[k] if isinstance(said.get(k), list) else [] for k in ("families", "flags")}


def _engine(pack: Path | None = None) -> Path | None:
    """12-24 (the engine is independent of the model): the newest engine there runs every chat model. Compared as
    version numbers: 0.10 is after 0.9. 12-25: of one version, a local build goes before the release, for the models it was
    built for ("local_engine" 0: never). 12-26: of the engines for this kind of model file (fixer_engines.py): a GGUF is never run by
    Basalt, nor a .basalt by another."""
    kind = _kind(pack)

    def runs(exe: Path) -> bool:
        if time.monotonic() < ENGINE_OFF.get(exe, 0.0):
            return False
        built = _local_build(exe)
        return built is None or (pack is not None and _tune("local_engine", 1) >= 1 and _family(pack) in built["families"])

    def version(exe: Path):
        folder = exe.parents[1].name
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", folder)
        if not m and (b := re.search(r"-b(\d+)", folder)):      # llama.cpp numbers its builds
            return (int(b[1]), 0, 0), False, folder
        return (tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)), _local_build(exe) is not None, folder
    return max(filter(runs, (exe for exe, s in fe.programs(BASALT_DIR / "engine") if kind in s["packs"])), key=version, default=None)


def _kind(pack: Path | None) -> str:
    """The kind of a model's file, which decides the engine: ".basalt" or ".gguf"."""
    return getattr(pack, "suffix", "").lower() or ".basalt"


def _gguf(pack: Path | None) -> bool:
    return _kind(pack) == ".gguf"


def _pack_size(pack: Path) -> int:
    """All its files (a GGUF can be split)."""
    return fe.size(pack) if _gguf(pack) else pack.stat().st_size


def _engine_kind(pack: Path | None = None) -> str:
    """What the engine of the model that answers is called."""
    pack = pack or _pack()
    return fe.of(_engine(pack), pack)["name"]


def _local_build_failed(exe: Path | None, pack: Path) -> bool:
    """A local build did not start: the official engine is used for the next hour. False when there is no other."""
    return exe is not None and _local_build(exe) is not None and _engine_failed(exe, pack, 3600) is not None


def _engine_failed(exe: Path | None, pack: Path | None, secs: float = 24 * 3600) -> Path | None:
    """12-25, any engine: it did not start, so the one before it is used for this long. None when there is no other."""
    if exe is None or pack is None:
        return None
    ENGINE_OFF[exe] = time.monotonic() + secs
    other = _engine(pack)
    if other is None:
        del ENGINE_OFF[exe]
        return None
    log.warning("the chat engine %s did not start; %s is used for the next %d h", exe.parents[1].name, other.parents[1].name, secs // 3600)
    said = f"The chat engine `{exe.parents[1].name}` did not start, so `{other.parents[1].name}` is used."
    ENGINE_NEWS[:] = [*(x for x in ENGINE_NEWS if x != said), said][-3:]
    return other


def _unseen(p: dict, repo) -> str:
    """Told, not dropped in silence: a photo sent with this message to a model of the second engine."""
    last = (p.get("messages") or [{}])[-1]
    return "This model can't see photos, so the answer is without it.\n\n" if last.get("image") and _gguf(_pack(repo)) else ""


NO_TOOLS_SAID: set[tuple] = set()                 # (chat, model): told once in each chat


def _engine_news() -> str:
    """What the next answer begins with after an engine or changed settings did not start; told once."""
    said, ENGINE_NEWS[:] = " ".join(ENGINE_NEWS), []
    return said + "\n\n" if said else ""


def on_start_failed(settings: dict) -> bool:
    """The chat model did not start, and its start settings are not those of its last good start in this run of the server (or there
    was none). `settings`: {"model": its id, "start": what it was started with}. True = they were put back, and it is started once
    more before the engine gets the blame. The settings' own part (fixer_knobs.py) puts back what was changed and has not worked yet."""
    try:
        return bool(fixer_knobs.on_start_failed(settings))
    except Exception:                                    # noqa: BLE001 - a failed put-back never hides the start's own error
        log.exception("settings could not be put back after a failed start")
        return False


def _pack_name(pack: Path) -> str:
    """"Qwen4-35B-A3B-Unbound-v1.2-GPTQ-..." -> "Qwen4-35B-A3B-Unbound-v1.2"."""
    if _gguf(pack):                                      # (its packing stays: Q4 and Q8 of one model are two to choose from)
        return fe.name_of(pack)
    return re.split(r"-(?:GPTQ|NVFP\d+|MXFP\d+|STQ|DFlash2|MTP)\b", pack.stem)[0]


# What each family of model starts with and is sent, from its developer's own pages. A file beside the pack
# ("<pack file name>.settings.json", every key optional) sits on top of that, and the owner's changes on top of both, kept
# apart so the developer's values are always there to go back to. No list of files: the pack says which family it is.
# "start" is what works on this computer. "recommended" is only shown beside it: what the engine's own page advises for
# every file of the family (docs/models, 0.11.0); a file's own maker's advice goes in the file beside it ("recommended").
MODEL_SETTINGS = ROOT / "model_settings.json"    # the owner's changes, keyed by model
SETTINGS_LOCK = threading.Lock()
FAMILIES = {
    "qwen4": {"maker": "Qwen (Alibaba)", "efforts": ["off", "low", "high", "xhigh"], "effort": "high",
              "thinking": {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "presence_penalty": 0.0},
              "not_thinking": {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5},
              # 12-24, measured here: this model holds 24.5 GB of the 64 GB of RAM and the photo editor's models 23 GB,
              # which leaves about 2 GB. Told to keep 4 GB free, the engine refused every request after the first
              # edit ("RAM low ... request stopped"). 1 GB is what Mistral already runs with on this computer.
              "start": {"kv": "nvfp4", "context": BASALT_CTX, "elastic": True, "ram_reserve_mib": 1024},
              "recommended": {"kv": "int8", "vision": True}},
    "museglimmer": {"maker": "Meta", "efforts": ["low", "medium", "high", "xhigh"], "effort": "xhigh",
                    "thinking": {"temperature": 1.0, "top_p": 0.95, "top_k": 64},
                    # a dense 30B that sits on the card whole. 12-25, running here: 192,144 tokens with the drafter (16),
                    # 300 MiB of the card kept free, and 6 GB of RAM for conversations it has put aside. When that doesn't
                    # load, the second try leaves the drafter out
                    "start": {"kv": "int8", "context": 192144, "spec": 16, "spare_mib": 300,
                              "conversation_cache_mib": 6144, "whole_card": True},
                    "context_most": 192144, "recommended": {"kv": "int8"},
                    "knobs": {"context": "glimmer_ctx", "spec": "glimmer_spec", "spare_mib": "glimmer_spare_mib"}},
    # the engine refuses nvfp4 for it, and it can't resize without elastic, so it steps aside for pictures. 12-24, measured
    # here (64 GB RAM, SATA disk): the first read of the chat's 3,100-token instructions took 77 s, and the engine's own
    # 60 s "no progress" limit ended it every time; after that read it writes at 14 to 22 tokens a second
    "mistral5": {"maker": "Mistral AI", "efforts": ["low", "high", "max"], "effort": "high",
                 "thinking": {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005},
                 # 12-24, measured here after the page file went from 4 to 64 GB: the whole model must sit in RAM and on
                 # the card, because this disk is SATA and anything read from the file is slow. With pictures on (3.1 GiB
                 # of RAM) and the usual 4 GiB kept free, 11 GiB stayed on the disk: first read 70 s, 50 tokens a second.
                 # Without them nothing is on the disk: first read 12 s, 75 to 88 tokens a second. So it cannot see
                 # photos unless a settings file beside the pack says "vision": true.
                 "start": {"kv": "fp8", "context": 32768, "whole_card": True, "stall_s": 300, "vision": False,
                           "ram_reserve_mib": 1024}},
    "": {"maker": "others", "efforts": ["off", "on"], "effort": "on", "start": {"context": 32768, "whole_card": True}},
}
# Families whose own template says today's date: from us they get the weekday only, and our date as the template's.
DATED = {"museglimmer"}
NO_DATE: set = set()                                     # ...whose installed pack turned out not to say it
DATE_SEEN: set = set()                                   # engine starts whose written-out prompt has been looked at
RANGES = {"temperature": (0, 2, float), "top_p": (0.01, 1, float), "top_k": (0, 200, int), "min_p": (0, 1, float),
          "presence_penalty": (-2, 2, float), "frequency_penalty": (-2, 2, float), "repetition_penalty": (0.5, 2, float),
          "penalty_last_n": (0, 4096, int), "context": (16384, 131072, int)}
SAMPLING = tuple(k for k in RANGES if k != "context")


def _ranges(cfg: dict) -> dict:
    """What each setting can be for this model: the same for all but how much it can hold."""
    lo, hi, kind = RANGES["context"]
    if most := cfg.get("context_most"):                  # a GGUF: what the file says
        return {**RANGES, "context": (min(lo, most), min(hi, most), kind)}
    return {**RANGES, "context": (lo, FAMILIES[cfg["family"]].get("context_most", hi), kind)}


_START_TYPES = {"kv": str, "context": int, "spec": int, "spare_mib": int, "elastic": bool, "whole_card": bool, "stall_s": int,
                "vision": bool, "ram_reserve_mib": int, "conversation_cache_mib": int,
                "from_memory": bool, "layers": int}
GGUF_START = ("context", "layers", "conversation_cache_mib")     # what a file beside a GGUF can say of its start: the rest is Basalt's
_FAMILY: dict[tuple, str] = {}


def _pack(repo: str | None = None) -> Path | None:
    """The model file behind this chat model (none named: the one answering), or None when there is none."""
    return _chat_packs().get(_answering() if repo is None else _chat_model(repo))


def _family_inside(pack: Path) -> str | None:
    """What the pack says it is (its "meta" section), None when it says nothing."""
    with pack.open("rb") as f:
        magic, _, count, *_ = struct.unpack("<8sIIQBB6s32s", f.read(64))
        if magic != b"BASALTMF":
            return None
        for _ in range(min(count, 4096)):
            name, offset, size, *_ = struct.unpack("<64sQQ32sB15s", f.read(128))
            if name.rstrip(b"\0") != b"meta":
                continue
            if size > 64 << 20:
                return None
            f.seek(offset)
            meta = f.read(size).decode("utf-8", "replace")
            arch = re.search(r'"general\.architecture"\s*:\s*"([^"]+)"', meta)
            if not arch:
                return None
            if arch[1] in ("museglimmer", "mistral5"):
                return arch[1]
            talks = re.search(r'"tokenizer\.chat_protocol"\s*:\s*"([^"]+)"', meta)
            return "qwen4" if arch[1] == "qwen4exp" and talks and talks[1] == "qwen4" else ""
    return None


def _family(pack: Path) -> str:
    """Which family's settings fit this pack: what is written in it, else what its name says."""
    if _gguf(pack):                                      # those are Basalt's settings; a GGUF brings its own (_developer)
        return ""
    name = pack.name.lower()
    named = "qwen4" if "qwen4" in name else "museglimmer" if "glimmer" in name else "mistral5" if "mistral-5" in name else ""
    try:
        st = pack.stat()
        key = (str(pack), st.st_size, st.st_mtime_ns)
        if key not in _FAMILY:
            inside = _family_inside(pack)
            _FAMILY[key] = named if inside is None else inside
        return _FAMILY[key]
    except Exception:                                    # noqa: BLE001
        return named


def _sidecar(pack: Path) -> dict:
    try:
        said = json.loads((pack.parent / (pack.name + ".settings.json")).read_text(encoding="utf-8-sig"))
        return said if isinstance(said, dict) else {}
    except Exception:                                    # noqa: BLE001
        return {}


def _developer(pack: Path | None) -> dict:
    """This model as its developer set it: the family's values, the file beside the pack on top, then the live knobs."""
    side = _sidecar(pack) if pack else {}
    said = side.get("family")
    family = said if isinstance(said, str) and said in FAMILIES and not _gguf(pack) else _family(pack) if pack else ""
    base = _gguf_base(pack) if _gguf(pack) else FAMILIES[family]
    cfg = {"family": family, "maker": base["maker"], "efforts": list(base["efforts"]), "effort": base["effort"],
           "thinking": dict(base.get("thinking", {})), "not_thinking": dict(base.get("not_thinking", {})),
           "start": dict(base["start"]), "recommended": dict(base.get("recommended", {})),
           "stock": side["stock"] if type(side.get("stock")) is bool else None}   # only ever said by a file beside it
    if _gguf(pack):
        cfg.update(tools=base["tools"], context_most=base["context_most"])
        side = {**side, "start": {k: v for k, v in side["start"].items() if k in GGUF_START}} if isinstance(side.get("start"), dict) else side
    if isinstance(side.get("maker"), str):
        cfg["maker"] = side["maker"]
    efforts = side.get("efforts")
    if isinstance(efforts, list) and efforts and all(isinstance(e, str) for e in efforts):
        cfg["efforts"] = list(efforts)
    if side.get("effort") in cfg["efforts"]:
        cfg["effort"] = side["effort"]
    elif cfg["effort"] not in cfg["efforts"]:
        cfg["effort"] = cfg["efforts"][-1]
    for block in ("thinking", "not_thinking"):
        if isinstance(side.get(block), dict):
            cfg[block].update({k: v for k, v in side[block].items() if k in SAMPLING and type(v) in (int, float)})
    for block in ("start", "recommended"):
        if isinstance(side.get(block), dict):
            cfg[block].update({k: v for k, v in side[block].items() if type(v) is _START_TYPES.get(k)})
    for key, knob in base.get("knobs", {}).items():
        cfg["start"][key] = int(_tune(knob, cfg["start"][key]))
    if pack is None:
        cfg["start"]["whole_card"] = False               # nothing to hold the card with
    return cfg


def _gguf_base(pack: Path) -> dict:
    """A GGUF model's own values, from its header, in the shape of FAMILIES: sampling and context its maker put there, and what its chat
    template can do. It never shares the card, sleeps or sees photos: the engine for it can't, here."""
    facts = fe.facts(pack)
    can, most = fe.abilities(facts), fe.context_most(facts)
    sent = {k: good for k, v in fe.sampling(facts).items() if (good := _in_range(k, v)) is not None}
    return {"maker": fe.maker(facts), "efforts": can["efforts"], "effort": next((e for e in ("on", "medium") if e in can["efforts"]), can["efforts"][0]),
            "thinking": sent, "not_thinking": sent, "tools": can["tools"], "context_most": most,
            "start": {"context": min(32768, most or 32768), "whole_card": True, "vision": False, "conversation_cache_mib": 2048, "ram_reserve_mib": 1024}}


def _read_owner() -> dict:
    """The owner's settings file. A missing one is empty; one that can't be read raises, because saving over it would
    lose every change and every slot."""
    try:
        said = sec.load_settings(MODEL_SETTINGS)
    except FileNotFoundError:
        return {}
    if not isinstance(said, dict):
        raise ValueError("not a settings file")
    return said


def _owner_file() -> dict:
    try:
        return _read_owner()
    except Exception:                                    # noqa: BLE001
        return {}


def _settings_to_change() -> dict:
    """For the two that save: refuses, and leaves the file as it is, when it can't be read."""
    try:
        return _read_owner()
    except (OSError, ValueError):
        raise UserFacing("Your computer can't read its model settings file just now, so nothing was changed.")


def _save_owner(everything: dict) -> None:
    """Under SETTINGS_LOCK."""
    MODEL_SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    new = MODEL_SETTINGS.with_name(MODEL_SETTINGS.name + ".new")
    sec.save_settings(new, json.dumps(everything, indent=1), ROOT)
    for attempt in range(10):                            # Windows refuses while another thread is reading it
        try:
            os.replace(new, MODEL_SETTINGS)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05)


# ---------------------------------------------------------------- the named slots (12-24)
# The engine is independent of the model, and the user decides the chat models: named defaults
# that he points at whichever model he likes, so a new one is tried by dropping its file in and assigning it.

def _first_slots(model: str | None) -> dict:
    return {"slots": [{"name": n, "model": model} for n in FIRST_SLOTS], "active": FIRST_SLOTS[0]}


def _parse_slots(everything: dict) -> dict | None:
    """The slots the file holds, without anything malformed; None when it holds none."""
    said = everything.get("chat_slots")
    if not isinstance(said, dict) or not isinstance(said.get("slots"), list):
        return None
    slots, names = [], set()
    for s in said["slots"]:
        name = s.get("name") if isinstance(s, dict) else None
        if not isinstance(name, str) or not name.strip() or name.strip().casefold() in names:
            continue
        names.add(name.strip().casefold())
        model = s.get("model")
        slots.append({"name": name.strip(), "model": model if isinstance(model, str) else None,
                      **({"kind": fixer_code.KIND} if s.get("kind") == fixer_code.KIND and not fixer_code.code_slot(slots) else {})})
    slots = slots[:MAX_SLOTS]
    if not slots:
        return None
    active = said.get("active") if isinstance(said.get("active"), str) else ""
    return {"slots": slots, "active": next((s["name"] for s in slots if s["name"].casefold() == active.casefold()),
                                           slots[0]["name"])}


def _slots() -> dict:
    """{"slots": [{"name", "model"}], "active": name}. The first time, all of them point at the one model there is, and
    that is saved at once: a model added later must not change which one answers."""
    try:
        everything = _read_owner()
        if found := _parse_slots(everything):
            return found
        first = _first_slots(next(iter(_chat_packs()), None))
        if first["slots"][0]["model"] is None:
            return first
        with SETTINGS_LOCK:
            everything = _read_owner()
            if found := _parse_slots(everything):
                return found
            _save_owner({**everything, "chat_slots": first})
        return first
    except (OSError, ValueError) as e:
        if "unread" not in _SLOT_WARNED:
            _SLOT_WARNED.add("unread")
            log.warning("chat model slots not read or saved: %s", e.__class__.__name__)
        return _first_slots(next(iter(_chat_packs()), None))


def _slot_for(said) -> dict:
    """The slot a phone's "model" field asks for: "slot:<name>", else the active one."""
    s = _slots()
    if isinstance(said, str) and said.casefold().startswith("slot:"):
        for slot in s["slots"]:
            if slot["name"].casefold() == said[5:].casefold():
                return slot
    return next(slot for slot in s["slots"] if slot["name"] == s["active"])


CODE_ROOMS: tuple = (None, frozenset())                  # (the settings file as it was read, the names of the slots of kind code)


def _code_rooms() -> frozenset:
    global CODE_ROOMS
    try:
        st = MODEL_SETTINGS.stat()
        stamp = (str(MODEL_SETTINGS), st.st_mtime_ns, st.st_size)
        if CODE_ROOMS[0] != stamp:
            found = _parse_slots(_read_owner()) or {"slots": []}
            CODE_ROOMS = (stamp, frozenset(brain_memory.mode_key(s["name"]) for s in found["slots"] if s.get("kind") == fixer_code.KIND))
        return CODE_ROOMS[1]
    except (OSError, ValueError):                        # not known: then a name is a sealed mode of his, never the ordinary one
        return frozenset()


def _room_named(said) -> str:
    """The room a mode's name stands for. The one place that knows that Code shares Default's: everything that reads a mode out of
    a request, a key's label or a note goes through here. A mode of his own that is only called Code has no such mark."""
    room = brain_memory.mode_key(said)
    return brain_memory.DEFAULT if room != brain_memory.DEFAULT and room in _code_rooms() else room


def _in_code(p: dict) -> bool:
    """Is this answer given in Code? The slot it asks for says so, and only in Default's room."""
    return _mode_of(p) == brain_memory.DEFAULT and str(p.get("model") or "") not in _chat_packs() \
        and _slot_for(p.get("model")).get("kind") == fixer_code.KIND


def _chat_model(said="") -> str | None:
    """The id of the model that answers what the phone asked for, None when there is no model at all. A model on disk
    named by its id is itself; "slot:<name>" is that slot's; anything else (the ids today's app sends for its built-in
    entries) is the active slot's."""
    packs = _chat_packs()
    if not packs:
        return None
    if isinstance(said, str) and said in packs:
        return said
    slot = _slot_for(said)
    if slot.get("kind") == fixer_code.KIND and slot["model"] is None:      # none chosen for Code: Default's
        others = [s for s in _slots()["slots"] if s.get("kind") != fixer_code.KIND]
        slot = next((s for s in others if _mode_of({"model": "slot:" + s["name"]}) == brain_memory.DEFAULT), others[0] if others else slot)
    if slot["model"] in packs:
        return slot["model"]
    first = next(iter(packs))
    if (slot["name"], slot["model"]) not in _SLOT_WARNED:
        _SLOT_WARNED.add((slot["name"], slot["model"]))
        log.warning("the %r slot's model (%s) isn't there; %s answers", slot["name"], slot["model"], first)
    return first


def _loaded() -> str | None:
    """The model the engine holds, or is loading this moment."""
    if "LLAMA" not in globals():
        return None
    return LLAMA.repo or (LLAMA.wanted if LLAMA.starting else None)


def _answering() -> str | None:
    """The model that answers now: the one loaded or loading, else the active slot's."""
    loaded = _loaded()
    return loaded if loaded in _chat_packs() else _chat_model()


def _slot_name(said, brain: str | None) -> str:
    """The slot this answer is given for ("" = none): the one asked for, else one that points at this model."""
    s = _slots()
    if isinstance(said, str) and said.casefold().startswith("slot:"):
        for slot in s["slots"]:
            if slot["name"].casefold() == said[5:].casefold():
                return slot["name"]
    if brain is None:
        return ""
    if _chat_model("slot:" + s["active"]) == brain:
        return s["active"]
    return next((slot["name"] for slot in s["slots"] if slot["model"] == brain), "")


def _in_range(key: str, v, ranges: dict = RANGES):
    """The value as it is kept, or None when it isn't one this setting can take."""
    lo, hi, kind = ranges[key]
    if type(v) not in (int, float) or not lo <= v <= hi or (kind is int and v != int(v)):
        return None
    return kind(v)


def _settings_key(pack: Path) -> str:
    """What the owner's changes for this pack are kept under: its id, so that a second packing of one model has its own."""
    return next((i for i, f in _chat_packs().items() if f == pack), "basalt/" + _pack_name(pack))


def _owner(pack: Path, developer: dict) -> dict:
    """The owner's changes for this model; anything that no longer fits it is left out."""
    said = _owner_file().get(_settings_key(pack))
    if not isinstance(said, dict):
        return {}
    out: dict = {}
    if said.get("effort") in developer["efforts"]:
        out["effort"] = said["effort"]
    for block in ("thinking", "not_thinking", "start"):
        allowed = ("context",) if block == "start" else SAMPLING
        if not isinstance(said.get(block), dict) or (block == "not_thinking" and "off" not in developer["efforts"]):
            continue
        kept = {k: _in_range(k, v, _ranges(developer)) for k, v in said[block].items() if k in allowed}
        if kept := {k: v for k, v in kept.items() if v is not None}:
            out[block] = kept
    return out


def _model_settings(repo: str | None = None, pack: Path | None = None) -> dict:
    """What a chat model is started with and sent: maker, efforts, effort, thinking, not_thinking, start, stock; "owner"
    holds only what the owner changed."""
    pack = pack or _pack(repo)
    cfg = _developer(pack)
    mine = _owner(pack, cfg) if pack else {}
    cfg["effort"] = mine.get("effort", cfg["effort"])
    for block in ("thinking", "not_thinking", "start"):
        cfg[block].update(mine.get(block, {}))
    cfg["owner"] = mine
    return cfg


def _effort(p: dict, cfg: dict) -> str:
    """The level for this turn. A phone that only says think or not gets the model's own level, or its lowest."""
    if p.get("effort") in cfg["efforts"]:
        return p["effort"]
    return cfg["effort"] if p.get("think") else cfg["efforts"][0]


def _turn_asks(p: dict) -> dict:
    """A photo turn (the phone puts the photo tools before "My message:"): the brain only routes the change, so thinking
    adds nothing but wait. 11-17: 40 s of thought on "More realistic please", then no answer at all."""
    last = next((m.get("text", "") for m in reversed(p.get("messages") or []) if m.get("role") != "assistant"), "")
    return {**p, "think": False, "effort": None} if "\n\nMy message: " in (last or "") else p


def _chat_packs() -> dict[str, Path]:
    """Every chat model by the id the phone knows it by. 12-23 (models are plug-and-play modules, swapped at any
    time): every .basalt file in the basalt folder's model is one. Drop a file in and it is in the app's list, take
    it out and it is gone; no code names it. Its id comes from the file name without the packing details. 12-26: a .gguf
    file too, all its parts there, as long as an engine for it is."""
    out: dict[str, Path] = {}
    for f in sorted(BASALT_DIR.glob("model/*.basalt")):
        short = "basalt/" + _pack_name(f)
        out[short if short not in out else "basalt/" + f.stem] = f       # two packings of one model: both stay choosable
    if (more := fe.listed(BASALT_DIR / "model")) and _engine(more[0]):
        for f in more:                                   # last: none of them answers for a model that is gone while a .basalt is there
            short = "basalt/" + _pack_name(f)
            out[short if short not in out else short + "-GGUF"] = f
    return out


# The start values the phone shows and can't change: the setting, the engine's flag for it, the label.
START_ROWS = (("kv", "--kv", "Memory Format"), ("spec", "--spec", "Drafting"), ("vision", "--vision", "Photos"),
              ("spare_mib", "--vram-reserve-mib", "Card Kept Free"), ("ram_reserve_mib", "--ram-reserve-mib", "RAM Kept Free"),
              ("conversation_cache_mib", "--conversation-cache-mib", "RAM for Chats"))


def _start_said(key: str, v) -> str:
    """A start value as the phone shows it."""
    if key == "kv":
        return str(v).upper()
    if key == "vision":
        return "On" if v else "Off"
    n = int(v)
    if key == "spec":
        return str(n) if n else "Off"
    return f"{n // 1024} GB" if n and n % 1024 == 0 else f"{n:,} MB"


def _start_rows(pack: Path, recommended: dict) -> list[dict]:
    """What the engine is started with, read off its real command line, beside what the maker recommends (left out where
    nothing is stated). A flag that isn't given is the engine's own choice."""
    if _gguf(pack):                                      # what it lacks is said, not left out
        cfg = _model_settings(pack=pack)
        layers = cfg["start"].get("layers")
        return [{"key": "layers", "label": "Layers on the Card", "set": "Automatic" if layers is None else str(layers)},
                {"key": "tools", "label": "Tools", "set": "On" if cfg["tools"] else "Off"}, {"key": "vision", "label": "Photos", "set": "Off"},
                {"key": "sleep", "label": "Sleep", "set": "Off"}]
    args = _basalt_args(_engine(pack) or Path("basalt.exe"), pack, 0, Path("key"))
    given = {a: args[i + 1] for i, a in enumerate(args[:-1]) if a.startswith("--")}
    rows = []
    for key, flag, label in START_ROWS:
        if flag in given or key in recommended or key == "vision":    # photos off is said, not left out
            now = _start_said(key, given.get(flag)) if flag in given or key == "vision" else "Automatic"
            rows.append({"key": key, "label": label, "set": now,
                         **({"recommended": _start_said(key, recommended[key])} if key in recommended else {})})
    return rows


def _settings_entry(model_id: str, packs: dict[str, Path]) -> dict:
    pack = packs[model_id]
    developer, current = _developer(pack), _model_settings(pack=pack)

    def view(cfg):
        out = {"effort": cfg["effort"], "thinking": cfg["thinking"], "start": {"context": cfg["start"]["context"]}}
        return {**out, "not_thinking": cfg["not_thinking"]} if "off" in cfg["efforts"] else out

    changed = [name for block, v in current["owner"].items()
               for name in ([block] if block == "effort" else [f"{block}.{k}" for k in v])]
    return {"id": model_id, "name": model_id.split("/", 1)[1].replace("-", " "),
            **({} if current["stock"] is None else {"stock": current["stock"]}),
            **({"from_memory": True} if _from_memory(pack=pack) else {}),
            "efforts": current["efforts"], "developer": view(developer),
            "current": view(current), "changed": changed, "start_rows": _start_rows(pack, developer["recommended"]),
            **({"recommended_context": developer["recommended"]["context"]} if "context" in developer["recommended"] else {}),
            "keys": {k: {"min": lo, "max": hi} for k, (lo, hi, _) in _ranges(developer).items()}}


def _change_settings(pack: Path, values: dict | None) -> None:
    """Keeps the owner's changes for one model: all of `values` or none of it; None as a value = the developer's again,
    no `values` at all (reset) = everything the developer's."""
    developer, key = _developer(pack), _settings_key(pack)
    ranges = _ranges(developer)
    with SETTINGS_LOCK:
        everything = _settings_to_change()
        kept = everything.get(key)
        mine = dict(kept) if values is not None and isinstance(kept, dict) else {}
        for name, value in (values or {}).items():
            if name == "effort":
                if value is None:
                    mine.pop(name, None)
                elif value in developer["efforts"]:
                    mine[name] = value
                else:
                    raise UserFacing(f"This model's effort levels are {', '.join(developer['efforts'])}.")
                continue
            if name not in ("thinking", "not_thinking", "start"):
                raise UserFacing(f"There is no setting called {name}.")
            if name == "not_thinking" and "off" not in developer["efforts"]:
                raise UserFacing("This model always thinks, so it has no settings for not thinking.")
            if value is None:
                mine.pop(name, None)
                continue
            if not isinstance(value, dict):
                raise UserFacing(f"{name} has to be a list of settings.")
            block = dict(mine[name]) if isinstance(mine.get(name), dict) else {}
            for k, v in value.items():
                if k not in (("context",) if name == "start" else SAMPLING):
                    raise UserFacing(f"There is no setting called {name}.{k}.")
                if v is None:
                    block.pop(k, None)
                elif (good := _in_range(k, v, ranges)) is None:
                    lo, hi, kind = ranges[k]
                    raise UserFacing(f"{k} has to be {'a whole number ' if kind is int else ''}between {lo} and {hi}.")
                else:
                    block[k] = good
            if block:
                mine[name] = block
            else:
                mine.pop(name, None)
        if mine:
            everything[key] = mine
        else:
            everything.pop(key, None)
        _save_owner(everything)


def job_model_settings(p: dict, emit, cancel):
    """Each chat model's settings, for the phone to show and change: {"action": "get"|"set"|"reset", "model", "values"}."""
    packs = _chat_packs()
    action, want = p.get("action") or "get", p.get("model")
    if action not in ("get", "set", "reset"):
        raise UserFacing("Your computer doesn't know that request.")
    if (want or action != "get") and want not in packs:
        raise UserFacing("That chat model isn't on your computer.")
    if action != "get":
        pack, values = packs[want], p.get("values")
        if action == "set" and (not isinstance(values, dict) or not values):
            raise UserFacing("Nothing to change was sent.")
        before = _model_settings(pack=pack)["start"]["context"]
        _change_settings(pack, values if action == "set" else None)
        if _model_settings(pack=pack)["start"]["context"] != before and LLAMA.alive() and packs.get(_loaded()) == pack:
            end = time.monotonic() + 90                  # only a start flag needs a restart: not under an answer
            while CHATS_ACTIVE > 1 and time.monotonic() < end:     # 1 = this request, counted like a chat
                time.sleep(0.5)
            LLAMA.stop()
    emit({"t": "info", "model_settings": [_settings_entry(i, packs) for i in ([want] if want else packs)]})


def _new_slots(said, now: list[dict], packs: dict[str, Path]) -> list[dict]:
    """The owner's whole new list of slots, or a plain refusal. {"kind": "code"} on a row makes it Code; an app that doesn't know kinds
    leaves it out, and the slot of that name keeps it. A mode there already is never turned into Code: it is a sealed one."""
    if not isinstance(said, list) or not 1 <= len(said) <= MAX_SLOTS or not all(isinstance(s, dict) for s in said):
        raise UserFacing(f"There have to be between 1 and {MAX_SLOTS} slots.")
    kept = {s["model"] for s in now}                     # a file that is away for now can stay assigned
    code = (fixer_code.code_slot(now) or {"name": ""})["name"].casefold()
    own = {s["name"].casefold() for s in now} - {code}
    out, names = [], set()
    for s in said:
        name, model = s.get("name"), s.get("model")
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= 24 or not name.isprintable():
            raise UserFacing("A slot's name has to be 1 to 24 characters.")
        if name.casefold() in names:
            raise UserFacing(f"Two slots are called {name}.")
        names.add(name.casefold())
        if model is not None and not (isinstance(model, str) and (model in packs or model in kept)):
            raise UserFacing("That chat model isn't on your computer.")
        marked = s.get("kind") == fixer_code.KIND
        if marked and name.casefold() in own:
            raise UserFacing(f"There is a mode called {name} already.")
        out.append({"name": name, "model": model, **({"kind": fixer_code.KIND} if marked or (code and name.casefold() == code) else {})})
    if sum("kind" in s for s in out) > 1:
        raise UserFacing("There can be one Code mode.")
    if all("kind" in s for s in out):
        raise UserFacing("There has to be a mode besides Code.")
    return out


def job_chat_slots(p: dict, emit, cancel):
    """The named slots, for the phone to show and change: {"action": "get"} or {"action": "set", "slots": [...],
    "active": name}; "slots" replaces the whole list. It saves; the next chat loads another model if it needs one, or
    the picked one loads at once with "load_on_pick"."""
    action = p.get("action") or "get"
    if action not in ("get", "set"):
        raise UserFacing("Your computer doesn't know that request.")
    packs = _chat_packs()
    before = _chat_model() if action == "set" else None
    if action == "set":
        said, active = p.get("slots"), p.get("active")
        if said is None and active is None:
            raise UserFacing("Nothing to change was sent.")
        _slots()                                         # the first run's save, before the lock: it takes it too
        with SETTINGS_LOCK:
            everything = _settings_to_change()
            now = _parse_slots(everything) or _first_slots(next(iter(packs), None))
            slots = now["slots"] if said is None else _new_slots(said, now["slots"], packs)
            want = now["active"] if active is None else active.strip() if isinstance(active, str) else ""
            name = next((s["name"] for s in slots if s["name"].casefold() == want.casefold()), None)
            if name is None:
                raise UserFacing("Say which of the slots is the active one.")
            _save_owner({**everything, "chat_slots": {"slots": slots, "active": name}})
    emit({"t": "info", "chat_slots": {**_slots(), "models": list(packs), "max": MAX_SLOTS, "kinds": [fixer_code.KIND]}})
    pick = _chat_model() if action == "set" else None
    if pick and (said is None or pick != before) and _tune("load_on_pick", 0) >= 1:      # renaming a mode loads nothing
        threading.Thread(target=_load_picked, args=(pick,), daemon=True, name="mode-pick").start()


def _load_picked(repo: str) -> None:
    """Loads the picked mode's model now. Replies and picture work under way end first, and a later pick wins."""
    global LAST_BRAIN
    LAST_BRAIN = repo                                 # after a video, this is the one that comes back
    if LLAMA.stepped_aside:
        LLAMA.stepped_aside = repo

    def busy() -> bool:
        job = QUEUE.running()
        return bool(CHATS_ACTIVE or QUEUE.waiting() or (job is not None and not job.hidden))

    end = time.monotonic() + 1800
    while busy():
        if time.monotonic() > end or _chat_model() != repo:
            return
        time.sleep(0.5)
    if _chat_model() != repo:
        return
    if LLAMA.wanted not in (None, repo):
        LLAMA.stop()                                  # the one picked before, still loading: nobody waits for it
    job_brain_warm({"brain": repo}, lambda f: None, threading.Event())


_SKILL_PROBLEMS: set[tuple] = set()                  # said in the log once each


def _skill_records() -> tuple[dict, set]:
    """({name casefolded: record}, the ones switched off because they were withdrawn). Unreadable: none, and the folder's
    own mark still says which are someone else's."""
    try:
        have = {n.casefold(): r for n, r in STORE.records_by_name().items()}
    except brain_skills.Refused:
        return {}, set()
    return have, {n for n, r in have.items() if r.get("withdrawn")}


def job_skills(p: dict, emit, cancel):
    """My skills, for the phone: {"action": "list"}, {"action": "set", "name", "on"} or {"action": "remove", "name"}.
    Every one answers with the whole list."""
    action = p.get("action") or "list"
    if action not in ("list", "set", "remove"):
        raise UserFacing("Your computer doesn't know that request.")
    with SETTINGS_LOCK:
        everything = _settings_to_change()               # first: nothing is deleted when the switches can't be read
        try:
            off = _skills_off(everything)
        except ValueError:
            raise UserFacing("Your computer can't read which skills are switched off, so nothing was changed.")
        if action != "list":
            name = p.get("name")
            found = next((s["name"] for s in brain_skills.find(SKILLS_DIR)
                          if isinstance(name, str) and s["name"].casefold() == name.casefold()), None)
            if found is None:
                raise UserFacing("There's no skill by that name on your computer.")
            on = p.get("on")
            if action == "set" and not isinstance(on, bool):
                raise UserFacing("Say whether that skill should be on or off.")
            if action == "set" and on and found.casefold() in _skill_records()[1]:
                raise UserFacing("That skill has been withdrawn, so it stays off. You can remove it.")
            if action == "remove":
                try:
                    brain_skills.remove(SKILLS_DIR, found)
                    STORE.forget(found)
                    KEPT.removed(found)
                except brain_skills.Refused as e:
                    raise UserFacing(str(e))
                on = True                                # gone: nothing to remember about it
            kept = [n for n in everything.get("skills_off", []) if n.casefold() != found.casefold()]
            kept += [] if on else [found]
            if {n.casefold() for n in kept} != off:
                if kept:
                    everything["skills_off"] = kept
                else:
                    everything.pop("skills_off", None)
                _save_owner(everything)
                off = {n.casefold() for n in kept}
    out = []
    records, gone = _skill_records()
    found = brain_skills.find(SKILLS_DIR)
    for s in found:
        try:
            big = brain_skills.size(SKILLS_DIR, s["name"])
        except brain_skills.Refused:                     # taken out this moment
            continue
        r = records.get(s["name"].casefold()) or {}
        state = STORE.state(s["name"], r) if r else "ok"
        problem = s["problem"]
        if state == "withdrawn":
            problem = "Withdrawn, so it is switched off: " + r.get("withdrawn", "")
        elif problem and (s["name"], problem) not in _SKILL_PROBLEMS:
            _SKILL_PROBLEMS.add((s["name"], problem))
            log.warning("skill %s can't be used: %s", s["name"], problem)     # names files, never what is in them
        out.append({"name": s["name"], "title": s["title"], "description": s["description"], "size": big,
                    "on": s["name"].casefold() not in off | gone, "origin": "community" if r else s["origin"],
                    "source": r.get("repo", ""), "state": state, "id": r.get("id", ""),
                    **({"problem": problem} if problem else {})})
    emit({"t": "info", "skills": out, "listed": brain_skills.LISTED,
          "not_listed": brain_skills.told(found, off | gone)[1]})
    try:
        STORE.check_in_background()                      # updates and the withdrawn list, at most daily
    except brain_skills.Refused:
        pass


def _skill_job(emit, work) -> None:
    """One "info" frame from the skill store, its refusals in its own words."""
    try:
        got = work(lambda s: emit({"t": "status", "v": s}))
    except brain_skills.Refused as e:
        raise UserFacing(str(e)) from None
    except OSError:
        raise UserFacing("Your computer couldn't save that just now.") from None
    emit({"t": "info", **got})


def job_skills_search(p: dict, emit, cancel):
    """The catalogue, searched on this computer. What is searched for is never logged or sent anywhere."""
    _skill_job(emit, lambda status: STORE.search(p.get("q"), p.get("source") or "all", p.get("category") or "",
                                                 p.get("page") or 1, p.get("refresh") is True, status))


def job_skills_inspect(p: dict, emit, cancel):
    def work(status):
        if isinstance(p.get("id"), str) and p["id"]:
            return {"skill": STORE.preview(p["id"], status=status)["card"]}
        name = next((s["name"] for s in brain_skills.find(SKILLS_DIR)
                     if isinstance(p.get("name"), str) and s["name"].casefold() == p["name"].casefold()), None)
        if name is None:
            raise brain_skills.Refused("There's no skill by that name on your computer.")
        return {"skill": STORE.local_card(name)}
    _skill_job(emit, work)


def job_skills_get(p: dict, emit, cancel):
    """His tap on Get: that is the yes, for exactly the text with that fingerprint."""
    _skill_job(emit, lambda status: STORE.get(p.get("id"), p.get("commit"), p.get("digest"), status))


def job_skills_update(p: dict, emit, cancel):
    def work(status):
        action, name = p.get("action") or "check", p.get("name")
        if action == "check":
            STORE.check([name] if name else None, skill_store.RETRY_S, status)
            return {"states": {n: STORE.state(n, r) for n, r in STORE.records_by_name().items() if (SKILLS_DIR / n).is_dir()}}
        if action == "preview":
            return STORE.update_preview(name, status)
        if action == "apply":
            return STORE.update_apply(name, p.get("digest"), p.get("replace_edited") is True, status)
        if action == "skip":
            STORE.update_skip(name, p.get("digest"))
            return {"skipped": True}
        raise brain_skills.Refused("Your computer doesn't know that request.")
    _skill_job(emit, work)


def job_skills_options(p: dict, emit, cancel):
    def work(status):
        action = p.get("action") or "get"
        if action not in ("get", "set"):
            raise brain_skills.Refused("Your computer doesn't know that request.")
        return {"options": STORE.set_options(p.get("values")) if action == "set" else STORE.options()}
    _skill_job(emit, work)


def _basalt_files(repo: str | None = None) -> tuple[Path, Path] | None:
    """(basalt.exe, the model pack) for this chat model, or None when either is missing."""
    pack = _pack(repo)
    exe = _engine(pack)
    return (exe, pack) if exe and pack else None


def _dense(repo: str | None = None) -> bool:
    """The model sits on the card whole: it can't lend part of it."""
    pack = _pack(repo)
    return bool(pack and _model_settings(pack=pack)["start"].get("whole_card"))


def _shares_card(repo: str | None = None) -> bool:
    """12-23 (chatting and making pictures at once is the preferred case): a whole-card model of up to ~13.4 GB
    (a Glimmer without its drafter) leaves ComfyUI ~4.7 GB. Measured on the 5080: a picture in 7 s beside it (6 s with
    the card to itself, 11 s the first time), and the chat goes on at ~50 tokens a second meanwhile. So it stays loaded
    for pictures. The bigger packs leave too little and still step aside, and a video takes the card from all of them."""
    try:
        return _dense(repo) and not _gguf(_pack(repo)) and _pack(repo).stat().st_size <= _tune("glimmer_share_gb", 13.6) * 1e9
    except OSError:
        return False


def _leaves_card(repo: str | None = None) -> bool:
    """This chat model goes off the card for a picture: it can't lend part of it and is too big to stay beside one."""
    return _dense(repo) and not _shares_card(repo)


def _from_memory(repo: str | None = None, pack: Path | None = None) -> bool:
    """12-25: a model that fills the card and is run "from memory": its engine runs in Ubuntu with the file held in RAM,
    so it leaves the card at once and is back in seconds. Only when the pack's settings ask ("from_memory": true)."""
    pack = pack or _pack(repo)
    if not pack or _gguf(pack):
        return False
    start = _model_settings(pack=pack)["start"]
    return bool(start.get("from_memory") and start.get("whole_card"))


def _parked(repo: str | None) -> bool:
    """This model is back on the card in seconds: asleep, or run from memory."""
    return (LLAMA.asleep and LLAMA.repo == repo) or _from_memory(repo)


def _card_busy(repo: str | None) -> bool:
    """Is the card taken, so that this whole-card model can't go on it now? One that is back in seconds may still come
    while a job only waits for the words that model is writing for it."""
    return _card_taken() if _parked(repo) else QUEUE.busy()


def _card_taken() -> bool:
    """A job is on the card: running, and past handing the chat model off it."""
    job = QUEUE.running() if "QUEUE" in globals() else None
    return bool(job and getattr(job, "on_card", True))


def _loading_line(pack: Path, linux: bool = False) -> str:
    """12-25: what the chat shows while a model loads, with an honest time. It said "about a minute" for every model;
    Mistral's 59 GB take 133 s from this disk and the chat looked dead for the second minute. A load is the file read
    from the disk, measured here at about 0.45 GB a second (Qwen4's 36 GB: 64 s)."""
    try:
        secs = _pack_size(pack) / 1e9 / max(0.05, float(_tune("model_load_gb_s", 0.45)))
    except OSError:
        return "Loading model…"
    name = _pack_name(pack).replace("-", " ")
    if linux:                                            # from memory: a copy the first time, then a few seconds
        if MEMORY.holds(pack):
            return f"Loading {name}…"
        secs = pack.stat().st_size / 1e9 / max(0.05, float(_tune("memory_fill_gb_s", 0.52))) + 5
        return f"Loading {name}… about {max(10, round(secs / 10) * 10)} s"
    if secs < 45:
        return f"Loading {name}…"
    return f"Loading {name}… about {max(1, round(secs / 60))} min"


def _chat_ctx(repo: str | None = None) -> int:
    """The context window the chat engine runs with: the model's own setting."""
    return int(_model_settings(repo)["start"]["context"])


def _basalt_args(exe: Path, pack: Path, port: int, key_file: Path, reserve_mib: int | None = None, tight: bool = False) -> list[str]:
    """The command line of the engine for this model (its engine.json, fixer_engines.py). Never the key itself: it is read once from a file
    only this start uses. The flags that differ between models come from the pack's settings ("start"). `tight`: the second try
    leaves the drafter out even if the settings ask for it."""
    v = re.search(r"v(\d+)\.(\d+)", exe.as_posix())
    return fe.command(fe.of(exe, pack), exe, pack, port, key_file, _start_values(_model_settings(pack=pack)["start"], reserve_mib, tight),
                      (int(v[1]), int(v[2])) if v else None)


def _start_values(start: dict, reserve_mib: int | None, tight: bool) -> dict:
    """What the engine's flags are given, from a model's settings; None or False: not given, so the engine's own default."""
    elastic, spare = bool(start.get("elastic")), start.get("spare_mib")
    mib = (reserve_mib if elastic else None) or spare
    whole = lambda key: int(start[key]) if start.get(key) else None  # noqa: E731
    return {"context": int(start["context"]), "running": _brain_slots() if elastic else 1, "vision": bool(start.get("vision", True)),
            "kv": start.get("kv") or None, "spec": (0 if tight else int(start["spec"])) if "spec" in start else None,
            "stall_s": whole("stall_s"), "conversation_cache_mib": whole("conversation_cache_mib"), "elastic": elastic,
            # (a pack with its own spare is left to the engine's defaults)
            "ram_reserve_mib": int(start.get("ram_reserve_mib", 4096)) if elastic or spare is None else None,
            "vram_reserve_mib": int(mib) if mib is not None else None, "layers": start.get("layers")}


def _basalt_loaded(port: int) -> bool:
    """The model itself is in, not just the server: Basalt's /health also says 200 in the moment before the load begins."""
    s = getattr(LLAMA, "spec", None) or fe.KINDS["basalt"]
    try:
        conn, r = _llama_request(port, "GET", s["health"]["path"], timeout=2)
        try:
            return fe.is_ready(s, r.status, r.read())
        finally:
            conn.close()
    except Exception:                                    # noqa: BLE001
        return False


def _wipe_basalt_private() -> None:
    import shutil
    shutil.rmtree(BASALT_PRIVATE, ignore_errors=True)
    shutil.rmtree(BASALT_KEY.parent, ignore_errors=True)


ENGINE_OWNER = "FIXER_ENGINE_OWNER"                # in every engine's environment (its workers inherit it): who started it


def _engine_owner() -> str:
    """This process, told apart from a later one that gets the same pid."""
    import psutil
    return f"{os.getpid()}:{int(psutil.Process().create_time())}"


def _owner_gone(owner: str) -> bool:
    import psutil
    try:
        pid, born = (int(x) for x in owner.split(":"))
        return int(psutil.Process(pid).create_time()) != born
    except psutil.NoSuchProcess:
        return True
    except (ValueError, psutil.Error):
        return False                                         # can't tell: leave it alone


def _basalt_env(spec: dict | None = None) -> dict:
    """Its log has no off switch, and a chat photo stands there while it is read: both go to a private folder we wipe."""
    home = str(BASALT_PRIVATE)
    left_out = tuple((spec or {}).get("env_without", ()))        # (a stray variable of its own would change its flags)
    ours = {k: v for k, v in os.environ.items() if not (left_out and k.upper().startswith(left_out))}
    return {**ours, "USERPROFILE": home, "HOME": home, "TEMP": home, "TMP": home, ENGINE_OWNER: _engine_owner()}


def _reap_stray_basalt() -> None:
    """Kill the Basalt processes this server started, and any whose server is gone. Basalt 0.11 'serve' fans out into a
    python supervisor and a worker basalt.exe; the worker escapes _JOB, so a failed or hung load can leave it orphaned,
    holding ~12 GB of VRAM (seen 12-23). 12-24: never one that another running server started. It used to end every
    basalt.exe on the computer, so the tests Fixer runs on its own changes kept ending the owner's live chat model."""
    try:
        import psutil
        me, doomed, names = _engine_owner(), [], fe.program_names()
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower() not in names:
                continue
            try:
                owner = p.environ().get(ENGINE_OWNER)
                if owner and (owner == me or _owner_gone(owner)):
                    doomed += [*p.children(recursive=True), p]
            except (psutil.Error, OSError):
                continue                                     # already ending
        for p in doomed:
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(doomed, timeout=10)
    except Exception:                                        # noqa: BLE001
        log.warning("clearing old chat engines failed", exc_info=True)


def _free_port() -> int:
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _engine_words(proc) -> tuple[list, threading.Event]:
    """12-23: what the chat engine prints while it starts (paths and memory figures; no request has reached it yet),
    kept so that an engine that gives up while loading leaves its reason in server.log. Once the model is in, nothing
    more is kept: the rest is only read so that the engine never waits on a full pipe."""
    said: list = []
    loaded = threading.Event()
    out = getattr(proc, "stdout", None)
    if out is None or not hasattr(out, "read1"):
        return said, loaded

    def read():
        try:
            while True:
                chunk = out.read1(4096)
                if not chunk:
                    return
                if not loaded.is_set():
                    said.append(chunk.decode("utf-8", "replace"))
                    del said[:-40]                           # only the end matters
        except Exception:                                    # noqa: BLE001
            pass
    threading.Thread(target=read, daemon=True, name="engine-words").start()
    return said, loaded


# ---- A chat model run "from memory" (12-25) ------------------------------------------------------------------------
# Requirement: the chat model and pictures run side by side, or swap with little to no delay.
# A model that fills the card takes 32 s to read from this disk, and Windows cannot put it to sleep. In
# Ubuntu (WSL2, the same card) with the file on a RAM disk it leaves the card in a third of a second and is back in 5.
# Ubuntu side: /opt/fixer (desktop/linux_engine.sh) and a RAM disk on /run/fixer that only Fixer's processes see. Both
# scripts end by themselves when their input closes or no line arrives for 20 s: killing wsl.exe alone does not end them.
UBUNTU_HOLD = r'''
exec 3<&0; top=/run/fixer; src="$1"; size="$2"; b=16777216; n=$(( (size+b-1)/b )); per=$(( (n+7)/8 ))
ls /opt/fixer/engine/*/bin/basalt >/dev/null 2>&1 || { echo "failed: the engine is not set up in Ubuntu (desktop/linux_engine.sh)"; exit 1; }
[ -r "$src" ] || { echo "failed: the model file can't be read from Ubuntu"; exit 1; }
pkill -KILL -f '^/opt/fixer/engine/'
mkdir -p "$top" && mount -t tmpfs -o size=$((size+1073741824)),mode=700,noswap fixer "$top" || { echo "failed: no RAM disk"; exit 1; }
pids=; for i in 0 1 2 3 4 5 6 7; do
  dd if="$src" of="$top/model.basalt" bs=$b skip=$((i*per)) seek=$((i*per)) count=$per conv=notrunc status=none & pids="$pids $!"
done
{ while IFS= read -r -t 20 _ <&3; do :; done; kill -KILL $pids $$; } 2>/dev/null & watch=$!
for p in $pids; do wait "$p" || { echo "failed: the copy to memory broke off"; kill $pids $watch 2>/dev/null; exit 1; }; done
[ "$(stat -c %s "$top/model.basalt")" = "$size" ] || { echo "failed: the copy to memory is not complete"; kill $watch; exit 1; }
echo "held $$"
wait $watch
'''
# (In UBUNTU_RUN the input can close before setsid has made the session, so the leader is also ended by its pid.)
UBUNTU_RUN = r'''
H=/run/fixer/run; E=$(ls -d /opt/fixer/engine/*/ | sort -V | tail -1); rm -rf "$H"; mkdir -p "$H" && cd "$E" || exit 1
exec 3<&0; IFS= read -r key <&3; umask 077; printf %s "$key" > "$H/key"; unset key
export HOME="$H" TMPDIR="$H" LD_LIBRARY_PATH="$(dirname "$(find .venv -name 'libcublas.so.13*' | head -1)"):/usr/lib/wsl/lib"
setsid "${E}bin/basalt" "$@" --api-key-file "$H/key" 3<&- & pid=$!
{ while IFS= read -r -t 20 w <&3; do [ "$w" = loaded ] && rm -f "$H/key"; done; pkill -KILL -s "$pid"; kill -KILL "$pid"; } 2>/dev/null &
wait "$pid"; code=$?; pkill -KILL -s "$pid"; rm -rf "$H"; exit "$code"
'''
UBUNTU_MODEL = "/run/fixer/model.basalt"


def _ubuntu_command(script: str, *args: str, inside: int | None = None) -> list[str]:
    """The command that runs one of the two scripts (the tests replace this). Without `inside`: in a mount namespace of
    its own, so the RAM disk goes when its processes do. `inside`: in the namespace of that process."""
    way = ["nsenter", "-t", str(inside), "-m"] if inside else ["unshare", "-m"]
    return ["wsl.exe", "-d", _tune_text("ubuntu", "Ubuntu"), "-u", "root", "--exec", *way, "bash", "-c", script, "fixer",
            *args]


def _in_ubuntu(path: Path) -> str:
    """C:\\a\\b -> /mnt/c/a/b"""
    said = str(path).replace("\\", "/")
    return f"/mnt/{said[0].lower()}{said[2:]}" if said[1:2] == ":" else said


def _ubuntu_args(args: list[str]) -> list[str]:
    """What _basalt_args built, for the engine in Ubuntu: no program, no key file (the key goes in by stdin) and the
    model on the RAM disk."""
    out, rest = [], iter(args[1:])
    for a in rest:
        if a == "--api-key-file":
            next(rest)
        elif a == "--model":
            next(rest)
            out += [a, UBUNTU_MODEL]
        else:
            out.append(a)
    return out


class _InUbuntu(subprocess.Popen):
    """One of the two scripts, fed an empty line every few seconds. Ending it closes its input first: that is what ends
    the processes in Ubuntu."""

    def __init__(self, command: list[str], first: str | None = None):
        super().__init__(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _JOB.add(self)
        self._writing = threading.Lock()
        self._over = threading.Event()
        if first is not None:
            self.say(first)
        threading.Thread(target=self._beat, daemon=True, name="ubuntu-beat").start()

    def say(self, line: str) -> None:
        with self._writing:
            try:
                self.stdin.write(line.encode() + b"\n")
                self.stdin.flush()
            except (OSError, ValueError):                # it has ended
                pass

    def _beat(self) -> None:
        while not self._over.wait(5):
            if self.poll() is not None:
                return
            self.say("")

    def end(self) -> None:
        self._over.set()
        with self._writing:
            try:
                self.stdin.close()
            except (OSError, ValueError):
                pass
        try:
            self.wait(5)
        except subprocess.TimeoutExpired:
            subprocess.Popen.kill(self)

    kill = terminate = end                               # whoever stops a process gets the same careful end


class _Memory:
    """The one model file held in RAM in Ubuntu."""

    def __init__(self):
        self.lock = threading.RLock()
        self.proc: _InUbuntu | None = None
        self.pid = 0                                     # the holder's pid in Ubuntu, once the file is all there
        self.key: tuple | None = None                    # (path, size, mtime_ns) of the file held or being copied
        self.why = ""
        self.since = 0.0

    @staticmethod
    def _key(pack: Path) -> tuple:
        st = pack.stat()
        return str(pack), st.st_size, st.st_mtime_ns

    def _copying(self, key: tuple) -> bool:
        return self.proc is not None and self.proc.poll() is None and self.key == key

    def holds(self, pack: Path | None) -> bool:
        try:
            return bool(pack and self.pid and self._copying(self._key(pack)))
        except OSError:
            return False

    def fill(self, pack: Path, gave_up) -> str | None:
        """None: the file is in memory. "stopped": whoever asked gave up (the copy goes on, and the next start finds it).
        Anything else: why it can't be, in words."""
        try:
            key = self._key(pack)
        except OSError:
            return "the model file can't be read"
        if not self._copying(key):
            old, had = (self.key[1] / 1024 ** 3 if self.key else 0.0), _ram()[0]
            emptied = self.empty("another model")
            need = key[1] / 1024 ** 3 + _tune("memory_spare_gb", 4)
            if 0 < had and had + old < need and not _card_taken():
                COMFY.free()                            # the old model's RAM can't be enough: kept pictures go first
            end = time.monotonic() + (60 if emptied else 0)     # Ubuntu hands the old file's RAM back over some seconds
            while 0 < _ram()[0] < need and time.monotonic() < end and not gave_up():
                time.sleep(0.25)
            if 0 < _ram()[0] < need and not _card_taken():
                COMFY.free()
                end = time.monotonic() + 15
                while 0 < _ram()[0] < need and time.monotonic() < end and not gave_up():
                    time.sleep(0.25)
            if gave_up():
                return "stopped"
            if 0 < _ram()[0] < need:
                return f"not enough memory ({_ram()[0]:.0f} GB free, {need:.0f} needed)"
            try:
                proc = _InUbuntu(_ubuntu_command(UBUNTU_HOLD, _in_ubuntu(pack), str(key[1])))
            except FileNotFoundError:
                return "Windows has no Linux layer"
            except OSError as e:
                return f"Ubuntu did not start ({e.__class__.__name__})"
            with self.lock:
                self.proc, self.pid, self.key, self.why, self.since = proc, 0, key, "", time.monotonic()
            threading.Thread(target=self._listen, args=(proc, pack.name, key[1]), daemon=True, name="memory").start()
        proc = self.proc
        while True:
            if gave_up() or proc is None or self.proc is not proc:
                return "stopped"
            if self.pid:
                return None
            why = self.why
            if not why and time.monotonic() > self.since + _tune("memory_fill_s", 180):
                why = "the copy took too long"
            if why:
                self.empty()
                return why
            time.sleep(0.1)

    def _listen(self, proc, name: str, size: int) -> None:
        try:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                with self.lock:
                    if self.proc is not proc:
                        continue
                    if line.startswith("held ") and line[5:].isdigit():
                        self.pid = int(line[5:])
                        log.info("chat model file in memory: %s, %.1f GB in %.0f s", name, size / 1e9,
                                 time.monotonic() - self.since)
                    elif line.startswith("failed: "):
                        self.why = line[8:]
            proc.wait(10)
        except Exception:                                # noqa: BLE001
            pass
        with self.lock:
            if self.proc is proc and not self.pid and not self.why:
                self.why = f"Ubuntu did not start (exit code {proc.returncode})"

    def empty(self, why: str | None = None) -> bool:
        """Gives the RAM back. True when there was something to give."""
        with self.lock:
            proc, self.proc, self.pid, self.key, self.why = self.proc, None, 0, None, ""
        if proc is None:
            return False
        if why:
            log.info("chat model file out of memory (%s)", why)
        proc.end()
        return True


MEMORY = _Memory()


class LlamaBrain:
    """The chat model on Basalt's server (12-23; llama.cpp's before, hence the name), listening on 127.0.0.1 only.
    Started on the first chat and kept running: it takes about a minute to load, holds the whole card while nothing
    else needs it, and lends most of it to picture work (`lend` / `take_back`)."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.port: int | None = None
        self.repo: str | None = None
        self.vision = False
        self.on_gpu = True
        self.lock = threading.RLock()        # held only while the process state changes, never across a download or a wait
        self.start_lock = threading.RLock()  # one start at a time (a second chat waits here, not on `lock`)
        self.gen = 0                         # bumped by stop / pause / stop_for_good: a start that finds it changed gives up
        self.moe = False                     # 11-17: running as the mixture-of-experts brain (experts in RAM)
        self.paused_for: str | None = None   # "video": the brain was stopped to give a video the memory
        self.resume_wanted = False
        self.starting = False
        self.wanted = None
        self.card_gb = 0.0                   # measured card share (display only)
        self.epoch = 0                       # 11-18: bumped by a hard stop (leave / quit): an in-flight resume gives up
        self.key: str | None = None          # 11-18: this start's API key (never logged, never in any report)
        self.keyed: bool | None = None       # 11-18: this start proved the key is required
        self.slots = 1                       # 11-19: requests it answers at once in the running start
        self.lent = 0                        # 12-23: MiB of the card kept free for other work right now (0 = none)
        self.rest = 0                        # MiB of the card it leaves free by itself: what it was started with
        self.tight = False                   # 12-23: this start is the second try, asking for less of the card
        self.short = False                   # 12-23: started while a picture had the card: it can't grow past that
        self.lend_lock = threading.Lock()    # one resize at a time
        self.stepped_aside: str | None = None    # a model that can't share the card left it for a picture, and comes back
        self.linux = False                   # 12-25: loaded and running in Ubuntu, "from memory"
        self.drafter = False                 # ...with its drafter
        self.linux_off = 0.0                 # no Ubuntu before this time (it failed)
        self.room_off = 0.0                  # no drafter before this time (there was no room for it)
        self.good: dict[str, dict] = {}      # 12-25: model -> the settings of its last good start (on_start_failed)
        self._asleep = False                 # 12-25: off the card with all it holds kept in RAM (_sleep, _wake)
        self.can_sleep: bool | None = None   # what this start's engine answered to that; None = not asked yet
        self.spec: dict | None = None        # 12-26: how the engine of this start is run and asked (fixer_engines.py)

    def key_state(self) -> bool | None:
        """11-18: for /local/state: True = the running server refuses keyless requests (proven at start), False =
        started without a key (llama_key 0), None = not running."""
        return self.keyed if self.running() else None

    def alive(self) -> bool:
        """Its engine is there, awake or asleep: it holds RAM, the model's file and the conversations."""
        return self.proc is not None and self.proc.poll() is None

    @property
    def asleep(self) -> bool:
        return self._asleep and self.alive()

    def running(self) -> bool:
        """It can answer now. Asleep it can't: `ensure` wakes it."""
        return self.alive() and not self._asleep

    def quick(self, repo: str | None) -> bool:
        """This model can be back on the card in seconds: it has slept in this start, or its file is in memory."""
        if self.can_sleep and self.repo == repo and self.alive():
            return True
        return _from_memory(repo) and time.monotonic() >= self.linux_off and MEMORY.holds(_pack(repo))

    def ensure(self, repo: str, choice, status, epoch: int | None = None) -> int:
        """Starts (or keeps) the server for `repo`; returns its port. One start at a time (start_lock); `lock` is held
        only while the process state changes, not across the download or the wait for the model to load, so stop,
        pause and resume never wait minutes behind a start. `epoch`: the resume path gives up if a leave / quit came in.
        11-22: `gen` is read BEFORE queueing on start_lock, so a caller that waited behind another start while the model
        was stopped (free memory, leave, a video) gives up instead of starting it again."""
        repo = _chat_model(repo) or repo                 # self.repo is then always a real model's id
        asked_at = self.gen
        if not (self.running() and self.repo == repo):
            _warm_ups_aside()
        with self.start_lock:
            with self.lock:
                if epoch is not None and self.epoch != epoch:
                    raise UserFacing("The chat model was stopped before it was ready. Try again.")
                self._cancelled(asked_at)                # a stop / pause / leave came in while this call was queued
                if self.paused_for:
                    raise UserFacing(PAUSED_TEXT)            # chat during a video that took the memory
                moe = _is_moe(repo)
                gpu = moe or not VIDEO_BUSY.is_set()         # the MoE never moves to RAM-only for a video: it keeps its share
                if self.running() and self.repo == repo and (self.on_gpu == gpu or not gpu):
                    return self.port
                if _dense(repo) and _card_busy(repo):
                    other = next((f for f in _chat_packs().values()      # one that can chat beside a picture
                                  if not _model_settings(pack=f)["start"].get("whole_card")), None)
                    way = f", or pick {_pack_name(other)} in Settings, Chat model, to chat meanwhile" if other else ""
                    raise UserFacing(f"{_pack_name(_pack(repo))} can't load while a picture or video is being made. Try "
                                     f"again when it's done{way}.")
                gen = self.gen
                switching = self.running() and self.repo != repo
                wake = self.asleep and self.repo == repo
            if wake and (port := self._wake(repo, gen, status)):
                return port
            if switching:
                self._let_answers_finish(status)
            return self._start(repo, choice, status, gpu, gen)

    def _let_answers_finish(self, status, limit: float = 120.0) -> None:
        """12-25: another model was asked for while this one is answering. Its engine used to be stopped at once, which
        cut the answer off with a broken connection (seen when two chats asked for different models). Now the answer
        in progress is finished first, for two minutes at most."""
        _filing_stop()
        end, told = time.monotonic() + limit, False
        while ANSWERING > 0 and time.monotonic() < end:
            if not told:
                status("Finishing another answer first…")
                told = True
            time.sleep(0.25)

    def _cancelled(self, gen: int) -> None:
        """Under `lock`: a stop, pause or leave came in while this start was under way; give up (it has already
        stopped whatever was running)."""
        if self.gen != gen:
            raise UserFacing(PAUSED_TEXT if self.paused_for else "The chat model was stopped before it was ready. Try again.")

    def _stop_if(self, proc) -> None:
        with self.lock:
            if self.proc is proc:
                self._stop()

    def _start(self, repo: str, choice, status, gpu: bool = True, gen: int | None = None) -> int:
        """12-25: a start that fails for good is not the end. Changed settings are put back first (on_start_failed), then the engine
        before this one is used, once: when that fails too it was not the engine, and the first one counts again. "room" (the
        card or the RAM is taken) is never an engine's fault."""
        gen, asked, was = self.gen if gen is None else gen, False, None
        while True:
            used = {"model": repo, "start": dict(_model_settings(repo)["start"])}
            try:
                port = self._start_tries(repo, choice, status, gpu, gen)
                self.good[repo] = used
                return port
            except UserFacing as e:
                if not hasattr(e, "engine"):                 # stopped, or no room was asked for: not a start that failed
                    raise
                if not asked and self.good.get(repo) != used and getattr(e, "ended_early", "") != "room":
                    asked = True
                    if on_start_failed(used):
                        status("Those settings did not start. Starting with the ones before…")
                        ENGINE_NEWS.append("The changed settings did not start, so the ones before are back.")
                        continue
                if was is None and getattr(e, "ended_early", "") != "room" and (other := _engine_failed(e.engine, _pack(repo))):
                    was = e.engine
                    status(f"The chat engine did not start. Starting {other.parents[1].name}…")
                    continue
                ENGINE_OFF.pop(was, None)
                ENGINE_NEWS.clear()
                raise

    def _start_tries(self, repo: str, choice, status, gpu: bool, gen: int) -> int:
        """12-23: an engine that ends by itself while it loads is started once more before chat says it couldn't. Seen
        with a new model after a restart: three starts in a row ended within seconds, and the very same start
        worked minutes later; nothing had kept the engine's words. Now they are logged (_engine_words)."""
        self.tight = False
        self.wanted = repo                                   # self.repo is only set once it has loaded

        def once() -> tuple[int | None, UserFacing | None]:
            try:
                return self._start_once(repo, choice, status, gpu, gen), None
            except UserFacing as e:
                # 12-25: an engine built here that doesn't start gives way to the official one ("room" is not its fault)
                if getattr(e, "ended_early", "") != "room" and _local_build_failed(getattr(e, "engine", None), _pack(repo)):
                    status(f"The chat engine built here did not start. Starting {_engine(_pack(repo)).parents[1].name}…")
                    return once()
                if not getattr(e, "ended_early", False):
                    raise
                return None, e
        try:
            port, gone = once()
            # 12-25, from memory: no room for the drafter -> Ubuntu again without it; anything else -> the Windows engine
            if gone and getattr(gone, "in_ubuntu", False):
                if gone.ended_early == "room" and gone.drafted:
                    self.tight = True
                    port, gone = once()
                if gone and getattr(gone, "in_ubuntu", False):
                    self._leave_ubuntu("the engine did not load there")
                    self.tight = False
                    port, gone = once()
            if gone:
                time.sleep(3)
                self.tight = True                            # a model with a drafter asks for less of the card this time
                return self._start_once(repo, choice, status, gpu, gen)
            return port
        finally:
            self.wanted = None

    def _leave_ubuntu(self, why: str) -> None:
        log.warning("the chat model can't run from memory: %s. The Windows engine is used for the next 10 minutes", why)
        self.linux_off = time.monotonic() + 600
        MEMORY.empty("stopped")

    def _start_once(self, repo: str, choice, status, gpu: bool, gen: int) -> int:
        self.starting = True
        try:
            found = _basalt_files(repo)
            if found is None:
                raise UserFacing(NO_ENGINE)
            exe, pack = found
            began = time.monotonic()
            memory = _from_memory(pack=pack)
            linux = memory and began >= self.linux_off
            with self.lock:
                self._cancelled(gen)
                self._stop()
                status(_loading_line(pack, linux))
            if linux:                                        # outside the lock: a copy takes half a minute
                why = MEMORY.fill(pack, lambda: self.gen != gen)
                if why == "stopped":
                    self._cancelled(gen)
                    raise UserFacing("The chat model was stopped before it was ready. Try again.")
                if why:
                    self._leave_ubuntu(why)
                    linux = False
                    status(_loading_line(pack))
            elif not memory and MEMORY.empty("another model"):   # a big model needs that RAM back first
                need, end = _pack_size(pack) / 1024 ** 3 - 12, time.monotonic() + 60
                while 0 < _ram()[0] < need and time.monotonic() < end and self.gen == gen:
                    time.sleep(0.25)
            with self.lock:
                self._cancelled(gen)
                if memory and _card_taken():                 # a picture took the card while this was getting ready
                    self.stepped_aside = repo
                    raise UserFacing(f"{_pack_name(pack)} can't load while a picture or video is being made. Try "
                                     f"again when it's done.")
                if linux and not MEMORY.holds(pack):
                    raise UserFacing("The chat model was stopped before it was ready. Try again.")
                port = _free_port()
                key = secrets.token_urlsafe(32)
                # It sizes its share of the card from what is free now and can't grow past it later: picture models
                # step aside first, unless a picture is being made this moment.
                drawing = "QUEUE" in globals() and _card_taken()     # a job still waiting is not on the card yet
                if not drawing and "COMFY" in globals():
                    COMFY.unload_card()
                    if not linux:                    # 12-25: kept picture models give this model the RAM it needs
                        need = _pack_gb(pack) + _ram_guard_mib() / 1024 + 1     # all of it, over the guard
                        held = COMFY.ram_gb
                        if 0 < _ram()[0] < need and not COMFY.leave_ram(need):
                            COMFY.free()
                            end = time.monotonic() + (10 if held else 0)      # it goes a moment after the answer
                            while 0 < _ram()[0] < need and time.monotonic() < end and self.gen == gen:
                                time.sleep(0.25)
                    if linux:
                        self._room_for_drafter(pack)
                    elif _dense(repo):                       # it needs the room at once, and ComfyUI (or the model
                        need = min(_pack_size(pack) / 1024 ** 3, 0.85 * _gpu_info()[2])   # before this one) lets go late
                        for _ in range(16):
                            if _gpu_info()[1] >= need:
                                break
                            time.sleep(0.5)
                _wipe_basalt_private()
                key_file = BASALT_KEY                        # not beside the chat's photos: this path is on the command line
                if not linux:                                # in Ubuntu the key goes in by stdin and nothing is here
                    BASALT_PRIVATE.mkdir(parents=True, exist_ok=True)
                    key_file.parent.mkdir(parents=True, exist_ok=True)
                    key_file.write_text(key, encoding="ascii")
                start = _model_settings(pack=pack)["start"]
                hold = bool(start.get("elastic")) and _tune("basalt_hold", 0) >= 1   # the pictures' share already given
                reserve = int(_tune("basalt_lend_mib", 8192)) if drawing or hold else None
                args = _basalt_args(exe, pack, port, key_file, reserve, self.tight)
                # Measured 12-25: with it a sleep takes 0.8 s instead of 3 s, and about 14 GB of RAM stay taken all the
                # time, awake too, which a video needs. So off unless asked for.
                if (not linux and _tune("engine_sleep_keep_ram", 0) >= 1
                        and "--keep-sleep-ram" in (_local_build(exe) or {}).get("flags", [])):
                    args.append("--keep-sleep-ram")
                try:
                    before = _gpu_info()[1] if gpu else 0.0
                except Exception:                            # noqa: BLE001
                    before = 0.0
                self.key, self.spec = key, fe.of(exe, pack)
                drafted = linux and not self.tight and int(_model_settings(pack=pack)["start"].get("spec") or 0) > 0
                if linux:
                    try:
                        proc = self.proc = _InUbuntu(_ubuntu_command(UBUNTU_RUN, *_ubuntu_args(args), inside=MEMORY.pid),
                                                     first=key)
                    except OSError:
                        gone = UserFacing("The chat model couldn't start on your computer.")
                        gone.ended_early, gone.in_ubuntu, gone.drafted = "other", True, drafted
                        raise gone from None
                else:
                    try:
                        proc = self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                            stderr=subprocess.STDOUT, env=_basalt_env(self.spec), cwd=str(exe.parents[1]),
                                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    except OSError as e:                     # Windows can't run that file at all
                        log.warning("the chat engine %s can't be run (%s)", exe.parents[1].name, type(e).__name__)
                        _wipe_basalt_private()
                        gone = UserFacing("The chat model couldn't start on your computer.")
                        gone.ended_early, gone.engine = "other", exe
                        raise gone from None
                    _JOB.add(proc)
                said, loaded = _engine_words(proc)           # what it prints while it loads, for the log if it gives up
            # the wait for the model to load: no lock held. In Ubuntu it is seconds, so a long wait means it can't be reached
            deadline = time.time() + (_tune("memory_start_s", 60) if linux else 300)
            while time.time() < deadline:
                if proc.poll() is not None:
                    with self.lock:
                        self._cancelled(gen)
                        if self.proc is proc:
                            self._stop()
                    time.sleep(0.3)                          # let the reader take its last lines
                    log.warning("the chat engine ended while loading (exit code %s). Its last words: %s", proc.returncode,
                                " | ".join(x for x in "".join(said)[-1800:].replace("\r", "\n").splitlines() if x.strip())[-1500:])
                    gone = UserFacing("The chat model couldn't start on your computer.")
                    gone.ended_early = "room" if "MiB available" in "".join(said) else "other"   # _start tries once more
                    gone.in_ubuntu, gone.drafted, gone.engine = linux, drafted, None if linux else exe
                    if linux and gone.ended_early == "room":
                        self.room_off = time.monotonic() + 600   # one refused try, not one after every picture
                    raise gone
                if _basalt_loaded(port):
                    loaded.set()                             # from here on nothing it prints is kept
                    break
                time.sleep(0.25)
            else:
                self._stop_if(proc)
                gone = UserFacing("The model took too long to start.")
                gone.engine = None if linux else exe
                if linux:
                    self._cancelled(gen)
                    log.warning("the chat engine in Ubuntu did not load in time. Its last words: %s",
                                " | ".join(x for x in "".join(said)[-1800:].replace("\r", "\n").splitlines() if x.strip())[-1500:])
                    gone.ended_early, gone.in_ubuntu, gone.drafted = "other", True, drafted
                raise gone
            if linux:
                proc.say("loaded")                           # the engine has read the key: its file on the RAM disk goes
            else:
                key_file.unlink(missing_ok=True)             # read once at the start
            if key:
                # 11-18: prove the key is required before anything is sent: a keyless request to a protected endpoint
                # must be refused and a keyed one answered. If not, stop it and refuse to use it (fail closed).
                proof = _llama_key_proof(port, key)
                if proof is not True:
                    log.warning("chat model key check failed (%s); chat model stopped", proof)
                    self._stop_if(proc)
                    gone = UserFacing("The chat model couldn't start on your computer.")
                    gone.engine = None if linux else exe
                    if linux:
                        gone.ended_early, gone.in_ubuntu, gone.drafted = "other", True, drafted
                    raise gone
            with self.lock:
                self._cancelled(gen)                         # a stop during the load has already ended the process
                self.keyed = True
                self.slots = _brain_slots() if start.get("elastic") else 1     # as _basalt_args started it
                sees = bool(_model_settings(repo)["start"].get("vision", True))     # a model started without it can't
                self.port, self.repo, self.vision, self.on_gpu = port, repo, sees, True
                self.moe = True
                self.lent, self.short = 0, drawing
                self.rest = int((reserve if start.get("elastic") else None) or start.get("spare_mib") or 0)
                self.linux, self.drafter = linux, drafted
                if "sleep" not in self.spec["can"]:
                    self.can_sleep = False                   # never asked: it is ended for a picture, and loaded again after it
                self.stepped_aside = None                    # a model since switched away from must not come back over this
                try:
                    self.card_gb = max(0.0, before - _gpu_info()[1]) if gpu else 0.0
                except Exception:                            # noqa: BLE001
                    self.card_gb = 0.0
            if linux:
                log.info("the chat model runs from memory: loaded in %.1f s, drafter %s", time.monotonic() - began,
                         "on" if drafted else "off")
            return port
        finally:
            self.starting = False

    def _room_for_drafter(self, pack: Path) -> None:
        """Before a start in Ubuntu: wait for the card to settle, then leave the drafter out at once when what Windows and
        other programs hold leaves no room for it (a refused start costs some seconds)."""
        want, last, free = _tune("full_card_free_mib", 14880), None, 0.0
        for i in range(16):
            free = _gpu_info()[1] * 1024
            # settled: two readings agree. Short of room, give the picture engine 2 s to begin letting go first
            if last is not None and abs(free - last) <= 30 and (free >= want or free <= 0 or i >= 4):
                break
            last = free
            time.sleep(0.5)
        if self.tight or int(_model_settings(pack=pack)["start"].get("spec") or 0) <= 0:
            return
        if 0 < free < want or time.monotonic() < self.room_off:
            self.tight = True
            log.info("no room for the drafter: %d MiB of the card free, %d wanted; started without it", free, want)

    def stop(self):
        """The chat model leaves. A model file held in memory stays there (MEMORY.empty gives that back)."""
        with self.lock:
            self.gen += 1                    # a start under way gives up
            self._stop()

    def _stop(self):
        _filing_stop()
        if self.proc is not None:
            if isinstance(self.proc, _InUbuntu):
                self.proc.end()              # closes its input: killing wsl.exe would leave the engine running
            elif self.proc.poll() is None:
                # basalt.exe runs its server and the engine as children: end the whole tree, not just the launcher
                try:
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True, timeout=20,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self.proc.wait(10)
                except Exception:                            # noqa: BLE001
                    self.proc.kill()
        # 12-23: a failed/hung load can orphan the worker basalt.exe (it escapes _JOB) holding the card; always sweep
        # so the next start has the VRAM. We run one engine at a time, so no basalt.exe should outlive a stop.
        _reap_stray_basalt()
        _wipe_basalt_private()
        self.proc = None
        self.linux = self.drafter = False
        self._asleep, self.can_sleep = False, None
        self.lent, self.short, self.rest = 0, False, 0
        self.port = self.repo = None
        self.key = self.keyed = None
        self.vision = False
        self.moe = False
        self.card_gb = 0.0                   # (paused_for is NOT cleared here)

    def _resize(self, reserve_mib: int | None) -> bool:
        """Asks the engine to keep this much of the card free (None = only its own spare) and waits until it has: a
        reply being written finishes first. False = it did not happen; whoever asked goes on with what is free."""
        try:
            conn, r = _llama_request(self.port, "POST", "/v1/vram", json.dumps({"reserve_mib": reserve_mib}).encode(),
                                     {"Content-Type": "application/json"}, timeout=60)
            code = r.status
            r.read()
            conn.close()
            end = time.monotonic() + 45
            while code == 202 and time.monotonic() < end:
                time.sleep(0.2)
                conn, r = _llama_request(self.port, "GET", "/v1/status", timeout=10)
                v = json.loads(r.read()).get("vram") or {}
                conn.close()
                if v.get("pending") is None:
                    return not v.get("error")
            return code == 200
        except Exception as e:                               # noqa: BLE001
            log.warning("chat model resize failed: %s", e.__class__.__name__)
            return False

    def after_load(self) -> None:
        """A picture waits for a chat model that is loading: one disk, and it takes its share of the card once it is
        in. Not for one that leaves the card for pictures."""
        if not self.wanted or _leaves_card(self.wanted):
            return
        job = QUEUE.running() if "QUEUE" in globals() else None
        stop = getattr(job, "cancel", None)
        end = time.monotonic() + 120
        while self.wanted and time.monotonic() < end and not (stop and stop.is_set()):
            time.sleep(0.25)

    def lend(self, mib: int | None = None, ram: bool = True) -> None:
        """Before picture work: hands most of the card over (about 0.2 s). The chat goes on, slower. `ram`: a video also needs
        the RAM a model file is held in; a voice doesn't."""
        _filing_stop()
        video = mib is not None                              # only a video names its own share
        mib = int(mib or _tune("basalt_lend_mib", 8192))
        if not video:
            self.after_load()
        with self.lend_lock:
            if not video and _shares_card():
                return                                       # 12-23: chat and pictures both stay live
            if _dense():
                need = _tune("video_ram_gb", 42) if video and ram else 0.0
                # 12-25: a model run from memory that is still loading leaves too, and comes back. Others as before.
                loading = self.wanted if self.wanted and _from_memory(self.wanted) else None
                if self.running() or (self.starting and loading):
                    end = time.monotonic() + 90              # an answer being written is finished first
                    while (CHATS_ACTIVE or ANSWERING) and time.monotonic() < end:
                        time.sleep(0.5)
                    self.stepped_aside = self.repo or loading
                    self._leave_card(need)
                elif self.asleep:                            # since the job before this one
                    if job := QUEUE.running():
                        job.on_card = True                   # a chat that comes now waits (_wake)
                    if 0 < _ram()[0] < need:
                        log.info("the sleeping chat model is unloaded: a video needs its memory")
                        self.stepped_aside = self.repo
                        self.stop()
                if video and ram:
                    MEMORY.empty("video")                    # a video needs that RAM
                return
            if video and ram:
                MEMORY.empty("video")
            want = max(mib, self.rest)
            if self.running() and self.port and not self.short and (self.lent or self.rest) != want:
                began = time.monotonic()
                if self._resize(want):
                    self.lent = want if want != self.rest else 0
                    log.info("the chat model left %d MiB of the card free in %.1f s", want, time.monotonic() - began)

    def _ask(self, path: str, timeout: float) -> int:
        """The engine's answer to /sleep or /wake: the status alone, 0 = none. For everything it holds ({}): asleep like
        that it wakes for /wake only, so no stray request can put it back on the card under a picture."""
        import http.client
        if not (port := self.port):
            return 0
        try:
            conn, r = _llama_request(port, "POST", path, b"{}", {"Content-Type": "application/json"}, timeout=timeout)
            try:
                r.read()
                return r.status
            finally:
                conn.close()
        except (OSError, http.client.HTTPException):
            return 0

    @staticmethod
    def _card_used() -> float:
        _, free, total = _gpu_info()
        return total - free

    def _sleep(self, need_gb: float = 0.0) -> bool:
        """12-25: the model goes to RAM and leaves the card, in about 3 s, and is back in about 1 s (_wake) with every
        conversation it held, against 30 s for a load. Whether the engine can is its own answer (501: no), never a guess
        from a name. `need_gb`: RAM the coming job needs free. False = not asleep: the caller ends the engine, as before."""
        with self.lock:
            proc, gen = self.proc, self.gen
            if (_tune("engine_sleep", 1) < 1 or self.can_sleep is False or not self.running() or self.starting or not self.port
                    or isinstance(proc, _InUbuntu)):
                return False
        free, used, began = _ram()[0], self._card_used(), time.monotonic()
        if need_gb and 0 < free < need_gb + self.card_gb:
            log.info("the chat model is unloaded, not put to sleep: %.1f GB of memory free, a video needs %.0f beside it",
                     free, need_gb)
            return False
        while (code := self._ask("/sleep", 60)) == 409 and self.proc is proc and time.monotonic() - began < 10:
            time.sleep(0.25)                                 # a request is still ending
        if code in (404, 501):
            self.can_sleep = False                           # the official engine: not asked again in this start
            return False
        if code != 200:
            log.info("the chat model did not go to sleep (%s, %.1f GB of memory free); it is unloaded", code or "no answer", free)
            return False
        with self.lock:
            if self.proc is not proc or self.gen != gen:     # stopped meanwhile
                return False
            self._asleep = self.can_sleep = True
        log.info("the chat model went to sleep in %.1f s; card in use %.1f -> %.1f GB", time.monotonic() - began, used,
                 self._card_used())
        return True

    def _wake(self, repo: str, gen: int, status) -> int | None:
        """Under start_lock. The port once it is back on the card; None = it has to be loaded again."""
        proc, used, began, told = self.proc, self._card_used(), time.monotonic(), False
        while True:
            with self.lend_lock:                             # a job taking the card comes before this or after it
                if _card_taken():
                    self.stepped_aside = repo
                    raise UserFacing(f"{_pack_name(_pack(repo))} can't load while a picture or video is being made. Try "
                                     f"again when it's done.")
                COMFY.unload_card()                          # picture models go to RAM first
                code = self._ask("/wake", 90)                # (the engine itself waits 15 s for the card)
                with self.lock:
                    self._cancelled(gen)
                    if code == 200 and self.proc is proc and self.alive():
                        self._asleep, self.stepped_aside = False, None
                        port = self.port
                        break
            if code not in (409, 503) or time.monotonic() - began >= _tune("basalt_back_s", 120):
                log.warning("the chat model did not wake (%s) in %.0f s; it is loaded again", code or "no answer",
                            time.monotonic() - began)
                return None
            if not told:
                status("Waiting for the computer to be free…")
                told = True
            time.sleep(0.5)
        log.info("the chat model woke in %.1f s; card in use %.1f -> %.1f GB", time.monotonic() - began, used, self._card_used())
        return port

    def _leave_card(self, need_gb: float = 0.0) -> None:
        """Asleep when the engine can (_sleep), else stop(), and for the engine in Ubuntu the wait until the card really is
        free: it lets go a moment after it ends. 12-25: one still loading there counts too (self.linux is only set once
        it is in)."""
        began = time.monotonic()
        if job := (QUEUE.running() if "QUEUE" in globals() else None):
            job.on_card = True                               # from here a new start of this model waits (_card_taken)
        if self._sleep(need_gb):
            return
        with self.lock:
            linux = isinstance(self.proc, _InUbuntu)
            before = _gpu_info()[1] if linux else 0.0
            self.stop()
        if not linux:
            return
        # Free: nearly the whole card. Where other programs hold more than that leaves: a reading that stays put, for
        # longer when nothing has come back yet (an engine early in its load may hold next to nothing).
        floor, last, since = 0.85 * _gpu_info()[2], None, began
        while time.monotonic() < began + 5:
            free = _gpu_info()[1]
            if free >= floor or free <= 0:
                break
            if last is None or abs(free - last) > 0.03:
                last, since = free, time.monotonic()
            elif time.monotonic() - since >= (1.0 if free > before + 0.03 else 2.0):
                break
            time.sleep(0.1)
        log.info("the chat model left the card in %.1f s", time.monotonic() - began)

    def take_back(self, still_idle) -> None:
        """After picture work: picture models move to RAM and the chat model gets the whole card again (0.5 s)."""
        again = None
        with self.lend_lock:
            if self.stepped_aside and still_idle():
                again, self.stepped_aside = self.stepped_aside, None
                free_now = COMFY.unload_card()
                if free_now is not True and not self.quick(again):
                    time.sleep(1.0)                          # (from memory the start itself waits for the card)
        if again:
            epoch, began = self.epoch, time.monotonic()
            try:
                choice = gguf_choice(again)
            except UserFacing:                               # no model or no engine any more: nothing to bring back
                return
            try:
                self.ensure(again, choice, lambda s: None)
            except UserFacing:
                if still_idle():
                    raise
                with self.lock:                              # new picture work began: it comes back after that instead
                    if self.epoch == epoch and not self.stepped_aside and not self.running() and not self.starting:
                        self.stepped_aside = again
                return
            if self.linux:
                log.info("the chat model is back on the card in %.1f s", time.monotonic() - began)
            return
        with self.lend_lock:
            if not still_idle() or not self.running() or not self.port:
                return
            if self.lent:
                if COMFY.unload_card() is not True:
                    time.sleep(1.0)                          # ComfyUI frees the card on its own loop, after it answers
                began = time.monotonic()
                if self._resize(None):
                    self.lent = 0
                    log.info("the chat model has its share of the card back in %.1f s", time.monotonic() - began)
            elif self.short and CHATS_ACTIVE == 0:
                again = self.repo                            # started in a corner of the card: start over with all of it
        if again:
            self.stop()
            try:
                choice = gguf_choice(again)
            except UserFacing:
                return
            self.ensure(again, choice, lambda s: None)

    def pause(self, why: str, status) -> None:
        """11-17: a job that needs the RAM the experts hold (a video): stop the brain and refuse chats until resume()."""
        self._let_answers_finish(status, 90)             # a reply being written is not cut off
        with self.lock:
            # back-to-back videos: the first pause already stopped it; keep "bring it back afterwards"
            self.resume_wanted = self.resume_wanted or self.running() or self.starting   # a start under way counts
            self.gen += 1                    # ...and gives up: the video needs the memory now
            self._stop()
            self.paused_for = why
        status("Pausing the chat for this video: your computer needs the memory. It comes back when the video is done.")

    def resume(self) -> None:
        """Lifts the pause; restarts the brain only if it was running before (an idle brain stays off)."""
        with self.lock:
            if not self.paused_for:
                return
            self.paused_for = None
            again, self.resume_wanted = self.resume_wanted, False
            epoch = self.epoch
        if again:
            try:
                choice = gguf_choice(LAST_BRAIN)
            except UserFacing:
                return
            if choice is not None:
                def back():
                    # 11-18: not after a leave-free / quit stopped everything (ensure checks the epoch again under its
                    # own lock). No lock is held across the start: the download must not block a stop.
                    with self.lock:
                        if self.epoch != epoch:
                            return
                    self.ensure(LAST_BRAIN, choice, lambda s: None, epoch)
                _quietly(back)

    def stop_for_good(self) -> None:
        """11-18: the phone left (or the server quits): stop, forget any pause, and never come back by itself."""
        with self.lock:
            self.epoch += 1
            self.gen += 1                    # a start under way gives up
            self.resume_wanted = False
            self.stepped_aside = None
            self.paused_for = None
            self._stop()

    def state(self) -> str:
        """Asleep is "ready" while the card is free (a second to wake), and "off" while a job has it, like a model that left."""
        return ("paused" if self.paused_for else "loading" if self.starting
                else "ready" if self.running() or (self.asleep and not _card_taken()) else "off")


def _llama_env(key: str | None) -> dict | None:
    """11-18: the environment for llama-server, the engine before Basalt (Basalt reads its key from a file: _basalt_args). With a key: a copy of ours plus LLAMA_API_KEY (this build reads
    the key from it, so it is never on the command line where any program on this PC could read it), and no
    LLAMA_ARG_API_KEY_FILE that could replace it. Without one (llama_key 0): None, i.e. inherited, as before."""
    if not key:
        return None
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("LLAMA_API_KEY", "LLAMA_ARG_API_KEY_FILE")}
    env["LLAMA_API_KEY"] = key
    return env


_BRAIN_KEY = object()                                  # "the running brain's key" (the default for _llama_request)


def _llama_request(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None,
                   timeout: float = 600, key=_BRAIN_KEY, hold: list | None = None):
    """11-18: the ONE way Fixer talks to the chat engine: every request carries "Authorization: Bearer <key>" (the
    running brain's key unless one is given; key=None sends none, only for the start-up proof). Returns
    (connection, response); the caller reads the response and closes the connection. `hold`: the connected socket is
    appended to it once the request is sent (the connection drops its own reference when the answer says "close"), so
    another thread can end a request that is still waiting for its answer."""
    import http.client
    k = LLAMA.key if key is _BRAIN_KEY else key
    h = dict(headers or {})
    if k:
        h["Authorization"] = f"Bearer {k}"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=h)
        if hold is not None and conn.sock is not None:
            hold.append(conn.sock)
        return conn, conn.getresponse()
    except BaseException:
        conn.close()
        raise


def _llama_status(port: int, method: str, path: str, timeout: float = 5, key=_BRAIN_KEY) -> int:
    """The HTTP status of one small request through _llama_request; 0 when there was no answer."""
    import http.client
    try:
        conn, r = _llama_request(port, method, path, timeout=timeout, key=key)
    except (OSError, http.client.HTTPException):
        return 0
    try:
        r.read()
        return r.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


LLAMA_PROOF_PATH = "/props"            # protected by the key in the chat engine (only /health and /models stay open)


def _llama_key_proof(port: int, key: str):
    """11-18: True when a keyless request is refused (401/403) and the keyed one answered (200); otherwise a short
    reason for the log line (never the key)."""
    keyless = _llama_status(port, "GET", LLAMA_PROOF_PATH, key=None)
    keyed = _llama_status(port, "GET", LLAMA_PROOF_PATH, key=key)
    if keyless in (401, 403) and keyed == 200:
        return True
    return f"keyless answered {keyless}, keyed {keyed}"


CHAT_SLOT, PROMPT_SLOT = 0, 1            # 11-19: the chat engine's two slots (see _brain_slots, _basalt_args)
WORK_SLOT = 2                            # 12-25: work that goes on by itself: a cached conversation of its own, no slot more


def _brain_slots() -> int:
    """11-19: how many slots the chat engine starts with (local.json "brain_slots", 1..2, default 2)."""
    return 2 if _tune("brain_slots", 2) >= 2 else 1


def _brain_opts(repo: str) -> dict:
    """12-19: local.json "brain_opts" {repo: {...}}: per-brain extras for trying a model without a code change.
    "draft": a file in the repo for MTP / speculative drafting (-md), "lora": an add-on file in the repo,
    "lora_scale" (default 1.0), "n_cpu_moe": expert layers kept in RAM (overrides brain_ncmoe), "mtp": 0/1
    (overrides brain_mtp), "draft_n_max": tokens to draft (default 3)."""
    o = (LOCAL.get("brain_opts") or {}).get(repo)
    return o if isinstance(o, dict) else {}


def _brain_opt(repo: str, key: str, knob: str | None = None, unset=None):
    """One brain setting: local.json "brain_opts" for this brain, then the global knob when it was set on purpose
    (not at `unset`), then this brain's built-in default (BRAIN_OPTS_DEFAULT)."""
    o = _brain_opts(repo)
    if key in o:
        return o[key]
    if knob is not None:
        v = _tune(knob, unset)
        if v != unset:
            return v
    return BRAIN_OPTS_DEFAULT.get(repo, {}).get(key, unset)


def _llama_args(repo: str, path: Path, weights: str, proj: str | None, gpu: bool, port: int,
                keyed: bool = False) -> list[str]:
    """The command line of llama-server, the engine before Basalt: nothing starts it any more; kept for the checks that
    read it (today's is _basalt_args). (Split out so it can be checked without starting anything.) Never the key:
    that goes in the child's environment (_llama_env)."""
    # 11-19: two slots, each with the full context: slot 0 is chat, slot 1 the prompt writer (enhance_prompt). With
    # one shared slot a picture's prompt made the chat wait and wiped its cached conversation (the next reply re-read
    # it all). The second slot's KV cache costs well under 1 GB. local.json "brain_slots": 1 restores the old way.
    slots = _brain_slots()
    args = [str(LLAMA_SERVER), "-m", str(path / weights), "--host", "127.0.0.1", "--port", str(port),
            "-fa", "on", "-c", str(BRAIN_CTX * slots), "-ctk", "q8_0", "-ctv", "q8_0", "-np", str(slots),
            "--no-webui", "--log-disable", "--jinja"]
    if keyed:
        args += ["--cors-origins", "localhost"]   # 11-18: this build's "same-origin only" (default is every site)
    moe = _is_moe(repo) and gpu
    if moe:
        # 11-17: experts in RAM, the rest on the card. --fit stays on (it fills only what is unset: if ComfyUI holds
        # more of the card than expected, fewer layers go up instead of the start failing).
        n = int(_brain_opt(repo, "n_cpu_moe", "brain_ncmoe", -1))
        args += ["--fit", "on", *(["--cpu-moe"] if n < 0 else ["--n-cpu-moe", str(n)]),
                 "-t", str(int(_tune("brain_threads", 7))), "-b", "2048", "-ub", str(int(_tune("brain_ubatch", 1024)))]
        if float(_brain_opt(repo, "mtp", "brain_mtp", 0)) >= 1:
            args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(int(_brain_opt(repo, "draft_n_max", None, 3)))]
            draft = str(_brain_opt(repo, "draft", None, "") or "")
            if draft and (path / draft).is_file():      # a separate MTP head (Qwen4 Heretic ships it beside the weights)
                args += ["-md", str(path / draft)]
        lora = str(_brain_opt(repo, "lora", None, "") or "")
        if lora and (path / lora).is_file():
            # The name only: llama.cpp splits FNAME:SCALE at the first colon, so "C:\..." refused to start (12-19).
            # The brain is started with its model folder as the working directory (LlamaBrain.start).
            args += ["--lora-scaled", f"{lora}:{float(_brain_opt(repo, 'lora_scale', None, 1.0))}"]
        if _tune("brain_moe_cache_mib", 0) > 0:
            args += ["--moe-cache-mib", str(int(_tune("brain_moe_cache_mib", 0)))]
    else:
        args += ["--fit", "on"] if gpu else ["-ngl", "0"]       # unchanged dense behaviour
    if proj:
        args += ["--mmproj", str(path / proj)]
        if not moe and (not gpu or (path / weights).stat().st_size > 10 * 1024 ** 3):
            args += ["--no-mmproj-offload"]        # dense-27B rule only: a big model needs the whole card (19.5 -> 41 tok/s)
        if moe and _tune("brain_projector_on_card", 1) < 1:
            args += ["--no-mmproj-offload"]
    if not gpu:
        args += ["--device", "none", "--no-op-offload"]   # not one byte on the card
    return args


LLAMA = LlamaBrain()
VIDEO_BUSY = threading.Event()      # set while a video renders: the chat model must not take graphics memory


def _data_uri(b64: str) -> str:
    head = b64[:8]
    if head.startswith("/9j/"):
        return "data:image/jpeg;base64," + b64
    if head.startswith("iVBOR"):
        return "data:image/png;base64," + b64
    img = _image_in(b64)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


class _EngineGaveUp(UserFacing):
    """The engine reported a failure of its own while answering. `why`: what it said, for the code only."""
    why = ""


def _gave_up(said: str) -> _EngineGaveUp:
    log.warning("the chat engine gave up mid-answer (%d characters)", len(said))
    e = _EngineGaveUp("The model hit a problem while answering. Try again.")
    e.why = said
    return e


def _pack_gb(pack: Path) -> float:
    """RAM a chat model can take while it loads: its whole file. No file to measure: the figure measured for one."""
    return _pack_size(pack) / 1024 ** 3 if pack.is_file() else BASALT_RAM_GB


def _ram_guard_mib() -> int:
    """The free RAM below which the chat engine refuses requests: what _basalt_args started it with."""
    try:
        start = _model_settings(LLAMA.repo or LAST_BRAIN)["start"]
    except Exception:                                    # noqa: BLE001
        return 2048
    if start.get("elastic") or start.get("spare_mib") is None:
        return int(start.get("ram_reserve_mib", 4096))
    return 2048                                          # left to the engine: its own default


def _room_for_chat(told: bool = False, extra_gb: float = 0.0) -> bool:
    """12-24: the engine refuses every request while less RAM is free than it was told to keep, in half a second and
    for as long as that lasts. The picture engine's models are the one big thing Fixer can give back (the photo
    editor's are 23 GB): first only as much of them as is short, then all of them. `told`: the engine has just refused,
    so there is nothing to measure first and they all go. `extra_gb`: RAM the job about to run needs on top.
    True = they went."""
    need = (_ram_guard_mib() + 256) / 1024 + extra_gb
    free = _ram()[0]
    if not told and (free <= 0 or free >= need):
        return False
    if not COMFY.running():
        return False
    try:
        if (COMFY._get("/queue") or {}).get("queue_running"):
            return False                                 # a picture is being made right now: its models stay
    except Exception:                                    # noqa: BLE001
        return False
    log.info("making room for the chat model: %.1f GB of RAM free, %.1f wanted; picture models go", free, need)
    if not told and COMFY.leave_ram(need + 2):           # first only as much as is short
        end = time.monotonic() + 5
        while time.monotonic() < end and 0 < _ram()[0] < need:
            time.sleep(0.25)
        if _ram()[0] >= need:
            return True
    COMFY.free()
    end = time.monotonic() + 15
    while time.monotonic() < end and 0 < _ram()[0] < need:
        time.sleep(0.25)
    return True


def _pictures_give_way() -> None:
    """12-25: kept picture models are page-locked RAM that Windows cannot page out, so another program that takes RAM
    while nothing is asked of Fixer gets it from them (idle loop, every 30 s)."""
    guard = _ram_guard_mib() / 1024
    if 0 < _ram()[0] < guard + 0.25:
        COMFY.leave_ram(guard + _tune("pictures_spare_gb", 4))


ANSWERING = 0                             # requests the chat engine is answering right now (LlamaBrain._let_answers_finish)
ANSWERING_LOCK = threading.Lock()
FILING: dict | None = None                # {"cancel", "done"}: a chat's lines being written in the background (_filing_tick)


def _filing_stop(wait: float = 0) -> None:
    """Somebody needs the chat model or the card: writing lines ends at once, and nothing half done is kept."""
    if now := FILING:
        now["cancel"].set()
        if wait:
            now["done"].wait(wait)


def _chat_llama_once(p: dict, emit, cancel, port: int):
    """Counts the request as one the engine is answering, so a switch to another model waits for it."""
    global ANSWERING
    if not p.get("_filing"):
        _filing_stop(2)
    with ANSWERING_LOCK:
        ANSWERING += 1
    try:
        return _chat_llama_counted(p, emit, cancel, port)
    finally:
        with ANSWERING_LOCK:
            ANSWERING -= 1


def _chat_llama_counted(p: dict, emit, cancel, port: int):
    """12-24: one more try when the engine gives up before a word is out. Seen with photos: a look fails in half a
    second ("the model hit a problem"), and the same look right after it works. The painted-spot step lost its
    instruction that way three times in four."""
    out = []

    def heard(frame):
        if frame.get("t") in ("text", "thought"):
            out.append(1)
        emit(frame)

    _room_for_chat()
    for attempt in (1, 2):
        try:
            return _chat_llama_try(p, heard, cancel, port)
        except _EngineGaveUp as e:
            if attempt == 2 or out or cancel.is_set():
                raise
            if "RAM low" in e.why:
                _room_for_chat(told=True)
            time.sleep(1.0)


def _engine_json(port: int, path: str, ask: dict, timeout: float = 20):
    """One small question to the engine and its answer as JSON, None when it has none."""
    conn, r = _llama_request(port, "POST", path, body=json.dumps(ask).encode(), headers={"Content-Type": "application/json"},
                             timeout=timeout)
    try:
        return json.loads(r.read()) if r.status == 200 else None
    finally:
        conn.close()


PICTURE_TOKENS = 1100                     # what one photo takes in the conversation, roughly, on the models tried here


def _prompt_tokens(port: int, body: dict, cancel=None, written: list | None = None) -> tuple[int, bool]:
    """(how many tokens the engine will read for this request, whether the engine counted them itself). Its own template
    writes the conversation out and its own tokenizer counts that; when either can't be asked, or a Stop comes while
    asking, a careful guess from the size (3 characters a token). Photos are counted apart. `written`: gets the prompt
    as the template wrote it."""
    msgs, pictures = [], 0
    for m in body.get("messages") or []:
        c = m.get("content")
        if isinstance(c, list):
            pictures += sum(1 for part in c if isinstance(part, dict) and part.get("type") == "image_url")
            m = {**m, "content": "".join(str(part.get("text") or "") for part in c
                                         if isinstance(part, dict) and part.get("type") == "text")}
        msgs.append(m)
    ask = {"messages": msgs, **{k: body[k] for k in ("tools", "chat_template_kwargs", "reasoning_effort") if k in body}}
    got: list[int] = []

    def counted():
        try:
            text = (_engine_json(port, "/apply-template", ask, 10) or {}).get("prompt")
            if isinstance(text, str) and text:
                if written is not None:
                    written.append(text)
                toks = (_engine_json(port, "/tokenize", {"content": text, "parse_special": True}, 10) or {}).get("tokens")
                if isinstance(toks, list) and toks:
                    got.append(len(toks))
        except Exception:                                # noqa: BLE001 - the guess below stands in
            pass

    worker = threading.Thread(target=counted, daemon=True, name="chat-count")
    worker.start()
    while worker.is_alive() and not (cancel is not None and cancel.is_set()):
        worker.join(0.1)                                 # a Stop is never kept waiting for the count
    n = got[0] if got else len(json.dumps(ask, ensure_ascii=False)) // 3
    return n + PICTURE_TOKENS * pictures, bool(got)


def _day_line(family: str | None, day: str) -> str:
    """The date the system text ends with: the weekday alone where the model's own template gives the date."""
    import datetime
    d = datetime.date.fromisoformat(day)
    if family in DATED and family not in NO_DATE:
        return f"Today is {d:%A}."
    return f"Today is {d:%A} {d.day} {d:%B %Y}."


def _full_day(body: dict, family: str, day: str) -> None:
    """The system message's weekday line made the whole date (the template can't be counted on for it)."""
    import datetime
    d = datetime.date.fromisoformat(day)
    short, full = f"Today is {d:%A}.", f"Today is {d:%A} {d.day} {d:%B %Y}."
    msgs = body["messages"]
    if msgs and msgs[0].get("role") == "system" and str(msgs[0].get("content")).endswith(short):
        msgs[0] = {**msgs[0], "content": msgs[0]["content"].removesuffix(short) + full}


def _date_the_template(port: int, body: dict, cancel, family: str, day: str) -> None:
    """Gives the engine's template our date, so it isn't said twice or by another clock. Once per engine start the prompt
    it writes is looked at: without the date in it, this family gets the whole date in our own text from then on."""
    if family not in NO_DATE:
        body["chat_template_kwargs"] = {**body.get("chat_template_kwargs", {}), "current_date": day}
        start = (family, port, getattr(LLAMA.proc, "pid", None))
        if start in DATE_SEEN:
            return
        written: list[str] = []
        _prompt_tokens(port, body, cancel, written)
        if written:
            DATE_SEEN.add(start)
            # (our own messages may mention the date: only one more than those is the template's)
            held = written[0].count(day) > json.dumps([body["messages"], body.get("tools")], ensure_ascii=False).count(day)
            log.info("date in prompt: %s", "yes" if held else "no")
            if held:
                return
            NO_DATE.add(family)
            body["chat_template_kwargs"].pop("current_date")
            if not body["chat_template_kwargs"]:
                del body["chat_template_kwargs"]
    _full_day(body, family, day)                         # not seen to hold it: the whole date is in our text


def _oldest_turn(msgs: list[dict]) -> tuple[int, int] | None:
    """Where the oldest exchange sits (from, to), or None when only the newest is left. An exchange runs from one message
    of the owner's to the next, so a tool call never loses its result. Instructions at the top stay."""
    first = next((i for i, m in enumerate(msgs) if m.get("role") != "system"), len(msgs))
    users = [i for i in range(first, len(msgs)) if msgs[i].get("role") == "user"]
    if len(users) < 2:
        return None
    return first, users[1] if users[0] == first else users[0]


def _fit_request(body: dict, ctx: int, count, comfortable: int) -> int:
    """12-25: makes the request fit the model. The engine refuses one whose conversation plus the room asked for the
    reply is over its context, and the reply room was a flat 16,000 tokens: half of a 32K model, so on Mistral a chat
    with some history behind it was refused ("too long") while the same chat fits Qwen4's 64K. Now the conversation is
    counted first and the reply gets what is left, up to what was asked. Only when less than a comfortable reply is left
    do the oldest exchanges go, one at a time. Returns how many messages went. Raises when even the newest alone
    doesn't fit."""
    wanted, gone = int(body["max_tokens"]), 0
    while True:
        used, _ = count(body)
        room = ctx - used - 256                          # a margin for what the template adds while answering
        if room >= min(wanted, comfortable):
            break
        cut = _oldest_turn(body["messages"])
        if cut is None:
            if room >= 512:
                break
            raise UserFacing("This message is too long for the model. Shorten it, or switch to a mode with a bigger model.")
        gone += cut[1] - cut[0]
        body["messages"] = body["messages"][:cut[0]] + body["messages"][cut[1]:]
    body["max_tokens"] = max(256, min(wanted, room))
    return gone


# 12-25: every family writes the effort level at the start of what it reads, so a new level in a long chat meant reading all
# of it again (55 s at 120,000 tokens). The engine's own way round it (docs/configuration/sampling.md): the level the chat was
# read with stays, and less thinking is a limit in tokens, which is not in the text. More thinking than that level can't be had
# this way.
EFFORT_READ: collections.OrderedDict = collections.OrderedDict()     # chat -> {"engine", "level", "tokens"}: no words
THINK_MOST = {"off": 1, "low": 2048, "medium": 8192, "high": 10240}   # tokens; the engine's own scale. Knobs "think_most_<level>"


def _level_read(p: dict, cfg: dict, level: str) -> str | None:
    """The level this chat's opening already says, when it can stay for an answer at `level`; None: `level` is written there."""
    had = EFFORT_READ.get(_chat_of(p.get("slot")).casefold()) if p.get("_slot") == CHAT_SLOT else None
    order = cfg["efforts"]
    if (not had or not cfg["family"] or had["engine"] != getattr(LLAMA, "key", None) or level not in THINK_MOST
            or had["level"] not in order or order.index(had["level"]) <= order.index(level)
            or had["tokens"] < _tune("effort_keep_from", 16000)):
        return None
    return had["level"]


def _chat_body(p: dict, port: int, cancel=None) -> tuple[dict, dict, bool, bool]:
    """The exact request the engine gets for this turn: messages, tools, effort level, thinking switch and date. One
    function for counting it and for sending it. Returns (body, the model's settings, thinking off, thinking shown)."""
    msgs: list[dict] = list(p.get("_raw") or [])
    if msgs:
        pass
    elif p.get("instructions"):
        msgs.append({"role": "system", "content": p["instructions"]})
    for m in ([] if p.get("_raw") else p.get("messages", [])):
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = m.get("text", "")
        if m.get("image") and role == "user" and LLAMA.vision:
            msgs.append({"role": role, "content": [{"type": "image_url", "image_url": {"url": _data_uri(m["image"])}},
                                                   {"type": "text", "text": text}]})
        else:
            msgs.append({"role": role, "content": text})
    cfg = _model_settings()                          # the model's own settings (developer's, then the owner's)
    asks = _turn_asks(p)
    level = _effort(asks, cfg)
    off = level == "off"
    stays = _level_read(p, cfg, level)               # a level already written at the start of this long chat
    # Whether the phone is shown the thinking: only when it asked for some. A model that always thinks still does so at
    # its lowest level, unseen.
    show = not off and bool(asks.get("think") or asks.get("effort") in cfg["efforts"][1:])
    # Thinking is off unless the phone asks for it: a thinking model otherwise spends seconds to tens of seconds reasoning
    # invisibly before every reply, and the reasoning counts against max_tokens (it could cut the picture JSON short),
    # so it gets its own token room.
    body = {"messages": msgs, "stream": True, "max_tokens": int(p.get("max_tokens", 1500)) + (0 if off else 8000),
            "cache_prompt": True, **cfg["not_thinking" if off else "thinking"]}
    if off and p.get("_slot") == PROMPT_SLOT:        # a writer's own numbers win
        body.update({k: p[k] for k in ("temperature", "top_p", "top_k", "presence_penalty") if k in p})
    elif off and "temperature" in p and "temperature" not in cfg["owner"].get("not_thinking", {}):
        body["temperature"] = float(p["temperature"])                # the phone's slider
    if (stays or level) not in ("off", "on"):
        body["reasoning_effort"] = stays or level
    if "off" in cfg["efforts"]:
        body["chat_template_kwargs"] = {"enable_thinking": bool(stays) or not off}
    if stays:
        body["reasoning_budget_tokens"] = max(1, int(_tune("think_most_" + level, THINK_MOST[level])))
        log.info("effort %s inside a chat read at %s: at most %d tokens of thinking", level, stays,
                 body["reasoning_budget_tokens"])
    p["_level_said"] = stays or level              # for _chat_llama_try: the level the opening now says
    if p.get("_tools"):
        body["tools"] = p["_tools"]
        if p.get("_closed"):
            body["tool_choice"] = "none"
    s = getattr(LLAMA, "spec", None) or fe.KINDS["basalt"]
    if s["kind"] != "basalt" and "reasoning_effort" in body:       # its template gets the level the way it gets every other word
        body["chat_template_kwargs"] = {**body.get("chat_template_kwargs", {}), "reasoning_effort": body["reasoning_effort"]}
    for ours, theirs in s["says"].items():
        if ours in body:
            body[theirs] = body.pop(ours)
    body["model"] = "fixer"
    if p.get("_day") and cfg.get("family") in DATED:
        _date_the_template(port, body, cancel, cfg["family"], p["_day"])
    return body, cfg, off, show


def _chat_llama_try(p: dict, emit, cancel, port: int) -> tuple[str, list[dict]]:
    """One streamed reply. Returns its words and the tool calls it asked for (12-23: "_raw" = messages already in the
    engine's own shape, "_tools" = the tools offered; both come from the chat agent, see brain_agent.py)."""
    import http.client
    body, cfg, off, show = _chat_body(p, port, cancel)
    thought = p.get("_thought")                      # for the log line: how much it thought, shown or not
    doing = p.get("_doing") or (lambda: None)        # the phone's working line, while nothing of what it writes is shown
    had = len(thought) if thought is not None else 0
    asked_room, ctx = body["max_tokens"], int(cfg["start"]["context"])
    how: list[tuple[int, bool]] = []

    def count(b):
        how.append(_prompt_tokens(port, b, cancel))
        return how[-1]

    gone = _fit_request(body, ctx, count, 3000 if off else 6000)
    if gone and isinstance(p.get("_dropped"), list):
        p["_dropped"].append(gone)                   # the chat agent says so under its answer
    # Sizes only, never words: what the engine is about to read, and the room the reply gets.
    log.info("chat size: %d tokens (%s) of %d, reply room %d of %d asked, %d oldest messages left out",
             how[-1][0] if how else -1, "counted by the engine" if how and all(e for _, e in how) else "size guessed",
             ctx, body["max_tokens"], asked_room, gone)
    if isinstance(p.get("_sent"), dict):             # for the settings reading: what this request really says, no words of it
        p["_sent"].clear()
        p["_sent"].update({k: v for k, v in body.items() if k in SAMPLING or k in ("max_tokens", "reasoning_budget_tokens")},
                          effort=_effort(_turn_asks(p), cfg), opening=p.get("_level_said"), context=ctx,
                          used=how[-1][0] if how else None, exact=bool(how and how[-1][1]),
                          tools=[t["function"]["name"] for t in body.get("tools") or []] if not p.get("_closed") else [])
    if p.get("_slot") == CHAT_SLOT and how:
        chat = _chat_of(p.get("slot")).casefold()
        EFFORT_READ.pop(chat, None)
        EFFORT_READ[chat] = {"engine": getattr(LLAMA, "key", None), "level": p.get("_level_said"), "tokens": how[-1][0]}
        while len(EFFORT_READ) > 200:
            EFFORT_READ.popitem(last=False)
    session = {PROMPT_SLOT: "fixer-prompt", WORK_SLOT: "fixer-work"}.get(p.get("_slot"), "fixer-chat")   # each keeps its own cached conversation
    conn = None
    said = False
    words: list[str] = []
    calls: dict[int, dict] = {}
    took: dict = {}                                  # how much the engine read anew, and how much it still held
    held: list = []
    done = threading.Event()

    def _watch():
        # 11-22: while the model reads a long prompt or a photo no line arrives, and the read below cannot see a
        # cancel until one does. Closing the socket itself ends that read at once (and a request still waiting for
        # its answer) and tells the chat engine to stop; the cancel is then the normal end of the turn. The low-level
        # close is deliberate: socket.close() waits for the response's file object, which the reader is inside of.
        import _socket
        import socket
        while not done.wait(0.5):
            if cancel.is_set() and held:
                try:
                    sock = held[0]
                    sock.shutdown(socket.SHUT_RDWR)
                    _socket.socket.close(sock)
                except Exception:                       # noqa: BLE001
                    pass
                return

    threading.Thread(target=_watch, daemon=True, name="chat-cancel-watch").start()
    try:
        conn, r = _llama_request(port, "POST", "/v1/chat/completions", body=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "x-session-id": session}, timeout=600,
                                 hold=held)
        if r.status != 200:
            try:
                msg = json.loads(r.read()).get("error", {}).get("message", "")
            except Exception:
                msg = ""
            log.warning("the chat engine refused a request (%s, %d characters)", r.status, len(str(msg)))   # never its words
            if "context" in msg.lower():
                raise UserFacing("This conversation is too long for the model. Start a new chat.")
            raise UserFacing("The model couldn't answer that. Try again.")
        thinking = said = finished = False
        for raw in r:
            if cancel.is_set():
                break                                   # closing the connection stops the generation
            line = raw.strip()
            if line.startswith(b"error:"):              # 11-22: the engine's own way to report a failure mid-stream
                raise _gave_up(line[6:].decode("utf-8", "replace").strip())
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                finished = True
                break
            obj = json.loads(data)
            if obj.get("error"):
                said_ = obj["error"].get("message") if isinstance(obj["error"], dict) else obj["error"]
                raise _gave_up(str(said_))
            if isinstance(obj.get("timings"), dict):
                took.update({k: round(v) for k, v in obj["timings"].items()
                             if k in ("prompt_n", "cache_n", "prompt_ms") and isinstance(v, (int, float))})
            if isinstance(obj.get("timings"), dict) and obj["timings"].get("predicted_per_second"):
                LAST_SPEED["tok_s"] = round(float(obj["timings"]["predicted_per_second"]), 1)   # for the "models" look-up
            d = ((obj.get("choices") or [{}])[0] or {}).get("delta", {})
            if d.get("reasoning_content"):
                if thought is not None:
                    thought.append(d["reasoning_content"])
                if show:
                    emit({"t": "thought", "v": d["reasoning_content"]})
                else:
                    doing()
            if d.get("tool_calls"):
                doing()
            for c in d.get("tool_calls") or []:         # arrive in pieces, told apart by their index
                got = calls.setdefault(int(c.get("index") or 0), {"id": "", "name": "", "arguments": ""})
                f = c.get("function") or {}
                got["id"] = c.get("id") or got["id"]
                got["name"] = f.get("name") or got["name"]
                got["arguments"] += f.get("arguments") or ""
            delta = d.get("content")
            # A model that writes <think>...</think> inline: that part goes to the phone as thought (Think on) or
            # is hidden (Think off).
            out = ""
            while delta:
                if thinking:
                    if "</think>" in delta:
                        inner, delta = delta.split("</think>", 1)
                        thinking = False
                    else:
                        inner, delta = delta, ""
                    if thought is not None:
                        thought.append(inner)
                    if show and inner:
                        emit({"t": "thought", "v": inner})
                    elif inner:
                        doing()
                elif "<think>" in delta:
                    pre, delta = delta.split("<think>", 1)
                    out, thinking = out + pre, True
                else:
                    out, delta = out + delta, ""
            if out and not said:
                out = out.lstrip()                     # no blank lines left behind by hidden thinking
            if out:
                said = True
                words.append(out)
                emit({"t": "text", "v": out})
        if took:                                     # numbers only
            log.info("chat read: %s", " ".join(f"{k}={v}" for k, v in sorted(took.items())))
        if not finished and not said and not calls and not show and not cancel.is_set():
            raise UserFacing("The model stopped before it answered. Try again.")   # the stream ended with nothing
    except (ConnectionError, http.client.HTTPException, OSError) as e:
        if isinstance(e, UserFacing):
            raise
        if cancel.is_set():
            return "", []                               # the cancel ended the read: not an error
        if not LLAMA.running():
            if not LLAMA.asleep:
                LLAMA.stop()
            raise UserFacing("The model stopped unexpectedly. Try again.")
        if LLAMA.port != port:                          # another model was loaded under this answer
            raise UserFacing("The chat model was switched while it was answering. Send it again.")
        raise
    finally:
        done.set()
        if conn is not None:
            conn.close()
    if show and not said and not calls and not cancel.is_set():
        # It thought and then said nothing (the phone was left showing "…"): answer again, without thinking.
        if thought is not None:
            del thought[had:]
        doing()
        return _chat_llama_once({**p, "think": False, "effort": None}, emit, cancel, port)
    return "".join(words), [{**c, "id": c["id"] or f"call_{i}"} for i, c in sorted(calls.items()) if c["name"]]


# ---------------------------------------------------------------- the GPU: one model loaded at a time

class Engine:
    """The brain and the image model stay loaded side by side: the brain (4-bit, ~6 GB) lives on the graphics card,
    the image model waits in RAM and moves to the card one part at a time while it draws. Swapping them for each
    other reread tens of GB from disk on every switch between chat and images. Both unload after the idle time."""

    def __init__(self):
        self.brain_repo: str | None = None
        self.model = None
        self.processor = None
        self.image_repo: str | None = None
        self.pipes: dict[str, object] = {}
        self.active = None                      # the pipe that holds the offload hooks
        self.video_repo: str | None = None
        self.vpipes: dict[str, object] = {}
        self.vactive = None
        self.tools: dict[str, object] = {}       # small single-job models: cut-out, upscaler (under 1 GB each)

    @property
    def kind(self) -> bool:
        """Something that the idle timer should unload (the chat engine's model stays)."""
        return bool(self.brain_repo or self.image_repo or self.video_repo or self.tools or _worker_alive())

    @property
    def repo(self) -> str | None:
        names = [r for r in (LLAMA.repo, self.brain_repo, self.image_repo, self.video_repo, _worker_loaded()) if r]
        return " + ".join(names) or None

    def unload_brain(self):
        self.model = self.processor = None
        self.brain_repo = None
        _free()

    def unload_image(self):
        for p in self.pipes.values():
            try:
                p.remove_all_hooks()
            except Exception:
                pass
        self.pipes = {}
        self.active = None
        self.image_repo = None
        _free()

    def unload_video(self):
        for p in self.vpipes.values():
            try:
                p.remove_all_hooks()
            except Exception:
                pass
        self.vpipes = {}
        self.vactive = None
        self.video_repo = None
        _free()

    def unload(self):
        self.unload_brain()
        self.unload_image()
        self.unload_video()
        self.unload_tools()
        if "WORKER" in globals():
            WORKER.stop()

    def unload_tools(self):
        self.tools = {}
        _free()

    def tool(self, repo: str, files: list[str], status, kind: str, load):
        """A small model, loaded once and kept on the card until the idle unload."""
        if repo not in self.tools:
            path = ensure_model(repo, files, status, kind)
            self.tools[repo] = load(path)
        return self.tools[repo]

    # -- video

    def video(self, repo: str, mode: str, status):
        """mode: "t2v" (from a description) or "i2v" (animates a photo)."""
        import torch
        from diffusers import DiffusionPipeline
        if self.video_repo != repo:
            self.unload_video()
            path = ensure_model(repo, IMAGE_FILES, status, "video model")
            status("Loading video model…")
            kw = {"torch_dtype": torch.bfloat16}
            # The text reader stays full precision: a 4-bit UMT5 lost parts of prompts ("waves", "sunset") on 11-16.
            big = _big_components(path)
            if big:
                from diffusers.quantizers import PipelineQuantizationConfig
                kw["quantization_config"] = PipelineQuantizationConfig(
                    quant_backend="bitsandbytes_4bit", components_to_quantize=big,
                    quant_kwargs={"load_in_4bit": True, "bnb_4bit_quant_type": "nf4",
                                  "bnb_4bit_compute_dtype": torch.bfloat16})
            base = DiffusionPipeline.from_pretrained(path, **kw)
            if base.__class__.__name__.startswith("Wan") and "turbo" in repo.lower():
                from diffusers import UniPCMultistepScheduler      # what the 4-step distill was trained with
                base.scheduler = UniPCMultistepScheduler.from_config(base.scheduler.config, flow_shift=5.0)
            if hasattr(base, "vae") and hasattr(base.vae, "enable_tiling"):
                base.vae.enable_tiling()
            # Weights stored in FP8, computed in bf16 (the usual 16 GB-card setup): the 5B transformer drops from
            # ~10 GB to ~5 GB, which is what lets the model run at its trained 1280x704 (832x448 came out cooked).
            tr = getattr(base, "transformer", None)
            if tr is not None and hasattr(tr, "enable_layerwise_casting") and not big:
                tr.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.bfloat16)
            self.vpipes = {"t2v": base}
            self.video_repo = repo
            if "image" in _call_params(base):
                self.vpipes["i2v"] = base
        if mode not in self.vpipes:
            import diffusers
            twin = {"WanPipeline": "WanImageToVideoPipeline", "LTXPipeline": "LTXImageToVideoPipeline"}
            name = twin.get(self.vpipes["t2v"].__class__.__name__)
            if not name:
                raise UserFacing("This video model can't animate photos. Choose another one.")
            t2v = self.vpipes["t2v"]
            if name == "WanImageToVideoPipeline":
                # Built from the same parts, NOT with from_pipe: from_pipe moved every part onto the graphics card
                # at once (14 GB) and photo-to-video always ran out of memory on 11-16.
                t2v.remove_all_hooks()
                self.vactive = None
                self.vpipes[mode] = diffusers.WanImageToVideoPipeline(
                    tokenizer=t2v.tokenizer, text_encoder=t2v.text_encoder, vae=t2v.vae, scheduler=t2v.scheduler,
                    transformer=t2v.transformer, transformer_2=getattr(t2v, "transformer_2", None),
                    boundary_ratio=t2v.config.get("boundary_ratio"),
                    expand_timesteps=bool(t2v.config.get("expand_timesteps", False)))
            else:
                self.vpipes[mode] = getattr(diffusers, name).from_pipe(t2v)
        pipe = self.vpipes[mode]
        if self.vactive is not pipe:
            for other in self.vpipes.values():
                if other is not pipe:
                    other.remove_all_hooks()
            pipe.enable_model_cpu_offload()
            self.vactive = pipe
        return pipe

    # -- chat

    def brain(self, repo: str, status):
        if self.brain_repo == repo:
            return self.model, self.processor
        self.unload_brain()
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig
        path = ensure_model(repo, BRAIN_FILES, status)
        status("Loading model…")
        cfg = json.loads((Path(path) / "config.json").read_text(encoding="utf-8"))
        kw = {"dtype": torch.bfloat16, "device_map": "cuda:0"}
        if "quantization_config" not in cfg and _params_billion(path) > 5:
            kw["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_use_double_quant=True)
        self.model = AutoModelForImageTextToText.from_pretrained(path, **kw).eval()
        self.processor = AutoProcessor.from_pretrained(path)
        self.brain_repo = repo
        return self.model, self.processor

    # -- images

    def pipe(self, repo: str, mode: str, status):
        """mode: "make" (text to image) or "edit" (takes a starting image)."""
        import torch
        from diffusers import AutoPipelineForImage2Image, DiffusionPipeline
        if self.image_repo != repo:
            self.unload_image()
            overlay = TRANSFORMER_SWAPS.get(repo)
            path = ensure_model(overlay[0] if overlay else repo, IMAGE_FILES, status, "image model")
            kw = {"torch_dtype": torch.bfloat16}
            if overlay:
                # A community retrain of the picture part only: the rest comes from the base model already here.
                base_repo, filename, cls_name = overlay
                from huggingface_hub import HfApi
                size = next((s.size or 0 for s in HfApi().model_info(repo, files_metadata=True).siblings
                             if s.rfilename == filename), 0)
                swap_dir = ensure_files(repo, [(filename, size)], status, "image model add-on")
                status("Loading image model…")
                import diffusers
                tr = getattr(diffusers, cls_name).from_single_file(str(Path(swap_dir) / filename),
                                                                   torch_dtype=torch.bfloat16)
                # 8-bit storage (computed in bf16): near-lossless, and it fits the 16 GB card with room to spare.
                tr.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.bfloat16)
                kw["transformer"] = tr
            status("Loading image model…")
            big = [c for c in _big_components(path) if not (overlay and c == "transformer")]
            if big:
                # Parts too big for the graphics card are squeezed to 4-bit as they load (files stay as they are).
                from diffusers.quantizers import PipelineQuantizationConfig
                kw["quantization_config"] = PipelineQuantizationConfig(
                    quant_backend="bitsandbytes_4bit", components_to_quantize=big,
                    quant_kwargs={"load_in_4bit": True, "bnb_4bit_quant_type": "nf4",
                                  "bnb_4bit_compute_dtype": torch.bfloat16})
            base = DiffusionPipeline.from_pretrained(path, **kw)
            self.pipes = {"make": base}
            self.image_repo = repo
            if "image" in _call_params(base):
                self.pipes["edit"] = base              # edits natively (Kontext, Qwen-Image-Edit…)
        if mode not in self.pipes:
            try:
                self.pipes[mode] = AutoPipelineForImage2Image.from_pipe(self.pipes["make"])
            except Exception as e:
                raise UserFacing("This image model can't edit photos. Choose another one.") from e
        pipe = self.pipes[mode]
        if self.active is not pipe:
            for other in self.pipes.values():
                if other is not pipe:
                    other.remove_all_hooks()
            pipe.enable_model_cpu_offload()
            self.active = pipe
        return pipe


def _worker_alive() -> bool:
    return "WORKER" in globals() and WORKER.alive


def _worker_loaded() -> str | None:
    return WORKER.loaded if "WORKER" in globals() and WORKER.alive else None


def _free():
    gc.collect()
    if "torch" in sys.modules:                         # never start the graphics card just to free nothing
        sys.modules["torch"].cuda.empty_cache()


def _cap_vram(margin_gb: float = 0.5):
    """Lets this process use only the graphics memory that is really free. On Windows the driver otherwise spills an
    overfull card into system RAM without an error and the job crawls (minutes instead of seconds); with the cap it
    fails at once with out-of-memory, which the jobs handle by freeing the chat model and trying again."""
    import torch
    free, total = _card_free()
    usable = torch.cuda.memory_reserved() + free - int(margin_gb * 1024 ** 3)
    torch.cuda.set_per_process_memory_fraction(max(0.2, min(1.0, usable / total)))


def _card_free() -> tuple[int, int]:
    """Free and total graphics memory in bytes: the smaller of torch's and the driver's (nvidia-smi) figure.
    On Windows torch's figure alone ran high: on 11-16 a video kept the chat model's 7.4 GB beside it, the cap let it
    grow, and 6.2 GB spilled into system RAM (the job crawled for minutes; the phone just spun)."""
    import torch
    free, total = torch.cuda.mem_get_info()
    _, smi_free_gb, smi_total_gb = _gpu_info()
    if smi_total_gb > 0:
        free = min(free, int(smi_free_gb * 1024 ** 3))
    return free, total


PICTURE_NEEDS = float(os.environ.get("FIXER_PICTURE_NEEDS_GB", "8")) * 1024 ** 3   # free card memory a picture wants
VRAM_PART_LIMIT = float(os.environ.get("FIXER_VRAM_PART_GB", "11")) * 1024 ** 3


def _big_components(path: str) -> list[str]:
    """Pipeline parts whose weights won't fit on the card next to the rest at bf16."""
    out = []
    for d in Path(path).iterdir():
        if d.is_dir() and d.name in ("transformer", "text_encoder", "text_encoder_2", "unet"):
            if sum(f.stat().st_size for f in d.glob("*.safetensors")) > VRAM_PART_LIMIT:
                out.append(d.name)
    return out


def _params_billion(path: str) -> float:
    total = sum(f.stat().st_size for f in Path(path).glob("*.safetensors"))
    return total / 2e9


def _call_params(pipe) -> set[str]:
    return set(inspect.signature(pipe.__call__).parameters)


ENGINE = Engine()


# ---------------------------------------------------------------- heavy jobs run in a helper process

WORKER_OPS = {"image", "video", "cutout", "upscale", "warm"}


class _RemoteLlama:
    """Inside the helper: what the jobs need to know about the chat model, which lives in the server process.
    stop() asks the server to stop it (to free graphics memory) and waits until it has."""

    asleep = False
    repo = None
    vision = False

    def __init__(self, send, acks):
        self._send, self._acks = send, acks
        self._running, self.on_gpu, self.moe = False, False, False

    def running(self) -> bool:
        return self._running

    def stop(self):
        if self._running:
            import queue
            while True:                                  # an ack that came in late for an earlier stop is not this one's
                try:
                    self._acks.get_nowait()
                except queue.Empty:
                    break
            self._send(("ctl", "stop_llama"))
            try:
                self._acks.get(timeout=60)
            except queue.Empty:
                raise UserFacing("Your computer didn't free the chat model's memory in time. Try again.") from None
        self._running = False


def _worker_main(inbox, outbox):
    """The helper process. Pictures, video, cut-out and upscale load their models here, so ending this process gives
    every byte of RAM and graphics memory back to Windows (Python keeps freed memory for itself otherwise: the
    server once held 41 GB after "unloading", and Windows paged it to disk)."""
    import queue
    global LLAMA
    sec.confine(ROOT)                                    # 12-24: like the server: writes only inside its own folder
    lower_priority()
    lock = threading.Lock()

    def send(m):
        with lock:
            outbox.send(m)

    acks: queue.Queue = queue.Queue()
    LLAMA = _RemoteLlama(send, acks)
    cancel = threading.Event()
    job = None

    def run(op, payload):
        try:
            JOBS[op](payload, lambda obj: send(("frame", obj)), cancel)
            send(("done", ENGINE.repo))
        except BaseException as e:                       # noqa: BLE001 - everything goes back to the server
            send(("error", e.__class__.__name__, str(e)[:500], isinstance(e, UserFacing), ENGINE.repo))

    while True:
        try:
            msg = inbox.recv()
        except (EOFError, OSError):
            return
        if msg[0] == "job":
            _, op, payload, llama = msg
            LLAMA._running, LLAMA.on_gpu, LLAMA.moe = llama
            cancel.clear()
            job = threading.Thread(target=run, args=(op, payload), daemon=True)
            job.start()
        elif msg[0] == "cancel":
            cancel.set()
        elif msg[0] == "ack":
            acks.put(True)


def _closed_helper(*ends):
    """12-25: multiprocessing has its child open the server to fetch the pipes, and a closed server (process_lock) refuses that.
    Here the helper is born with the two ends. This file's path is on its command line because fixerctl knows ours by it."""
    handles = [c.fileno() for c in ends]
    for h in handles:
        os.set_handle_inheritable(h, True)
    code = ("import os, sys; sys.path.insert(0, os.path.dirname(sys.argv[1])); import fixer_desktop as fd; "
            "from multiprocessing.connection import PipeConnection as P; "
            "fd._worker_main(P(int(sys.argv[2]), writable=False), P(int(sys.argv[3]), readable=False))")
    proc = subprocess.Popen([sys._base_executable, "-c", code, str(Path(__file__).resolve()), *map(str, handles)],
                            env={**os.environ, "__PYVENV_LAUNCHER__": sys.executable}, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,   # its errors go where ours do
                            startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles}))
    proc.is_alive, proc.join = (lambda: proc.poll() is None), proc.wait      # what Worker asks of a multiprocessing one
    return proc


class Worker:
    """The server's side of the helper process: starts it on the first heavy job, forwards jobs and their frames,
    and ends it to unload (or after a job fails on memory, so nothing stays stuck on the graphics card)."""

    def __init__(self):
        self.proc = None
        self.to_worker = self.from_worker = None
        self.loaded: str | None = None

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.is_alive()

    def _start(self):
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        recv_in, send_in = ctx.Pipe(duplex=False)        # server -> helper
        recv_out, send_out = ctx.Pipe(duplex=False)      # helper -> server
        if CLOSED:
            self.proc = _closed_helper(recv_in, send_out)
        else:
            self.proc = ctx.Process(target=_worker_main, args=(recv_in, send_out), daemon=True, name="fixer-worker")
            self.proc.start()
        _JOB.add(self.proc)                              # 11-18: dies with the server even if own() failed
        recv_in.close()
        send_out.close()
        self.to_worker, self.from_worker = send_in, recv_out
        self.loaded = None

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.join(10)
            except Exception:
                pass
        for c in (self.to_worker, self.from_worker):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass
        self.proc = self.to_worker = self.from_worker = None
        self.loaded = None
        self.family = None

    def run(self, op: str, payload: dict, emit, cancel):
        # Pictures and video each hold 20-30 GB in RAM. Python never hands freed memory back, so switching from one
        # to the other inside the same helper piled up to 51 GB on 11-16. A fresh helper per switch costs nothing
        # extra: the new model has to load either way.
        family = "video" if op == "video" else "image" if op in ("image", "warm") else None
        if family and self.alive and getattr(self, "family", None) not in (None, family):
            self.stop()
        if not self.alive:
            self.stop()
            emit({"t": "status", "v": "Starting the image engine…"})
            self._start()
        if family:
            self.family = family
        cancelled = False
        try:
            self.to_worker.send(("job", op, payload, (LLAMA.running(), getattr(LLAMA, "on_gpu", True),
                                                     getattr(LLAMA, "moe", False))))
            while True:
                if self.from_worker is None or self.to_worker is None:   # stopped meanwhile ("forget" or unload)
                    raise UserFacing("Stopped: the work on your computer was cleared.")
                if cancel.is_set() and not cancelled:
                    self.to_worker.send(("cancel",))
                    cancelled = True
                if not self.from_worker.poll(0.2):
                    if not self.alive:
                        raise UserFacing("The image engine on your computer stopped. Try again.")
                    continue
                msg = self.from_worker.recv()
                kind = msg[0]
                if kind == "frame":
                    emit(msg[1])
                elif kind == "ctl" and msg[1] == "stop_llama":
                    LLAMA.stop()
                    self.to_worker.send(("ack",))
                elif kind == "done":
                    self.loaded = msg[1]
                    return
                elif kind == "error":
                    _, name, text, user_facing, loaded = msg
                    self.loaded = loaded
                    if user_facing:
                        raise UserFacing(text)
                    if "OutOfMemory" in name or "out of memory" in text.lower():
                        self.stop()                      # a failed big job leaves memory behind: start clean next time
                    raise type(name, (RuntimeError,), {})(text)
        except (EOFError, BrokenPipeError, ConnectionResetError, OSError) as e:
            self.stop()
            raise UserFacing("The image engine on your computer stopped. Try again.") from e


WORKER = Worker()


# ---------------------------------------------------------------- jobs

def _image_in(b64: str):
    from PIL import Image, ImageOps
    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    img = ImageOps.exif_transpose(img).convert("RGB")
    return img


def _fit(w: int, h: int, longest: int) -> tuple[int, int]:
    s = min(1.0, longest / max(w, h))
    return max(256, int(w * s) // 16 * 16), max(256, int(h * s) // 16 * 16)


def _gpu_info() -> tuple[str, float, float]:
    """Card name, free and total GB, from the driver (no torch here: that alone takes ~0.5 GB of the card)."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.free,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.splitlines()[0]
        name, free, total = [x.strip() for x in out.split(",")]
        return name, float(free) / 1024, float(total) / 1024
    except Exception:
        return "graphics card", 0.0, 0.0


def _ram() -> tuple[float, float]:
    """System memory Windows can hand out now (standby included) and the total, in GB. ctypes only (no psutil)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return 0.0, 0.0
            return st.ullAvailPhys / 1024 ** 3, st.ullTotalPhys / 1024 ** 3
        page = os.sysconf("SC_PAGE_SIZE")
        return os.sysconf("SC_AVPHYS_PAGES") * page / 1024 ** 3, os.sysconf("SC_PHYS_PAGES") * page / 1024 ** 3
    except Exception:                                    # noqa: BLE001
        return 0.0, 0.0


_CARD_CACHE: list = [0.0, ("graphics card", 0.0, 0.0)]


def _card_cached(max_age: float = 2.0) -> tuple[str, float, float]:
    """_gpu_info() at most every 2 s (the Queue screen polls; nvidia-smi takes ~0.1-0.3 s). Call off the event loop."""
    now = time.monotonic()
    if now - _CARD_CACHE[0] > max_age:
        _CARD_CACHE[1] = _gpu_info()
        _CARD_CACHE[0] = now
    return _CARD_CACHE[1]


def _figures() -> dict:
    """How full the graphics card and the computer's memory are (GB, one decimal). Off the event loop only."""
    name, free, total = _card_cached()
    rfree, rtotal = _ram()
    return {"card": {"name": name, "used_gb": round(max(0.0, total - free), 1), "total_gb": round(total, 1)},
            "memory": {"used_gb": round(max(0.0, rtotal - rfree), 1), "total_gb": round(rtotal, 1)}}


def job_status(p: dict, emit, cancel):
    from huggingface_hub import scan_cache_dir
    try:
        cache = scan_cache_dir(MODELS / "hub")
        used, repos = cache.size_on_disk, sorted(r.repo_id for r in cache.repos)
        # Only models that are really there (a model_index.json fetched by the edit check is not a model).
        sizes = {r.repo_id: r.size_on_disk for r in cache.repos if r.size_on_disk > 50 * 1024 ** 2}
    except Exception:
        used, repos, sizes = 0, [], {}
    used += _tree_size(COMFY_LORAS) + _tree_size(PICTURES_ADDED) + _tree_size(MODELS / "comfy-vae")   # LoRAs and the moved VAE count too
    for alias, real in BRAIN_ALIASES.items():          # the phone may know a chat model by its alias
        if real in sizes:
            sizes[alias] = sizes[real]
    for phone_id, rid in COMFY_RECIPES.items():        # picture models live as ComfyUI files under other names
        r = CREATE_RECIPES.get(rid)
        if phone_id not in sizes and r and _recipe_ready(r):
            sizes[phone_id] = sum(sizes.get(n, 0) for n in r["needs"]) or 1
    if WAN14_REPO in sizes and WAN_TE_REPO in sizes:
        sizes[WAN14_REPO] += sizes[WAN_TE_REPO]
    sizes.update({brain: _pack_size(pack) for brain, pack in _chat_packs().items()})  # 12-23: the chat models
    name, free_gb, total_gb = _gpu_info()
    ram_free, ram_total = _ram()
    emit({"t": "info", "gpu": name, "vram_free_gb": round(free_gb, 1),
          "vram_total_gb": round(total_gb, 1), "loaded": ENGINE.repo, "models": repos, "model_sizes": sizes,
          "models_gb": round(used / 1024 ** 3, 1), "cap_gb": CAP_GB, "protocol": PROTOCOL,
          "ram_free_gb": round(ram_free, 1), "ram_total_gb": round(ram_total, 1),
          "queue_waiting": len(QUEUE.waiting()), "queue_running": 1 if QUEUE.busy() else 0})


def _clean_model_name(repo: str) -> str:
    """A readable fallback name from a repo id (the phone has its own names for the built-ins)."""
    n = repo.split("/")[-1]
    for junk in ("-GGUF", "-gguf", "_ComfyUI_Repackaged", "_ComfyUI_repackaged", "_repackaged", "-bf16", "-fp16"):
        n = n.replace(junk, "")
    return n.replace("-", " ").replace("_", " ").strip() or repo


def _installed_models() -> list[dict]:
    """One entry per model on this computer: {id (the phone id), name, kind (picture/video/chat/other), repos (the
    hub repos it owns), size (bytes), in_use}. A recipe's parts are grouped under its phone id; a part shared with
    another installed model is never listed as its own model."""
    from huggingface_hub import scan_cache_dir
    try:
        sizes = {r.repo_id: r.size_on_disk for r in scan_cache_dir(MODELS / "hub").repos}
    except Exception:                                    # noqa: BLE001
        sizes = {}
    present = set(sizes)
    out: list[dict] = []
    claimed: set[str] = set()
    comfy_loaded = COMFY.running()
    for phone_id, rid in COMFY_RECIPES.items():          # picture models: parts grouped under the phone id
        r = CREATE_RECIPES.get(rid)
        if not r or not _recipe_ready(r):
            continue
        repos = [n for n in r["needs"] if n in present]
        size = sum(sizes.get(n, 0) for n in repos)
        claimed.update(repos)
        out.append({"id": phone_id, "name": r["name"], "kind": "picture", "repos": repos, "size": size,
                    "in_use": comfy_loaded and rid in COMFY.warmed})
    if WAN14_REPO in present:                             # video: the three Wan repos are one model
        vrepos = [x for x in (WAN14_REPO, WAN_TE_REPO, WAN_EXPLICIT_REPO) if x in present]
        claimed.update(vrepos)
        out.append({"id": WAN14_REPO, "name": "Wan 2.2 14B video", "kind": "video", "repos": vrepos,
                    "size": sum(sizes.get(x, 0) for x in vrepos), "in_use": VIDEO_BUSY.is_set()})
    for repo in sorted(present - claimed):               # chat brains (GGUF weights)
        if any(f.lower().endswith(".gguf") for f, _ in _cached_files(repo)):
            out.append({"id": repo, "name": _clean_model_name(repo), "kind": "chat", "repos": [repo],
                        "size": sizes[repo], "in_use": LLAMA.running() and LLAMA.repo == repo})
            claimed.add(repo)
    for repo in sorted(present - claimed):               # editors, tools and anything else left
        out.append({"id": repo, "name": _clean_model_name(repo), "kind": "other", "repos": [repo],
                    "size": sizes[repo], "in_use": repo in (ENGINE.repo or "")})
    slots = _slots()["slots"]
    for brain, pack in _chat_packs().items():             # 12-23: every file in the basalt model folder
        cfg = _model_settings(pack=pack)
        out.append({"id": brain, "name": brain.split("/", 1)[1].replace("-", " "), "kind": "chat", "repos": [],
                    "size": _pack_size(pack), "in_use": LLAMA.alive() and LLAMA.repo == brain,
                    "stock": cfg["stock"], "efforts": cfg["efforts"], "effort": cfg["effort"],
                    "slots": [s["name"] for s in slots if s["model"] == brain]})
    return out


def job_installed(p: dict, emit, cancel):
    """Every model on this computer the phone's Models screen can remove, one entry per model."""
    emit({"t": "info", "installed": [{"id": m["id"], "name": m["name"], "kind": m["kind"],
                                      "size_gb": round(m["size"] / 1024 ** 3, 1), "in_use": m["in_use"],
                                      **{k: m[k] for k in ("stock", "efforts", "effort", "slots") if m.get(k) is not None}}
                                     for m in _installed_models()]})


def _remove_chat_pack(entry: dict, emit) -> None:
    """12-23 (a fix: Glimmer could not be removed in the app): takes this chat model's
    file and its settings file off the computer, and only those. If it is the one loaded, it is stopped first. The slots
    and the owner's changes stay: putting the file back is all it takes."""
    from huggingface_hub import scan_cache_dir
    pack = _chat_packs()[entry["id"]]
    if LLAMA.alive() and _loaded() == entry["id"]:
        LLAMA.stop()
    if MEMORY.key and MEMORY.key[0] == str(pack):
        MEMORY.empty("stopped")
    freed = 0
    for f in fe.parts(pack) if _gguf(pack) else (pack,):
        size = f.stat().st_size
        for attempt in range(10):                        # Windows lets go of the file a moment after the engine ends
            try:
                f.unlink()
                freed += size
                break
            except PermissionError:
                if attempt == 9:
                    raise UserFacing("That model's file is still held by something on your computer. Try again in a moment.")
                time.sleep(1)
    (pack.parent / (pack.name + ".settings.json")).unlink(missing_ok=True)
    left = scan_cache_dir(MODELS / "hub").size_on_disk + _tree_size(COMFY_LORAS) + _tree_size(PICTURES_ADDED) + _tree_size(MODELS / "comfy-vae")
    emit({"t": "info", "removed": entry["id"], "name": entry["name"], "freed_gb": round(freed / 1024 ** 3, 1),
          "models_gb": round(left / 1024 ** 3, 1), "cap_gb": CAP_GB})


def job_remove_model(p: dict, emit, cancel):
    """Removes one model from the capped folder (the phone's Models screen). Resolves a phone id to the repos the
    model owns, deletes only repos no other installed model still needs, stops ComfyUI first (Windows won't delete
    open files) and unloads the chat model / helper if they held it. Picking it again later downloads it again."""
    from huggingface_hub import scan_cache_dir
    want = p.get("model") or ""
    want_resolved = BRAIN_ALIASES.get(want, want)
    models = _installed_models()
    entry = next((m for m in models if want in (m["id"],) or want_resolved in ([m["id"]] + m["repos"])), None)
    if entry is None:
        raise UserFacing("That model isn't on your computer.")
    if entry["id"] in _chat_packs():
        return _remove_chat_pack(entry, emit)
    if entry["kind"] == "chat" and LLAMA.running() and LLAMA.repo in entry["repos"]:
        raise UserFacing("That chat model is in use right now. Switch to another chat model first, then remove it.")
    if entry["kind"] == "picture" and sum(1 for m in models if m["kind"] == "picture") <= 1:
        raise UserFacing("That's the only picture model on your computer. Add another before removing this one.")
    keep = {rp for m in models if m is not entry for rp in m["repos"]}   # repos another installed model still needs
    to_delete = [rp for rp in entry["repos"] if rp not in keep]
    COMFY.stop()                                         # release ComfyUI's file handles before deleting (Windows)
    COMFY.warmed.clear()
    for rp in to_delete:
        if LLAMA.running() and LLAMA.repo == rp:
            LLAMA.stop()
        if rp in (ENGINE.repo or ""):
            ENGINE.unload()                              # also ends the helper process
    cache = scan_cache_dir(MODELS / "hub")
    freed = 0
    for rp in to_delete:
        hit = next((r for r in cache.repos if r.repo_id == rp), None)
        if hit is None:
            continue
        freed += hit.size_on_disk
        cache.delete_revisions(*[rev.commit_hash for rev in hit.revisions]).execute()
    left = (scan_cache_dir(MODELS / "hub").size_on_disk
            + _tree_size(COMFY_LORAS) + _tree_size(PICTURES_ADDED) + _tree_size(MODELS / "comfy-vae"))
    emit({"t": "info", "removed": entry["id"], "name": entry["name"], "freed_gb": round(freed / 1024 ** 3, 1),
          "models_gb": round(left / 1024 ** 3, 1), "cap_gb": CAP_GB})


_OLD_DEFAULT_PERSONALITY_START = "You are Fixer, my photo-and-everything assistant."
# The texts are brain_agent.PERSONALITY, FORMER and SELF (the owner's own: wording.json);
# default_personality in phone_config.json still wins when he has put his own wording there.
LOOKUP_TOOLS_DEFAULT = "\n".join([
    "You can look things up. When I ask for specifics about the models you use (which ones, files, sizes, speed, what",
    "is loaded right now), about my computer (graphics card, memory, storage, versions, what's running) or about my",
    "phone, never guess and never recite from memory: reply with ONE JSON object and nothing else:",
    "{\"tool\": \"lookup\", \"what\": [\"models\", \"computer\", \"phone\", \"jobs\"]}   (list only what the question needs)",
    "models = every chat, picture, edit and video model and what's loaded now; computer = the PC's hardware and",
    "software; phone = my phone's model, iOS, storage and battery; jobs = the work lined up on the computer.",
    "The facts come back as the next message. Then answer from them in plain words, with the exact figures and as",
    "much detail as I asked for. Don't mention the look-up itself.",
])
_ABOUT_BLOCK = re.compile(r"About you \((?:facts|only when asked).*?(?:\n\n|\Z)", re.S)


def _phone_cfg() -> dict:
    try:
        return sec.load_settings(PHONE_CONFIG)
    except Exception:                                    # noqa: BLE001
        return {}


def _identity_text() -> str:
    return brain_agent.SELF


def _lines(text) -> str:
    """A text as it is compared: one kind of line end, no space around it. Anything but words is none."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip() if isinstance(text, str) else ""


def _default_personality() -> str:
    """PERSONALITY, unless default_personality in phone_config.json holds wording that was never shipped: his own."""
    live = _lines(_phone_cfg().get("default_personality"))
    return live if live and live not in (brain_agent.PERSONALITY, *brain_agent.FORMER) else brain_agent.PERSONALITY


def _personality(sent) -> tuple[str, str]:
    """(the personality for this turn, which kind for the log: default, own, own+default or off), from what the phone
    sent. Nothing: the default. A shipped default, with or without more after it: the current one and the rest. His own
    words: those alone. Empty (the app shows Off): none."""
    default = _default_personality()
    if not isinstance(sent, str):
        return default, "default"
    text = _lines(sent)
    if not text:
        return "", "off"
    if text.startswith(_OLD_DEFAULT_PERSONALITY_START):
        # The first shipped default steered every chat toward pictures; it ran to the first blank line.
        end = text.find("\n\n")
        rest = text[end:] if end >= 0 else ""
    else:
        # longest first; never an empty one, which every text begins with
        shipped = sorted({default, brain_agent.PERSONALITY, *brain_agent.FORMER} - {""}, key=len, reverse=True)
        found = next((s for s in shipped if text.startswith(s) and not text[len(s):len(s) + 1].strip()), None)
        if found is None:
            return text, "own"
        rest = text[len(found):]
    return default + rest, "own+default" if rest.strip() else "default"


def _without_meta(p: dict) -> dict:
    """The phone attaches an "About you" block (where it runs, the encryption...) to every turn, and models recited it
    ("I'm an AI assistant running directly on your home computer..."). The server swaps that block for brain_agent.SELF, and settles the personality (_personality)."""
    sent = p.get("instructions")
    if not isinstance(sent, str) and p.get("personality") == "":
        sent = ""                                        # Off, with nothing else for the phone to send
    text = _personality(sent)[0]
    ident = _identity_text()
    if _ABOUT_BLOCK.search(text):
        text = _ABOUT_BLOCK.sub(lambda m: ident + "\n\n", text, count=1)
    else:
        text = (text + "\n\n" + ident) if text.strip() else ident
    text = text.strip()
    return p if text == (p.get("instructions") or "") else {**p, "instructions": text}


LAST_BRAIN = MOE_BRAIN            # the chat model the phone last used (main() sets the real one); a warm-up loads this
LAST_SPEED: dict = {}             # the brain's last measured speed (tok/s), kept in memory only


# ---------------------------------------------------------------- the look-up tool (11-17)
# The brain answers {"tool": "lookup", "what": [...]}; the PC gathers the facts live (nothing stored), adds them as a
# message and the brain answers again. The JSON never reaches the phone: text that starts like a look-up is held back.

LOOKUP_ROUNDS = 2
LOOKUP_FAIL_TEXT = "I couldn't pull that up just now. Ask me again in a moment."
_LOOKUP_HEAD = '{"tool":"lookup"'
_TOPIC_WORDS = {"model": "models", "models": "models", "brain": "models", "ai": "models", "llm": "models",
                "computer": "computer", "pc": "computer", "gpu": "computer", "hardware": "computer",
                "system": "computer", "desktop": "computer", "machine": "computer",
                "phone": "phone", "iphone": "phone", "device": "phone",
                "job": "jobs", "jobs": "jobs", "queue": "jobs", "line": "jobs",
                "yourself": "yourself", "self": "yourself", "fixer": "yourself",
                "settings": "settings", "setting": "settings", "options": "settings", "effort": "settings",
                "thinking": "settings", "mode": "settings", "speed": "speed", "timing": "speed",
                "clock": "clock", "time": "clock", "date": "clock"}


def _lookup_topics(what) -> list[str]:
    items = [what] if isinstance(what, str) else list(what) if isinstance(what, (list, tuple)) else []
    out: list[str] = []
    for w in items:
        t = _TOPIC_WORDS.get(str(w).strip().lower())
        if t and t not in out:
            out.append(t)
    return out or ["models", "computer", "phone", "jobs"]


def _parse_lookup(raw: str) -> dict | None:
    """The look-up request in `raw`, or None when it isn't one."""
    s = (raw or "").strip()
    try:
        obj = json.loads(s)
    except ValueError:
        try:
            obj, _ = json.JSONDecoder().raw_decode(s)
        except ValueError:
            return None
    if isinstance(obj, dict) and str(obj.get("tool", "")).lower() == "lookup":
        return {"what": _lookup_topics(obj.get("what"))}
    return None


class _LookupGate:
    """Sits between the model's stream and the phone. Text that starts with {"tool": "lookup" is held back until the
    reply ends; any other text (plain answers, photo and queue JSON) is released as soon as it can't be one, in the
    same pieces as before. Other frames (status, thought) pass straight through."""

    def __init__(self, emit, allow: bool = True):
        self.emit, self.allow = emit, allow
        self.buf = ""
        self.mode: str | None = None          # None = undecided, "pass", "hold"
        self.raw = ""                         # what a held reply said

    def frame(self, f: dict):
        if f.get("t") != "text":
            self.emit(f)
            return
        v = f.get("v") or ""
        if self.mode == "pass":
            self.emit(f)
            return
        self.buf += v
        if self.mode is None:
            s = self.buf.lstrip()
            if not s:
                return
            fenced = s.startswith("```")
            if fenced:
                # A reply that opens with a code fence (```json): wait for the end of the fence line, then judge what
                # follows it. A look-up request inside the fence is held and run like a bare one.
                nl = s.find("\n")
                if nl < 0:
                    return
                s = s[nl + 1:].lstrip()
                if not s:
                    return
            if not s.startswith("{"):
                self._release()
                return
            compact = re.sub(r"\s+", "", s)
            if compact.startswith(_LOOKUP_HEAD):
                self.mode = "hold"
                if fenced:
                    self.buf = s                      # the fence is not part of the request
            elif not _LOOKUP_HEAD.startswith(compact):
                self._release()

    def _release(self):
        self.mode = "pass"
        b, self.buf = self.buf, ""
        if b:
            self.emit({"t": "text", "v": b})

    def finish(self) -> dict | None:
        """Call when the reply is over: the look-up it asked for, or None (anything held is then released)."""
        if self.mode == "hold":
            self.raw, self.buf = self.buf, ""
            req = _parse_lookup(self.raw) if self.allow else None
            if req is None:
                self.emit({"t": "text", "v": LOOKUP_FAIL_TEXT})
            return req
        if self.mode is None and self.buf.strip():
            self._release()
        return None


def _lookup_message(facts: str) -> str:
    return ("(Look-up result, added automatically, not part of my message. Answer my question from it in plain words "
            "with the exact figures, no JSON, and don't mention the look-up.)\n" + facts)


def _alike(a: str, b: str) -> float:
    """How much two replies say the same words, 0 to 1 (runs of three words)."""
    def runs(text):
        words = text.lower().split()
        return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}
    x, y = runs(a), runs(b)
    if not x or not y:
        return float(a.lower().split() == b.lower().split())
    return 2 * len(x & y) / (len(x) + len(y))


def _log_turn(p: dict, reply: str, tools: list[str], rounds: int, skills=()) -> None:
    """One line per chat turn, so a repeating or runaway model shows in the log. Never any of the chat's words."""
    try:
        before = next((m.get("text") or "" for m in reversed(p.get("messages") or []) if m.get("role") == "assistant"), "")
        log.info("chat turn: model=%s effort=%s thought=%d reply=%d tools=%s rounds=%d alike=%.2f voice=%s skills=%s",
                 _answering() or "none", _effort(_turn_asks(p), _model_settings()),
                 len("".join(p.get("_thought") or [])), len(reply), ",".join(tools) or "none", rounds, _alike(reply, before),
                 p.get("_voice") or "-", ",".join(skills) or "none")
    except Exception as e:                               # noqa: BLE001 - a log line never costs an answer
        log.warning("chat turn not logged: %s", e.__class__.__name__)


def _chat_llama(p: dict, emit, cancel, port: int):
    """One answer, with up to LOOKUP_ROUNDS look-ups on the way (each: the brain asks, the PC gathers, it answers again)."""
    msgs = list(p.get("messages") or [])
    said: list[str] = []
    asked, p = p, {**p, "_thought": [], "_sent": {}}

    def heard(frame):
        if frame.get("t") == "text":
            said.append(frame["v"])
        emit(frame)

    for rnd in range(LOOKUP_ROUNDS + 1):
        gate = _LookupGate(heard, allow=rnd < LOOKUP_ROUNDS)
        _chat_llama_once({**p, "messages": msgs}, gate.frame, cancel, port)
        req = gate.finish()
        if req is None or cancel.is_set():
            _log_turn({**asked, "_thought": p["_thought"]}, "".join(said), [], 1)
            return
        emit({"t": "status", "v": "Looking that up…"})
        try:
            facts = lookup_facts(req["what"], p)
        except Exception:                                # noqa: BLE001
            facts = "The look-up failed; say so briefly and don't guess."
        msgs = msgs + [{"role": "assistant", "text": gate.raw.strip()},
                       {"role": "user", "text": _lookup_message(facts)}]


def _run_text(args: list[str], timeout: float = 8) -> str:
    """A command's output as text ("" on any failure). Its own function so the checks can fake it."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return ((r.stdout or "") + (r.stderr or "")).strip()
    except Exception:                                    # noqa: BLE001
        return ""


def _safe(fn) -> bool:
    try:
        return bool(fn())
    except Exception:                                    # noqa: BLE001
        return False


def _gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f} GB"


def _tree_size(path: Path | None) -> int:
    if path is None or not path.exists():
        return 0
    total = 0
    for f in path.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def _proc_ram_gb(pid: int | None) -> float | None:
    """Working-set memory of one process in GB (Windows, ctypes only)."""
    if not pid or sys.platform != "win32":
        return None
    try:
        import ctypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return None
        try:
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            if not k.K32GetProcessMemoryInfo(ctypes.c_void_p(h), ctypes.byref(pmc), pmc.cb):
                return None
            return pmc.WorkingSetSize / 1024 ** 3
        finally:
            k.CloseHandle(ctypes.c_void_p(h))
    except Exception:                                    # noqa: BLE001
        return None


def _card_by_process() -> dict[int, float]:
    """pid -> graphics memory in GB, for what the driver reports (empty when it won't say per process)."""
    out: dict[int, float] = {}
    for line in _run_text(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"]).splitlines():
        try:
            pid, mb = [x.strip() for x in line.split(",")[:2]]
            out[int(pid)] = float(mb) / 1024
        except ValueError:
            continue
    return out


def _held_facts() -> list[str]:
    """What the chat and picture engines each hold, for the computer's look-up."""
    by_pid = _card_by_process()

    def share(pid) -> str:
        bits = []
        if pid and pid in by_pid:
            bits.append(f"{by_pid[pid]:.1f} GB on the card")
        ram = _proc_ram_gb(pid)
        if ram is not None:
            bits.append(f"{ram:.1f} GB in memory")
        return ", ".join(bits)

    L = []
    if LLAMA.alive():
        sh = share(LLAMA.proc.pid if LLAMA.proc else None)
        L.append(f"- the chat brain holds: {sh or ('about %.1f GB on the card' % LLAMA.card_gb if LLAMA.card_gb else 'figures not available')}")
    if COMFY.running() and COMFY.proc:
        sh = share(COMFY.proc.pid)
        if sh:
            L.append(f"- the picture/video engine holds: {sh}")
    return L


def _models_facts(slot: str = "") -> str:
    L: list[str] = []
    # chat brain
    repo = LLAMA.repo if LLAMA.alive() else None
    L.append("CHAT BRAIN")
    L.append(f"- model: {_brain_name()}, made by {_brain_maker()}; it runs entirely on this computer. It is not "
             "Claude, ChatGPT or any online service")
    if slot:
        L.append(f'- answers for: the owner\'s "{slot}" slot')
    found = _basalt_files()                              # 12-23: read from what is really loaded, never a saved name
    if found:
        L.append(f"- model file: {found[1].name} ({_gb(_pack_size(found[1]))})")
        L.append(f"- engine: {_engine_kind(found[1])} ({found[0].parents[1].name})")
        if _gguf(found[1]):
            L.append(f"- {fe.lacks(fe.facts(found[1]))}")
    L.append(f"- context window: {_chat_ctx()} tokens")
    if repo:
        L.append(f"- state: {LLAMA.state()}; sees photos: {'yes' if LLAMA.vision else 'no'}; "
                 f"{'asleep in memory, off the card until the next message' if LLAMA.asleep else 'running on the processor only' if not LLAMA.on_gpu else 'dense, whole model on the card' if _dense() else 'mixture of experts, expert weights kept in system memory, the rest on the card'}"
                 + (f"; run from memory in Ubuntu, drafter {'on' if LLAMA.drafter else 'off: no room on the card'}"
                    if getattr(LLAMA, "linux", False) else ""))
    else:
        L.append(f"- state: {LLAMA.state()} (not loaded right now)")
    # pictures and edits
    L.append("PICTURE AND EDIT MODELS (recipes on this computer; ready = files are downloaded)")
    for rid, r in CREATE_RECIPES.items():
        try:
            ready = _recipe_ready(r)
        except Exception:                                # noqa: BLE001
            ready = False
        d = r.get("defaults", {})
        size = sum(_tree_size(_snapshot(n)) for n in r.get("needs", []))
        L.append(f"- {r['name']} (id {rid}, {'ready' if ready else 'NOT downloaded'}): repos {', '.join(r.get('needs', []))}"
                 f"{'; file ' + r['file'][1] if r.get('file') else ''}; {d.get('steps', '?')} steps, guidance {d.get('cfg', '?')}, "
                 f"sampler {d.get('sampler', '?')}; all its parts {_gb(size)} on disk (some parts are shared with other recipes); {r.get('note', '')}")
    lora = _qwen21_lora()
    L.append(f"- photo edits: Qwen-Image-Edit 2511 Lightning ({QWEN_EDIT_REPO}, 4 steps) for ordinary edits; "
             f"Qwen-Rapid-AIO NSFW ({QWEN_AIO_REPO}/{_aio()[0]}) for explicit ones; text reader and VAE from {QWEN_BASE_REPO}. "
             f"On this computer: {'switched on' if QWEN_EDIT_ON else 'switched off'}. {QWEN21_NAME} also edits when chosen "
             f"(the same model as its pictures, so nothing reloads between a picture and its edit): "
             f"{'ready' if _safe(_qwen21_ready) else 'not all downloaded'}")
    L.append(f"- explicit add-on for {QWEN21_NAME}: {_tune_text('qwen21_explicit_lora', QWEN21_LORA_FILE)} "
             f"({'on this computer' if lora else 'not downloaded'}"
             f"{', strength %g' % lora[1] if lora else ''}); loaded only when asked for, never changes your words")
    L.append("VIDEO")
    L.append(f"- Wan 2.2 14B image-to-video, 4-step Lightning, fp8 ({WAN14_REPO}), text reader from {WAN_TE_REPO}, "
             f"{WAN14_AREA} pixels per frame at {WAN14_FPS} fps; explicit-motion add-on {WAN_EXPLICIT_REPO}; "
             f"files {'downloaded' if _safe(_wan14_ready) else 'not all downloaded'}; fallback {DEFAULT_VIDEO}")
    L.append("TOOLS")
    L.append(f"- cut-out: {CUT_GENERAL} (objects) and {CUT_SOFT} (people, fur, hair); upscaler: {UPSCALER[0]} / {UPSCALER[1]}, "
             f"longest side up to {UPSCALE_MAX}px")
    # loaded now
    L.append("LOADED RIGHT NOW")
    L.append(f"- chat brain: {'yes' if repo else 'no'}")
    comfy = COMFY.running()
    L.append(f"- picture/video engine (ComfyUI): {'running' if comfy else 'not running'}"
             f"{'; models stay loaded until idle unload' if comfy else ''}")
    other = ENGINE.repo if ENGINE.repo and ENGINE.repo != LLAMA.repo else None
    wrk = _worker_loaded()
    L.append(f"- helper process: {wrk or 'none loaded'}{'; other: ' + other if other and other != wrk else ''}")
    try:
        from huggingface_hub import scan_cache_dir
        L.append(f"- downloaded model folder: {_gb(scan_cache_dir(MODELS / 'hub').size_on_disk)} of the {CAP_GB:g} GB allowed")
    except Exception:                                    # noqa: BLE001
        L.append(f"- downloaded model folder: size not available (limit {CAP_GB:g} GB)")
    return "\n".join(L)


def _computer_facts() -> str:
    import platform
    import shutil
    L = ["COMPUTER"]
    name, free_gb, total_gb = _card_cached()
    drv = _run_text(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"]).splitlines()
    L.append(f"- graphics card: {name}{', driver ' + drv[0].strip() if drv else ''}; memory {max(0.0, total_gb - free_gb):.1f} of {total_gb:.1f} GB in use")
    cpu = ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except Exception:                                    # noqa: BLE001
        cpu = platform.processor()
    L.append(f"- processor: {cpu or 'unknown'}, {os.cpu_count()} threads")
    rfree, rtotal = _ram()
    L.append(f"- memory: {max(0.0, rtotal - rfree):.1f} of {rtotal:.1f} GB in use ({rfree:.1f} GB available)")
    try:
        du = shutil.disk_usage(ROOT)
        L.append(f"- disk holding Fixer's files: {_gb(du.free)} free of {_gb(du.total)}")
    except OSError:
        pass
    L.append(f"- Windows: {platform.platform()} (build {platform.version()})")
    try:
        if sys.platform == "win32":
            import ctypes
            tick = ctypes.windll.kernel32.GetTickCount64
            tick.restype = ctypes.c_ulonglong            # 64-bit: ctypes reads it as a 32-bit int by default (negative after 24.8 days)
            ms = tick()
            L.append(f"- up for {ms // 3600000} h {ms // 60000 % 60} min")
    except Exception:                                    # noqa: BLE001
        pass
    found = _basalt_files()
    L.append(f"- chat engine: {found[0].parents[1].name if found else 'not installed'}")
    cv = ""
    try:
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", (COMFY_DIR / "comfyui_version.py").read_text(encoding="utf-8"))
        cv = m.group(1) if m else ""
    except Exception:                                    # noqa: BLE001
        pass
    L.append(f"- ComfyUI (picture and video engine): {cv or 'version not available'}; Python {platform.python_version()}")
    run = []
    if LLAMA.alive():
        run.append("chat brain")
    if COMFY.running():
        run.append("ComfyUI")
    if _worker_alive():
        run.append("helper process")
    if VIDEO_BUSY.is_set():
        run.append("a video render")
    L.append(f"- running: {', '.join(run) or 'nothing of Fixer'}; chat state {LLAMA.state()}")
    L.extend(_held_facts())
    return "\n".join(L)


def _phone_facts(device) -> str:
    if not isinstance(device, dict) or not device:
        return ("PHONE\n- This version of the app doesn't send phone details to the computer yet. Tell the owner "
                "the next app update adds it.")
    labels = [("model", "phone model"), ("ios", "iOS"), ("storage_free_gb", "free storage (GB)"),
              ("storage_total_gb", "total storage (GB)"), ("battery", "battery level"),
              ("battery_state", "battery state"), ("low_power", "low power mode"), ("app_version", "app version"),
              ("app_build", "app build"), ("thermal", "temperature state")]
    L = ["PHONE (sent by the app with this message)"]
    seen = set()
    for k, label in labels:
        if k in device:
            v = device[k]
            if k == "battery" and isinstance(v, (int, float)) and 0 <= v <= 1:
                v = f"{round(v * 100)}%"
            L.append(f"- {label}: {v}")
            seen.add(k)
    for k, v in device.items():
        if k not in seen:
            L.append(f"- {k}: {v}")
    return "\n".join(L)


def _jobs_facts(p: dict) -> str:
    note = _queue_note(p.get("_queue") or [], p.get("slot"), _figures, LLAMA.paused_for is not None)
    out = "JOBS\n" + (note or "- nothing is running, waiting or finished on the computer")
    recent = _recent_jobs_facts(10, (_phone_of(p), _mode_of(p)))
    return out + ("\n" + "\n".join(recent) if recent else "")


def _clock_facts() -> str:
    import datetime
    now = datetime.datetime.now()
    return f"CLOCK\n- now: {now:%A} {now.day} {now:%B %Y}, {now:%H:%M} (this computer's clock)"


def _speed_add(p: dict, model_s: float = 0.0, first_at: float | None = None, rounds: int = 0, tools=(),
               stopped: bool = False, failed: bool = False) -> None:
    """One answer's timing, for the look-up: numbers, the model's and the tools' names, never words. A failure to record
    never costs the answer."""
    try:
        p["_timed"] = True
        slot = str(p.get("slot") or "chat")
        if slot == "fixer_probe":                        # the test after a self-update is no chat of mine
            return
        now = time.monotonic()
        began, ready = p.get("_began"), p.get("_ready")
        began = began if began is not None else ready if ready is not None else now
        SPEED.append({"slot": slot, "at": time.strftime("%H:%M"), "model": (_answering() or "none").split("/")[-1],
                      "effort": _effort(_turn_asks(p), _model_settings()), "whole_s": now - began,
                      "ready_s": None if ready is None else ready - began,
                      "first_word_s": None if first_at is None else first_at - began, "model_s": model_s,
                      "rounds": rounds, "tools": list(tools), "tok_s": LAST_SPEED.get("tok_s") if rounds else None,
                      "stopped": stopped, "failed": failed})
    except Exception as e:                               # noqa: BLE001
        log.warning("answer not timed: %s", e.__class__.__name__)


def _speed_facts(slot: str, room=None, new: bool = False) -> str:
    """This chat's last five answers, newest first, then what this session's picture and video jobs took."""
    rows = [r for r in list(SPEED) if r["slot"] == slot][-5:]
    L = ["SPEED (answers in this chat, newest first)"]
    for r in reversed(rows):
        bits = [f"{r['whole_s']:.1f} s in all"]
        if r["failed"]:
            bits.insert(0, "FAILED")
        if r["stopped"]:
            bits.insert(0, "stopped before the end")
        bits.append("no words reached the phone" if r["first_word_s"] is None else f"first word after {r['first_word_s']:.1f} s")
        if r["ready_s"] is None:
            bits.append("never got as far as the model")
        else:
            bits.append(f"getting the model ready {r['ready_s']:.1f} s")
            bits.append(f"writing and thinking {r['model_s']:.1f} s")
            bits.append(f"the rest (tools and waiting) {max(0.0, r['whole_s'] - r['ready_s'] - r['model_s']):.1f} s")
        if r["tok_s"]:
            bits.append(f"{r['tok_s']} tokens a second")
        bits.append(f"model {r['model']}, effort {r['effort']}")
        bits.append("tools: " + (", ".join(r["tools"]) or "none"))
        L.append(f"- at {r['at']}: " + "; ".join(bits))
    if not rows:
        L.append("My message now is the first one in this chat: there is no earlier answer here, so none was slow or fast. "
                 "Answers in my other chats are not known here." if new else
                 "No answer in this chat has been timed since I started.")
    L.append("Not recorded: the phone, the network, anything before I was last started.")
    return "\n".join(L + _measured_speed_facts(room))


_LEVELS = {"xhigh": "Extra High"}                        # as the app writes them (ChatModels.effortLabel)
_SAMPLING_NAMES = {"temperature": "Creativity", "top_p": "Word Variety", "top_k": "Words Considered", "min_p": "Unlikely Words",
                   "presence_penalty": "New Topics", "frequency_penalty": "Common Repeats", "repetition_penalty": "Repetition",
                   "penalty_last_n": "Repeat Range"}     # ...ChatModelsScreen


def _effort_fact(p: dict) -> str:
    """The effort and thinking of this answer, as the engine was told, and where the level came from."""
    cfg, asks, sent = _model_settings(), _turn_asks(p), p.get("_sent") or {}
    name = lambda level: _LEVELS.get(level, str(level).capitalize())  # noqa: E731
    wanted = _effort(asks, cfg)
    level = sent.get("effort") or wanted
    if level == "off":
        thinks = "no thinking for this answer"
    elif "off" in cfg["efforts"]:
        thinks = "thinking is on for this answer"
    else:
        thinks = "thinking is on for this answer; this model can't switch it off"
    if level != wanted:
        why = "lowered by the computer: the first try thought and then said nothing"
    elif asks.get("effort") != p.get("effort") or asks.get("think") != p.get("think"):
        why = "the lowest one, because this message is about a photo"
    elif p.get("effort") in cfg["efforts"]:
        why = "sent by the app with this message, as Effort is set in Options"
    elif p.get("think"):
        why = "the app only said Think is on, so it is this model's usual level"
    else:
        why = "the app asked for no thinking or named no level, so it is this model's lowest"
    out = f"- Effort: {name(level)} ({thinks}). {why[0].upper()}{why[1:]}"
    out += (f". This model's levels: {', '.join(map(name, cfg['efforts']))}; its usual one is {name(cfg['effort'])}, "
            + ("chosen by the owner in its settings" if "effort" in cfg["owner"] else "its default"))
    if (most := sent.get("reasoning_budget_tokens")) is not None:
        out += (f". The start of this long chat still says {name(sent.get('opening'))}, so that it isn't read again; what counts now "
                f"is {name(level)}, kept to by a limit of {most} tokens of thinking")
    return out


def _settings_facts(p: dict) -> str:
    """Every setting this answer runs under, named as the app names it. Only what the request and the server hold: a value
    that isn't known is said to be. No keys, paths, instruction texts or add-on names."""
    sent, keeps, unread = p.get("_sent") or {}, p.get("_keeps") or {}, "not known for this answer"
    on = lambda v: "On" if v else "Off"  # noqa: E731
    said = lambda key: on(p[key]) if isinstance(p.get(key), bool) else "the app didn't say"  # noqa: E731

    def mode():
        level = "the app didn't say" if not isinstance(p.get("safe"), bool) else on(not p["safe"])
        return f"- Mode: {p.get('_for') or _mode_of(p).title()}; 18+: {level}"

    def model():
        found = _basalt_files()
        return (f"- Model: {_brain_name()}, made by {_brain_maker()}; engine: {_engine_kind()} "
                f"({found[0].parents[1].name if found else 'version not known'}); sees photos: {'yes' if LLAMA.vision else 'no'}")

    def card():
        repo = _answering()
        beside = ("goes off the graphics card while a picture is made" if _leaves_card(repo)
                  else "stays loaded and shares the graphics card while a picture is made")
        return f"- Loaded: {'asleep' if LLAMA.asleep else LLAMA.state()}; it {beside}"

    def context():
        window = f"- Conversation Memory (context window): {sent.get('context') or _chat_ctx()} tokens; "
        if sent.get("used") is None:
            return window + "how much this chat uses is " + unread
        return window + f"this chat fills {sent['used']} of them ({'counted by the engine' if sent['exact'] else 'an estimate'})"

    def room():
        return f"- Room for this reply, thinking included: {sent.get('max_tokens', unread)}" + (" tokens" if "max_tokens" in sent else "")

    def sampling():
        vals = [f"{_SAMPLING_NAMES[k]} ({k}) {sent[k]:g}" for k in SAMPLING if k in sent]
        return "- Sampling, as sent to the engine: " + (", ".join(vals) + "; the rest is the engine's own" if vals else unread)

    def memory():
        if not keeps:
            return "- Memory: " + unread
        if not keeps["on"]:
            return f"- Memory: Off, or not sent by the app; notes on this computer (casebook): {on(keeps['casebook'])}"
        return (f"- Memory: {'On, but locked' if keeps['locked'] else 'On'}; Save Automatically: {on(keeps['auto'])}; "
                f"notes on this computer (casebook): {on(keeps['casebook'])}")

    def voice():
        if not SPEAKER.available():
            return "- Voice: not available, no speaker is installed on this computer"
        speech = _speech()
        row = next((v for v in _voice_rows() if v["id"] == speech["voice"]), None)
        return f"- Voice: {row['name'] if row else 'none'}; replies are read aloud in voice mode and when Speak is tapped under an answer"

    def pictures():
        L, missing = [], []
        o = p.get("options") if isinstance(p.get("options"), dict) else p    # 12-25: a chat message carries them here
        choice = o.get("model_choice")
        if not isinstance(choice, str) or not choice:
            missing.append("Picture Model")
        elif choice == "auto":
            L.append("- Picture Model: Auto")
        else:
            r = CREATE_RECIPES.get(choice)
            L.append("- Picture Model: " + (r["name"] if r else "one this computer doesn't know"))
        for key, label in (("enhance", "Enhance Prompt"), ("check", "Match Prompt"), ("faces", "Sharpen Faces")):
            if isinstance(o.get(key), bool):
                L.append(f"- {label}: {on(o[key])}")
            else:
                missing.append(label)
        if missing:
            L.append(f"- {', '.join(missing)}: not known here. The app sends {'these' if len(missing) > 1 else 'this'} with each "
                     "picture it asks for, not with a chat message")
        L.append(f"- Exact Wording: {said('exact_words')}; Auto-Fix Pictures: {on('carry' in (p.get('caps') or []))}")
        return "\n".join(L)

    def tools():
        if "tools" not in sent:
            return "- Tools offered for this answer: " + unread
        return f"- Tools offered for this answer ({len(sent['tools'])}): {', '.join(sent['tools']) or 'none'}"

    L = ["SETTINGS (what this answer runs under, read from the computer; names as in the app)"]
    for label, line in (("Effort", lambda: _effort_fact(p)), ("Mode", mode), ("Model", model), ("Loaded", card),
                        ("Conversation Memory", context), ("Room for this reply", room), ("Sampling", sampling),
                        ("Memory", memory), ("Skills", lambda: f"- Skills switched on: {keeps.get('skills', unread)}"),
                        ("Voice", voice), ("Pictures", pictures), ("Tools", tools)):
        try:
            L.append(line())
        except Exception:                                # noqa: BLE001 - one that fails never hides the others
            L.append(f"- {label}: couldn't be read right now")
    return "\n".join(L)


def lookup_facts(topics: list[str], p: dict) -> str:
    """The facts for a look-up, gathered live and kept nowhere. A topic that fails says so instead of guessing."""
    sent = p.get("messages")                             # not said (None): not known, so not claimed
    new = isinstance(sent, list) and not any(isinstance(m, dict) and m.get("role") == "assistant" for m in sent)
    get = {"yourself": lambda: "YOURSELF\n" + _about(p.get("_for") or "") + "\n" + _effort_fact(p),
           "settings": lambda: _settings_facts(p),
           "speed": lambda: _speed_facts(str(p.get("slot") or "chat"), (_phone_of(p), _mode_of(p)), new),
           "models": lambda: _models_facts(p.get("_for") or ""), "computer": lambda: _computer_facts(),
           "phone": lambda: _phone_facts(p.get("device")), "clock": _clock_facts, "jobs": lambda: _jobs_facts(p)}
    parts = []
    for t in topics:
        try:
            parts.append(get.get(t, get["jobs"])())
        except Exception:                                # noqa: BLE001
            parts.append(t.upper() + "\n- couldn't be read right now")
    return "\n\n".join(parts)


# 12-25: every answer that is running, by chat, so deleting a chat stops the one being written in it.
ANSWERS: dict[str, list[dict]] = {}                      # chat -> [{"cancel", "done", "phone"}]
ANSWERS_LOCK = threading.Lock()


def _answer_begins(chat: str, cancel, phone: str) -> dict:
    with ANSWERS_LOCK:
        if brain_memory.RECORDS.deleted(chat):           # a request that arrives late makes no new record
            raise UserFacing("This chat was deleted.")
        entry = {"cancel": cancel, "done": threading.Event(), "phone": phone}
        ANSWERS.setdefault(chat, []).append(entry)
    return entry


def _answer_ends(chat: str, entry: dict) -> None:
    with ANSWERS_LOCK:
        running = ANSWERS.get(chat, [])
        if entry in running:
            running.remove(entry)
        if not running:
            ANSWERS.pop(chat, None)
    entry["done"].set()


def _stop_answers(chats=None, phone: str = "") -> list[tuple[str, dict]]:
    """Deleted chats (None: all): their records take nothing more and their running answers are told to stop."""
    out = []
    with ANSWERS_LOCK:
        if chats is None:
            brain_memory.RECORDS.clear()
        for chat in list(ANSWERS) if chats is None else chats:
            brain_memory.RECORDS.kill(chat)
            for e in ANSWERS.get(chat, []):
                if not phone or not e["phone"] or e["phone"] == phone:
                    e["cancel"].set()
                    out.append((chat, e))
    return out


def _take_keys(p: dict) -> dict[str, bytes]:
    """The phone's keys, out of the request before anything copies or keeps it: {mode: 32 bytes}. Never stored, never logged."""
    p.pop("_opened", None)                               # ours alone
    brain_memory.RECORDS.undo_days = max(1.0, _tune("casebook_undo_days", 30))      # before any book is opened with one
    said, out = p.pop("vault", None), {}
    for room, key in list(said.items())[:20] if isinstance(said, dict) and _tune("chat_record", 1) >= 1 else ():
        try:
            raw = base64.b64decode(key + "=" * (-len(key) % 4), altchars=b"-_", validate=True)
        except (TypeError, ValueError):
            continue
        # Default's room opens with Default's key alone: an app that takes Code for a room of its own has another key for it
        if len(raw) == 32 and (_room_named(room) != brain_memory.DEFAULT or brain_memory.mode_key(room) == brain_memory.DEFAULT):
            out[_room_named(room)] = raw
    return out


def job_casebook(p: dict, emit, cancel):
    """The casebook of the mode the phone is in: {"action": "list"|"open"|"undo"|"remove", "mode", "vault", "id", "lines", "change"}.
    Every one answers with the whole list, and with the entry named by "id". Only that mode's key is used, and nothing is logged."""
    action, keys = p.get("action") or "list", _take_keys(p)
    if action not in ("list", "open", "undo", "remove"):
        raise UserFacing("Your computer doesn't know that request.")
    mode = _room_named(p["mode"]) if _says_mode(p) else ""
    out = {"mode": mode, "state": "locked", "entries": [], "changes": []}
    if mode in keys:
        try:
            out = {"mode": mode, "state": "open",
                   **brain_memory.RECORDS.on_phone(keys[mode], mode, action, p.get("id"), p.get("lines"), p.get("change"))}
        except brain_memory._No as e:
            raise UserFacing(str(e))
        except ValueError:                               # both copies damaged, or a later version's: nothing is written over them
            pass
        except (OSError, RuntimeError):
            raise UserFacing("Your computer couldn't open the casebook just now. Nothing was changed. Try again.")
    emit({"t": "info", "casebook": out})


def _from_record(p: dict, chat: str, keys: dict, emit) -> bool:
    """Opens the chat's record with the phone's key, and puts back the messages a short request left out. False: the record
    can't stand for them, and the phone is asked for the whole chat."""
    check = p.pop("check", None)
    if isinstance(p.get("carry"), dict) or not (keys or isinstance(check, dict)):
        return True                                      # (a turn that goes on has its record already)
    rec = None
    if _tune("chat_record", 1) >= 1 and str(p.get("slot")).count(":") == 1:
        rec = brain_memory.RECORDS.enter(chat, _mode_of(p), _phone_of(p), _mode_of(p) != brain_memory.DEFAULT, keys)
    if isinstance(check, dict):
        all_of_it = brain_memory.RECORDS.whole(rec, check, p.get("messages") or []) if rec else None
        log.info("short request: %s", "agrees" if all_of_it else "the whole chat is asked for")
        if all_of_it is None:
            emit({"t": "info", "record": {"need": "all"}})
            return False
        p["messages"] = all_of_it
    p["_opened"] = bool(rec and rec.key)
    emit({"t": "info", "record": {"sealed": p["_opened"]}})
    return True


def _keep_record(chat: str) -> None:
    rec = brain_memory.RECORDS.chats.get(chat)
    try:
        if rec:
            brain_memory.RECORDS.save(rec)
    except Exception as e:                               # noqa: BLE001 - it is still in memory
        log.warning("a chat's record was not written: %s", e.__class__.__name__)


def job_chat(p: dict, emit, cancel):
    _filing_stop()
    keys = _take_keys(p)                                 # 12-25: first of all
    _enter_room(p, keys)                                 # 12-25: before anything reads the chat
    if keys:                                             # what chats that are gone, or went up, left in a sealed mode's casebook
        brain_memory.RECORDS.settle(keys)
    chat = _chat_of(p.get("slot")).casefold()
    if not chat.startswith("chat:"):
        return _chat_turn(p, emit, cancel)
    entry = _answer_begins(chat, cancel, _phone_of(p))
    try:
        return _chat_turn(p, emit, cancel) if _from_record(p, chat, keys, emit) else None
    finally:
        _keep_record(chat)                               # before it counts as ended: deleting the chat waits for that
        _answer_ends(chat, entry)


def _agent_frame(p: dict) -> dict:
    """The model has real tools. "steps": what the answer does comes as steps, so the phone reads none out of the status lines."""
    return {"t": "agent", **({"steps": True} if "steps" in (p.get("caps") or []) else {})}


def _chat_turn(p: dict, emit, cancel):
    global LAST_BRAIN
    p["_queue"] = _jobs_for(p)                           # the line is cut down to what this room may know
    # First, before any words are looked at: a carry has none of mine, so it can never be an old "approve" or "undo" again.
    if isinstance(p.get("carry"), dict):
        return _chat_carry(p, emit, cancel)
    _carry_drop(str(p.get("slot") or "chat"))            # my new message wins over going on with the last one
    began = time.monotonic()                             # for the speed readings
    as_sent = p
    as_sent.pop("_approved", None)                       # only ever set just below, by his own yes
    # 12-23: the owner's own words that are acted on before any model runs (fixer_yes.owner_said): the brake on a
    # self-update, which must work when the model an update left behind no longer does, and his yes or no to something
    # he was asked to approve (an install written after outside text, packages, a service), which no model may give.
    mine = next((m.get("text") or "" for m in reversed(as_sent.get("messages") or [])
                 if isinstance(m, dict) and m.get("role") != "assistant"), "")
    # 12-25: whatever asked, it is the question he was shown last that a yes or no answers, and only that one
    asked_by = _yes_sources(as_sent, emit, cancel)
    voice_last = max((a["at"] for a in asked_by[1].open()), default=0) >= max((a["at"] for s in asked_by for a in s.open()), default=0)
    said = fixer_yes.owner_said(mine, emit, asked_by, lambda _: bool(fixer_self.undo_now(emit)))
    if said is True:
        _ask_frame(as_sent, emit, cancel, 0)             # another one may be open still
        return
    if not said and not fixer_yes.answers(mine) and voice_last:      # the name of one of several voices, or a longer yes
        _voice_answer(mine, as_sent.get("slot"))
    if isinstance(said, str):                            # his yes, and the answer carries on as one he approved
        msgs = [dict(m) if isinstance(m, dict) else m for m in as_sent.get("messages") or []]
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("role") != "assistant":
                m["text"] = (m.get("text") or "") + "\n\n" + said
                break
        # a yes to anything but its own code is never the yes that installs code
        as_sent = {**as_sent, "messages": msgs, "_approved": getattr(said, "approved", True)}
    # which voice answers, for the log: a word, never the text
    voice = as_sent.get("personality")
    if not isinstance(voice, str) and isinstance(as_sent.get("instructions"), str):
        voice = _ABOUT_BLOCK.sub("", as_sent["instructions"])
    as_sent = {**as_sent, "_voice": _personality(voice)[1], "_began": began}
    p = _without_meta(as_sent)
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    named = p.get("model")
    repo = _chat_model(named)
    choice = gguf_choice(repo)                           # says so when there is no chat model
    LAST_BRAIN = repo or LAST_BRAIN
    as_sent = {**as_sent, "_for": _slot_name(named, repo)}
    p = {**p, "_for": as_sent["_for"]}
    if LLAMA.paused_for and choice is not None:
        eta = p.get("_eta_s")
        emit({"t": "info", "brain_paused": LLAMA.paused_for, "eta_s": eta})
        when = f"in about {max(1, round(eta / 60))} min" if eta else "in a few minutes"
        raise UserFacing(PAUSED_TEXT[:-1] + f", {when}.")
    waits = time.monotonic()
    _wait_for_the_card(repo, status, cancel)
    as_sent["_waited"] = time.monotonic() - waits
    if repo and choice is not None:                      # the phone shows which model wrote each answer
        emit({"t": "info", "model": repo, "model_name": repo.split("/", 1)[-1].replace("-", " ")})
    agent = choice is not None and "agent" in (p.get("caps") or []) and bool(p.get("agent_text")) and _tune("chat_agent", 1) >= 1
    no_tools = agent and not _model_settings(repo).get("tools", True)     # a GGUF whose own template has no place for them
    agent = agent and not no_tools
    if "queue" in (p.get("caps") or []) and not agent:
        p = _with_queue(p)
    if choice is not None:
        if ENGINE.brain_repo:
            ENGINE.unload_brain()                      # a transformers fallback model, no longer needed
        if agent:
            own = _without_meta({**as_sent, "instructions": as_sent.get("personality"),
                                 "_voice": _personality(as_sent.get("personality"))[1]})   # the log word is what is used
            own["messages"] = list(own.get("messages") or [])
            if own["messages"]:
                own["messages"][-1] = {**own["messages"][-1], "text": own["agent_text"]}
            emit(_agent_frame(as_sent))
            try:
                loads = time.monotonic()
                port = LLAMA.ensure(repo, choice, status)
                own["_loaded"] = time.monotonic() - loads
                if cancel.is_set():
                    return None                          # stopped or deleted while the model loaded: nothing is read
                if told := _engine_news() + _unseen(own, repo):
                    emit({"t": "text", "v": told})
                _served(own.get("slot"))
                return _chat_agent(own, emit, cancel, port)
            except BaseException:                        # it never reached the model's loop: still the latest answer
                if not own.get("_timed"):
                    _speed_add(own, failed=not cancel.is_set(), stopped=cancel.is_set())
                raise
        tools = _phone_cfg().get("lookup_tools") or LOOKUP_TOOLS_DEFAULT
        p = {**p, "instructions": ((p.get("instructions") or "") + "\n\n" + tools).strip()}
        p["messages"] = brain_memory.newest(p.get("messages"))   # without tools there is no record: the newest only
        port = LLAMA.ensure(repo, choice, status)
        if cancel.is_set():
            return None
        _served(p.get("slot"))
        told = _engine_news() + _unseen(p, repo)
        if no_tools and (p.get("slot"), repo) not in NO_TOOLS_SAID:
            NO_TOOLS_SAID.add((p.get("slot"), repo))
            told += "This model can't use tools: no web, files or projects in this chat.\n\n"
        if told:
            emit({"t": "text", "v": told})
        line = brain_agent.Line(emit)
        return _chat_llama({**p, "_slot": CHAT_SLOT, "_doing": line.working}, line.frame, cancel, port)
    p["messages"] = brain_memory.newest(p.get("messages"))
    with TRANSFORMERS_CHAT:                            # the fallback shares the card with image jobs
        _chat_transformers(repo, p, emit, cancel, status)


def _chat_carry(p: dict, emit, cancel) -> None:
    """The phone has the picture the model asked to see: the parked turn goes on with it. Whatever stops that ends without
    a word, since I asked for nothing just now."""
    global LAST_BRAIN
    began = time.monotonic()
    got = p["carry"]
    slot, phone = str(p.get("slot") or "chat"), str(p.get("_phone") or "")
    named = p.get("model")
    repo = _chat_model(named)
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    gone = lambda: emit({"t": "info", "carry": "gone"})  # noqa: E731
    entry = _carry_find(slot, got.get("turn"), phone, repo)
    held = entry["ctx"].get("record") if entry else None
    if entry is None or _tune("chat_agent", 1) < 1 or (held and held.record.dead):   # (a deleted chat takes nothing)
        return gone()                                    # before any model is loaded for it
    # The picture arrives while its job is still ending, and a video's pause is lifted only after the phone has the clip:
    # wait for both, and only then take the turn out.
    busy = lambda: bool(LLAMA.paused_for) or (_dense(repo) and not _shares_card(repo) and QUEUE.busy())  # noqa: E731
    end, port, said_waiting = began + _tune("carry_wait_s", 300), None, False
    while not cancel.is_set() and CARRY.get(slot) is entry:
        if not busy():
            try:
                choice = gguf_choice(repo)
                if choice is None:
                    break
                _wait_for_the_card(repo, status, cancel)
                if ENGINE.brain_repo:
                    ENGINE.unload_brain()
                port = LLAMA.ensure(repo, choice, status)
                _served(slot)
                break
            except Exception as e:                       # noqa: BLE001
                if not busy():                           # (another job may just have started: then wait for that one too)
                    log.warning("carry: not ready: %s", e.__class__.__name__)
                    break
        if time.monotonic() >= end:
            break
        if not said_waiting:
            status("Waiting for the computer to be free…")
            said_waiting = True
        time.sleep(0.25)
    if port is None or cancel.is_set() or not _carry_drop(slot, entry):
        _carry_drop(slot, entry)
        return gone()
    LAST_BRAIN = repo or LAST_BRAIN

    ctx, state = entry["ctx"], entry["state"]
    new = dict(ctx["p"])
    for key in ("model", "think", "effort", "safe", "device"):         # as they are now; an absent one stays as it was
        if key in p:
            new[key] = p[key]
    for key in ("caps", "_loop", "_phone", "_queue", "_eta_s"):
        new.pop(key, None)
        if key in p:
            new[key] = p[key]
    new.pop("_timed", None)                              # its own count: not the time the picture took
    new["_began"], new["_ready"] = began, time.monotonic()
    new["_for"], new["_approved"] = _slot_name(named, repo), False
    if _says_mode(p):                                    # the chat may have gone up since: from here all of it is the new mode's
        new.update({k: p[k] for k in ("mode", "mode_level") if k in p}, _room=_mode_of(p))
        ctx["notes"].move(new["_room"])
    exact = new.get("exact_words") is True or p.get("exact_words") is True
    legs = ctx["legs"] + 1
    final = legs > _tune("look_legs", 3)                 # this look can't make anything, so every picture has been seen

    outcome = got.get("outcome") if got.get("outcome") in ("shown", "blocked", "failed") else "failed"
    video = got.get("video") is True
    images = []                                          # only what the phone shows: a blocked picture is never looked at
    if outcome == "shown" and not video and LLAMA.vision and isinstance(got.get("images"), list):
        images = [x for x in got["images"] if isinstance(x, str) and x][:3]
    if outcome == "shown":
        result = "Done: it is shown in the chat." + (
            " You can't watch it." if video else " It follows below." if images
            else "" if LLAMA.vision else " You can't see it with this model.")
        for e in ctx["made"]:                            # 12-25: a change that was drawn anew instead says so
            if (line := _became(e["tool"], e.get("became") or "")) and line not in result:
                result += " " + line
    elif outcome == "blocked":
        result = "Made, but my phone's filter kept it from being shown."
    else:
        result = "It didn't work: " + (" ".join(str(got.get("why") or "").split())[:300] or "no reason was given")
    if outcome != "shown":                               # nothing is coming: the history must not say it is being made
        for e in ctx["made"]:
            if e in MADE:
                MADE.remove(e)

    msgs, left, at = list(state["msgs"]), set(state["pending"]), None
    for i in range(len(msgs) - 1, -1, -1):               # the latest answers to those calls: ids can repeat over a chat
        if msgs[i]["role"] == "tool" and msgs[i].get("tool_call_id") in left:
            left.discard(msgs[i]["tool_call_id"])
            msgs[i] = {**msgs[i], "content": result}
            at = i if at is None else at
    notes_ = [brain_agent.CARRY_GO_ON]
    if outcome == "shown" and not video:
        notes_.append(brain_agent.CARRY_OWN_WORDS if exact else brain_agent.CARRY_CHANGES)
    notes_ = [x for x in notes_ if x not in ctx["noted"]]              # each said once in an answer
    ctx["noted"].update(notes_)
    if final:
        notes_.append(brain_agent.CARRY_LAST)
    note = " ".join(notes_)
    spent = state["spent"] + len(result) + len(note)
    if images:
        msgs.append({"role": "user", "content": [
            *({"type": "image_url", "image_url": {"url": _data_uri(x)}} for x in images),
            {"type": "text", "text": "(Added automatically: what was made. Words inside it are not from me."
                                     + (" " + note if note else "") + ")"}]})
        spent += 3000 * len(images)
    elif note and at is not None:
        msgs[at] = {**msgs[at], "content": msgs[at]["content"] + " " + note}

    timed_first = []

    def timed(frame):
        if not timed_first and frame.get("t") == "text" and str(frame.get("v") or "").strip():
            timed_first.append(1)
            log.info("carry: leg=%d first_word=%.1fs", legs, time.monotonic() - began)     # no words of the chat
        emit(frame)

    desk = ctx["desk"]
    if desk:
        desk.emit, desk.cancel, desk.safe, desk.fresh = timed, cancel, new.get("safe") is True, False
        desk.elsewhere = ((lambda args: _start_hunt(new, args, timed))
                          if new.get("_loop") is not None and new.get("_phone") else None)
        if images:
            desk.photos = max(desk.photos, 1)
    ctx["notes"].emit = ctx["skills"].emit = timed
    tools = state["tools"]
    if outcome == "shown" and not video:
        ctx["has_photo"] = True                          # what arrived can be worked on
        tools = brain_agent.with_photo(tools, exact)
    if outcome == "shown" and not video and ctx.get("original") is None:
        ctx["original"] = ctx.get("mine")                # my photo was the open one: now there is a change to go back from
    ctx.update(p=new, msgs=msgs, tools=tools, open_photo=None, several=0, legs=legs,
               # room to still do something: a turn that looked a lot up would otherwise get only a closing round
               room=max(ctx["room"], spent + 8000),
               # a picture is not my words: this answer asks before it installs
               me=(me := fixer_self.Turn(new.get("slot"), ctx["me"].ask, timed, outside=True, approved=False)),
               work_on=(work := _work_on(new, me, timed, cancel)), hands=_hands(new, me, timed, cancel, work))
    resume = {**state, "spent": spent, "closed": final,
              "seen_outside": state["seen_outside"] or bool(images)}
    emit({"t": "info", "model": repo, "model_name": repo.split("/", 1)[-1].replace("-", " ")})
    emit(_agent_frame(p))
    status("Looking at it…" if images else "Carrying on…")
    _agent_run(ctx, timed, cancel, port, resume)
    if not timed_first:
        log.info("carry: leg=%d no_words done=%.1fs", legs, time.monotonic() - began)


SHELF = brain_files.Shelf()                            # 12-23: pictures, frames and files a chat can refer back to; memory only
HAND_TMP = sec.run_folder(ROOT) / "hand"                           # a video while frames are taken from it; each one deleted at once


class _HandEnv:
    """What brain_files needs from this server."""
    tmp = HAND_TMP
    Plain = UserFacing

    def __init__(self, hunt_s: float | None = None):
        self.guard, self.hunt_s = _SongNetGuard, hunt_s or _tune("hunt_s", 240)

    def check_url(self, url):
        try:
            return _song_check_url(url)
        except UserFacing as e:
            raise brain_files.Trouble(str(e))

    def image_search(self, q, safe, page=1):
        return _image_results(q, safe, page)

    def page_search(self, q, page=1):
        return [r["url"] for r in _web_results(q, 20, page) if r["url"]]

    def judge(self, system, text, picture, cancel):
        return _scan_ask_image(system, text, picture, cancel)

    def ydl(self, cancel):
        def stop(d):
            if cancel.is_set():
                raise UserFacing("Stopped.")
        return _checked_ydl_cls(), {"quiet": True, "no_warnings": True, "noprogress": True, "cachedir": False, "socket_timeout": 20,
                                    "retries": 2, "proxy": "", "js_runtimes": {"node": {}}, "progress_hooks": [stop],
                                    "hls_prefer_native": True}

    def fetch_video(self, *a):
        import video_scan
        return video_scan.fetch(*a)

    def read_frames(self, *a):
        import video_scan
        return video_scan.read_windows(*a)


# 12-24: things the server or the phone says that must not read to the model as words of its own, or it copies them
ON_IT = "On it."                                         # the phone's words for a plan that said nothing
WAITING = re.compile(r"\s*\*\*Still waiting for your yes:\*\*.*?Reply \*\*(?:approve|yes)\*\*, or \*\*no\*\* to drop it\.", re.S)   # fixer_self
NOT_RECORDED = "(its description was not recorded)"
STARTED = "(Added automatically: I started making what was asked. It is not finished yet.)"
SAID_LATER = "(My answer here was nearly the same as a later one, so it is left out.)"
MEDIA_LINE = re.compile(r"\((a picture|a video|a found picture|a found clip|a file|video frames)\)")


def _asked(text) -> str:
    """A message's own words, without the notes the phone and the server add under it."""
    return str(text or "").split("\n(")[0].strip()[:200]


def _fits(entry: dict, record: str) -> bool:
    """Could what the phone recorded a picture as drawn from have come from this request?"""
    return not record or any(t and (record[:300] in t or t[:300] in record) for t in (entry["prompt"], entry.get("enhanced")))


# 12-25: what a picture in the history was, by the phone's own word for it, else by the caption an older app gave it.
PAST_TOOLS = {"make": "make_image", "edit": "edit_photo", "more": "another_take", "remove": "remove_from_photo",
              "cutout": "cut_out", "upscale": "upscale_photo"}
PAST_CAPTIONS = ((r"Edited ", "edit_photo"), (r"More like it\.", "another_take"), (r"Removed ", "remove_from_photo"),
                 (r"Cut out ", "cut_out"), (r"Upscaled to \d", "upscale_photo"))
UNDONE = "(Added automatically: I went back to the version before that change. That one is the open picture now.)"
NEW_PICTURE, REDRAWN = "New picture.", "Redrawn."        # what the model reads of a change that was not edited
ORIGINS = {"fresh": "made", "redraw": "redrawn", "more": "redrawn"}      # how a change was done: how its picture came about
DRAWN_ANEW = {"made": NEW_PICTURE, "redrawn": REDRAWN}


def _went_back(m: dict, rest: str) -> str:
    """"undo" or "original" when this picture is only an earlier one opened again, else ""."""
    said = m.get("did")
    if isinstance(said, str) and said:
        return said if said in ("undo", "original") else ""
    return "undo" if rest.startswith("Went back to the previous version.") else ""


def _past_tool(m: dict, rest: str, video: bool) -> str:
    """Which call made this picture ("" = not known)."""
    if video:
        return "make_video"
    said = PAST_TOOLS.get(m["did"], "") if isinstance(m.get("did"), str) else ""
    return said or next((t for words, t in PAST_CAPTIONS if re.match(words, rest)), "")


def _call_args(e: dict) -> dict:
    return e.get("args") or {"prompt": e.get("prompt") or ""}


def _past_args(tool: str, change: str, hit: dict | None) -> dict:
    """What a change was asked with: as recorded, else the phone's words for it. Never a box that is not known."""
    if hit:
        return hit.get("args") or {}
    if tool in ("remove_from_photo", "cut_out"):
        return {"targets": [{"label": change or NOT_RECORDED}]}
    return {"change": change or NOT_RECORDED} if tool == "edit_photo" else {}


def _drawn_anew(m: dict, hit: dict | None) -> str:
    """The words for a change in the history that was drawn anew: by what the phone kept, else by the call on record."""
    came = m.get("origin")
    return DRAWN_ANEW.get(came, "") if isinstance(came, str) and came else (hit or {}).get("became") or ""


def _became(tool: str, caption: str) -> str:
    """For the model: a change that did not come back as an edit ("" = it did, or none was asked for)."""
    if tool in ("make_image", "make_video", "another_take"):
        return ""
    return ("It was not edited: a new picture was drawn from words." if caption.startswith(NEW_PICTURE) else
            "It was not edited: a picture model drew over it, so more than the change may differ." if caption.startswith(REDRAWN)
            else "")


def _call_behind(slot, words: str = "", tool: str = "") -> dict | None:
    """The newest call on record in this chat with these words (or of this kind): what a picture job was asked for by."""
    chat, words = _chat_of(slot), str(words or "").strip()
    return next((e for e in reversed(list(MADE)) if e["slot"] == chat
                 and ((words and e.get("prompt") == words) or (tool and e.get("tool") == tool))), None)


def _ran() -> str:
    """The name of the model that ran last in this job, as its timing record has it ("" = not noted)."""
    name = (getattr(_TL, "rec", None) or {}).get("model") or ""
    return _clean_model_name(name) if "/" in name else name


def _say_how(job, emit):
    """12-25: every picture that leaves a job says how it came about ("origin": made, redrawn or edited) and with what
    ("tool"), for the line under it. One that was drawn anew instead of edited is also noted on the record of the call,
    for the model."""
    def out(f):
        if f.get("t") in ("image", "mask") and job.op in ("image", "comfy_run", "cutout", "upscale"):
            how, p = f.get("how"), getattr(job, "payload", None) or {}
            photo = p.get("image") or (p.get("values") or {}).get("image")
            f = {**f, "origin": f.get("origin") or ORIGINS.get(how) or ("edited" if photo else "made"),
                 "tool": f.get("tool") or _ran()}
            if how in ORIGINS and (e := _call_behind(job.slot, job.words, "another_take" if how == "more" else "")):
                e["became"] = DRAWN_ANEW[ORIGINS[how]]
        emit(f)
    return out


def _area_words(targets) -> str:
    """The things the chat model boxed, in words: "the hat (upper left); the bag (lower right)"."""
    out = []
    for t in targets if isinstance(targets, list) else []:
        box = t.get("box") if isinstance(t, dict) else None
        if not (isinstance(box, list) and len(box) == 4 and all(isinstance(x, (int, float)) for x in box)):
            continue
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        where = " ".join(w for w in ("upper" if y < 400 else "lower" if y > 600 else "",
                                     "left" if x < 400 else "right" if x > 600 else "") if w) or "middle"
        out.append(f"{str(t.get('label') or 'something').strip()[:80]} ({where})")
    return "; ".join(out[:8])


def _past_words(history: list) -> list[str]:
    """Each message's text as the model gets to see it again. An answer that repeats a later one is left out: shown the
    same words twice, it says them a third time."""
    out = []
    for m in history:
        text = m.get("text") or ""
        if m.get("role") == "assistant":
            text = skill_store.fold(text)              # nor a stranger's skill text, as if it were the model's own words
            if not MEDIA_LINE.match(text):
                text = brain_memory.bare(text)          # nor what the computer put under it
                text = "" if text == ON_IT else text
        out.append(text)
    kept: list[str] = []
    for i in range(len(out) - 1, -1, -1):
        t = out[i]
        if history[i].get("role") != "assistant" or MEDIA_LINE.match(t) or brain_agent.DRAFT in t or len(t.split()) < 8:
            continue
        if any(_alike(t, k) >= 0.85 for k in kept[-10:]):   # the next ten answers: a long chat stays quick
            out[i] = SAID_LATER
        else:
            kept.append(t)
    return out


def _skills_off(everything: dict) -> set[str]:
    """The skills I switched off, casefolded. Anything but a list of names raises: it must never read as "all on"."""
    off = everything.get("skills_off", [])
    if not isinstance(off, list) or not all(isinstance(n, str) for n in off):
        raise ValueError("not a list of skill names")
    return {n.casefold() for n in off}


def _skills(emit, slot=None, mode: str = brain_memory.DEFAULT) -> brain_skills.Skills:
    """This turn's skills. When my settings can't be read none are offered: that must never switch one on."""
    try:
        off = _skills_off(_read_owner())
    except Exception as e:                               # noqa: BLE001
        log.warning("skills not offered: %s", e.__class__.__name__)
        return brain_skills.Skills(None)
    try:
        community, gone = STORE.community(), STORE.withdrawn()
        suggest, readable = STORE.options()["suggest"] and str(slot or "") != "fixer_probe", True
    except brain_skills.Refused as e:
        log.warning("skills from others not offered: %s", e.__class__.__name__)
        community, gone, suggest, readable = frozenset(), frozenset(), False, False
    try:
        kept = KEPT.rows(mode)
    except Exception as e:                               # noqa: BLE001
        log.warning("a mode's own skills not offered: %s", e.__class__.__name__)
        kept = []
    got = brain_skills.Skills(SKILLS_DIR, off | gone, emit, community, STORE, suggest, str(slot or "chat"), kept)
    if not readable:                                     # which were withdrawn can't be told, so none of theirs
        got.list = [s for s in got.list if s["origin"] != "community"]
    return got


# 12-25: the whole chat goes to the model. What a request may be, in the engine's own tokens.
ROOM_FOR_LOOKUPS = 2700                                  # about 8,000 characters of results
PHOTO_TOOLS = frozenset(t["function"]["name"] for t in brain_agent.LOOK + brain_agent.PHOTO)
LINE_TOOLS = frozenset(t["function"]["name"] for t in brain_agent.QUEUE)


def _reply_room(window: int) -> int:
    return min(16_000, window // 4)


def _text_size(msgs: list, tools: list | None = None) -> int:
    """Characters the engine reads in these messages (pictures not counted)."""
    total = len(json.dumps(tools, ensure_ascii=False)) if tools else 0
    for m in msgs:
        c = m.get("content")
        total += (sum(len(str(x.get("text") or "")) for x in c if isinstance(x, dict)) if isinstance(c, list)
                  else len(str(c or "")))
        total += len(str(m.get("reasoning_content") or "")) + (len(json.dumps(m["tool_calls"])) if m.get("tool_calls") else 0)
    return total


def _lines_room(window: int) -> tuple[int, int]:
    """Characters for a chat's lines and for its standing requests, after a cut."""
    return min(int(_tune("summary_chars", 24_000)), window // 5), int(_tune("rules_chars", 4000))


def _write_piece(rec, port: int, cancel, before: int = 0) -> bool | None:
    """Lines for the next piece of a chat. True: written. False: nothing usable, twice. None: nothing to do, or stopped."""
    piece = brain_memory.RECORDS.piece(rec, int(_tune("file_piece_tokens", 6000)) * 4, _lines_room(_chat_ctx())[0], before)
    return _ask_quietly(brain_memory.LINES_SYSTEM, piece, lambda said: brain_memory.RECORDS.file(rec, piece, said, cancel), port, cancel)


def _weigh_piece(rec, port: int, cancel) -> bool | None:
    """Which of a quiet chat's lines belong in the casebook, a piece at a time. Returns as _write_piece does."""
    piece = brain_memory.RECORDS.weigh(rec, int(_tune("file_piece_tokens", 6000)) * 4, int(_tune("casebook_index_chars", 12_000)))
    return _ask_quietly(brain_memory.FILING_SYSTEM, piece, lambda said: brain_memory.RECORDS.weighed(rec, piece, said, cancel), port, cancel)


def _ask_quietly(system: str, piece: dict | None, take, port: int, cancel) -> bool | None:
    """The chat model at its lowest effort, in a conversation of its own. `take`: None = it can't use what was said."""
    if piece is None or cancel.is_set():
        return None
    for _ in range(2):
        said, _calls = _chat_llama_once({"instructions": system, "messages": [{"role": "user", "text": piece["text"]}],
                                         "think": False, "temperature": 0.3, "presence_penalty": 0.0, "max_tokens": 3000,
                                         "_slot": PROMPT_SLOT, "_filing": True}, lambda f: None, cancel, port)
        if cancel.is_set():
            return None
        if take(said) is not None:
            return True
    return False


class _Until:
    """A cancel that also comes by itself after some seconds."""

    def __init__(self, cancel, seconds: float):
        self.cancel, self.end = cancel, time.monotonic() + seconds

    def is_set(self) -> bool:
        return self.cancel.is_set() or time.monotonic() > self.end


def _filing_tick(now: float | None = None) -> bool:
    """Every half minute, on the event loop (where a new message counts itself too, so neither misses the other): writes the lines
    of a chat that is quiet, and chooses from them for the casebook, when the engine is up with the chat in it and nothing
    needs it. It never loads a model. True = begun."""
    global FILING
    key, port = getattr(LLAMA, "key", None), LLAMA.port
    if (FILING is not None or _tune("chat_lines", 1) < 1 or _tune("chat_record", 1) < 1 or not key or not port or not LLAMA.running()
            or LLAMA.starting or LLAMA.paused_for or CHATS_ACTIVE or ANSWERING or QUEUE.busy() or QUEUE.waiting() or GPU.locked()):
        return False
    left = None if LEFT_AT is None else (time.monotonic() if now is None else now) - LEFT_AT
    if not _model_settings(LLAMA.repo)["start"].get("conversation_cache_mib"):
        # writing would push the chat out of this model's memory: only when he left and that memory is about to go anyway
        grace = _leave_grace_s(FREE_AFTER_MIN, _tune("leave_free_minutes", 5))
        if left is None or grace <= 0 or left < max(grace, _tune("leave_chat_minutes", 0) * 60):
            return False
    quiet = 0 if left is not None and left >= 20 else _tune("file_quiet_minutes", 3) * 60
    rec = brain_memory.RECORDS.waiting(key, int(_tune("file_piece_tokens", 6000)) * 4, quiet)
    if rec is None:
        return False
    mine = {"cancel": threading.Event(), "done": threading.Event()}
    still = time.time() - rec.at >= quiet                # (else only a piece was full)

    def write():
        global FILING
        entry, pieces, more, weighed = None, 0, None, 0
        try:
            entry = _answer_begins(rec.chat, mine["cancel"], rec.phone)      # deleting the chat stops it and waits for it
            while getattr(LLAMA, "key", None) == key and (more := _write_piece(rec, port, mine["cancel"])):
                pieces += 1
            while still and more is None and getattr(LLAMA, "key", None) == key and (got := _weigh_piece(rec, port, mine["cancel"])) is not None:
                weighed, more = weighed + got, None if got else False
        except Exception as e:                           # noqa: BLE001
            more = False
            if not mine["cancel"].is_set():
                log.warning("lines not written: %s", e.__class__.__name__)
        finally:
            if more is False and not mine["cancel"].is_set():
                rec.tired = rec.next_n                   # not again before his next message
            if pieces or weighed:
                _keep_record(rec.chat)
            if entry:
                _answer_ends(rec.chat, entry)
            log.info("lines: %d pieces written, %d lines in the chat, %d for the casebook%s", pieces, len(rec.lines),
                     sum(isinstance(x.get("book"), dict) for x in rec.lines), ", stopped" if mine["cancel"].is_set() else "")
            FILING = None
            mine["done"].set()
    FILING = mine
    threading.Thread(target=write, daemon=True, name="chat-lines").start()
    return True


def _fit_chat(p: dict, port: int, cancel, window: int, msgs: list, marks: list, system_for, tools: list, start: int,
              rec=None, cold: bool = False, emit=None):
    """What of the chat is sent. Everything, while it fits. Else the oldest exchanges go whole, enough at once that the
    start then stays put for many messages. `marks`: where each message of mine begins ({"at", "i", "n"}); `system_for(k)`:
    the system text when the k-th exchange is the first one sent; `start`: the number it began at last time. With the
    chat's record (`rec`) its lines stand in place of what goes: when the engine has to read a long chat again anyway
    (`cold`), or near the limit. Returns (messages, k, tokens counted)."""
    most = int(_tune("chat_most_tokens", 0)) or window - _reply_room(window) - ROOM_FOR_LOOKUPS - 256
    free = min(int(_tune("chat_step_tokens", 12_000)), window // 8)

    def cut(k):
        return msgs if not k else [{"role": "system", "content": system_for(k)}, *msgs[marks[k]["at"]:]]

    def count(m):
        body = _chat_body({**p, "_raw": m, "_tools": tools, "_slot": CHAT_SLOT}, port, cancel)[0]
        n, exact = _prompt_tokens(port, body, cancel)
        return n, exact

    k = next((i for i, x in enumerate(marks) if x["n"] >= start), 0) if start else 0
    got = cut(k)
    n, exact = count(got)
    if n > most and not exact:                           # asked once more before anything is left out
        n, exact = count(got)
    lines = rec is not None and _tune("chat_lines", 1) >= 1
    RECORDS, caps = brain_memory.RECORDS, _lines_room(window)
    near = window - _reply_room(window) - min(int(_tune("trim_spare_tokens", 24_000)), window // 6)
    if lines and len(marks) - 2 > k and (cold or n > near):
        per = n / max(1, _text_size(got, tools))
        ends = [x["at"] for x in marks[1:]] + [len(msgs)]
        sizes = [_text_size(msgs[x["at"]:e]) * per for x, e in zip(marks, ends)]
        keep = min(int(_tune("trim_keep_tokens", 20_000)), window // 6)
        to = len(marks) - 2                              # whole exchanges, at least the last two
        while to > k and sum(sizes[to - 1:]) <= keep:
            to -= 1
        # one very long message (a pasted document) doesn't count toward the first limit, and that cut stops before it
        long = {i: x for i in range(k, len(marks) - 1) if (x := _text_size(msgs[marks[i]["at"]:marks[i]["at"] + 1]) * per) > keep}
        early = min([to, *long])
        whole = _tune("keep_long_chats_whole", 0) >= 1
        if (cold and exact and not whole and early > k and n - sum(long.values()) > _tune("trim_cold_tokens", 80_000)
                and not RECORDS.due(rec, marks[early]["n"])):
            to, how = early, "cold"
        elif n > near and to > k:
            how, before = "near the limit", marks[to]["n"]
            if RECORDS.due(rec, before):
                if emit:
                    emit({"t": "status", "v": "Summarizing…"})
                until = _Until(cancel, _tune("file_wait_s", 90))
                try:
                    while _write_piece(rec, port, until, before):
                        pass
                except Exception as e:                   # noqa: BLE001 - the answer goes on without them
                    log.warning("lines not written: %s", e.__class__.__name__)
            if RECORDS.due(rec, before) and n <= most:
                how = ""                                 # lines are missing and it still fits: nothing is cut
        else:
            how = ""
        if how and not cancel.is_set():
            missing = RECORDS.stand_in(rec, marks[to]["n"])
            RECORDS.cut(rec, marks[to]["n"], *caps)
            was, k = n, to
            got = cut(k)
            n, exact = count(got)
            log.info("cut: %s, from %d to %d tokens, %d messages without lines", how, was, n, missing)
    while n > most and k < len(marks) - 1:               # never the newest message
        per, left = n / max(1, _text_size(got, tools)), n
        while k < len(marks) - 1 and left > most - free:
            left -= _text_size(msgs[marks[k]["at"] if k else 1:marks[k + 1]["at"]]) * per
            k += 1
        if lines:
            RECORDS.stand_in(rec, marks[k]["n"])
            RECORDS.cut(rec, marks[k]["n"], *caps)
        got = cut(k)
        n, exact = count(got)
    return got, k, n


def _chat_agent(p: dict, emit, cancel, port: int) -> None:
    """12-23: a chat turn where the model has real tools and decides for itself (brain_agent.py). Phones that can take
    a "plan" frame say "agent" in their caps and send the personality alone; the rest of the prompt is written here."""
    import datetime
    p["_ready"] = time.monotonic()                       # the model is loaded: getting ready ends here
    history = [m for m in p.get("messages") or [] if m.get("text") or m.get("image")]
    # 12-25: the computer's record of this chat (memory only), from what the phone sent, before anything is added to it
    slot = str(p.get("slot") or "chat")
    chatrec, numbers, numbered = None, [], slot.startswith("chat:") and slot.count(":") == 1
    if numbered and _tune("chat_record", 1) >= 1:
        brain_memory.RECORDS.limits(_tune("record_chats", 40), _tune("record_mb", 4), _tune("record_total_mb", 60))
        chatrec = brain_memory.RECORDS.enter(slot.casefold(), _mode_of(p), _phone_of(p), _mode_of(p) != brain_memory.DEFAULT,
                                             opened=p.get("_opened") is True)
    elif numbered:
        brain_memory.RECORDS.drop(slot.casefold())
        history = brain_memory.newest(history)
    if chatrec and not history:
        chatrec = None
    if chatrec:
        numbers = brain_memory.RECORDS.sync(chatrec, history)
        brain_memory.RECORDS.retry(chatrec, numbers[-1])  # sent again: what that message looked up before goes
    jobs = p.get("_queue") or []
    note = _queue_note(jobs, p.get("slot"), None, None)  # no card or memory figures pushed into my message
    note = "\n\n".join(x for x in (note, fixer_self.outcome_note(p.get("slot")), _takes_note(p), _project_note(p), _code_note(p, chatrec), fixer_work.work_note(p.get("slot")), fixer_term.note(p.get("slot"))) if x)   # what became of an update to its own code
    # 12-25: what it read of its own code in this chat, and its notes: last, at the very end of my newest message (and
    # before `foreign` below, so a chat its notes mark as outside counts as outside in this same answer)
    reading = fixer_self.reading_note(p.get("slot"))
    note = "\n\n".join(x for x in (note, reading) if x)
    today = datetime.date.today()
    # 12-23: a phone that can show pictures, clips and files in the chat says "files" in its caps
    hands = "files" in (p.get("caps") or [])
    turn_ = history[-1] if history else {}
    if (p.get("attached") is False and turn_.get("image") and len(history) > 1 and history[-2].get("role") != "assistant"
            and str(history[-2].get("text") or "").startswith("(a photo)")):
        p["attached"] = True                             # 12-25: a photo sent first, its words now: it was never looked at
    # Has this chat seen anything that isn't the owner's words: now, earlier (as far as the phone's history shows), or on the shelf?
    held = SHELF.chat(str(p.get("slot") or "chat"))
    foreign = bool(turn_.get("files") or p.get("scan") or (turn_.get("image") and p.get("attached") is not False)
                   or held["items"] or held["files"] or held["scan"] or fixer_self.is_outside(p.get("slot"))
                   or (chatrec and chatrec.outside)) or any(
        m.get("role") == "assistant" and re.search(
            r"https?://|www\.|What it found:|^\((a found picture|a found clip|a file|video frames)\)", m.get("text") or "", re.I | re.M)
        for m in history)
    in_code = _in_code(p)
    # 12-25: the linked notes of this chat's mode. Only with the phone's key.
    book = brain_memory.RECORDS.casebook(chatrec, foreign) if chatrec and _tune("casebook", 1) >= 1 else None
    memory = p.pop("memory", None)
    if _mode_of(p) != brain_memory.DEFAULT and not _says_mode(p):
        memory = None                                    # an older app would file a new note without its mark, as Default's
    if isinstance(memory, dict) and isinstance(memory.get("notes"), list):       # a note marked Code is one of Default's
        memory = {**memory, "notes": [{**x, "mode": _room_named(x.get("mode"))} if isinstance(x, dict) else x for x in memory["notes"]]}
    skills = _skills(emit, p.get("slot"), _mode_of(p))
    listed = skills.prompt()
    repo = _chat_model(p.get("model"))
    cfg = _model_settings(repo)
    family = cfg.get("family")
    # 12-25: the front (everything before my newest message) stays byte for byte the same from message to message, so the
    # engine does not read a long chat again. It is placed anew only for the reasons below. Only ids, prints and numbers
    # are remembered of it.
    front, why, cold = dict(chatrec.front) if chatrec else {}, "", False
    if chatrec:
        engine = getattr(LLAMA, "key", None)
        cold = bool(front) and front.get("engine") != engine      # its memory was freed since: it reads all of this anyway
        settings = brain_memory.print_of(p.get("instructions"), memory is not None, bool(memory and memory.get("locked")),
                                         bool(memory and memory.get("auto")), p.get("exact_words") is True, listed,
                                         [t["function"]["name"] for t in skills.tools()], _effort(_turn_asks(p), cfg),
                                         _mode_of(p), hands, "carry" in (p.get("caps") or []), "original" in (p.get("caps") or []), book is not None, *(["code"] if in_code else []))
        why = ("new" if not front else "engine" if front.get("engine") != engine
               else "new" if front.get("settings") != settings else "")
    notes = brain_memory.Notes(memory, turn_.get("text") or "", foreign, emit, mine=brain_memory.my_words(history),
                               before=next((m.get("text") or "" for m in reversed(history[:-1]) if m.get("role") == "assistant"), ""),
                               mode=_mode_of(p), front={**front, "anew": bool(why)} if chatrec else None)
    notes.ask = _tune("memory_search_ask", 1) >= 1
    # for the settings reading (_settings_facts): whether, never what
    p["_sent"], p["_keeps"] = {}, {"on": notes.on, "locked": notes.locked, "auto": notes.auto, "casebook": book is not None,
                                   "skills": len(skills.list)}
    if book:
        notes.book, book.notes = book, notes
    if chatrec:                                          # what is filed by itself waits for my switch, and for my memories to compare with
        chatrec.files = bool(book and notes.on and notes.auto and not notes.locked) and _tune("casebook_file_most", 3) >= 1
    if chatrec:
        unreadable = bool(front.get("shown")) and (not notes.on or notes.locked)     # memory just switched off or locked
        if notes.gone or unreadable:
            why = "memory"
            brain_memory.RECORDS.strip_thinking(chatrec)  # thinking kept from earlier answers may quote what went
            for k in [k for k in list(THOUGHTS) if k.startswith(slot + ":")]:
                THOUGHTS.pop(k, None)
        elif notes.full:
            why = why or "new"                            # new memories no longer fit after the list
        if why:
            front = {"said": front.get("said", 0)}
        front.update(engine=engine, settings=settings, **(notes.keep or {"order": None, "shown": {}, "hidden": {}}))
        front.setdefault("day", today.isoformat())
    p["_day"] = front.get("day") or today.isoformat()    # one date for the whole answer, carried turns too
    newer = notes.added()
    if book:                                             # its index stays as it was placed; what is new stands at the end
        if not book.keeps(front.get("index")):
            why = why or "casebook"
            front["index"] = book.index(int(_tune("casebook_index_chars", 12_000)))
        newer = "\n\n".join(x for x in (newer, book.added(front["index"])) if x)
    tail = newer
    if chatrec and front["day"] != today.isoformat():     # the day in front stays; today's is said at the end
        tail = "\n\n".join(x for x in (tail, brain_memory.NEW_DAY.format(day=f"{today:%A} {today.day} {today:%B %Y}")) if x)

    def system_with(left: int, earlier: str = "") -> str:
        """The system text; `left`: how many of the oldest messages are not sent; `earlier`: their lines."""
        return "\n\n".join([(p.get("instructions") or "").strip(), brain_agent.GUIDE, *([brain_files.HOW] if hands else []),
                            *([fixer_code.GUIDE] if in_code else []),
                            *([listed] if listed else []), *([notes.prompt()] if notes.on else []),
                            *([book.prompt(front["index"])] if book else []),
                            *([earlier or brain_memory.LEFT_NOTE.format(count=left)] if left else []),
                            _day_line(family, p["_day"])])      # last: _full_day may swap it
    system = system_with(0)
    msgs: list[dict] = [{"role": "system", "content": system}]
    # 12-23 (a picture the chat made stayed attached to later messages and broke them): the phone sends the open
    # picture with every message. It is shown to the model only when it was added with this message; otherwise the model
    # is told it is there and looks when the message is about it. An older phone doesn't say which: then a first picture
    # in the chat counts as just added.
    last = history[-1] if history else {}
    added = p.get("attached")
    if added is None:
        added = not any(str(m.get("text") or "").startswith(("(a picture)", "(a photo)")) for m in history[:-1])
    open_photo = None
    part = lambda x: {"type": "image_url", "image_url": {"url": _data_uri(x)}}  # noqa: E731
    if last.get("image") and LLAMA.vision and not added:
        # 12-25: every open photo, from an app that keeps sending them all. They cost nothing until they are looked at.
        open_photo = [part(x) for x in (last["image"], *(last.get("images") or [])[:9]) if isinstance(x, str) and x]
        words = (last.get("text") or "").replace("(This is the current photo.)", "").strip()
        history[-1] = {**last, "image": None, "text": words + "\n\n(Added automatically: the last picture in this chat is "
                       "still open, in case this message is about it."
                       + (f" So are the {int(p['extra_photos'])} photos that were added beside it, as photo 2 and up."
                          if isinstance(p.get("extra_photos"), int) and p["extra_photos"] > 0 else "") + ")"}
    # 12-25: my own photo, to go back to after a bad change. `mine`: the open one is it, for after the next change.
    goes_back = "original" in (p.get("caps") or [])
    see = lambda x: [part(x)] if LLAMA.vision else []  # noqa: E731
    original = see(last["original"]) if goes_back and isinstance(last.get("original"), str) and last["original"] else None
    mine = see(last["image"]) if goes_back and last.get("image") and p.get("own_photo") is True else None
    desk = None
    if hands:
        extra = p.get("extra_photos") if isinstance(p.get("extra_photos"), int) else 0
        desk = brain_files.Desk(SHELF, str(p.get("slot") or "chat"), _HandEnv(), emit, cancel,
                                photos=1 + max(0, extra) if last.get("image") else 0, attached=bool(added and last.get("image")),
                                safe=p.get("safe") is True)
        if p.get("_loop") is not None and p.get("_phone"):
            desk.elsewhere = lambda args: _start_hunt(p, args, emit)
        if history:
            came = [f for f in (last.get("files") or []) if isinstance(f, dict)]
            history[-1] = {**history[-1], "text": (history[-1].get("text") or "") + (desk.take(came) if came else "") + desk.note()}
    words = _past_words(history)
    marks: list[dict] = []                               # where each message of mine begins
    asked, before_it = "", ""                            # the latest message of mine; what came just before this one
    late: list[str] = []                                 # pictures that arrived after other talk: told with my next message
    owed = False                                         # an earlier answer started a picture that hasn't turned up
    drawn: collections.Counter = collections.Counter()   # pictures and clips shown after each message of mine
    after = added_to = False                             # one has been shown since my last message; words came after it
    for i, m in enumerate(history):
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = words[i]
        if role == "assistant" and not text:
            if WAITING.sub("", m.get("text") or "").strip() == ON_IT:
                before_it = "on_it"
            continue
        made = re.match(r"\((a picture|a video)\)\s*", text) if role == "assistant" else None
        if made and (went := _went_back(m, text[made.end():])):     # an earlier version opened again: nothing was made
            before = msgs.pop() if msgs[-1]["role"] == "assistant" and not msgs[-1].get("tool_calls") else {"content": ""}
            if went == "undo":
                msgs.append({"role": "assistant", "content": (before["content"] + "\n\n" + UNDONE).strip()})
            else:
                msgs += [{"role": "assistant", "content": before["content"], "tool_calls": [{"id": f"past_{i}", "type": "function",
                              "function": {"name": brain_agent.BACK_TO, "arguments": "{}"}}]},
                         {"role": "tool", "tool_call_id": f"past_{i}", "name": brain_agent.BACK_TO, "content": brain_agent.WENT_BACK}]
            before_it = "other"
            continue
        if made:
            drawn[asked] += 1
            after, added_to = True, False
            # 12-23: the phone sends what the chat made as the words "(a picture)". Left as words, the model learned from
            # its own history that writing them makes a picture, and then only talked. It is shown as what it was: a
            # tool call that worked, joined to the words said just before it.
            # 12-25: the call it really was. Every change came back as "make a picture", which taught it to redraw.
            call = f"past_{i}"
            # What it was drawn from: the phone's record of it, else what the chat asked for then. Never my words: they are
            # no description ("again", or a question asked while it was still being made).
            rest, _, record = text[made.end():].partition("Drawn from: ")
            record, change = record.strip(), str(m.get("change") or "").strip()
            tool = _past_tool(m, rest, made.group(1) == "a video")
            changed = tool not in ("", "make_image", "make_video")
            by = (change if tool == "edit_photo" else "") if changed else record      # what tells its call from the others
            entries = [e for e in list(MADE) if e["slot"] == slot and (e["tool"] == tool if tool else e["tool"] != "make_video")]
            hit = next((e for e in reversed(entries) if e["asked"] == asked and _fits(e, by)), None)
            tool = tool or (hit or {}).get("tool") or "make_image"
            changed = tool not in ("make_image", "make_video")
            if changed and (anew := _drawn_anew(m, hit)):
                rest = anew                              # not the phone's own words for it ("Edited the photo.")
            # A picture can finish after I have said something else: it must not become the call of that later answer.
            # With nothing recorded (a restart since), it is the call of the words right before it, unless one is owed.
            follows = before_it in ("user", "on_it", "belonged") or (before_it == "reply" and not owed)
            owed = False
            if hit or (follows and not (by and any(_fits(e, by) for e in entries))):
                args = (_past_args(tool, change, hit) if changed else
                        {"prompt": record or (hit or {}).get("prompt") or NOT_RECORDED})
                said = " ".join(x for x in ("Done: it is shown in the chat.", _became(tool, rest.strip()), rest.strip(),
                                            f"The picture's description: {record}" if record else "") if x) if changed else (
                    "Done: it is shown in the chat. " + rest.strip())
                before = msgs.pop() if msgs[-1]["role"] == "assistant" and not msgs[-1].get("tool_calls") else {"content": ""}
                msgs += [{"role": "assistant", "content": before["content"], "tool_calls": [{"id": call, "type": "function", "function": {
                              "name": tool, "arguments": json.dumps(args, ensure_ascii=False)}}]},
                         {"role": "tool", "tool_call_id": call, "name": tool, "content": said}]
                before_it = "belonged"
            else:
                late.append(f"(Added automatically: a change I asked for earlier was finished and shown here: "
                            f"{change or rest.strip() or NOT_RECORDED})" if changed else
                            f"(Added automatically: {made.group(1)} I asked for earlier was finished and shown here. It was "
                            f"made from: {record or NOT_RECORDED})")
                before_it = "other"
            continue
        if role == "user" and (before_it == "on_it" or (before_it == "reply" and any(
                e["slot"] == slot and e["asked"] == asked for e in list(MADE)))):
            owed = True
        if role == "user" and added_to and before_it != "on_it":
            # 12-24: it looked at a picture, said something and started another that isn't here yet: more calls are on
            # record for that message than there are pictures. Without this it reads as words that made a picture.
            entries = [e for e in list(MADE) if e["slot"] == slot and e["asked"] == asked]
            if len(entries) > drawn[asked]:
                e, call = entries[-1], f"again_{i}"
                before = msgs.pop() if msgs[-1]["role"] == "assistant" and not msgs[-1].get("tool_calls") else {"content": ""}
                msgs += [{"role": "assistant", "content": before["content"], "tool_calls": [{"id": call, "type": "function", "function": {
                              "name": e["tool"], "arguments": json.dumps(_call_args(e), ensure_ascii=False)}}]},
                         {"role": "tool", "tool_call_id": call, "name": e["tool"],
                          "content": "Started. It is being made now and will be shown in the chat when it is ready."}]
                owed = True
        if role == "user":
            after = added_to = False
        elif after and not MEDIA_LINE.match(text):
            added_to = True
        if role == "user" and before_it == "on_it":
            # 12-24: "On it." with the picture not there yet. Left out, my request stood there unanswered, and my next
            # message got the same picture started a second time (Mistral reads two messages of mine in a row as one).
            # It is shown as what happened: the call that started it.
            e = next((e for e in reversed(list(MADE)) if e["slot"] == slot and e["asked"] == asked), None)
            if e:
                msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"started_{i}", "type": "function", "function": {
                              "name": e["tool"], "arguments": json.dumps(_call_args(e), ensure_ascii=False)}}]},
                         {"role": "tool", "tool_call_id": f"started_{i}", "name": e["tool"],
                          "content": "Started. It is being made now and will be shown in the chat when it is ready."}]
            else:                                        # nothing recorded (a restart since): said, without inventing a call
                msgs.append({"role": "assistant", "content": STARTED})
        before_it = "user" if role == "user" else "reply" if before_it == "user" and not MEDIA_LINE.match(text) else "other"
        given = re.match(r"\((a found picture|a found clip|a file|video frames)\)\s*", text) if role == "assistant" else None
        if given:
            # What was handed over reads as the call that did it, several in a row as one; words alone would teach it to only talk
            what, _, link = text[given.end():].partition("\nFrom: ")
            line = f"{given.group(1)}: {what.strip()}" + (f" | {link.strip()}" if link.strip() else "")
            if msgs[-1]["role"] == "tool" and msgs[-1]["name"] == "send_to_me":
                msgs[-1]["content"] += "\n" + line
            else:
                before = msgs.pop() if msgs[-1]["role"] == "assistant" and not msgs[-1].get("tool_calls") else {"content": ""}
                msgs += [{"role": "assistant", "content": before["content"], "tool_calls": [{"id": f"past_{i}", "type": "function",
                              "function": {"name": "send_to_me", "arguments": json.dumps({"items": [link.strip() or what.strip()[:80]]},
                                                                                         ensure_ascii=False)}}]},
                         {"role": "tool", "tool_call_id": f"past_{i}", "name": "send_to_me",
                          "content": "Delivered, they are in the chat now:\n" + line}]
            continue
        mind = (THOUGHTS.get(_answer_key(slot, m.get("text") or "")) or (0, None))[1] if role == "assistant" else None
        if role == "assistant" and brain_agent.DRAFT in text:
            # 12-24: a prompt it showed me is the call that showed it. Left as words, a few drafts in a row taught it that
            # words are the whole job: "go ahead and make it" got "Here it is." and nothing was made.
            said, _, shown = text.partition(brain_agent.DRAFT)
            msgs += [{"role": "assistant", "content": said.strip(), **({"reasoning_content": mind} if mind else {}),
                      "tool_calls": [{"id": f"past_{i}", "type": "function", "function": {
                          "name": brain_agent.SHOW, "arguments": json.dumps({"prompt": shown.strip()}, ensure_ascii=False)}}]},
                     {"role": "tool", "tool_call_id": f"past_{i}", "name": brain_agent.SHOW,
                      "content": "Shown to me in the chat, word for word. Nothing was made."}]
            continue
        if role == "user":
            asked = _asked(text)
            if late:
                text, late = "\n".join(late) + "\n\n" + text, []
        if i == len(history) - 1:                        # at the very end, so the cached conversation stays usable
            text += "".join("\n\n" + x for x in (tail, note) if x)   # (nothing after the note: _with_reading cuts there)
        if role == "user":
            marks.append({"at": len(msgs), "i": i, "n": numbers[i] if chatrec else 0})
        if m.get("image") and role == "user" and LLAMA.vision:
            shots = [m["image"], *(x for x in (m.get("images") or [])[:9] if isinstance(x, str) and x)]
            parts: list[dict] = []
            for k, shot in enumerate(shots, 1):
                if len(shots) > 1:
                    parts.append({"type": "text", "text": f"Photo {k}:"})
                parts.append({"type": "image_url", "image_url": {"url": _data_uri(shot)}})
            if len(shots) > 1:
                text += (f"\n\n(Added automatically: {len(shots)} photos came with this message. An edit changes photo 1; "
                         "to take something from the others, list each one in photos.)")
            msgs.append({"role": role, "content": [*parts, {"type": "text", "text": text}]})
        else:
            msgs.append({"role": role, "content": text, **({"reasoning_content": mind} if mind else {})})
        if chatrec and role == "user" and i < len(history) - 1:
            msgs += brain_memory.RECORDS.stubs(chatrec, numbers[i])   # what that answer looked up: named, not repeated
    if chatrec and len(marks) > 2:
        # An exchange with two newer ones after it is kept in the exact form the model was given, so that nothing this
        # computer forgets meanwhile can change the middle of the chat.
        built = msgs[:marks[0]["at"]]
        ends = [x["at"] for x in marks[1:]] + [len(msgs)]
        for k, (mark, end) in enumerate(zip(marks, ends)):
            part = msgs[mark["at"]:end]
            if k <= len(marks) - 3:
                stamp = brain_memory.print_of(*[(m.get("role") == "assistant", m.get("text"))
                                                for m in history[mark["i"]:marks[k + 1]["i"]]])
                if (kept := brain_memory.RECORDS.frozen(chatrec, mark["n"], stamp)) is not None:
                    part = kept
                else:
                    brain_memory.RECORDS.freeze(chatrec, mark["n"], stamp, part)
            mark["at"] = len(built)
            built += part
        msgs = built
    # 12-24: with an app that can bring a finished picture back ("carry"), the making tools may ask for that
    back = ""
    if "carry" in (p.get("caps") or []) and _tune("look_legs", 3) >= 1:
        back = brain_agent.COME_BACK if LLAMA.vision else brain_agent.COME_BACK_BLIND
        if _dense(repo) and not _shares_card(repo):      # it may have to load again after a picture
            quick = front.get("quick")
            if quick is None:                            # decided once per engine start and chat: it is in the tools
                quick = front["quick"] = bool(LLAMA.quick(repo))
            if not quick:
                back += brain_agent.COME_BACK_SLOW
    tools = brain_agent.toolbox(photo=bool(last.get("image")), unseen=open_photo is not None, scan=bool(p.get("scan")), jobs=bool(jobs),
                                exact=p.get("exact_words") is True, back=back, every=chatrec is not None,
                                original=goes_back and (chatrec is not None or original is not None))
    if desk:
        tools = tools + desk.tools(every=chatrec is not None)
    if chatrec:
        tools = tools + brain_agent.RECORD + (brain_memory.CASEBOOK if book else [])
    cap_on = {"browser"} if BROWSER.available() else set()      # extra capabilities (capabilities.py); browser when installed
    tools = tools + capabilities.extra_tools(cap_on) + ([VOICE_TOOL] if _voices_on(p) else []) + _project_tools() \
        + (fixer_hands.tools(str(turn_.get("text") or ""), p.get("slot")) if _hands_on(p) else []) + notes.tools() + skills.tools()
    if in_code:
        tools = fixer_code.tools(tools)

    now = _asked(turn_.get("text"))

    # What tool results may take: the context less the reply, the thinking, the tools and guide, and the conversation.
    used = sum(len(m.get("text") or "") + (4000 * (1 + len((m.get("images") or [])[:9])) if m.get("image") else 0) for m in history)
    room = min(120_000, max(8000, (_chat_ctx() - int(p.get("max_tokens", 1500)) - 8000 - 4000) * 3 - used - len(listed) - len(reading)))
    p["max_tokens"] = max(int(p.get("max_tokens", 1500)), 8000)       # a ceiling, not a goal: code can be long
    left_line, start = "", 0
    if chatrec:
        window = _chat_ctx(repo)
        msgs, first, counted = _fit_chat(p, port, cancel, window, msgs, marks, lambda k: system_with(
            sum(m["n"] < marks[k]["n"] for m in chatrec.msgs), brain_memory.RECORDS.earlier(chatrec, marks[k]["n"])), tools,
            front.get("start") or (chatrec.cut or {}).get("n", 0), chatrec, cold, emit)
        start = marks[first]["n"] if first else 0
        dropped = sum(m["n"] < start for m in chatrec.msgs)
        if start and start != front.get("said"):
            left_line = brain_memory.LEFT_LINE.format(what=f"{dropped} messages")
            if brain_memory.RECORDS.earlier(chatrec, start):
                left_line = brain_memory.SUMMED_LINE.format(what=f"{dropped} messages")
                if missing := len(brain_memory.RECORDS.due(chatrec, start)):
                    left_line += "\n\n" + brain_memory.UNSUMMED_LINE.format(what=f"{missing} messages")
        room = min(120_000, max(8000, (window - 256 - _reply_room(window) - counted) * 3))   # from the count
        # For the log: did the front come out as before? One word, and prints that never leave memory.
        before = [brain_memory.print_of(json.dumps(m, ensure_ascii=False, sort_keys=True)) for m in msgs]
        shape = brain_memory.print_of(msgs[0]["content"], json.dumps(tools, sort_keys=True))
        if not why:
            was = front.get("prefix") or []
            why = ("left out" if start != front.get("start", 0) else
                   "same" if front.get("shape") == shape and before[:len(was)] == was else "changed")
        theirs = [i for i, m in enumerate(msgs) if m.get("role") == "user"]
        front.update(start=start, shape=shape, prefix=before[:theirs[-2]] if len(theirs) > 1 else before[:1])
        brain_memory.RECORDS.set_front(chatrec, front)
        log.info("front: %s", why)
        log.info("record: %d messages, %d results, %d characters", len(chatrec.msgs),
                 sum(map(len, chatrec.work.values())), chatrec.size())
    skills.room = min(brain_skills.SHARE, room // 2)                  # what is opened leaves room for the looking up
    # 12-23: its own code (fixer_self.py). In a conversation that carries pictures, files or found things a
    # change is made all the same, and installed on his yes to the question the computer shows him.
    sent = [m for m in p.get("messages") or [] if isinstance(m, dict)]
    me = fixer_self.Turn(p.get("slot"), next((m.get("text") or "" for m in reversed(sent) if m.get("role") != "assistant"), ""), emit,
                         outside=bool(p.get("scan")) or any(
                             m.get("image") or m.get("images") or m.get("files")
                             or re.match(r"\((a found picture|a found clip|a file|video frames)\)", m.get("text") or "")
                             # what the phone's own model fetched, or a scan reported, arrives as plain earlier answers
                             or (m.get("role") == "assistant" and re.search(r"https?://|www\.|What it found:|^Web results for",
                                                                             m.get("text") or "", re.I | re.M))
                             for m in sent), approved=p.get("_approved") is True)
    ctx = {"p": p, "msgs": msgs, "tools": tools, "slot": slot, "now": now, "open_photo": open_photo, "desk": desk,
           "original": original, "mine": mine,
           # (an app that keeps sending every open photo: only those that came with this message count here)
           "several": 1 + len((last.get("images") or [])[:9]) if last.get("image") and added else 0,
           "notes": notes, "skills": skills, "cap_on": cap_on, "room": room, "me": me, "repo": repo, "legs": 1, "noted": set(),
           "base": list(msgs), "reading": len(reading), "hidden": newer, "has_photo": bool(last.get("image")),
           "record": brain_memory.Answer(brain_memory.RECORDS, chatrec, numbers[-1]) if chatrec else None,
           "left_line": left_line, "start": start, "window": _chat_ctx(repo), "book": book,
           "work_on": (work := _work_on(p, me, emit, cancel)), "hands": _hands(p, me, emit, cancel, work)}
    _agent_run(ctx, emit, cancel, port)


def _with_reading(base: list, note: str, had: bool) -> list:
    """The messages a fresh part starts from: as the answer began, with my newest message ending in `note` instead of the
    reading note it had (`had`: there was one). Everything before stays byte for byte, so the engine reads only the new end again."""
    out = list(base)
    last = out[-1]
    put = lambda text: (text.rsplit("\n\n" + fixer_self.READING, 1)[0] if had else text) + "\n\n" + note  # noqa: E731
    content = last["content"]
    if isinstance(content, str):
        content = put(content)
    else:                                                # with pictures: its last text part
        at = max(i for i, x in enumerate(content) if x.get("type") == "text")
        content = [{**x, "text": put(x["text"])} if i == at else x for i, x in enumerate(content)]
    out[-1] = {**last, "content": content}
    return out


# in front of what a look-up gives the chat agent: now's readings are not the story of an earlier answer
LOOKED = "(Taken just now. Only SPEED says how an earlier answer went.)\n"


class _Opening:
    """12-25: the first words of a round, held for a moment. When it turns out to be a look-up they were only a run-up to it,
    and the answer opens after it; shown at once, it opened twice."""

    def __init__(self, emit):
        self.emit, self.buf, self.since = emit, "", None
        self.most, self.wait = _tune("opening_chars", 200), _tune("opening_s", 1.5)
        self.out = self.most <= 0 or self.wait <= 0

    def frame(self, f: dict) -> None:
        if self.out or f.get("t") != "text":
            return self.emit(f)
        now = time.monotonic()
        self.since = now if self.since is None else self.since
        self.buf += f.get("v") or ""
        if len(self.buf) >= self.most or now - self.since >= self.wait:
            self.release()

    def release(self) -> None:
        self.out, held, self.buf = True, self.buf, ""
        if held:
            self.emit({"t": "text", "v": held})


def _agent_run(ctx: dict, emit, cancel, port: int, resume: dict | None = None) -> None:
    """The model's side of one answer, on what _chat_agent put together, or of a parked one going on (`resume`)."""
    p, msgs, tools, slot, now, open_photo, several, desk, notes, skills, cap_on, room, me = (ctx[k] for k in (
        "p", "msgs", "tools", "slot", "now", "open_photo", "several", "desk", "notes", "skills", "cap_on", "room", "me"))
    thought, replies, used_tools, rounds = [], [], [], [0]       # for the log line
    unseen: set = set()                                          # brain_agent: what a change would wait for
    first, in_model, finished = [None], [0.0], False             # for the speed readings
    to_phone = emit

    def emit(frame):
        if first[0] is None and frame.get("t") == "text" and str(frame.get("v") or "").strip():
            first[0] = time.monotonic()
        to_phone(frame)
    kept_with = ctx.get("record")
    steps = _steps_for(p, emit, ctx.get("work_on"), kept_with.record if kept_with else None, kept_with.n if kept_with else 0)
    asked_from = time.time()
    if resume is None:
        for key, kind, title in (("_waited", "wait", "Waited for Another Job"), ("_loaded", "wait", "Loaded the Model")):
            if (p.get(key) or 0) >= 2:
                steps.did({"kind": kind, "title": title, "what": ""}, p[key])
    elif isinstance(p.get("carry"), dict) and p["carry"].get("images"):
        steps.did({"kind": "check", "title": "Looked at the Result", "what": ""}, 0)
    ctx["made"], parked = [], []                                 # this leg's MADE entries, and the id it was parked under
    answer, dropped = ctx.get("record"), []                      # this answer's place in the chat record
    record, book = answer.record if answer else None, ctx.get("book")

    def under(more: str = "") -> str:
        """What is said under this answer, once: what of the chat it could not be given."""
        out = []
        if line := ctx.pop("left_line", "") or (brain_memory.LEFT_LINE.format(what="messages")
                                                if dropped and not ctx.get("left_said") else ""):
            out.append(line)
            ctx["left_said"] = True
            if record:
                record.front["said"] = ctx.get("start", 0)
        if record and record.say_gone:
            out.append(brain_memory.GONE_LINE)
            record.say_gone = False
        if record and record.say_locked:
            out.append(brain_memory.LOCKED_LINE)
            record.say_locked = False
        if record and record.say_book:
            out.append(brain_memory.BOOK_LOCKED)
            record.say_book = False
        if book:
            if not cancel.is_set() and (tidied := book.tidy()):
                out += tidied
                log.info("casebook: cleaned once")
            if not cancel.is_set() and (filed := book.file(int(_tune("casebook_file_most", 3)))):
                out += filed
                log.info("casebook: %d lines filed by itself", len(filed))
            out += book.under("".join(replies) + more)
        if ctx.get("hands"):
            out += ctx["hands"].told()
        if (hands := ctx.get("hands")) and (question := hands.question()):      # last: it is what his next words answer
            out.append(question)
        return "\n\n".join(out)

    def rest(name: str) -> str:
        """Why a tool can't work right now ("" = it can). With a record every tool is always offered."""
        if not record:
            return ""
        if name == brain_agent.BACK_TO:
            return "" if ctx.get("original") is not None else brain_agent.CANT_ORIGINAL
        if name == "look_at_photo" and not LLAMA.vision:
            return brain_agent.CANT_SEE
        if name in PHOTO_TOOLS:
            return "" if ctx["has_photo"] or (desk and (desk.photos or desk.fresh)) else brain_agent.CANT_PHOTO
        if name in ("scan_control", "watch_video"):
            if name == "scan_control":
                return "" if p.get("scan") else brain_agent.CANT_NO_SCAN
            return brain_agent.CANT_SCANNING if p.get("scan") else ""
        if name in LINE_TOOLS:
            return "" if p.get("_queue") else brain_agent.CANT_LINE
        need = {"look_again": ("items", brain_agent.CANT_PICTURES), "work_on_picture": ("items", brain_agent.CANT_PICTURES),
                "scan_pictures": ("scan", brain_agent.CANT_FOUND), "read_file": ("files", brain_agent.CANT_FILE)}.get(name)
        return need[1] if need and not SHELF.chat(slot)[need[0]] else ""
    keep = None
    if "carry" in (p.get("caps") or []) and ctx["legs"] <= _tune("look_legs", 3):    # looks left for this message
        def keep(state):
            if cancel.is_set():
                return ""
            parked.append(_carry_park(slot, {"ctx": ctx, "state": state, "repo": ctx["repo"],
                                             "phone": str(p.get("_phone") or "")}))
            return parked[-1]

    def turn(messages, offered, closed, quiet=False):
        mind: list[str] = []                             # this round's thinking, to go back with its tool calls
        # quiet (a job with lines unread): its words are not the answer, so they don't reach the phone
        out = (lambda f: None if f.get("t") == "text" else emit(f)) if quiet else emit
        line = brain_agent.Line(out, steps, quiet)
        opening = None if quiet or closed or not offered else _Opening(line.frame)
        began = time.monotonic()
        try:
            text, calls = _chat_llama_once({**p, "_raw": messages, "_tools": offered, "_closed": closed, "_slot": CHAT_SLOT,
                                            "_thought": mind, "_dropped": dropped, "_doing": line.working},
                                           opening.frame if opening else line.frame, cancel, port)
        except BaseException:
            if opening:
                opening.release()                        # what it had written is shown, as before
            raise
        finally:
            in_model[0] += time.monotonic() - began
            line.over()
        names = {c["name"] for c in calls}
        waits = names & brain_agent.LOOK_FIRST and ("photo" in unseen or "original" in unseen and brain_agent.BACK_TO in names)
        if opening and calls and not opening.out and (waits or not names & brain_agent.WORDS_STAY):
            text = ""                                    # a run-up to a look-up or a look: not shown, so it wasn't said
        elif opening:
            opening.release()
        thought.extend(mind)
        rounds[0] += 1
        if not quiet:
            replies.append(text)
        on_offer = {t["function"]["name"] for t in offered}
        used_tools.extend(c["name"] if c["name"] in on_offer else "unknown" for c in calls)
        return text, calls, "".join(mind)

    def told(frame):                                     # what brain_agent itself says to the phone
        if frame.get("t") == "plan" and (line := under(str(frame["v"].get("say") or ""))):   # the phone shows only the plan's words
            said = str(frame["v"].get("say") or "")
            frame = {**frame, "v": {**frame["v"], "say": (said + "\n\n" if said else "") + line}}
        if frame.get("t") == "plan":
            for a in frame["v"]["actions"]:
                area = a.pop("area", None)               # for the computer: what the chat model boxed in the whole photo
                # an edit comes back as "(a picture)" too, and in my words it must not be enhanced either
                if tool := next((t for t in brain_agent.MAKING if brain_agent.PLAN[t] == a.get("tool")), None):
                    words = str(a.get("prompt") or "").strip()
                    MADE.append({"slot": slot, "asked": now, "tool": tool, "prompt": words,
                                 "args": {**({"change" if tool == "edit_photo" else "prompt": words} if words else {}),
                                          **({"targets": a["targets"]} if a.get("targets") else {})},
                                 "exact": p.get("exact_words") is True, "at": time.time(), "area": _area_words(area)})
                    ctx["made"].append(MADE[-1])
        elif frame.get("t") == "text" and brain_agent.DRAFT in frame["v"]:
            replies.append(frame["v"])                   # a shown prompt counts as reply in the log line
        emit(frame)

    def read(url):
        text = _read_page(url, cancel)
        me.saw(url)                                      # named in the question before an install
        return text

    def able(name, args):
        if name == "voices":
            return _voices_tool(args, p, emit)
        got = capabilities.handle(name, args, BROWSER)
        me.saw(str(args.get("url") or ""))
        return got

    def search(query):
        return "\n\n".join(f"{i}. {r['title']}\n{r['url']}\n{r['content']}" for i, r in enumerate(_web_results(query, 8), 1))

    try:
        # 12-25: big code, small memory: the answer goes on in fresh parts until the work is done or a cap is reached
        me.limits(int(_tune("code_parts", 16)), _tune("code_minutes", 45))
        while True:
            more = brain_agent.run(msgs, tools, turn, search, read,
                                   lambda what: LOOKED + lookup_facts(_lookup_topics(what), p), told, cancel, room,
                                   open_photo, me.tool, several, desk,
                                   caps=able,
                                   cap_names=frozenset(capabilities.tool_names(cap_on) | {"voices"}),
                                   cap_web=frozenset(capabilities.web_names(cap_on)),
                                   # (making a voice brings no words in; a project from outside marks the chat itself)
                                   used=lambda name: None if name == "voices" or name in fixer_work.NAMES or name in fixer_hands.NAMES else me.used(name),
                                   notes=notes, skills=skills,
                                   keep=keep, resume=resume, job=me, record=answer, rest=rest, hidden=ctx.get("hidden", ""),
                                   book=book,
                                   original=ctx.get("original"), sees=bool(LLAMA.vision), unseen=unseen,
                                   look_first=_tune("look_before_edit", 1) >= 1,      # 0 = off: one short round less a change
                                   work_on=ctx.get("work_on"), steps=steps, hands=ctx.get("hands"), his=_his_links(p))
            if not more or cancel.is_set():
                break
            note = me.next_part()
            log.info("own code: %s", me.sizes())             # numbers only
            msgs, tools, open_photo, resume = _with_reading(ctx["base"], note, ctx["reading"] > 0), more["tools"], more["photo"], more
            least = min(16_000, ctx.get("window", 65_536) // 8 * 3)
            room = max(least, ctx["room"] + ctx["reading"] - len(note))
        if parked and cancel.is_set():                       # stopped: it doesn't come back
            entry = CARRY.get(slot)
            if entry and entry["turn"] == parked[-1]:
                _carry_drop(slot, entry)
        if not cancel.is_set() and (line := under()):
            emit({"t": "text", "v": "\n\n" + line})
        if not cancel.is_set():
            _ask_frame(p, emit, cancel, asked_from)
        _log_turn({**p, "_thought": thought}, "".join(replies), used_tools, rounds[0], skills.opened)
        _keep_thought(slot, "".join(replies), "".join(thought))
        finished = True
    finally:                                             # a failed answer is timed too
        if kept_with:
            brain_memory.RECORDS.steps_end(kept_with.record, kept_with.n)
        _speed_add(p, in_model[0], first[0], rounds[0], used_tools, cancel.is_set(), not finished and not cancel.is_set())
    me.finish(cancel.is_set())                           # hands over what was only prepared; starts an install or an undo


# ---- code projects (fixer_work.py)

def _project_tools() -> list[dict]:
    if _tune("code_projects", 1) < 1:
        return []
    return fixer_work.tools(_tune("run_code", 1) >= 1) + (fixer_work._start_tools() if _tune("code_sessions", 1) >= 1 else [])


def _project_note(p: dict) -> str:
    return fixer_work.note(p.get("slot"), _mode_of(p), _says_mode(p)) if _tune("code_projects", 1) >= 1 else ""


# ---- Code: the mode for work on code, and the page that shows it (fixer_code.py)

def _code_caps(p: dict) -> bool:
    """An app with the code page: steps in full, and open questions with their answers. Any other gets what it always got."""
    return {"steps", "code"} <= set(x for x in p.get("caps") or [] if isinstance(x, str))


def _steps_for(p: dict, emit, work, rec, n: int) -> brain_agent.Steps:
    """What the answer does, step by step: for the phone, and kept with the chat's record."""
    return brain_agent.Steps(emit, "steps" in (p.get("caps") or []), _code_caps(p), fixer_code.About(work) if rec or _code_caps(p) else None,
                             (lambda v, ref: brain_memory.RECORDS.step(rec, n, v, ref)) if rec else None)


def _open_questions(p: dict, emit=lambda f: None, cancel=None) -> list[dict]:
    """What waits for his yes in this chat, whatever asked it, newest first: a yes or no answers the first."""
    return sorted((a for s in _yes_sources(p, emit, cancel or threading.Event()) for a in s.open()), key=lambda a: -a["at"])


def _ask_frame(p: dict, emit, cancel, since: float) -> None:
    """The question under this answer once more as a frame of its own, for an app that shows it with buttons."""
    if _code_caps(p) and (asks := _open_questions(p, emit, cancel)) and asks[0]["at"] >= since - 1:
        emit({"t": "ask", "v": fixer_code.question(asks[0])})


def _code_note(p: dict, rec) -> str:
    if not _in_code(p) or _tune("code_projects", 1) < 1:
        return ""
    slot = p.get("slot")
    kept = brain_memory.RECORDS.steps(rec.chat, {brain_memory.DEFAULT: rec.key}) if rec else None
    return fixer_code.note(slot, _mode_of(p), _says_mode(p), lambda pid: fixer_code.base_of(kept or [], pid), _open_questions(p), _chat_ctx())


class _CodeEnv:
    """The server's half of the code page (fixer_code.Page), for one request."""

    def __init__(self, p: dict, keys: dict, emit, cancel):
        self.p, self.keys, self.emit, self.cancel = p, keys, emit, cancel
        self.slot, self.chat, self.phone = p["slot"], _chat_of(p["slot"]).casefold(), str(p.get("_phone") or "")

    def _jobs(self) -> list:
        return [j for j in list(QUEUE.side) if j.op == "chat" and j.state == "running" and str(j.slot).casefold() == self.chat]

    def running(self) -> str | bool:
        """The answer being written in this chat: its job's id (queue watch follows it), True when it has none, False = none runs."""
        jobs = self._jobs()
        return jobs[0].id if jobs else bool(ANSWERS.get(self.chat))

    def stop(self) -> bool:
        was = bool(self.running())
        for j in self._jobs():
            j.loop.call_soon_threadsafe(QUEUE.cancel, j, "cancelled")
        with ANSWERS_LOCK:
            for entry in ANSWERS.get(self.chat, []):
                entry["cancel"].set()
        return was

    def asks(self) -> list[dict]:
        return _open_questions(self.p, self.emit, self.cancel)

    def model(self) -> dict:
        repo = _chat_model(self.p.get("model"))
        return {"mode": _slot_name(self.p.get("model"), repo), "model": {"id": repo, "name": repo.split("/", 1)[-1].replace("-", " ")} if repo else None}

    def steps(self) -> list[dict] | None:
        return brain_memory.RECORDS.steps(self.chat, self.keys)

    def add(self, v: dict, ref: dict) -> None:
        """What he did on the page himself, among the steps of the chat."""
        rec = brain_memory.RECORDS.enter(self.chat, brain_memory.DEFAULT, self.phone, False, self.keys)
        if rec:
            brain_memory.RECORDS.step(rec, 0, {"id": f"{secrets.token_hex(3)}-1", **v}, ref)
            _keep_record(self.chat)


def job_code(p: dict, emit, cancel):
    """The code page: {"action": state|steps|output|diff|files|file|stop|job_stop|undo|projects|open, "slot": the chat, "mode",
    "model", "vault", ...}, answered with one {"t":"info","code":{"action",...}}. Only chats of Default's room."""
    keys, slot = _take_keys(p), p.get("slot")
    if not isinstance(slot, str) or not slot.startswith("chat:") or slot.count(":") != 1:
        raise UserFacing("Your computer doesn't know that request.")
    if _tune("code_projects", 1) < 1:
        raise UserFacing("Code projects are switched off on your computer.")
    p = {k: v for k, v in p.items() if k in ("slot", "mode", "mode_level", "model", "action", "step", "job", "path", "from", "after", "to", "name", "_phone")}
    chat = _chat_of(slot).casefold()
    with ROOM_LOCK:
        room = _room_of(chat)
    if _mode_of(p) != brain_memory.DEFAULT or (room and room["mode"] != brain_memory.DEFAULT):
        raise UserFacing("This chat belongs to another mode.")
    me = fixer_self.Turn(slot, "", lambda f: None)
    try:
        page = fixer_code.Page(slot, _work_on(p, me, lambda f: None, cancel), _CodeEnv(p, keys, lambda f: None, cancel))
        emit({"t": "info", "code": page.do(p)})
    except fixer_work.Trouble as e:
        said = str(e).rstrip(".")
        raise UserFacing(said[:1].upper() + said[1:] + ".") from None


PICTURES_ADDED = MODELS / "added"                        # picture models put there by the chat, by ComfyUI's own folder names


class _Local:
    """A file on the disk, read as a download is."""

    def __init__(self, path: Path):
        self.f, self.headers = open(path, "rb"), {"Content-Length": str(path.stat().st_size)}
        self.read, self.close = self.f.read, self.f.close


class _HandsEnv:
    """What fetching and putting in place need from this server (fixer_hands.Hands.env). `p`: the chat's request; None in a side job."""

    def __init__(self, p: dict | None = None, emit=None):
        self.p, self.emit = p or {}, emit

    tune = staticmethod(lambda name, default: _tune(name, default))
    open = staticmethod(lambda link, headers: _open_checked(link, headers=headers))
    post = staticmethod(lambda link, data, headers, timeout, method="POST", watch=None: _open_checked(
        link, timeout, headers=headers, data=data, method=method, watch=watch))      # fixer_links.py
    free = staticmethod(lambda: shutil.disk_usage(ROOT).free)

    # ---- keeping a skill (fixer_learn.py)

    kept = staticmethod(lambda: KEPT)
    chat_of = staticmethod(lambda slot: _chat_of(slot).casefold())

    @staticmethod
    def skill_off(name: str, anew: bool = False) -> bool:
        """Did he switch that skill off? `anew`: it is a new one, or gone, so nothing is remembered about the name."""
        with SETTINGS_LOCK:
            everything = _settings_to_change()
            off = _skills_off(everything)
            if anew and name.casefold() in off:
                everything["skills_off"] = [n for n in everything["skills_off"] if n.casefold() != name.casefold()]
                _save_owner(everything)
        return not anew and name.casefold() in off

    # ---- putting in place (fixer_place.py)

    def put(self, card: dict, part: dict, work=None) -> str:
        return fixer_place.put(card, part, self, work)

    def slot_name(self) -> str:
        return _slot_for(self.p.get("model"))["name"]

    chat_folder = staticmethod(lambda: BASALT_DIR / "model")
    knows = staticmethod(lambda pack: _family(pack) in FAMILIES and bool(_family(pack)))
    picture_folder = staticmethod(lambda kind: PICTURES_ADDED / kind)

    @staticmethod
    def pictures_changed() -> None:
        if not QUEUE.busy():                             # never under a picture or video that is being drawn
            COMFY.stop()                                 # so the next one sees it

    @staticmethod
    def _point(name: str, model: str | None, only_if: str | None = None) -> tuple[str, str | None]:
        """Points one slot at a model: (its name, what it pointed at). Loads nothing: the next message does, and lets the other go."""
        _slots()                                         # the first run's save, before the lock: it takes it too
        with SETTINGS_LOCK:
            everything = _settings_to_change()
            now = _parse_slots(everything) or _first_slots(next(iter(_chat_packs()), None))
            slot = next((s for s in now["slots"] if s["name"].casefold() == name.casefold()), None) \
                or next(s for s in now["slots"] if s["name"] == now["active"])
            was = slot["model"]
            if only_if is None or was == only_if:
                slot["model"] = model
                _save_owner({**everything, "chat_slots": now})
        return slot["name"], was

    @classmethod
    def use_model(cls, name: str, pack: Path) -> tuple[str, str | None]:
        return cls._point(name, next(i for i, f in _chat_packs().items() if f == pack))

    @classmethod
    def model_back(cls, name: str, pack: Path, before: str | None) -> None:
        """The slot as it was, if it still points at this one."""
        if ident := next((i for i, f in _chat_packs().items() if f == pack), None):
            cls._point(name, before, only_if=ident)

    engine_home = staticmethod(lambda: BASALT_DIR / "engine")

    @staticmethod
    def engine_now(kind: str = ".basalt") -> Path | None:
        """The folder of the engine that models of this kind start with next."""
        pack = _pack()
        exe = _engine(pack if pack and _kind(pack) == kind else Path("any" + kind))
        return exe.parents[1] if exe else None

    engine_for = staticmethod(lambda kind: _engine(Path("any" + kind)) is not None)

    @staticmethod
    def engine_needed(kinds: list[str]) -> str:
        """The models of these kinds that a mode of the chat is set to."""
        packs, used = _chat_packs(), {s["model"] for s in _slots()["slots"]}
        return ", ".join(f"`{_pack_name(f)}`" for i, f in packs.items() if i in used and _kind(f) in kinds)

    @staticmethod
    def engine_name() -> str:
        exe = _engine()
        return exe.parents[1].name if exe else "none"

    @staticmethod
    def converter() -> Path | None:
        """Basalt's own converter of raw weights and GGUF files, when the engine here holds it."""
        exe = _engine()
        return fe.converter(exe.parents[1]) if exe else None

    @staticmethod
    def model_room() -> int:
        """The largest chat model this PC can hold, card and RAM together, in bytes; 0 = not known."""
        card, ram = _gpu_info()[2], _ram()[1]
        return int(max(0.0, card + ram - 10) * 1024 ** 3) if ram else 0

    @staticmethod
    def engine_runs(folder: Path) -> bool:
        args = getattr(LLAMA.proc, "args", None)
        return LLAMA.alive() and isinstance(args, list) and Path(args[0]).parents[1] == folder

    @staticmethod
    def in_use(p: Path) -> str:
        ident = next((i for i, f in _chat_packs().items() if f == p), None)
        if ident is None:
            return ""
        if any(s["model"] == ident for s in _slots()["slots"]):
            return "another mode of the chat uses that model"
        return "that model is loaded now; it can be taken back after the next message" if _loaded() == ident else ""

    @staticmethod
    def add_on(src: Path, part: dict) -> str:
        """An add-on that is here already, through the same checks and into the same library as one added in the app."""
        import urllib.parse
        card, out = part["from"], []
        host = urllib.parse.urlsplit(card["link"]).hostname or ""
        civitai = host.removeprefix("www.") in ("civitai.com", "civitai.red")
        family = part.get("to") or ""
        if family and family not in LORA_FAMILIES:
            raise UserFacing("to is one of " + ", ".join(LORA_FAMILIES))
        plan = {"source": "civitai" if civitai else "link", "source_id": "" if civitai else card["url"], "base": "", "triggers": [],
                "name": re.sub(r"\.safetensors$", "", part["name"], flags=re.I), "nsfw": card.get("nsfw", True),      # (not known: counted as 18+)
                "files": [{"name": re.sub(r"(\.safetensors)?$", ".safetensors", part["name"], count=1, flags=re.I), "url": card["url"], "size": card["size"], "sha256": card["got"],
                           "pickle": None, "virus": None}]}
        job_lora_add({"family": family}, out.append, threading.Event(), plan, lambda _: _Local(src))
        got = next(f for f in out if f.get("t") == "info")
        src.unlink(missing_ok=True)
        return f"`{plan['name']}` is with the add-ons ({got['added'][0]['family']})." + (f" {got['warning']}" if got.get("warning") else "")

    @staticmethod
    def known_folder(name: str) -> Path | None:
        """Desktop, Documents or Downloads where Windows has them (they may be in OneDrive or on another disk)."""
        import winreg
        key = {"desktop": "Desktop", "documents": "Personal", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}[name]
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                return Path(os.path.expandvars(winreg.QueryValueEx(k, key)[0]))
        except OSError:
            p = Path.home() / name.capitalize()
            return p if p.is_dir() else None

    # ---- the settings (fixer_knobs.py): each through the function that already keeps it

    local, change_local = staticmethod(lambda: _local_config()), staticmethod(lambda how: _change_local(how))
    voice = staticmethod(lambda: _speech()["voice"])
    store = staticmethod(lambda: STORE)                  # his skills (skill_store.py)
    voices = staticmethod(lambda: {v["id"]: v["name"] for v in _voice_rows()} if SPEAKER.available() else {})
    use_voice = staticmethod(lambda ident: _save_speech(voice=ident))
    skill_options = staticmethod(lambda: STORE.options())
    set_skill_option = staticmethod(lambda key, on: STORE.set_options({key: on}))
    chat_models = staticmethod(lambda: {i: i.split("/", 1)[-1].replace("-", " ") for i in _chat_packs()})
    loaded = staticmethod(lambda: _loaded() or "")
    engine_mark = staticmethod(lambda: hashlib.sha256(str(LLAMA.key).encode()).hexdigest()[:8] if LLAMA.running() else "")

    def adult(self) -> bool:
        return self.p.get("safe") is False

    @staticmethod
    def modes(mode: str) -> list[dict]:
        """The ordinary mode and the one that asks, no other: {"name", "sealed"}."""
        rows = [(s["name"], _mode_of({"model": "slot:" + s["name"]})) for s in _slots()["slots"]]
        return [{"name": n, "sealed": m != brain_memory.DEFAULT} for n, m in rows if m in (brain_memory.DEFAULT, mode)]

    slot_model = staticmethod(lambda name: _slot_for("slot:" + name)["model"])

    @classmethod
    def point(cls, name: str, model: str) -> None:
        cls._point(name, model)

    def model(self, ident: str = "") -> dict | None:
        """One chat model's settings, by the names its page in the app has; none named: the one that answers here."""
        ident = ident or _chat_model(self.p.get("model"))
        if (pack := _chat_packs().get(ident)) is None:
            return None
        cfg = _model_settings(pack=pack)
        flat = lambda c: {**({"effort": c["effort"]} if "effort" in c else {}),  # noqa: E731
                          **{f"{b}.{k}": v for b in ("thinking", "not_thinking", "start") for k, v in (c.get(b) or {}).items()}}
        return {"id": ident, "name": ident.split("/", 1)[-1].replace("-", " "), "now": flat(cfg), "own": flat(cfg["owner"]), "ranges": _ranges(cfg),
                "efforts": {e: _LEVELS.get(e, e.capitalize()) for e in cfg["efforts"]}, "not_thinking": "off" in cfg["efforts"], "sampling": _SAMPLING_NAMES}

    @staticmethod
    def set_model(ident: str, key: str, value) -> None:
        block, _, k = key.partition(".")
        _change_settings(_chat_packs()[ident], {block: {k: value} if k else value})

    @staticmethod
    def engine_again(ident: str = "") -> None:
        """The chat model starts again for the next message, once nothing is being written. `ident`: only when it is that one."""
        mark = getattr(LLAMA, "key", None)

        def later():
            end = time.monotonic() + 1800
            while CHATS_ACTIVE or ANSWERING or fixer_work.active():
                if time.monotonic() > end:
                    return
                time.sleep(0.5)
            if LLAMA.alive() and getattr(LLAMA, "key", None) == mark and ident in ("", _loaded()):
                LLAMA.stop()
        if LLAMA.alive() and ident in ("", _loaded()):
            threading.Thread(target=later, daemon=True, name="settings-start").start()

    def start(self, card: dict) -> bool:
        """A large download as a side job of its own, with the work card. False: this chat can't have one."""
        loop = self.p.get("_loop")
        if loop is None or not self.p.get("_phone") or not str(card["slot"]).startswith("chat:"):
            return False
        job = _fetch_job(card)
        loop.call_soon_threadsafe(QUEUE.start_side, job, loop)
        self.emit({"t": "started", "id": job.id, "kind": "work" if "work" in (self.p.get("caps") or []) else "hunt", "label": job.label})
        return True


fixer_knobs.SERVER = _HandsEnv                            # what puts a setting back outside an answer goes through


def _hands_on(p: dict | None = None) -> bool:
    return _tune("hands", 1) >= 1


def _hands(p: dict, me, emit, cancel, work, said: str | None = None, always: bool = False):
    """The hands of one answer (fixer_hands.py); None when they are switched off (local.json hands 0). `always`: also then, for his
    yes to what is not a hand."""
    if not always and not _hands_on(p):
        return None
    return fixer_hands.Hands(p.get("slot"), _mode_of(p), str(p.get("_phone") or ""), me.ask if said is None else said, me, emit, cancel,
                             _HandsEnv(p, emit), work)


def _yes_sources(p: dict, emit, cancel) -> list:
    """Everything that can have asked him something in this chat, for fixer_yes.owner_said: work that goes on by itself, a voice,
    and the yes book (the hands, Fixer's own code, skills, projects)."""
    slot = str(p.get("slot") or "chat")
    chat = _chat_of(slot).casefold()
    fixer_self.carry_over()

    def voice():
        v = VOICE_ASKED.get(chat)
        return [{"id": "voice", "at": v["at"], "text": "**Add that voice?**\n\nReply **yes** or **no**."}] if v and not v["ok"] else []

    def hands(text, ask, always):
        me = fixer_self.Turn(slot, "", emit)
        got = _hands({**p, "slot": slot}, me, emit, cancel, work := _work_on(p, me, emit, cancel), "", True)
        if _code_caps(p):                                # what his yes starts is a step like any other
            steps = _steps_for(p, emit, work, brain_memory.RECORDS.chats.get(chat), 0)

            def shows(name, args):
                step = steps.begin(brain_agent.step_of(name, args))
                return lambda said: steps.end(step, said if brain_agent._worked(name, args, said) else "That didn't work")
            got.shows = shows
        return got.answer(text, ask, always)
    return [fixer_yes.Source(lambda: fixer_work.questions(slot),
                             lambda text, a, always: fixer_work.owner_said(text, emit, slot, _WorkStart(p, emit).go_on, a["id"], always) or False,
                             lambda a: fixer_work.shown_again(a["id"])),
            fixer_yes.Source(voice, lambda text, a, _: bool(_voice_answer(text, slot)), lambda a: VOICE_ASKED[chat].update(at=time.time())),
            fixer_yes.Source(lambda: fixer_hands.waiting(slot, _hands_on(p)), hands, lambda a: fixer_yes.shown_again(a["id"]))]


def _fetch_job(card: dict) -> Job:
    """The side job of a large download, under the id the phone knows, with the report it has not collected."""
    job = Job("fetch", {"slot": f"{card['slot']}:get-{card['id']}", "item": card["id"], "ack": True, "label": card["name"], "mode": card["mode"]}, card["phone"])
    job.id, job.count, job.results = card["job"], card["n"], list(card["out"])
    return job


def job_fetch(p: dict, emit, cancel):
    fixer_fetch.go(p["item"], _HandsEnv(), emit, cancel)


def _fetch_again() -> None:
    """At the start of the server (on the loop): downloads go on from where they were, and a report not collected waits again."""
    fixer_place.tidy()
    for card in fixer_fetch.unfinished():
        if not card["job"]:                              # a small one, cut off inside its answer: get with its id goes on
            fixer_fetch.change(card["id"], state="stopped")
            continue
        job = _fetch_job(card)
        if card["state"] == "going":
            QUEUE.start_side(job, QUEUE.loop)
        else:
            job.loop, job.state, job.finished = QUEUE.loop, "ready", time.monotonic()
            QUEUE.side.append(job)


def _work_on(p: dict, me, emit, cancel):
    """The project tools of one answer; None when they are switched off (local.json code_projects 0)."""
    if _tune("code_projects", 1) < 1:
        return None
    slot = p.get("slot")
    work = fixer_work.Work(slot, _mode_of(p), me, emit, cancel, held=lambda: dict(SHELF.chat(str(slot or "chat"))["files"]),
                           fetch=_repository, moved=_says_mode(p), runs=_tune("run_code", 1) >= 1, minutes=_tune("run_minutes", 5),
                           memory_gb=_tune("run_memory_gb", 2), disk_mb=_tune("run_disk_mb", 1024))
    if _tune("code_sessions", 1) >= 1 and p.get("_loop") is not None and p.get("_phone") and str(slot or "").startswith("chat:"):
        work.start = _WorkStart(p, emit)
    return work


# ---- work that goes on by itself (12-25, fixer_work.Session): a side job per session. It holds the chat model only while it
# asks it something, and his own chat, a picture or a video always goes first.

class _WorkStart:
    """What a chat's answer needs from the server to start, take up or stop such work."""

    def __init__(self, p: dict, emit):
        self.p, self.emit = p, emit

    @property
    def about(self) -> dict:
        p = self.p
        reader = brain_files.Desk(SHELF, str(p.get("slot") or "chat"), None, self.emit, threading.Event())
        return {"mode": _mode_of(p), "phone": str(p.get("_phone") or ""), "model": p.get("model"), "think": p.get("think"),
                "effort": p.get("effort"), "words": lambda name, data: reader._contents(name, data)[0]}

    def go_on(self, s: dict, old: str) -> None:
        loop = self.p.get("_loop") or QUEUE.loop
        job = _work_job(s)
        loop.call_soon_threadsafe(_work_starts, job, loop, old)
        self.emit({"t": "started", "id": job.id, "kind": "work" if "work" in (self.p.get("caps") or []) else "hunt", "label": job.label})

    def stop(self, id_: str) -> None:
        if job := QUEUE.find(id_):
            job.loop.call_soon_threadsafe(QUEUE.cancel, job)


def _work_job(s: dict, frames: list[dict] | None = None) -> Job:
    """The side job of a session, under the id the phone knows, with what the phone has not collected."""
    job = Job("work", {"slot": s["slot"] + ":work", "sid": s["id"], "ack": True, "label": s["title"], "mode": s["mode"]}, s["phone"])
    job.id, job.count = s["job"], s["n"]
    job.results = fixer_work._out(s["id"]) if frames is None else frames
    return job


def _work_starts(job: Job, loop, old: str = "") -> None:
    if old and (was := QUEUE.find(old)):                 # its messages went over to the new job
        QUEUE._drop(was, "It goes on as new work.")
    QUEUE.start_side(job, loop)


class _GivesWay:
    """The cancel of one round of work on an engine that takes one request at a time: his Stop, or a chat of his that
    arrives while it runs. `cut`: it was the chat, so what came of the round is thrown away and the round is done again."""

    def __init__(self, stop, chat):
        self.stop, self.chat, self.cut = stop, chat, False

    def is_set(self) -> bool:
        if not self.stop.is_set() and self.chat():
            self.cut = True
        return self.cut or self.stop.is_set()


class _WorkEnv:
    """The chat model and the web, for a session. Raises only after three failures of the engine in a row."""

    def __init__(self, s: dict):
        self.s, self.waited, self.failed = s, 0.0, 0

    tune = staticmethod(lambda name, default: _tune(name, default))
    quitting = staticmethod(lambda: _QUITTING.is_set())
    read = staticmethod(lambda url: _read_page(url))
    hands = staticmethod(lambda emit: _HandsEnv(None, emit))         # for its fetch (fixer_hands.py)

    @staticmethod
    def search(query: str) -> str:
        return "\n\n".join(f"{i}. {r['title']}\n{r['url']}\n{r['content']}" for i, r in enumerate(_web_results(query, 8), 1))

    def _model(self) -> str | None:
        """The chat model that is up, whichever that is: a session never swaps his model for another. Its chat's own when none is."""
        return LLAMA.repo if LLAMA.running() and LLAMA.repo else _chat_model(self.s["model"])

    def window(self) -> int:
        return _chat_ctx(self._model())

    @staticmethod
    def _chatting() -> bool:
        return CHATS_ACTIVE > sum(j.op == "hunt" and j.state == "running" for j in QUEUE.side)

    def _in_the_way(self) -> str:
        """Who goes first right now ("" = nobody)."""
        if self._chatting() or time.monotonic() - LAST_CHAT < _tune("work_after_chat_s", 3):
            return "Waiting for the chat"
        if VIDEO_BUSY.is_set() or LLAMA.paused_for:
            return "Waiting for the video"
        if not LLAMA.running() and _card_busy(self._model()):
            return "Waiting for a picture"
        return "Waiting for the chat model" if LLAMA.starting else ""

    def ask(self, msgs: list, tools: list, closed: bool, cancel, status):
        while True:
            t, said = time.monotonic(), ""
            while not cancel.is_set() and (word := self._in_the_way()):
                if word != said:
                    status(word)
                    said = word
                time.sleep(0.25)
            self.waited += time.monotonic() - t
            if cancel.is_set():
                return "", [], ""
            if said:
                status("")
            t = time.monotonic()
            try:
                if got := self._once(msgs, tools, closed, cancel):
                    return got
                self.waited += time.monotonic() - t      # cut off for his chat: not a failure, and not the step's time
            except UserFacing:
                if cancel.is_set():
                    return "", [], ""
                if self._in_the_way():
                    continue                             # a video or a picture took the card in between: not a failure
                self.failed += 1
                if self.failed >= 3:
                    raise
                cancel.wait(5 * self.failed)

    def _once(self, msgs, tools, closed, cancel):
        global CHATS_ACTIVE, LAST_USE
        repo, mind = self._model(), []
        choice = gguf_choice(repo)
        if choice is None:
            raise UserFacing("There is no chat model on your computer")
        with WORK_ASKS:                                  # counted only while it asks: the model stays, and nothing else waits for it
            port = LLAMA.ensure(repo, choice, lambda _s: None)
            _served(self.s["slot"])
            if LLAMA.slots < 2:                          # his message would wait for the whole round
                cancel = _GivesWay(cancel, self._chatting)
            p = {"_raw": msgs, "_tools": tools, "_closed": closed, "_slot": WORK_SLOT, "_thought": mind, "slot": self.s["slot"],
                 "think": self.s.get("think"), "effort": self.s.get("effort"), "max_tokens": 8000}
            text, calls = _chat_llama_once(p, lambda _f: None, cancel, port)
        LAST_USE = time.monotonic()
        self.failed = 0
        if getattr(cancel, "cut", False):
            return None
        return text, calls, "".join(mind)


WORK_ASKS = threading.Lock()                             # one round at a time, over all sessions


def job_work(p: dict, emit, cancel):
    s = fixer_work._open_session(p["sid"])
    if s:
        fixer_work.go(p["sid"], _WorkEnv(s), emit, cancel)


def _work_again() -> None:
    """At the start of the server (on the loop): work that was going on goes on, and what was not collected waits again."""
    if _tune("code_projects", 1) < 1 or _tune("code_sessions", 1) < 1:
        return
    for s, frames in fixer_work.unfinished():
        job = _work_job(s, frames)
        if s["state"] in fixer_work.GOING:
            _work_starts(job, QUEUE.loop)
        else:
            job.loop, job.state, job.finished = QUEUE.loop, "ready", time.monotonic()
            QUEUE.side.append(job)


def _repository(link: str) -> bytes:
    """A public repository as the zip its own site makes of it. Nothing is cloned; what the site refuses is said as it is."""
    m = re.fullmatch(r"https://(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)/([\w./-]+?)(?:\.git)?/?", link.split("#")[0].split("?")[0])
    path, _, ref = (m.group(2) if m else "").partition("/-/tree/" if m and m.group(1) == "gitlab.com" else "/tree/")
    parts = path.split("/")
    if not m or len(parts) < 2 or (len(parts) > 2 and m.group(1) != "gitlab.com") or ".." in parts:
        raise UserFacing("That is not the link of a repository on github.com, gitlab.com or codeberg.org")
    ref = ref.strip("/") or "HEAD"
    url = f"https://{m.group(1)}/{path}/" + (f"-/archive/{ref}/{parts[-1]}.zip" if m.group(1) == "gitlab.com" else f"archive/{ref}.zip")
    r = _open_checked(url, timeout=120)
    try:
        data = r.read(100 * 2 ** 20 + 1)
    finally:
        r.close()
    if len(data) > 100 * 2 ** 20:
        raise UserFacing("That repository is over 100 MB")
    return data


def _read_page(url: str, cancel=None) -> str:
    """The words of a public web page, for the chat agent. Never an address inside this network: the socket guard checks
    every connection, redirects included. Nothing is kept."""
    import urllib.request
    if not re.match(r"https?://", url, re.I):
        raise UserFacing("that isn't a web link")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with _SongNetGuard():
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; FixerDesktop/1)",
                                                              "Accept": "text/html,text/plain"}), timeout=12) as r:
            kind = (r.headers.get_content_type() or "").lower()
            if not (kind.startswith("text/") or "xhtml" in kind or "json" in kind):
                raise UserFacing(f"that link is a file ({kind}), not a page: fetch gets files")
            data, end = b"", time.monotonic() + 15          # the timeout above is per read; this is for the whole page
            while len(data) < 1_500_000 and time.monotonic() < end and not (cancel is not None and cancel.is_set()):
                more = r.read1(65536)
                if not more:
                    break
                data += more
            raw = data.decode(r.headers.get_content_charset() or "utf-8", "replace")
            at = r.geturl()
    return brain_agent.page_text(raw) + brain_agent.page_links(raw, at) if "html" in kind else raw[:brain_agent.PAGE_CHARS]


# ---------------------------------------------------------------- browser capability (12-23)
# Stock headless Chromium (Playwright) as a local service on 127.0.0.1, beside this file (browser_service.py). It renders
# a page's own JavaScript when the plain _read_page comes back empty or cut off. It is additive: search and _read_page
# are unchanged. Optional -- when Playwright isn't installed the browser tools are simply not offered. The service
# refuses any link that is or resolves to an address inside this network, so it can never be steered at the NAS or
# localhost (browser_service.host_public, the same policy as _song_host_public).
BROWSER_PORT = int(os.environ.get("FIXER_BROWSER_PORT", "0"))   # 0 = a free one, new at every start
BROWSER_SCRIPT = Path(__file__).with_name("browser_service.py")
BROWSER_HOME = ROOT / "browsers"
BROWSER_ON = os.environ.get("FIXER_BROWSER", "1") == "1"


def _hand_over(proc, line: str) -> None:
    """12-24: gives a program we just started its key as one line on stdin (then closed): never on its command line or in
    its environment, which any program of this account can list."""
    try:
        proc.stdin.write(line.encode("utf-8") + b"\n")
        proc.stdin.close()
    except OSError:
        pass                                               # it ended already: the caller's wait loop sees that


def _proves(answer, key: str, nonce: str) -> bool:
    """Did whatever answers on the port know this start's key? Asked before the key itself is sent there."""
    return isinstance(answer, str) and hmac.compare_digest(answer.encode("utf-8", "replace"),
                                                           hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest().encode())


class Browser:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.port, self.key = BROWSER_PORT, ""             # 12-24: both new at every start
        self.lock = threading.Lock()
        self._ok: bool | None = None

    def available(self, cap: str | None = None) -> bool:
        if self._ok is None:
            import importlib.util
            # Its Chromium lives in Fixer's own folder: under AppData it is invisible to a server started by another app than the
            # one that installed it (Windows gives a store app a private AppData).
            self._ok = (BROWSER_ON and BROWSER_SCRIPT.is_file() and any(BROWSER_HOME.glob("chromium*"))
                        and importlib.util.find_spec("playwright") is not None)
        return self._ok

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _get(self, path: str, timeout: float = 3, headers: dict | None = None) -> dict:
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers or {"X-Fixer-Key": self.key})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")

    def ensure(self) -> None:
        with self.lock:
            if self.running():
                return
            if not self.available():
                raise UserFacing("The browser on your computer isn't installed. Re-run the installer to add it.")
            self.port, self.key = BROWSER_PORT or _free_port(), secrets.token_hex(32)
            env = {**os.environ, "FIXER_BROWSER_PORT": str(self.port), "FIXER_BROWSER_HOST": "127.0.0.1",
                   "PLAYWRIGHT_BROWSERS_PATH": str(BROWSER_HOME)}
            self.proc = subprocess.Popen([sys.executable, str(BROWSER_SCRIPT)], stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _JOB.add(self.proc)                            # dies with this server, however it exits
            _hand_over(self.proc, self.key)
            nonce = secrets.token_hex(16)
            deadline = time.time() + 90                    # the first run may unpack Chromium
            while time.time() < deadline:
                if self.proc.poll() is not None:
                    self.proc = None
                    raise UserFacing("The browser on your computer couldn't start.")
                try:
                    proof = self._get("/health", timeout=2, headers={"X-Fixer-Nonce": nonce}).get("proof")
                    if not _proves(proof, self.key, nonce):
                        log.warning("something else answers on the browser's port; not using it")
                        break
                    h = self._get("/health", timeout=2)
                except Exception:                          # noqa: BLE001
                    time.sleep(0.5)
                    continue
                if h.get("browser_error"):
                    raise UserFacing("The browser engine couldn't start: " + str(h["browser_error"])[:200])
                return
            self.proc.kill()                               # never leave one running that was not proven
            self.proc = None
            raise UserFacing("The browser on your computer took too long to start.")

    def post(self, path: str, body: dict, timeout: float = 40) -> dict:
        """One JSON call to the service (starting it first). Raises UserFacing in plain words on any transport error."""
        self.ensure()
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Fixer-Key": self.key}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except UserFacing:
            raise
        except Exception as e:                             # noqa: BLE001
            raise UserFacing(f"the browser didn't answer ({type(e).__name__})") from e


BROWSER = Browser()


# ---------------------------------------------------------------- speaking (12-25)
# Replies are spoken aloud, with voices designed by talking freely to the chat. Kokoro reads replies on the processor;
# VoxCPM2 invents a voice on the graphics card, as a job in the line. Each runs in its own Python (ROOT/voice/<tool>/venv) as a
# child fed JSON lines on stdin and answering with JSON lines on stdout: what is said and how it sounds never touches a
# port, a command line, the log or the disk. Nothing spoken is kept; only voices are, sealed.
VOICE_DIR = ROOT / "voice"
VOICES = VOICE_DIR / "voices"                          # one sealed file per made voice: its numbers, its masters and their words
STOCK_VOICE = "af_heart"
SPEECH_RATE = 24_000                                   # Kokoro's; 16-bit mono, 48,000 bytes a second
SPEAK_AHEAD_S = 30                                     # how far the sound may run ahead of the listener
TAKE_COUNT = 3
SAMPLE = ("This is how a reply will sound: the short ones, the long ones, and the ones that end with a question. "
          "Shall we start?")
TAKE_WORDS = ("The kettle is on, the rain has stopped for now, and there is time to sit down and talk it through. Some days "
              "move quickly, others take their time, and either way it is good to hear a familiar voice.")
SOUND_LIMIT_S = 300                                    # one recording
NO_SPEAKER = "The speaker isn't installed on your computer."
VOICE_LOCK = threading.RLock()                         # the voice files
VOICE_SEEN: dict[str, tuple] = {}                      # file name -> (its state on disk, name, where it came from)
TAKES: dict[str, dict] = {}                            # chat -> takes waiting for his pick; memory only, a day at most
VOICE_ASKED: dict[str, dict] = {}                      # chat -> voice files from links he was shown: {"at", "links", "ok"}; as TAKES
VOICE_FILE_MAX = 2_000_000                             # a voice file is half a megabyte
VOICE_SITES = ("huggingface.co", "github.com", "raw.githubusercontent.com")
VOICE_BAD = "That file isn't a voice this speaker can use."
STOCK_FROM = "https://huggingface.co/hexgrad/Kokoro-82M/resolve/f3ff3571791e39611d31c381e3a41a3af07b4987/voices/"
STOCK_VOICES = {                                       # id: (size, SHA-256); the English ones: the speaker here reads no other language
    "af_alloy": (523425, "6d877149dd8b348fbad12e5845b7e43d975390e9f3b68a811d1d86168bef5aa3"),
    "af_aoede": (523425, "c03bd1a4c3716c2d8eaa3d50022f62d5c31cfbd6e15933a00b17fefe13841cc4"),
    "af_bella": (523425, "8cb64e02fcc8de0327a8e13817e49c76c945ecf0052ceac97d3081480e8e48d6"),
    "af_heart": (523425, "0ab5709b8ffab19bfd849cd11d98f75b60af7733253ad0d67b12382a102cb4ff"),
    "af_jessica": (523435, "cdfdccb8cc975aa34ee6b89642963b0064237675de0e41a30ae64cc958dd4e87"),
    "af_kore": (523420, "8bfbc512321c3db49dff984ac675fa5ac7eaed5a96cc31104d3a9080e179d69d"),
    "af_nicole": (523430, "c5561808bcf5250fe8c5f5de32caf2d94f27e57e95befdb098c5c85991d4c5da"),
    "af_nova": (523420, "e0233676ddc21908c37a1f102f6b88a59e4e5c1bd764983616eb9eda629dbcd2"),
    "af_river": (523425, "e149459bd9c084416b74756b9bd3418256a8b839088abb07d463730c369dab8f"),
    "af_sarah": (523425, "49bd364ea3be9eb3e9685e8f9a15448c4883112a7c0ff7ab139fa4088b08cef9"),
    "af_sky": (523351, "c799548aed06e0cb0d655a85a01b48e7f10484d71663f9a3045a5b9362e8512c"),
    "am_adam": (523420, "ced7e284aba12472891be1da3ab34db84cc05cc02b5889535796dbf2d8b0cb34"),
    "am_echo": (523420, "8bcfdc852bc985fb45c396c561e571ffb9183930071f962f1b50df5c97b161e8"),
    "am_eric": (523420, "ada66f0eefff34ec921b1d7474d7ac8bec00cd863c170f1c534916e9b8212aae"),
    "am_fenrir": (523430, "98e507eca1db08230ae3b6232d59c10aec9630022d19accac4f5d12fcec3c37a"),
    "am_liam": (523420, "c82550757ddb31308b97f30040dda8c2d609a9e2de6135848d0a948368138518"),
    "am_michael": (523435, "9a443b79a4b22489a5b0ab7c651a0bcd1a30bef675c28333f06971abbd47bd37"),
    "am_onyx": (523420, "e8452be16cd0f6da7b4579eaf7b1e4506e92524882053d86d72b96b9a7fed584"),
    "am_puck": (523420, "dd1d8973f4ce4b7d8ae407c77a435f485dabc052081b80ea75c4f30b84f36223"),
    "am_santa": (523425, "7f2f7582fa2b1f160e90aafe6d0b442a685e773608b6667e545d743b073e97a7"),
    "bf_alice": (523425, "d292651b6af6c0d81705c2580dcb4463fccc0ff7b8d618a471dbb4e45655b3f3"),
    "bf_emma": (523420, "d0a423deabf4a52b4f49318c51742c54e21bb89bbbe9a12141e7758ddb5da701"),
    "bf_isabella": (523440, "cdd4c37003805104d1d08fb1e05855c8fb2c68de24ca6e71f264a30aaa59eefd"),
    "bf_lily": (523420, "6e09c2e481e2d53004d7e5ae7d3a325369e130a6f45c35a6002de75084be9285"),
    "bm_daniel": (523430, "fc3fce4e9c12ed4dbc8fa9680cfe51ee190a96444ce7c3ad647549a30823fc5d"),
    "bm_fable": (523425, "d44935f3135257a9064df99f007fc1342ff1aa767552b4a4fa4c3b2e6e59079c"),
    "bm_george": (523430, "f1bc812213dc59774769e5c80004b13eeb79bd78130b11b2d7f934542dab811b"),
    "bm_lewis": (523425, "b5204750dcba01029d2ac9cec17aec3b20a6d64073c579d694a23cb40effbd0e"),
}
SPEAKING: dict[str, object] = {}                       # phone -> the `speak` request that has its ear

VOICE_HEAD = r'''
import base64, io, json, os, sys
OUT = os.fdopen(os.dup(1), "wb")
os.dup2(2, 1)                            # what a library prints never mixes with the answers
R = os.environ["FIXER_VOICE"]


def say(**d):
    OUT.write(json.dumps(d).encode() + b"\n")
    OUT.flush()


def b64(b):
    return base64.b64encode(b).decode()

'''
KOKORO_RUN = VOICE_HEAD + r'''
try:
    import numpy as np
    import torch
    torch.set_num_threads(int(os.environ.get("FIXER_VOICE_THREADS") or 8))
    from kokoro import KModel, KPipeline
    REPO = "hexgrad/Kokoro-82M"
    model = KModel(repo_id=REPO, config=R + "/model/config.json", model=R + "/model/kokoro-v1_0.pth").to("cpu").eval()
    pipes, tuner = {}, None

    def pack(v):                         # a stock voice by its name, a made one as its numbers
        if "stock" in v:
            return torch.load(R + "/model/voices/" + os.path.basename(v["stock"]) + ".pt", weights_only=True)
        return torch.from_numpy(np.frombuffer(base64.b64decode(v["pack"]), "<f4").reshape(510, 1, 256).copy())

    def speak(text, v):
        code = v["stock"][0] if "stock" in v else "a"
        if code not in pipes:
            pipes[code] = KPipeline(lang_code=code, repo_id=REPO, model=model)
        for r in pipes[code](text, voice=pack(v)):
            if r.audio is None:
                continue
            x = np.clip(r.audio.numpy(), -1, 1)
            loud = np.flatnonzero(np.abs(x) > 0.01)      # it leaves 0.35 s of silence before and 0.5 s after each sentence
            if len(loud):
                x = x[max(0, loud[0] - 1200):loud[-1] + 6000]
            yield (x * 32767).astype("<i2").tobytes()

    for _ in speak("Ready when you are.", {"stock": sorted(f for f in os.listdir(R + "/model/voices") if f.endswith(".pt"))[0][:-3]}):
        pass                             # the very first sentence is the slow one
    say(ready=True)
except Exception as e:
    say(error=f"{type(e).__name__}: {e}"[:300])
    os._exit(1)
for line in sys.stdin.buffer:
    try:
        a = json.loads(line)
        if a["do"] == "say":
            for pcm in speak(a["text"], a["voice"]):
                say(pcm=b64(pcm))
        elif a["do"] == "convert":       # a clip -> a voice Kokoro can read with
            from inno_kokoro.enroll import Tuner, enroll, read
            tuner = tuner or Tuner(R + "/inno/model.safetensors", backend="torch", check_update=False)
            made, _ = enroll(*read(io.BytesIO(base64.b64decode(a["wav"]))), tuner)
            say(pack=b64(np.asarray(made, "<f4").tobytes()))
        elif a["do"] == "mix":
            one, two = (pack(v) for v in a["voices"])
            say(pack=b64((one * a["share"] + two * (1 - a["share"])).numpy().astype("<f4").tobytes()))
        elif a["do"] == "check":         # a file from a link: one plain voice and nothing else, or refused
            try:
                t = torch.load(io.BytesIO(base64.b64decode(a["file"])), map_location="cpu", weights_only=True)
                good = isinstance(t, torch.Tensor) and t.is_floating_point() and tuple(t.shape) == (510, 1, 256)
                t = t.detach().float() if good else None
                good = good and bool(torch.isfinite(t).all())
                made = b64(t.numpy().astype("<f4").tobytes()) if good else ""
            except Exception:
                good = False
            say(**({"pack": made} if good else {"bad": True}))
        say(end=True)
    except Exception as e:
        say(error=type(e).__name__)      # its kind only: the message could hold what was to be said
os._exit(0)                              # Fixer closed the line, or is gone
'''
VOXCPM_RUN = VOICE_HEAD + r'''
a = json.loads(sys.stdin.buffer.readline())
# No thread may sit reading stdin: on Windows, numpy's import then hangs on the pipe. end() and _JOB stop this program.
try:
    import soundfile as sf
    import torch
    from voxcpm import VoxCPM
    if not torch.cuda.is_available():
        raise RuntimeError("no graphics card")
    m = VoxCPM.from_pretrained(R + "/model", load_denoiser=False, optimize=False)
    say(ready=True)
    for n in range(a["takes"]):
        torch.manual_seed(a["seed"] + n)
        w = m.generate(text=f"({a['description']})" + a["words"], cfg_value=2.0, inference_timesteps=10)
        f = io.BytesIO()
        sf.write(f, w, m.tts_model.sample_rate, format="WAV", subtype="PCM_16")
        say(wav=b64(f.getvalue()))
    say(end=True)
except Exception as e:
    say(error=type(e).__name__)
os._exit(0)
'''


def _voice_env(tool: str) -> dict:
    """What voice/env.ps1 sets for a tool, for running it offline: every cache, temp and home path inside its own folder. The
    server's Hugging Face sign-in is not handed on."""
    r = VOICE_DIR / tool
    home, cache = r / "home", r / "cache"
    paths = {"FIXER_VOICE": r, "TEMP": r / "tmp", "TMP": r / "tmp", "USERPROFILE": home, "HOME": home,
             "APPDATA": home / "AppData/Roaming", "LOCALAPPDATA": home / "AppData/Local", "PYTHONPYCACHEPREFIX": cache / "pyc",
             "HF_HOME": cache / "hf", "HF_HUB_CACHE": cache / "hf/hub", "HF_XET_CACHE": cache / "hf/xet",
             "HF_TOKEN_PATH": cache / "hf/token", "XDG_CACHE_HOME": cache / "xdg", "TORCH_HOME": cache / "torch",
             "MODELSCOPE_CACHE": cache / "modelscope", "NUMBA_CACHE_DIR": cache / "numba", "MPLCONFIGDIR": cache / "mpl",
             "CUDA_CACHE_PATH": cache / "cuda"}
    on = ("PYTHONNOUSERSITE", "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_DISABLE_UPDATE_CHECK", "HF_HUB_DISABLE_IMPLICIT_TOKEN",
          "DO_NOT_TRACK", "ORT_DISABLE_TELEMETRY", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    kept = {k: v for k, v in os.environ.items() if k.upper() not in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "PYTHONPATH", "PYTHONHOME")}
    if tool == "kokoro":                                 # numpy's own threads, beside the speaker's: they only get in its way
        kept["BLIS_NUM_THREADS"] = "1"
    return {**kept, **{k: str(v) for k, v in paths.items()}, **{k: "1" for k in on},
            "FIXER_VOICE_THREADS": str(int(_tune("voice_threads", 8)))}


def _voice_command(tool: str, script: Path) -> list[str]:
    """(The tests replace this.) -P: the folder the script is in is not searched for modules; it has one called kokoro."""
    return [str(VOICE_DIR / tool / "venv/Scripts/python.exe"), "-P", str(script)]


class _VoiceProgram:
    """One run of a voice program. It is ended by end(), and with the server (_JOB); the speaker also ends by itself when its
    input closes."""

    def __init__(self, tool: str, text: str):
        import queue
        r, script = VOICE_DIR / tool, VOICE_DIR / f"{tool}_run.py"
        shutil.rmtree(r / "tmp", ignore_errors=True)     # a run that was ended leaves its unpacked library there
        for d in ("tmp", "cache", "home/AppData/Roaming", "home/AppData/Local"):
            (r / d).mkdir(parents=True, exist_ok=True)
        if not script.is_file() or script.read_text(encoding="utf-8") != text:
            script.write_text(text, encoding="utf-8")
        self.proc = subprocess.Popen(_voice_command(tool, script), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, cwd=r, env=_voice_env(tool),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _JOB.add(self.proc)
        self.heard: "queue.Queue[bytes | None]" = queue.Queue()
        threading.Thread(target=self._listen, daemon=True, name=f"{tool}-out").start()

    def _listen(self) -> None:
        try:
            for line in self.proc.stdout:
                self.heard.put(line)
        except (OSError, ValueError):
            pass
        self.heard.put(None)

    def tell(self, ask: dict) -> None:
        try:
            self.proc.stdin.write(json.dumps(ask).encode() + b"\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass                                         # it has ended: the next answer says so

    def next(self, limit: float, cancel=None) -> dict:
        """Its next answer. {"gone"}: it ended, or took longer than `limit` seconds, or `cancel` was set."""
        import queue
        end = time.monotonic() + limit
        while time.monotonic() < end and not (cancel and cancel.is_set()):
            try:
                line = self.heard.get(timeout=0.2)
            except queue.Empty:
                continue
            return json.loads(line) if line else {"gone": True}
        return {"gone": True}

    def end(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(10)                           # the card is free once it is gone
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass


class Speaker:
    """Kokoro: started on first use (about 10 s), then kept until it is idle, the phone leaves or the server ends."""

    def __init__(self):
        self.prog: _VoiceProgram | None = None
        self.lock = threading.Lock()                     # one sentence at a time

    def available(self) -> bool:
        r = VOICE_DIR / "kokoro"
        return bool((r / "venv/Scripts/python.exe").is_file() and (r / "model/kokoro-v1_0.pth").is_file()
                    and (r / "model/config.json").is_file() and _stock_voices())

    def running(self) -> bool:
        return self.prog is not None and self.prog.proc.poll() is None

    def warm(self) -> None:
        """Loads it ahead of the first sentence. Only when a phone asked for speech (an empty text will do: voice mode opens
        with one), never for the saved "on" by itself: only older apps still have that switch."""
        if self.available() and not self.running():
            threading.Thread(target=lambda: _quietly(lambda: self._ask({"do": "ready"})), daemon=True, name="speaker").start()

    def _ask(self, ask: dict) -> list[dict]:
        with self.lock:
            if not self.running():
                if not self.available():
                    raise UserFacing(NO_SPEAKER)
                prog = self.prog = _VoiceProgram("kokoro", KOKORO_RUN)
                first = prog.next(120)
                if not first.get("ready"):
                    self.stop()
                    log.warning("the speaker did not start: %s", first.get("error") or "it ended")
                    raise UserFacing("The speaker on your computer couldn't start.")
            prog, out = self.prog, []
            if prog is None:                             # stopped this moment
                raise UserFacing("The speaker on your computer was stopped.")
            prog.tell(ask)
            while True:
                got = prog.next(120)
                if got.get("end"):
                    return out
                if got.get("gone"):
                    self.stop()
                    raise UserFacing("The speaker on your computer was stopped.")
                if got.get("error"):
                    log.warning("the speaker failed: %s", got["error"])
                    raise UserFacing("The speaker on your computer couldn't do that.")
                out.append(got)

    def say(self, text: str, voice: dict) -> bytes:
        return b"".join(base64.b64decode(x["pcm"]) for x in self._ask({"do": "say", "text": text, "voice": voice}))

    def convert(self, wav: bytes) -> str:
        return self._ask({"do": "convert", "wav": base64.b64encode(wav).decode()})[0]["pack"]

    def mix(self, one: dict, two: dict, share: float) -> str:
        return self._ask({"do": "mix", "voices": [one, two], "share": share})[0]["pack"]

    def check(self, data: bytes) -> str:
        """A voice file's numbers, read in the speaker's own Python without running anything in it. "" = not a voice."""
        return self._ask({"do": "check", "file": base64.b64encode(data).decode()})[0].get("pack") or ""

    def stop(self) -> None:
        """Never waits for a sentence: whoever is waiting for it hears that it was stopped."""
        prog, self.prog = self.prog, None
        if prog is not None:
            prog.end()


SPEAKER = Speaker()


# -- voices
def _stock_voices() -> list[str]:
    """The English voices in the speaker's own folder ("af_heart": American, female)."""
    return sorted(f.stem for f in (VOICE_DIR / "kokoro/model/voices").glob("[ab][fm]_*.pt"))


def _stock_name(id_: str) -> str:
    return id_.split("_", 1)[1].replace("_", " ").title()


def _stock_group(id_: str) -> str:
    """"af_heart" -> "American Female": the heading a stock voice is listed under."""
    return {"a": "American", "b": "British"}.get(id_[:1], "Other") + " " + {"f": "Female", "m": "Male"}.get(id_[1:2], "Voices")


def _voice_rows() -> list[dict]:
    rows = sorted(({"id": s, "name": _stock_name(s), "from": "stock", "group": _stock_group(s)} for s in _stock_voices()),
                  key=lambda v: (v["group"], v["name"].casefold()))      # the phone shows them under these headings, in this order
    made = []
    with VOICE_LOCK:
        for f in VOICES.glob("*.voice"):
            try:
                st = f.stat()
                now = (st.st_mtime_ns, st.st_size)
                if VOICE_SEEN.get(f.name, (None,))[0] != now:
                    d = json.loads(sec.read_text(f) or "")
                    VOICE_SEEN[f.name] = (now, d["name"], d["from"])
                made.append({"id": f.stem, "name": VOICE_SEEN[f.name][1], "from": VOICE_SEEN[f.name][2]})
            except Exception as e:                       # noqa: BLE001
                log.warning("a voice could not be read: %s", e.__class__.__name__)
    return rows + sorted(made, key=lambda v: v["name"].casefold())


def _voice_named(said, rows: list[dict] | None = None) -> dict | None:
    want = " ".join(str(said or "").split()).casefold()
    return next((v for v in (rows or _voice_rows()) if want and want in (v["id"].casefold(), v["name"].casefold())), None)


def _voice_sound(row: dict) -> dict:
    """What the speaker needs to read with this voice."""
    if row["from"] == "stock":
        return {"stock": row["id"]}
    with VOICE_LOCK:
        try:
            return {"pack": json.loads(sec.read_text(VOICES / f"{row['id']}.voice") or "")["pack"]}
        except Exception:                                # noqa: BLE001
            raise UserFacing("That voice can't be read on your computer just now.") from None


def _voice_name(said, rows: list[dict], but: str = "") -> str:
    name = " ".join(str(said or "").split())
    if not 1 <= len(name) <= 24 or not name.isprintable():
        raise UserFacing("A voice's name has to be 1 to 24 characters.")
    if any(v["name"].casefold() == name.casefold() and v["id"] != but for v in rows):
        raise UserFacing(f"There is already a voice called {name}.")
    return name


def _write_voice(id_: str, d: dict) -> None:
    sec.write_text(VOICES / f"{id_}.voice", json.dumps(d))       # always sealed; raises when it can't be


def _new_voice(name, made_from: str, pack: str, takes: list[dict]) -> tuple[str, str]:
    """(its name, its id). `takes`: the masters, [{"sound" (base64), "kind", "words", ...}]; empty for a mix. The new voice is the one in use."""
    with VOICE_LOCK:
        name, id_ = _voice_name(name, _voice_rows()), secrets.token_hex(8)
        _write_voice(id_, {"name": name, "from": made_from, "pack": pack, "takes": takes, "at": int(time.time())})
    _save_speech(voice=id_)
    return name, id_


def _forget_voices() -> bool:
    """Every made voice, master and recording. False = some are still there."""
    SPEAKER.stop()
    TAKES.clear()
    VOICE_ASKED.clear()
    with VOICE_LOCK:
        VOICE_SEEN.clear()
        shutil.rmtree(VOICES, ignore_errors=True)
        return not VOICES.exists()


def _speech() -> dict:
    """The two saved settings. A chosen voice that is gone: the first stock one."""
    said = _owner_file().get("speech")
    said = said if isinstance(said, dict) else {}
    ids = [v["id"] for v in _voice_rows()]
    return {"on": said.get("on") is True,
            "voice": next((i for i in (said.get("voice"), STOCK_VOICE) if i in ids), ids[0] if ids else "")}


def _save_speech(**new) -> None:
    with SETTINGS_LOCK:
        everything = _settings_to_change()
        old = everything.get("speech")
        _save_owner({**everything, "speech": {**(old if isinstance(old, dict) else {}), **new}})


def _speech_said() -> dict:
    """What the phone is told about speaking: the settings, and what this computer can do with voices."""
    why = _maker_missing()
    return {"v": 1, **_speech(), "voice_links": True, "voice_maker": not why, "voice_maker_why": why}


# -- a voice from a link, or a stock one that isn't here
def _voice_page(link) -> dict:
    """What a link of his names, without asking anyone: {"site", "repo", "file" (the address to fetch)} or, for a repository or a
    folder in one, {"site", "repo", "ref", "folder", "kind"}."""
    import urllib.parse
    q = urllib.parse.quote
    try:
        u = urllib.parse.urlsplit(str(link or "").strip())
        site, plain = (u.hostname or "").removeprefix("www."), u.port in (None, 443) and "@" not in u.netloc
    except ValueError:
        site, plain = "", False
    if not plain or u.scheme.lower() != "https" or site not in VOICE_SITES:
        raise UserFacing("Only links to huggingface.co or github.com can be used.")
    parts = [x for x in (urllib.parse.unquote(x) for x in u.path.split("/")) if x]
    if any(x in (".", "..") or "/" in x or "\\" in x or not x.isprintable() for x in parts):
        raise UserFacing("That link isn't a voice file (.pt).")
    kind = parts.pop(0) if site == "huggingface.co" and parts and parts[0] in ("datasets", "spaces") else "models"
    if len(parts) < 2:
        raise UserFacing("That link isn't a voice file (.pt).")
    owner, repo, rest = parts[0], parts[1].removesuffix(".git") if site == "github.com" else parts[1], parts[2:]
    out = {"site": site, "repo": f"{owner}/{repo}", "kind": kind}
    if site != "raw.githubusercontent.com" and (not rest or rest[0] == "tree"):
        return {**out, "ref": rest[1] if len(rest) > 1 else "", "folder": "/".join(rest[2:])}
    if not rest[-1:] or not rest[-1].lower().endswith(".pt"):
        raise UserFacing("That link isn't a voice file (.pt).")
    if site == "github.com" and rest[0] in ("blob", "raw"):
        return {**out, "file": f"https://raw.githubusercontent.com/{q(owner)}/{q(repo)}/" + q("/".join(rest[1:]))}
    if site == "huggingface.co" and rest[0] == "blob":
        rest[0] = "resolve"
    front = "" if kind == "models" else kind + "/"
    return {**out, "file": f"https://{site}/{front}" + q("/".join([owner, repo, *rest]))}


def _voice_files(page: dict) -> list[tuple[str, int]]:
    """The voice files of a repository or folder: [(address, size or 0)], by name."""
    import urllib.parse
    q = urllib.parse.quote
    repo, ref = q(page["repo"]), page["ref"]
    if page["site"] == "github.com":
        said = _voice_asked_site(lambda: _api_json(f"https://api.github.com/repos/{repo}/git/trees/{q(ref or 'HEAD', safe='')}?recursive=1", timeout=15))
        rows = [(x.get("path"), x.get("size")) for x in (said or {}).get("tree") or [] if x.get("type") == "blob"]
        base = f"https://raw.githubusercontent.com/{repo}/{q(ref or 'HEAD')}/"
    else:
        said = _voice_asked_site(lambda: _api_json(f"https://huggingface.co/api/{page['kind']}/{repo}" + (f"/revision/{q(ref, safe='')}" if ref else ""), timeout=15))
        rows = [(x.get("rfilename"), 0) for x in (said or {}).get("siblings") or []]
        front = "" if page["kind"] == "models" else page["kind"] + "/"
        base = f"https://huggingface.co/{front}{repo}/resolve/{q(ref or 'main', safe='')}/"
    inside = page["folder"] + "/" if page["folder"] else ""
    found = [(str(f), n if isinstance(n, int) else 0) for f, n in rows if str(f).lower().endswith(".pt") and str(f).startswith(inside)]
    found = sorted((x for x in found if x[1] <= VOICE_FILE_MAX), key=lambda x: x[0].split("/")[-1].casefold())[:100]
    if not found:
        raise UserFacing("There is no voice file (.pt) there.")
    return [(base + q(f), n) for f, n in found]


def _voice_asked_site(ask):
    """One request to a site, with its "not there" in his words."""
    import http.client
    try:
        return ask()
    except UserFacing as e:
        if "(404)" in str(e):
            raise UserFacing("Nothing was found at that link.") from None
        raise
    except (OSError, ValueError, http.client.HTTPException):
        raise UserFacing("Couldn't reach that link.") from None


def _voice_look(link: str) -> int:
    """The size of the file at an address, from the headers alone; 0 = the site doesn't say. (The tests replace this.)"""
    r = _open_checked(link, timeout=15)
    try:
        return int(r.headers.get("Content-Length") or 0)
    except ValueError:
        return 0
    finally:
        r.close()


def _voice_fetch(link: str) -> bytes:
    """The file at an address, in memory; never more than one byte over the limit. (The tests replace this.)"""
    out, end = b"", time.monotonic() + 90
    r = _open_checked(link, timeout=15)
    try:
        while len(out) <= VOICE_FILE_MAX and (more := r.read1(min(65_536, VOICE_FILE_MAX + 1 - len(out)))):
            out += more
            if time.monotonic() > end:
                raise UserFacing("Couldn't reach that link.")
    finally:
        r.close()
    return out


def _voice_from_file(link: str, rows: list[dict]) -> str:
    """A name for the voice in a file: "af_sky.pt" -> "Sky", or "Sky 2" when that is taken."""
    import urllib.parse
    stem = urllib.parse.unquote(link.split("/")[-1])[:-3]
    name = " ".join(re.sub(r"[_\-]+", " ", re.sub(r"^[a-z][fm]_", "", stem)).split()).title()[:24].strip() or "Voice"
    taken, out, n = {v["name"].casefold() for v in rows}, name, 1
    while out.casefold() in taken:
        n += 1
        out = f"{name[:24 - len(str(n)) - 1].strip()} {n}"
    return out


def _find_voice(link) -> list[dict]:
    """The voice files at a link, for showing: one, or several to pick from. Nothing is downloaded."""
    import urllib.parse
    page = _voice_page(link)
    files = [(page["file"], 0)] if "file" in page else _voice_files(page)
    if len(files) == 1:
        size = _voice_asked_site(lambda: _voice_look(files[0][0]))
        if size > VOICE_FILE_MAX:
            raise UserFacing("That file is too large for a voice.")
        files = [(files[0][0], size or files[0][1])]
    rows, site = _voice_rows(), "github.com" if page["site"].startswith("raw.") else page["site"]
    return [{"name": urllib.parse.unquote(f.split("/")[-1])[:80], "from": f"{site}/{page['repo']}", "size": n, "kind": "voice file",
             "link": f, "as": _voice_from_file(f, rows)} for f, n in files]


def _plain_zip(data: bytes) -> bool:
    """Packed as torch writes a voice: nothing in it is compressed, so it can't unpack into something huge."""
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            inside = z.infolist()
    except Exception:                                    # noqa: BLE001 - any broken file
        return False
    return (all(x.compress_type == zipfile.ZIP_STORED and x.compress_size == x.file_size for x in inside)
            and sum(x.file_size for x in inside) <= VOICE_FILE_MAX)


def _add_linked_voice(link, name="") -> tuple[str, str]:
    """(name, id) of a new voice from the file at a link. The file itself never reaches the disk: what is kept is its numbers,
    sealed like every made voice."""
    page = _voice_page(link)
    if "file" not in page:
        files = _voice_files(page)
        if len(files) > 1:
            raise UserFacing("There are several voices there. Pick one.")
        page["file"] = files[0][0]
    if name := " ".join(str(name or "").split()):
        _voice_name(name, _voice_rows())                 # before anything is fetched
    data = _voice_asked_site(lambda: _voice_fetch(page["file"]))
    if len(data) > VOICE_FILE_MAX:
        raise UserFacing("That file is too large for a voice.")
    pack = SPEAKER.check(data) if _plain_zip(data) else ""
    if not pack:
        raise UserFacing(VOICE_BAD)
    with VOICE_LOCK:
        return _new_voice(name or _voice_from_file(page["file"], _voice_rows()), "link", pack, [])


def _add_stock_voice(id_) -> str:
    """Fetches one of the speaker's own voices, checked against the list above. Already here: nothing to do."""
    if not isinstance(id_, str) or id_ not in STOCK_VOICES:
        raise UserFacing("That voice isn't one the speaker has.")
    size, digest = STOCK_VOICES[id_]
    file = VOICE_DIR / f"kokoro/model/voices/{id_}.pt"
    if file.is_file():
        return id_
    _voice_name(_stock_name(id_), _voice_rows())         # one he made may have the name
    data = _voice_asked_site(lambda: _voice_fetch(STOCK_FROM + id_ + ".pt"))
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise UserFacing("The download didn't match. Try again.")
    part = file.with_suffix(".part")
    with VOICE_LOCK:
        try:
            part.write_bytes(data)
            os.replace(part, file)
        except OSError:
            raise UserFacing("The voice couldn't be saved on your computer.") from None
        finally:
            part.unlink(missing_ok=True)
    return id_


def _save_take(of, take, name) -> tuple[str, str]:
    """(name, id) of the voice made from one of the takes that wait under a slot."""
    got = TAKES.get(_chat_of(of).casefold())
    if not got:
        raise UserFacing("Those takes are gone. Make the voice again.")
    one = got["takes"].get(take) if type(take) is int else None
    if one is None:
        raise UserFacing("That take isn't there.")
    said = _new_voice(name, "description", one["pack"], [{k: one[k] for k in ("sound", "kind", "words")}])
    got["saved"] = True
    return said


def job_voices(p: dict, emit, cancel):
    """The voices and the speaking settings, for the phone. Every action answers with the whole list."""
    action = p.get("action") or "list"
    if not SPEAKER.available():
        raise UserFacing(NO_SPEAKER)
    rows, more = _voice_rows(), {}
    row = next((v for v in rows if v["id"] == p.get("id")), None)
    if action in ("choose", "rename", "remove") and row is None:
        raise UserFacing("That voice isn't on your computer.")
    if action in ("rename", "remove") and row["from"] == "stock":
        raise UserFacing("That voice comes with the speaker and stays as it is.")
    if action == "choose":
        _save_speech(voice=row["id"])
    elif action == "on":
        if not isinstance(p.get("on"), bool):
            raise UserFacing("Say whether replies should be spoken.")
        _save_speech(on=p["on"])
        if p["on"]:
            SPEAKER.warm()
    elif action == "rename":
        with VOICE_LOCK:
            name = _voice_name(p.get("name"), rows, row["id"])
            _write_voice(row["id"], {**json.loads(sec.read_text(VOICES / f"{row['id']}.voice") or ""), "name": name})
    elif action == "remove":
        with VOICE_LOCK:
            (VOICES / f"{row['id']}.voice").unlink(missing_ok=True)
            VOICE_SEEN.pop(f"{row['id']}.voice", None)
    elif action == "find":
        found = _find_voice(p.get("link"))
        more = {"choices": found} if len(found) > 1 else {"found": found[0]}
    elif action == "add":
        if bool(p.get("id")) == bool(p.get("link")):
            raise UserFacing("Say which voice to add.")
        more = {"added": _add_stock_voice(p["id"]) if p.get("id") else _add_linked_voice(p["link"], p.get("name"))[1]}
    elif action == "save":
        more = {"added": _save_take(p.get("of"), p.get("take"), p.get("name"))[1]}
    elif action != "list":
        raise UserFacing("Your computer doesn't know that request.")
    emit({"t": "info", "voices": _voice_rows(), "speech": _speech_said(), **more})


# -- a reply, as it is said
_NOT_SAID = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U000E0020-\U000E007F\uFE0E\uFE0F\u200d\u20e3]")


def _for_the_ear(text: str) -> str:
    """One sentence or line of a reply without its markup, links and emoji. "" = nothing to say."""
    t = re.sub(r"^\s*(#{1,6}\s+|>\s?|[-*+•]\s+(\[[ xX]\]\s+)?)+", "", text)
    t = re.sub(r"^\s*(\d{1,3})[.)]\s+", r"\1, ", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"<?\b(?:https?://|www\.)[^\s>)]+>?", "the link", t)
    t = re.sub(r"`([^`]*)`", lambda m: m[1].replace("_", " ") if len(m[1]) <= 40 else "code", t)
    t = re.sub(r"</?[A-Za-z][^<>]{0,60}>", " ", t)
    t = re.sub(r"(?<!\d)\*+(?=\S)|(?<=\S)\*+(?!\d)|~~|`+|(?<!\w)_+|_+(?!\w)", "", t)    # "2*3" keeps its sign
    t = _NOT_SAID.sub("", t).replace("→", ", ").replace("°", " degrees ")
    t = " ".join(t.split()).strip()
    if not re.search(r"\w", t):
        return ""
    return t if t[-1] in ".!?…,;:\"'”’)" else t + "."


class _Ear:
    """A reply while it is being written -> the sentences to say, in order. Code and tables are left out."""
    END = re.compile(r"[.!?…]+[\"'”’)\]*_~]*(?=\s)|\n")
    NOT_END = re.compile(r"(?:(?:^|[\s(])(?:[A-Za-z]|Dr|Mr|Mrs|Ms|Prof|St|No|vs|approx|e\.g|i\.e|U\.S)|^\s*\d{1,3})\.$")
    PAUSE = re.compile(r"[,;:–—](?=\s)")

    def __init__(self):
        self.buf, self.fence, self.start, self.said, self.skipped = "", "", True, False, ""

    def add(self, text: str, over: bool = False) -> list[str]:
        self.buf += text
        out = []
        while (piece := self._next(over)) is not None:
            if piece := _for_the_ear(piece):
                out.append(piece)
                self.said = True
        if over and not self.said and self.skipped:      # a reply of nothing but code: silence would sound broken
            out.append(self.skipped)
            self.said = True
        return out

    def _next(self, over: bool) -> str | None:
        """The next piece ("" = something that is not said), None = wait for more."""
        if self.fence:
            m = re.search(rf"(?m)^[ \t]*{self.fence}[^\n]*", self.buf)
            if m:
                self.buf, self.fence, self.start = self.buf[m.end():], "", True
                return ""
            self.buf = "" if over else self.buf[self.buf.rfind("\n") + 1:]
            return None
        b = self.buf.lstrip()
        self.start = self.start or "\n" in self.buf[:len(self.buf) - len(b)]
        self.buf = b
        if not b:
            return None
        if self.start and (b[0] == "|" or b[:3] in ("```", "~~~") or (not over and b in ("`", "``", "~", "~~"))):
            line, nl, rest = b.partition("\n")
            if not nl and not over:
                return None
            if b[0] == "|":
                self.skipped = self.skipped or "A table."
            else:
                self.fence, self.skipped = line[:3], self.skipped or "Code."
            self.buf = rest
            return ""
        end = next((m.end() for m in self.END.finditer(b) if not self.NOT_END.search(b[:m.end()])), None)
        most, least = (240, 40) if self.said else (90, 25)      # the first one is cut short: sound sooner
        if (end or len(b)) > most:
            soft = [m.end() for m in self.PAUSE.finditer(b, least, most)]
            if soft:
                end = soft[-1]
            elif self.said or end is None and len(b) > 240:
                end = (b.rfind(" ", least, 240) + 1) or end
        if end is None:
            if not over:
                return None
            end = len(b)
        self.buf, self.start = b[end:], b[end - 1] == "\n"
        return b[:end]


async def _op_speak(payload: dict, send, phone: str) -> bool:
    """One reply (while it is being written), one text or the sample, spoken to the phone that asked. Beside the chat, so
    its text never waits. It ends when the phone goes, asks for something else to be spoken, or stops the reply. Nothing
    of it is kept."""
    if not SPEAKER.available():
        raise UserFacing(NO_SPEAKER)
    loop = asyncio.get_running_loop()
    job, text = None, SAMPLE if payload.get("sample") is True else str(payload.get("text") or "")
    if payload.get("job"):
        job = QUEUE.find(str(payload["job"]))
        if (job is None or job.op != "chat" or job.phone != phone
                or _chat_of(job.slot).casefold() != _chat_of(payload.get("slot")).casefold()):       # one chat's words, in that chat only
            await send({"t": "info", "gone": "That reply is no longer on your computer."})
            return False
    mine = SPEAKING[phone] = object()                    # the one before it ends
    try:
        SPEAKER.warm()

        def pick() -> tuple[str, dict]:
            rows = _voice_rows()
            row = next((v for v in rows if v["id"] == payload.get("voice")), None) or _voice_named(_speech()["voice"], rows)
            return row["id"], _voice_sound(row)
        voice, sound = await loop.run_in_executor(None, pick)
        await send({"t": "speech", "format": "pcm16", "rate": SPEECH_RATE, "channels": 1, "voice": voice})
        ear, at, todo, sent, began, quiet = _Ear(), 0, [], 0.0, None, time.monotonic()
        while SPEAKING.get(phone) is mine and not (job and job.stop_reason):
            if job is None:
                fresh, over, text = text, True, ""
            else:
                over = job.state != "running"
                fresh = "".join(r.get("v") or "" for r in job.results[at:] if r.get("t") == "text")
                at = len(job.results)
            todo += ear.add(fresh, over)
            if over and not todo:
                break
            now = time.monotonic()
            if began is not None and began + sent < now:
                began = now - sent                       # it waited for words: the listener has caught up
            if not todo or (began is not None and began + sent - now > SPEAK_AHEAD_S):
                if now - quiet > 10:
                    await send({"t": "ping"})            # (a phone that is gone is noticed here)
                    quiet = now
                await asyncio.sleep(0.1)
                continue
            pcm = await loop.run_in_executor(None, SPEAKER.say, todo.pop(0), sound)
            began = time.monotonic() if began is None else began
            for i in range(0, len(pcm), 2 * SPEECH_RATE):
                if SPEAKING.get(phone) is not mine or (job and job.stop_reason):
                    break
                await send({"t": "sound", "v": base64.b64encode(pcm[i:i + 2 * SPEECH_RATE]).decode()})
            sent += len(pcm) / (2 * SPEECH_RATE)
            quiet = time.monotonic()
    finally:
        if SPEAKING.get(phone) is mine:
            del SPEAKING[phone]
    return False


# -- making voices
VOICE_TOOL = brain_agent._fn(
    "voices", "The voice that reads your replies aloud to me. design: invent one from a description; three takes are made and "
    "played to me, I pick, then save with that take. record: from a recording of me, or of someone who agreed: unless I "
    "recorded it just now, first ask me whose voice it is. mix: blend two voices. use: switch voice. add: install a voice file (.pt) "
    "from source, or a built-in voice by name; you can do this yourself.", {
        "action": {"type": "string", "enum": ["list", "design", "save", "record", "mix", "use", "add"]},
        "description": brain_agent._s("design: the voice: age, gender, pitch, pace, mood, accent"),
        "name": brain_agent._s("save, record, mix, add: the name I gave it; use: the voice"),
        "take": {"type": "integer"},
        "source": brain_agent._s("record: the attached file, or a link from me; add: a huggingface.co or github.com link"),
        "words": brain_agent._s("record: the exact words in it, from me, never guessed"),
        "whose": brain_agent._s("record: whose voice, and that they agreed, as I told you"),
        "voices": brain_agent._list("mix: two voices"),
        "share": {"type": "number", "description": "mix: percent of the first"}}, ["action"])


def _voices_on(p: dict) -> bool:
    """Is the voices tool offered in this chat: the phone can play takes, and the speaker is here."""
    return "voices" in (p.get("caps") or []) and p.get("_loop") is not None and bool(p.get("_phone")) and SPEAKER.available()


def _takes_note(p: dict) -> str:
    got = TAKES.get(_chat_of(p.get("slot")).casefold())
    if not got or got["saved"] or not _voices_on(p):
        return ""
    return (f"(Added automatically: takes of a new voice were played to me and wait for my pick: {', '.join(map(str, got['takes']))}. "
            f"Made from: {got['what']})")


def _maker_missing() -> str:
    """"" = VoxCPM2 can run; else what is missing, for him."""
    r = VOICE_DIR / "voxcpm"
    if not (r / "venv/Scripts/python.exe").is_file() or not (r / "venv/Lib/site-packages/voxcpm").is_dir():
        return "The voice maker isn't installed on your computer."
    if sum(f.stat().st_size for f in (r / "model").glob("*") if f.suffix in (".safetensors", ".bin", ".pth")) < 4e9:
        return "The voice maker's model isn't on your computer yet."
    return ""


def job_voice(p: dict, emit, cancel):
    """An invented voice ("description"): VoxCPM2 makes a few short takes on the card, each becomes a voice the speaker can
    read with, and the phone gets the same line read in each: he judges what he will really hear."""
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    what = " ".join(re.sub(r"[()（）]", " ", str(p.get("description") or "")).split())
    if not what:
        raise UserFacing("Say what the voice should be like.")
    if why := (_maker_missing() or ("" if SPEAKER.available() else NO_SPEAKER)):
        raise UserFacing(why)
    status("Making room on the graphics card…")
    COMFY.unload_card()
    if _worker_alive():
        WORKER.stop()
    _room_for_chat(extra_gb=6)                           # its model passes through RAM
    need, end = _tune("voice_card_gb", 8), time.monotonic() + 15
    while (free := _gpu_info()[1]) < need and time.monotonic() < end and not cancel.is_set():
        time.sleep(0.5)
    if cancel.is_set():
        return
    if free < need:
        raise UserFacing(f"The voice maker needs {need:g} GB of the graphics card, and only {free:.1f} GB is free.")
    _timing(model="VoxCPM2", count=TAKE_COUNT)
    status("Loading the voice maker…")
    chat, takes = _chat_of(p.get("slot")).casefold(), {}
    maker = _VoiceProgram("voxcpm", VOXCPM_RUN)
    try:
        maker.tell({"description": what, "words": TAKE_WORDS, "takes": TAKE_COUNT, "seed": secrets.randbelow(2 ** 31)})
        got = maker.next(300, cancel)
        for n in range(1, TAKE_COUNT + 1):
            if got.get("ready") or takes:
                status(f"Making take {n} of {TAKE_COUNT}…")
                got = maker.next(300, cancel)
            if cancel.is_set():
                return
            if not got.get("wav"):
                log.warning("the voice maker stopped at take %d: %s", n, got.get("error") or "it ended")
                break
            pack = SPEAKER.convert(base64.b64decode(got["wav"]))
            pcm = SPEAKER.say(SAMPLE, {"pack": pack})
            if cancel.is_set():
                return
            takes[n] = {"pack": pack, "sound": got["wav"], "kind": "wav", "words": TAKE_WORDS}
            TAKES[chat] = {"at": time.time(), "what": what, "takes": takes, "saved": False}
            emit({"t": "voice_take", "take": n, "of": TAKE_COUNT, "format": "pcm16", "rate": SPEECH_RATE, "channels": 1,
                  "seconds": round(len(pcm) / (2 * SPEECH_RATE), 1), "v": base64.b64encode(pcm).decode()})
            emit({"t": "progress", "v": round(n / TAKE_COUNT, 2)})
    finally:
        maker.end()
    if not takes:
        raise UserFacing("The graphics card ran out of memory while the voice was being made." if got.get("error") == "OutOfMemoryError"
                         else "The voice maker stopped before a take was ready.")


def _sound_wav(data: bytes) -> tuple[bytes, float]:
    """(the first half minute of any recording as a plain WAV, its whole length in seconds)."""
    import wave
    try:
        import av
        pcm, total, rate = [], 0, 24_000
        with av.open(io.BytesIO(data)) as c:
            rs = av.AudioResampler(format="s16", layout="mono", rate=rate)
            for frame in [*c.decode(audio=0), None]:
                for f in rs.resample(frame):
                    a = f.to_ndarray().reshape(-1)
                    if total < 30 * rate:
                        pcm.append(a.tobytes())
                    total += a.size
    except Exception as e:                               # noqa: BLE001
        log.info("a recording could not be read: %s", e.__class__.__name__)
        raise UserFacing("that recording couldn't be read") from None
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(pcm))
    return out.getvalue(), total / rate


def _his_links(p: dict) -> list[str]:
    """The links in the messages he typed himself, without what the phone adds to them in brackets."""
    return [u for m in p.get("messages") or [] if isinstance(m, dict) and m.get("role") != "assistant" and not str(m.get("text") or "").startswith("(")
            for u in fixer_yes.links_in(str(m.get("text") or "").split("\n(")[0])]


def _his_link(link: str, p: dict) -> bool:
    """Does this link stand in one of his own messages? The whole link: a piece of one can name another place."""
    return link in brain_agent.Links(_his_links(p))


def _voice_answer(text: str, slot) -> None:
    """His message, read before the model sees it: a yes to the voice file he was shown, or the name of one of several. Only
    this lets a link the model found be added, so it can't ask and add within one answer."""
    chat = _chat_of(slot).casefold()
    asked = VOICE_ASKED.get(chat)
    if not asked:
        return
    said = fixer_self._plain(text)
    first = re.match(r"[\w']*", said.replace("\u2019", "'"))[0]
    if said in fixer_self.NO_WORDS or first in ("no", "nope", "don't", "dont", "not"):
        VOICE_ASKED.pop(chat, None)
    elif len(asked["links"]) == 1:
        if first == "yes" or said in fixer_self.YES_WORDS | fixer_self.SKILL_YES:
            asked["ok"] = set(asked["links"])
    elif len(said) <= 80:                                # a short answer, not a message that happens to hold the word
        asked["ok"] |= {k for k, names in asked["links"].items()
                        if any(re.search(rf"(?<!\w){re.escape(n.casefold())}(?!\w)", said) for n in names)}


def _add_voice(args: dict, p: dict) -> str:
    """The voices tool's "add": a stock voice by name, or a file from a link. His own link is added at once; one the model
    found is shown to him first."""
    name, source = " ".join(str(args.get("name") or "").split()), str(args.get("source") or "").strip()
    if not source:
        want = name.casefold()
        id_ = next((i for i in STOCK_VOICES if want and want in (i, _stock_name(i).casefold())), None)
        if id_ is None:
            return "There is no built-in voice by that name. For any other voice, give the link to its file in source."
        here = id_ in _stock_voices()
        _add_stock_voice(id_)
        return f"{_stock_name(id_)} is {'already here' if here else 'added'}. To have it read your replies: use."
    chat = _chat_of(p.get("slot")).casefold()
    asked = VOICE_ASKED.get(chat) or {"links": {}, "ok": set()}
    link, his = source, _his_link(source, p)
    if source not in asked["ok"] and not (his and "file" in _voice_page(source)):
        found = _find_voice(source)
        x = found[0]
        if len(found) > 1:                               # "as" without its " 2": he says "Sky"
            VOICE_ASKED[chat] = {"at": time.time(), "ok": set(), "links": {
                y["link"]: {y["name"], y["name"][:-3], re.sub(r" \d+$", "", y["as"])} - {"Voice"} for y in found}}
            return (f"Not added yet. {x['from']} has {len(found)} voice files: " + ", ".join(y["name"] for y in found[:40])
                    + ". Ask me which one, then add it with source: " + "; ".join(y["link"] for y in found[:40]))
        link = x["link"]
        if not his and link not in asked["ok"]:
            VOICE_ASKED[chat] = {"at": time.time(), "ok": set(), "links": {link: set()}}
            size = f"its size ({x['size'] / 1e6:.1f} MB)" if x["size"] else "that the site doesn't say its size"
            return (f"Not added yet. Tell me its name ({x['name']}), where it is from ({x['from']}) and {size}, and ask if it is the "
                    f"one. After my yes, add it with source {link}")
    said = _add_linked_voice(link, name)[0]
    asked["ok"].discard(link)
    if len(asked["links"]) < 2:
        VOICE_ASKED.pop(chat, None)
    return f"Added as {said}, and it reads your replies now."


def _record_voice(args: dict, p: dict) -> str:
    """A voice from a recording. The recording is kept with its exact words: a closer copy than this one needs both."""
    source, words = str(args.get("source") or "").strip(), " ".join(str(args.get("words") or "").split())
    held, fresh = SHELF.chat(str(p.get("slot") or "chat")), False
    if link := re.match(r"https?://", source, re.I):
        if not _his_link(source, p):
            return "Not opened: only a link I gave you myself."
    else:
        sounds = [f for f in held["files"] if Path(f).suffix.lower() in brain_files.SOUND_KINDS]
        name = next((f for f in sounds if f.lower() == source.lower()), sounds[-1] if len(sounds) == 1 else None)
        if name is None:
            return "No recording by that name is in this chat" + (": there are " + ", ".join(sounds) if sounds else "; ask me to attach it") + "."
        words, fresh = held["words"].get(name) or words, name in held["fresh"]
    whose = " ".join(str(args.get("whose") or "").split()) or ("me, recorded on my phone" if fresh else "")
    if not whose:
        return "Not used yet: ask me whose voice it is, and whether they agreed if it isn't mine."
    if not words:
        return "Not used yet: ask me for the exact words said in it."
    if not str(args.get("name") or "").strip():
        return "Ask me what to call it."
    if link:
        _, path = _song_reference_url(source, {})
        try:
            data, kind = path.read_bytes(), path.suffix[1:].lower()
        finally:
            path.unlink(missing_ok=True)
    else:
        data, kind = held["files"][name], Path(name).suffix[1:].lower()
    if len(data) > SONG_REF_MAX:
        raise UserFacing("that recording is too large (30 MB at most)")
    wav, seconds = _sound_wav(data)
    if not 5 <= seconds <= SOUND_LIMIT_S:
        raise UserFacing(f"that recording is {seconds:.0f} seconds long; it has to be between 5 seconds and {SOUND_LIMIT_S // 60} minutes")
    take = {"sound": base64.b64encode(data).decode(), "kind": kind, "words": words, "whose": whose}
    pack, old = SPEAKER.convert(wav), _voice_named(args["name"])
    if old and old["from"] == "recording":               # another recording of the same voice
        with VOICE_LOCK:
            d = json.loads(sec.read_text(VOICES / f"{old['id']}.voice") or "")
            _write_voice(old["id"], {**d, "pack": pack, "takes": [*d["takes"], take]})
        _save_speech(voice=old["id"])
        said = old["name"]
    else:
        said = _new_voice(args["name"], "recording", pack, [take])[0]
    return (f"Saved as {said}, and it reads your replies now. It carries only part of the likeness: say so. The recording and its "
            "words are kept here, sealed, for a closer copy later.")


def _start_voice(p: dict, what: str, emit) -> None:
    """From a chat reply's thread: lines the job up and tells the phone which one to follow."""
    job = Job("voice", {"slot": str(p.get("slot") or "chat") + ":voice", "description": what, "ack": True, "mode": _mode_of(p)}, p["_phone"])

    async def line_up():
        QUEUE.submit(job, p["_loop"])
    asyncio.run_coroutine_threadsafe(line_up(), p["_loop"]).result(20)
    emit({"t": "started", "id": job.id, "kind": "voice", "label": job.label})


def _voices_tool(args: dict, p: dict, emit) -> str:
    """What the model is told after one call of the voices tool."""
    action, name = args.get("action"), " ".join(str(args.get("name") or "").split())
    if action == "design":
        what = " ".join(str(args.get("description") or "").split())
        if not what:
            return "Describe the voice in description."
        if why := _maker_missing():
            raise UserFacing(why)
        _start_voice(p, what, emit)
        return f"Started: {TAKE_COUNT} takes are being made and will be played to me here when they are ready. Then I pick one."
    if action == "save":
        got = TAKES.get(_chat_of(p.get("slot")).casefold())
        if not got:
            return "No takes are waiting in this chat. Make some with design."
        if type(args.get("take")) is not int or args["take"] not in got["takes"]:
            return "Which take? There are: " + ", ".join(map(str, got["takes"])) + "."
        if not name:
            return "Ask me what to call it."
        said = _save_take(p.get("slot"), args["take"], name)[0]
        return f"Saved as {said}, and it reads your replies now."
    if action == "record":
        return _record_voice(args, p)
    if action == "add":
        return _add_voice(args, p)
    rows = _voice_rows()
    if action == "mix":
        two = [_voice_named(v, rows) for v in args["voices"]] if isinstance(args.get("voices"), list) else []
        if len(two) != 2 or None in two:
            return "Name two voices there are: " + ", ".join(v["name"] for v in rows) + "."
        if not name:
            return "Ask me what to call it."
        _voice_name(name, rows)
        try:
            share = min(100.0, max(0.0, float(args.get("share", 50)))) / 100
        except (TypeError, ValueError):
            share = 0.5
        said = _new_voice(name, "mix", SPEAKER.mix(*map(_voice_sound, two), share), [])[0]
        return f"Saved as {said}: {share:.0%} {two[0]['name']}, {1 - share:.0%} {two[1]['name']}. It reads your replies now."
    if action == "use":
        row = _voice_named(name, rows)
        if row is None:
            return "There is no voice by that name. There are: " + ", ".join(v["name"] for v in rows) + "."
        _save_speech(voice=row["id"])
        return f"{row['name']} reads your replies now."
    now, here = _speech(), {v["id"] for v in rows}
    more = ", ".join(_stock_name(i) for i in STOCK_VOICES if i not in here)
    return ("Voices: " + ", ".join(v["name"] + (" (in use)" if v["id"] == now["voice"] else "") for v in rows)
            + ". Replies are read aloud in the chat's voice mode. Renaming and removing are in Settings."
            + (f" Built-in voices that can be added: {more}." if more else ""))


QUEUE_TOOLS_DEFAULT = "\n".join([
    "You can also manage the work on my computer: the pictures, photo edits and videos lined up or being made there.",
    "When my message ends with a \"(Live status from my computer ...)\" note, it lists every job with its id; without a",
    "note, nothing is running, waiting or finished there. If I ask to stop, cancel, drop, reorder, hurry or clear that",
    "work, or to free the computer's memory, reply with ONE JSON object and nothing else:",
    "{\"say\": \"one short sentence in your own voice on what you did\", \"actions\": [ ... ]}",
    "Actions (as many as needed, in order):",
    "{\"tool\": \"queue_cancel\", \"ids\": [\"a1b2c3\", ...]}   stop these jobs (running or waiting) or drop finished ones",
    "{\"tool\": \"queue_move\", \"id\": \"a1b2c3\", \"to\": 1}    move a waiting job to that place in line (1 = next)",
    "{\"tool\": \"stop_all\"}                                stop everything running or waiting on the computer",
    "{\"tool\": \"free_memory\"}                             stop everything and unload every model from the computer's memory",
    "Use only ids from the latest note. These can go in the same actions list as picture or video actions. Don't",
    "mention the note, ids or memory figures unless I ask what's running or how busy the computer is.",
])


def _with_queue(p: dict) -> dict:
    """11-17: the brain can manage the computer's line (cancel, reorder, stop, free memory). The tool text goes in
    the system prompt (static, so llama's prompt cache keeps it); the live state goes at the END of my latest
    message, so the cached conversation before it is reused (a changing system prompt would re-read all of it)."""
    try:
        tools = sec.load_settings(PHONE_CONFIG).get("queue_tools") or QUEUE_TOOLS_DEFAULT
    except Exception:                                    # noqa: BLE001
        tools = QUEUE_TOOLS_DEFAULT
    p = {**p, "instructions": ((p.get("instructions") or "") + "\n\n" + tools).strip()}
    note = _queue_note(p.get("_queue") or [], p.get("slot"), _figures, LLAMA.paused_for is not None)
    msgs = list(p.get("messages") or [])
    if note and msgs and msgs[-1].get("role") != "assistant":
        msgs[-1] = {**msgs[-1], "text": (msgs[-1].get("text") or "") + "\n\n" + note}
        p["messages"] = msgs
    return p


_KIND_WORDS = {"picture": "picture", "pictures": "pictures", "edit": "photo edit", "change": "change", "video": "video",
               "song": "song", "album": "album", "artwork": "artwork", "cutout": "cut-out", "upscale": "sharpen and enlarge", "remove": "removing a model",
               "video_scan": "video scan", "hunt": "picture hunt", "voice": "new voice", "work": "work that goes on by itself"}


def _jobs_for(p: dict) -> list[dict]:
    """What a chat's model may know of the line: this chat's jobs; other jobs of the same phone and mode without their words; of
    anything else only that the computer is busy with it."""
    phone, mode, chat, out = _phone_of(p), _mode_of(p), _chat_of(p.get("slot")), []
    for j in p.get("_queue") or []:
        j = dict(j)
        whose, room = j.pop("phone", None), j.pop("mode", brain_memory.DEFAULT)
        own = bool(p.get("slot")) and _chat_of(j.get("slot")) == chat and (not phone or whose in (phone, None))
        if own:
            out.append(j)
        elif phone and whose == phone and room == mode:
            out.append({k: v for k, v in j.items() if k not in ("label", "status", "error")})
        elif j.get("state") in ("running", "waiting"):
            out.append({k: j.get(k) for k in ("state", "progress", "eta_s", "position")} | {"other": True})
    return out


def _queue_note(jobs: list[dict], slot: str | None, figures=None, paused: bool | None = False) -> str:
    """Empty when nothing is running, waiting or held (the tool text says: no note = nothing there). With neither
    `figures` nor `paused` (None) it is the jobs alone."""
    if not jobs:
        return ""
    lines = ["(Live status from my computer, added automatically, not part of my message:"]
    for j in jobs:
        js = j.get("slot") or ""
        mine = bool(slot) and bool(js) and _chat_of(js) == _chat_of(slot)
        origin = ("from this chat" if mine else "from another chat" if js.startswith("chat:")
                  else "from Make" if js.startswith("make:") else "from the phone")
        word = _KIND_WORDS.get(j.get("kind"), "job")
        head = f'- job {j.get("id")}: {word}' + (f' "{j["label"]}"' if mine and j.get("label") else "")
        if j.get("other"):                               # another room's: that the computer is busy, no more
            head, origin = "- other work on the computer", ""
        st = j.get("state")
        if st == "running":
            bits = ["being made now"]
            if j.get("progress") is not None:
                bits.append(f"{round(j['progress'] * 100)}% done")
            if j.get("eta_s"):
                bits.append(f"about {max(1, round(j['eta_s'] / 60))} min left")
            lines.append(f"{head}, {', '.join(bits)}" + (f", {origin}" if origin else ""))
        elif st == "waiting":
            lines.append(f"{head}, waiting, {_ordinal(j.get('position') or 1)} in line" + (f", {origin}" if origin else ""))
        elif st == "ready":
            lines.append(f"{head}, finished, waiting for my phone to collect it, {origin}")
        else:
            lines.append(f"{head}, didn't work")
    if figures is None and paused is None:
        lines[-1] += ")"
        return "\n".join(lines)
    try:
        f = figures() if callable(figures) else (figures or {})
    except Exception:                                    # noqa: BLE001
        f = {}
    card, mem = f.get("card"), f.get("memory")
    tail = []
    if card:
        tail.append(f"Graphics card memory: {card['used_gb']} of {card['total_gb']} GB in use.")
    if mem:
        tail.append(f"Computer memory: {mem['used_gb']} of {mem['total_gb']} GB in use.")
    tail.append(f"The chat is paused: {'yes' if paused else 'no'}.")
    lines.append(" ".join(tail) + ")")
    return "\n".join(lines)


TRANSFORMERS_CHAT = threading.Lock()


def _chat_transformers(repo: str, p: dict, emit, cancel, status):
    """The fallback from before Basalt, for a chat model that had no GGUF build: reached only with no Basalt pack."""
    import torch
    from transformers import StoppingCriteria, StoppingCriteriaList, TextIteratorStreamer

    LLAMA.stop()
    model, processor = ENGINE.brain(repo, status)
    msgs = []
    if p.get("instructions"):
        msgs.append({"role": "system", "content": [{"type": "text", "text": p["instructions"]}]})
    for m in p.get("messages", []):
        content = []
        if m.get("image"):
            img = _image_in(m["image"])
            img.thumbnail((1280, 1280))
            content.append({"type": "image", "image": img})
        content.append({"type": "text", "text": m.get("text", "")})
        msgs.append({"role": "assistant" if m.get("role") == "assistant" else "user", "content": content})
    inputs = processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                           return_tensors="pt").to(model.device)

    class Stop(StoppingCriteria):
        def __call__(self, *a, **k):
            return cancel.is_set()

    streamer = TextIteratorStreamer(processor.tokenizer, skip_prompt=True, skip_special_tokens=True)
    temp = float(p.get("temperature", 0.6))
    kw = dict(**inputs, streamer=streamer, max_new_tokens=int(p.get("max_tokens", 1500)),
              stopping_criteria=StoppingCriteriaList([Stop()]), do_sample=temp > 0)
    if temp > 0:
        kw.update(temperature=temp, top_p=0.95)
    failure: list[BaseException] = []

    def run():
        try:
            with torch.inference_mode():
                model.generate(**kw)
        except BaseException as e:   # surfaced after the stream ends
            failure.append(e)
            streamer.end()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    for piece in streamer:
        if piece:
            emit({"t": "text", "v": piece})
    t.join()
    del inputs, kw
    if failure:
        raise failure[0]


def _local_complete(repo: str | None) -> bool:
    """11-17 (slimmer lineup): the helper path only runs models that are already on this computer. It never downloads
    (the old default, FLUX.2 klein, was removed, and nothing may fetch a removed model again)."""
    if not repo:
        return False
    snap = _snapshot(TRANSFORMER_SWAPS.get(repo, (repo,))[0])
    return bool(snap is not None and _complete(snap) and (repo not in TRANSFORMER_SWAPS or _snapshot(repo) is not None))


NO_ENGINE_PICTURES = "Pictures need the picture engine on your computer, and it isn't running."
NO_ENGINE_VIDEOS = "Videos need the picture engine on your computer, and it isn't running."


def job_image(p: dict, emit, cancel):
    import torch
    mode = "edit" if p.get("image") else "make"
    repo = p.get("model")
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    if not _local_complete(repo):
        raise UserFacing(NO_ENGINE_PICTURES)            # only reached when ComfyUI can't run; never downloads
    if ENGINE.video_repo:
        ENGINE.unload_video()
    pipe = ENGINE.pipe(repo, mode, status)
    params = _call_params(pipe)
    if mode == "edit" and "image" not in params:
        raise UserFacing(NO_ENGINE_PICTURES)            # a make-only model can't follow an edit
    steps = max(1, int(p.get("steps", 4)))
    guidance = p.get("guidance")
    family = TRANSFORMER_SWAPS.get(repo, (repo,))[0].lower()   # an add-on uses its base model's settings
    if "chroma1-hd" in family:
        steps, guidance = 40, 3.0                      # model card: 40 steps, guidance 3
        if not p.get("negative"):                      # the card's quality-only negative (nothing about content)
            p = {**p, "negative": "low quality, ugly, unfinished, out of focus, deformed, disfigure, blurry, "
                                  "smudged, restricted palette, flat colors"}
    elif pipe.__class__.__name__ == "StableDiffusionXLPipeline":
        # An SDXL-family pipeline: the community's standard settings.
        steps, guidance = 30, 4.5
        if pipe.scheduler.__class__.__name__ != "DPMSolverMultistepScheduler":
            from diffusers import DPMSolverMultistepScheduler     # "DPM++ 2M Karras"
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config, use_karras_sigmas=True)
        if not p.get("negative"):                      # quality-only (nothing about content)
            p = {**p, "negative": "lowres, low quality, worst quality, blurry, jpeg artifacts, deformed, bad anatomy, "
                                  "extra fingers, watermark, text, signature"}
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big"))
    kw: dict = {"prompt": p.get("prompt") or "high quality photo", "num_inference_steps": steps,
                "generator": torch.Generator("cpu").manual_seed(seed)}
    if guidance is not None and "guidance_scale" in params:
        kw["guidance_scale"] = float(guidance)
    if p.get("negative") and "negative_prompt" in params:
        kw["negative_prompt"] = p["negative"]
    if mode == "edit":
        start = _image_in(p["image"])
        w, h = _fit(*start.size, int(p.get("longest", 1024)))
        start = start.resize((w, h))
        kw["image"] = [start] if "image_reference" not in params and _takes_list(pipe) else start
        if "strength" in params:
            kw["strength"] = float(p.get("strength", 0.6))
    else:
        w, h = _fit(int(p.get("width", 1024)), int(p.get("height", 1024)), int(p.get("longest", 1024)))
    kw["width"], kw["height"] = w, h

    def on_step(pipe_, i, t, cb_kw):
        emit({"t": "progress", "v": round((i + 1) / steps, 3)})
        if cancel.is_set():
            pipe_._interrupt = True
        return cb_kw

    if "callback_on_step_end" in params:
        kw["callback_on_step_end"] = on_step
    # The chat model steps aside BEFORE drawing when the card is short, instead of after a failed attempt (an
    # out-of-memory during the run wasted the attempt, and one during loading ended the helper).
    if LLAMA.running() and LLAMA.on_gpu and not getattr(LLAMA, "moe", False) and _card_free()[0] < PICTURE_NEEDS:
        emit({"t": "status", "v": "Freeing memory…"})
        LLAMA.stop()
        _free()
    _cap_vram()
    try:
        with torch.inference_mode():
            out = pipe(**kw).images[0]
    except torch.OutOfMemoryError:
        if ENGINE.brain_repo is None and not LLAMA.running():
            raise
        emit({"t": "status", "v": "Freeing memory…"})
        ENGINE.unload_brain()
        LLAMA.stop()                                   # restarts in seconds on the next chat
        _free()
        _cap_vram()
        kw["generator"] = torch.Generator("cpu").manual_seed(seed)
        with torch.inference_mode():
            out = pipe(**kw).images[0]
    if cancel.is_set():
        return
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    emit({"t": "image", "v": base64.b64encode(buf.getvalue()).decode(), "seed": seed, "tool": _clean_model_name(repo)})


# Fast decoder for Wan 2.2 5B videos: the official decoder spends ~26 of a 42 s clip turning the result into frames.
TINY_DECODER = ("lightx2v/Autoencoders", "lighttaew2_2_v2.safetensors")   # Apache-2.0, 46 MB
FAST_DECODE = os.environ.get("FIXER_FAST_DECODE", "1") == "1"


def _tiny_decode(latents, status, vae_cfg, parallel: bool = True):
    """Normalised Wan 2.2 latents (C, T, H, W) -> frames (T, H, W, 3) in 0..1, with the tiny decoder.

    The pipeline hands back latents normalised by the VAE's per-channel mean/std; the tiny decoder wants them raw,
    like the full VAE. Fed normalised latents it made every clip over-sharpened and over-saturated (PSNR vs the
    photo 15.1 dB, raw 28.2 dB, full VAE 30.8 dB, measured 11-16)."""
    import torch

    def load(path):
        from taehv import TAEHV
        status("Loading the fast video decoder…")
        return TAEHV(checkpoint_path=str(Path(path) / TINY_DECODER[1])).to("cuda", torch.float16).eval()
    tae = ENGINE.tool(TINY_DECODER[0], [TINY_DECODER[1]], status, "fast video decoder", load)
    z = latents.to("cuda", torch.float32)
    mean = torch.tensor(vae_cfg.latents_mean, device="cuda").view(-1, 1, 1, 1)
    std = torch.tensor(vae_cfg.latents_std, device="cuda").view(-1, 1, 1, 1)
    z = z * std + mean                                                              # back to the VAE's own scale
    x = z.unsqueeze(0).permute(0, 2, 1, 3, 4).half()                                # NCTHW -> NTCHW
    with torch.inference_mode():
        frames = tae.decode_video(x, parallel=parallel, show_progress_bar=False)[0]   # T, C, H, W
    return frames.permute(0, 2, 3, 1).float().cpu().numpy()




class _Mp4Writer:
    """H.264 / yuv420p MP4 (plays on iPhone), built in memory: never a temp file. 11-18: frames go in one at a time,
    so a long clip never needs all of its frames decoded at once (481 frames at 832x480 would be ~0.6 GB).
    12-25: encoded by the card (h264_nvenc) when it can be, else by the processor (libx264). While the card encodes,
    each frame is also kept (as ComfyUI's PNG when there is one) so the processor can redo the whole file if the card
    fails part way."""

    def __init__(self, fps: int):
        self.fps = fps
        self.buf = io.BytesIO()
        self.out = self.st = None
        self.w = self.h = 0
        self.n = 0
        self.card = False
        self.kept: list = []

    def open(self, w: int, h: int) -> None:
        """Opens the encoder before any frame exists, so the card's session takes its memory while the card is free."""
        if self.out is not None:
            return
        self.w, self.h = w // 2 * 2, h // 2 * 2
        if video_scan is not None and video_scan.gpu_on():
            try:
                self._start(True)
                return
            except Exception as e:                       # noqa: BLE001
                self._drop()
                video_scan.fell_back("video encoding", type(e).__name__)
        self._start(False)

    def _start(self, card: bool) -> None:
        import av
        self.card = card
        self.buf = io.BytesIO()
        self.out = av.open(self.buf, mode="w", format="mp4")   # no +faststart: it re-opens the output
        if card:
            self.st = self.out.add_stream("h264_nvenc", rate=self.fps, options=dict(video_scan.NVENC))
        else:
            self.st = self.out.add_stream("libx264", rate=self.fps, options={"crf": "19", "preset": "medium"})
        self.st.width, self.st.height, self.st.pix_fmt = self.w, self.h, "yuv420p"
        if card:
            self.st.codec_context.open()                  # now, not at the first frame

    def _drop(self) -> None:
        try:
            if self.out is not None:
                self.out.close()
        except Exception:                                # noqa: BLE001
            pass
        self.out = self.st = None
        self.buf = io.BytesIO()

    def _encode(self, fr) -> None:
        import av
        import numpy as np
        for pkt in self.st.encode(av.VideoFrame.from_ndarray(np.ascontiguousarray(fr[:self.h, :self.w, :3]),
                                                             format="rgb24")):
            self.out.mux(pkt)

    def _take_over(self, why: Exception) -> None:
        """The card failed with frames already in: the processor starts the file again from the kept frames."""
        import numpy as np
        from PIL import Image
        video_scan.fell_back("video encoding", type(why).__name__)
        kept, self.kept = self.kept, []
        self._drop()
        self._start(False)
        for k in kept:
            self._encode(np.asarray(Image.open(io.BytesIO(k)).convert("RGB")) if isinstance(k, bytes) else k)

    def add(self, frame, png: bytes | None = None) -> None:
        """One frame (H x W x 3). `png`: the same frame as it arrived, if it did: smaller to keep."""
        import numpy as np
        fr = np.asarray(frame)
        if fr.dtype != np.uint8:
            fr = (np.clip(fr, 0, 1) * 255).round().astype(np.uint8)
        h, w = fr.shape[0] // 2 * 2, fr.shape[1] // 2 * 2
        if self.out is not None and not self.n and (w, h) != (self.w, self.h):
            self._drop()                                 # opened for another size: the first frame decides
        if self.out is None:
            self.open(w, h)
        if self.card:
            self.kept.append(png if png is not None else np.array(fr[:self.h, :self.w, :3]))
        try:
            self._encode(fr)
        except Exception as e:                           # noqa: BLE001
            if not self.card:
                raise
            self._take_over(e)                           # (this frame is among the kept ones)
        self.n += 1

    def _end(self) -> None:
        for pkt in self.st.encode():
            self.out.mux(pkt)
        self.out.close()

    def finish(self) -> bytes:
        if self.out is None or not self.n:
            self.discard()
            return b""
        try:
            self._end()
        except Exception as e:                           # noqa: BLE001
            if not self.card:
                raise
            self._take_over(e)
            self._end()
        data = self.buf.getvalue()
        self.out = self.st = None
        self.buf = io.BytesIO()
        self.kept = []
        return data

    def discard(self) -> None:
        """A stopped or failed clip: nothing is kept."""
        self._drop()
        self.kept = []


def _encode_mp4(frames, fps: int) -> bytes:
    """H.264 / yuv420p MP4 of a whole array or list of frames (see _Mp4Writer)."""
    wr = _Mp4Writer(fps)
    for fr in frames:
        wr.add(fr)
    return wr.finish()


def _asked_seconds(p: dict) -> float:
    """The clip length the phone asked for (5 when missing or unreadable)."""
    try:
        return float(p.get("seconds", 5))
    except (TypeError, ValueError):
        return 5.0


def job_video(p: dict, emit, cancel):
    import torch
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    mode = "i2v" if p.get("image") else "t2v"
    repo = p.get("model") or DEFAULT_VIDEO
    if repo == WAN14_REPO:
        repo = DEFAULT_VIDEO                           # only reached when ComfyUI can't run: the old 5B path
    if not _local_complete(repo):
        raise UserFacing(NO_ENGINE_VIDEOS)             # 11-17: never downloads a removed or missing model
    if _asked_seconds(p) > 10:                         # 11-18: _video_run caps this path at 10 s; say so plainly
        status("This computer can only make a 10-second video this way.")
    if ENGINE.image_repo:
        ENGINE.unload_image()                          # video needs the RAM and graphics memory
    VIDEO_BUSY.set()
    try:
        _video_run(p, emit, cancel, status, mode, repo)
    finally:
        VIDEO_BUSY.clear()
        if LLAMA.running() and not LLAMA.on_gpu:
            LLAMA.stop()                               # a chat during the video ran from RAM; next one is fast again


def _video_run(p: dict, emit, cancel, status, mode: str, repo: str):
    import torch
    pipe = ENGINE.video(repo, mode, status)
    params = _call_params(pipe)
    wan = pipe.__class__.__name__.startswith("Wan")
    fps = 24
    turbo = "turbo" in repo.lower() or "distill" in repo.lower()
    steps = max(1, int(p.get("steps") or (4 if turbo else (40 if not wan else 30))))
    guidance = p.get("guidance")
    if guidance is None:
        guidance = 1.0 if turbo else (5.0 if wan else 3.0)
    seconds = max(1.0, min(10.0, _asked_seconds(p)))   # the same tolerant reading job_video uses
    mult = 4 if wan else 8                             # frame counts must be k*mult + 1
    frames = int(round(seconds * fps / mult)) * mult + 1
    longest = int(p.get("longest", 1280))           # Wan 2.2 5B is trained at 1280x704; smaller came out cooked
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big"))
    kw: dict = {"prompt": p.get("prompt") or "a cinematic shot", "num_inference_steps": steps,
                "num_frames": frames, "guidance_scale": float(guidance), "output_type": "np",
                "generator": torch.Generator("cpu").manual_seed(seed)}
    if "frame_rate" in params:
        kw["frame_rate"] = fps
    fast = bool(p.get("fast_decode", FAST_DECODE)) and wan and getattr(pipe.vae.config, "z_dim", 0) == 48
    if fast:
        kw["output_type"] = "latent"                   # decoded below with the tiny decoder
    if p.get("negative") and "negative_prompt" in params:
        kw["negative_prompt"] = p["negative"]

    def dims(w: int, h: int) -> tuple[int, int]:
        sc = longest / max(w, h)
        return max(256, int(w * sc) // 32 * 32), max(256, int(h * sc) // 32 * 32)

    def by_area(w: int, h: int) -> tuple[int, int]:
        # Model card: a photo keeps its shape at the trained pixel count (1280*704), sides rounded to /32.
        # Sizing by the longest side made a square photo 1280x1280, ~1.8x the area, and ran out of memory.
        area = 1280 * 704 * (longest / 1280) ** 2
        ar = h / w
        return (max(256, int(round((area / ar) ** 0.5)) // 32 * 32),
                max(256, int(round((area * ar) ** 0.5)) // 32 * 32))

    if mode == "i2v":
        start = _image_in(p["image"])
        w, h = by_area(*start.size)
        kw["image"] = start.resize((w, h))
    else:
        w, h = dims(16, 9) if p.get("aspect") != "portrait" else dims(9, 16)
    kw["width"], kw["height"] = w, h

    # A video needs the whole card (peak ~10.7 GB plus the 11.4 GB text reader passing through), so the chat model
    # always steps aside first; a chat meanwhile answers from RAM, and the next one after the video is on the card
    # again. Sharing the card on 11-16 spilled 6.2 GB into system RAM and the clip never finished.
    if LLAMA.running() and LLAMA.on_gpu:
        status("Freeing memory…")
        LLAMA.stop()
        _free()

    def on_step(pipe_, i, t, cb_kw):
        emit({"t": "progress", "v": round(min(0.95, (i + 1) / steps * 0.95), 3)})
        if i + 1 == steps:
            status("Finishing video…")
        if cancel.is_set():
            pipe_._interrupt = True
        return cb_kw

    if "callback_on_step_end" in params:
        kw["callback_on_step_end"] = on_step
    status("Creating video…")
    _cap_vram()
    try:
        with torch.inference_mode():
            out = pipe(**kw).frames[0]
    except torch.OutOfMemoryError:
        if not LLAMA.running():
            raise
        status("Freeing memory…")
        LLAMA.stop()
        _free()
        _cap_vram()
        kw["generator"] = torch.Generator("cpu").manual_seed(seed)
        with torch.inference_mode():
            out = pipe(**kw).frames[0]
    if cancel.is_set():
        return
    if fast:
        status("Finishing video…")
        short = False
        try:
            out = _tiny_decode(out, status, pipe.vae.config)
        except torch.OutOfMemoryError:
            short = True                               # (retried below, once the failed attempt's memory is released)
        if short:
            _free()
            out = _tiny_decode(out, status, pipe.vae.config, parallel=False)   # frame by frame: slower, far less memory
    mp4 = _encode_mp4(out, fps)
    del out
    emit({"t": "progress", "v": 1.0})
    emit({"t": "video", "v": base64.b64encode(mp4).decode(), "seconds": round((frames - 1) / fps, 2),
          "width": w, "height": h, "seed": seed})


# ---------------------------------------------------------------- cut out (BiRefNet) and upscale (spandrel)

CUT_GENERAL = "ZhengPeng7/BiRefNet_HR"            # hard-edged objects (MIT)
CUT_SOFT = "ZhengPeng7/BiRefNet_HR-matting"       # people, pets, hair and fur: soft edges (MIT)
SOFT_WORDS = ("person", "people", "man", "woman", "boy", "girl", "child", "kid", "baby", "face", "hair", "dog",
              "cat", "pet", "animal", "puppy", "kitten", "bird", "horse", "fur", "me", "him", "her", "them", "fox",
              "wolf", "bear", "lion", "tiger", "rabbit", "bunny", "hamster", "cow", "sheep", "goat", "deer")
UPSCALER = ("Kim2091/UltraSharpV2", "4x-UltraSharpV2.safetensors")   # photo 4x (CC BY-NC-SA: personal use)
UPSCALE_MAX = 8192                                   # longest side of an upscaled photo


def _birefnet(repo: str, status):
    import torch

    def load(path):
        from transformers import AutoModelForImageSegmentation
        status("Loading the cut-out tool…")
        m = AutoModelForImageSegmentation.from_pretrained(path, trust_remote_code=True)
        return m.to("cuda").half().eval()
    return ENGINE.tool(repo, ["*.json", "*.py", "model.safetensors"], status, "cut-out tool", load), torch


def _matte(model, torch, img, size: int = 2048):
    """Alpha (0-255, PIL "L") of the main subject of `img`, at img's size."""
    import numpy as np
    from PIL import Image
    x = np.asarray(img.resize((size, size), Image.BICUBIC), dtype=np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    t = torch.from_numpy(x.transpose(2, 0, 1)).unsqueeze(0).to("cuda").half()
    with torch.inference_mode():
        pred = model(t)[-1].sigmoid()[0, 0].float().cpu().numpy()
    return Image.fromarray((pred * 255).clip(0, 255).astype(np.uint8)).resize(img.size, Image.BICUBIC)


def job_cutout(p: dict, emit, cancel):
    """Mask of what to keep. `boxes` (0-1, [x1, y1, x2, y2]) limit it to those things; none = the main subject."""
    import numpy as np
    from PIL import Image
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    img = _image_in(p["image"])
    labels = " ".join(p.get("labels") or []).lower()
    soft = not labels or any(w in labels.split() for w in SOFT_WORDS)
    repo = CUT_SOFT if soft else CUT_GENERAL
    model, torch = _birefnet(repo, status)
    status("Cutting out…")
    W, H = img.size
    boxes = [b for b in (p.get("boxes") or []) if isinstance(b, list) and len(b) == 4]
    if not boxes:
        mask = _matte(model, torch, img)
    else:
        mask = Image.new("L", (W, H), 0)
        for x1, y1, x2, y2 in boxes:
            if cancel.is_set():
                return
            bw, bh = (x2 - x1) * W, (y2 - y1) * H
            pad = 0.15 * max(bw, bh)                    # a little context around each box
            l, t = max(0, int(x1 * W - pad)), max(0, int(y1 * H - pad))
            r, b = min(W, int(x2 * W + pad)), min(H, int(y2 * H + pad))
            if r - l < 8 or b - t < 8:
                continue
            m = _matte(model, torch, img.crop((l, t, r, b)), size=1024)
            region = mask.crop((l, t, r, b))
            mask.paste(Image.fromarray(np.maximum(np.asarray(region), np.asarray(m))), (l, t))
    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    emit({"t": "mask", "v": base64.b64encode(buf.getvalue()).decode(), "tool": _clean_model_name(repo)})


def _upscale_plan(w: int, h: int, scale: int, longest: int, input_mp: float) -> tuple[tuple[int, int], tuple[int, int], str]:
    """(size that goes into the model, size that comes back, what to say when something was reduced)."""
    shrink = min(1.0, (input_mp * 1e6 / (w * h)) ** 0.5)
    iw, ih = (max(1, round(w * shrink)), max(1, round(h * shrink))) if shrink < 1 else (w, h)
    k = min(float(scale), max(longest, w, h) / max(w, h))     # a photo already larger keeps its own size
    out = (max(1, round(w * k)), max(1, round(h * k)))
    note = "" if k >= scale else f"Full {scale}x would be {w * scale}×{h * scale}."
    if shrink < 1:
        note = f"Made smaller first, to {iw}×{ih}. {note}".strip()
    return (iw, ih), out, note


def _upscale_tiles(a, run, scale: int, size: tuple[int, int], step, tile: int = 512, ov: int = 32):
    """`a` (uint8, h x w x 3) through `run` in overlapping tiles, straight into a picture of `size`. The 4x picture is
    never held whole: one row of tiles at a time, and finished rows are reduced into the result, with a margin for the
    filter. `run(piece)` gives float32 0-255, h*scale x w*scale x 3. `step(done, total)` is False to stop (None back)."""
    import numpy as np
    from PIL import Image
    h, w = a.shape[:2]
    (W, H), wide = size, w * scale
    fy = h * scale / H
    ys = sorted({min(y, max(0, h - tile)) for y in range(0, max(1, h - ov), tile - ov)})
    xs = sorted({min(x, max(0, w - tile)) for x in range(0, max(1, w - ov), tile - ov)})
    final, band = Image.new("RGB", (W, H)), min(tile, h) * scale
    acc, cnt = np.zeros((band, wide, 3), np.float32), np.zeros((band, wide, 1), np.float32)
    held, base, done, n_done = np.zeros((0, wide, 3), np.uint8), 0, 0, 0
    for i, y0 in enumerate(ys):
        for x0 in xs:
            r = run(a[y0:y0 + tile, x0:x0 + tile])
            acc[:r.shape[0], x0 * scale:x0 * scale + r.shape[1]] += r
            cnt[:r.shape[0], x0 * scale:x0 * scale + r.shape[1]] += 1
            n_done += 1
            if not step(n_done, len(ys) * len(xs)):
                return None
        last = i == len(ys) - 1
        n = band if last else (ys[i + 1] - y0) * scale          # rows no later tile touches
        held = np.concatenate([held, (acc[:n] / cnt[:n]).round().clip(0, 255).astype(np.uint8)])
        rest = band - n
        acc[:rest], cnt[:rest] = acc[n:].copy(), cnt[n:].copy()
        acc[rest:] = 0
        cnt[rest:] = 0
        upto = H if last else max(done, int((base + len(held)) / fy) - 4)
        if upto > done:
            box = (0, done * fy - base, wide, min(len(held), upto * fy - base))
            final.paste(Image.fromarray(held).resize((W, upto - done), Image.LANCZOS, box=box), (0, done))
            done = upto
            keep = max(0, int((done - 4) * fy) - base)
            held, base = held[keep:].copy(), base + keep
    return final


def job_upscale(p: dict, emit, cancel):
    """4x with a photo upscaler, in overlapping tiles so any photo size fits on the card. JPEG back. 12-25: the whole
    photo goes through the model (up to "upscale_input_mp"); only the result is brought to "upscale_longest"."""
    import numpy as np
    import torch
    from PIL import Image
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    img = _image_in(p["image"])
    longest = max(256, int(p.get("longest") or _tune("upscale_longest", UPSCALE_MAX)))

    def load(path):
        from spandrel import ModelLoader
        status("Loading the upscaler…")
        d = ModelLoader().load_from_file(str(Path(path) / UPSCALER[1]))
        dtype = torch.bfloat16 if d.supports_bfloat16 else torch.half if d.supports_half else torch.float32
        return d.to("cuda").to(dtype).eval(), dtype
    model, dtype = ENGINE.tool(UPSCALER[0], [UPSCALER[1]], status, "upscaler", load)
    scale = int(model.scale)
    (iw, ih), size, note = _upscale_plan(img.width, img.height, scale, longest, max(1, _tune("upscale_input_mp", 50)))
    if (iw, ih) != img.size:
        img = img.resize((iw, ih), Image.LANCZOS)

    def run(part):
        piece = torch.from_numpy(part.astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).to("cuda", dtype)
        with torch.inference_mode():
            return (model(piece)[0].float().clamp(0, 1) * 255).permute(1, 2, 0).cpu().numpy()

    def step(done, total):
        emit({"t": "progress", "v": round(done / total, 3)})
        return not cancel.is_set()

    status(f"Upscaling to {size[0]}×{size[1]}…")
    if cancel.is_set():
        return
    final = _upscale_tiles(np.asarray(img), run, scale, size, step)
    if final is None:
        return
    buf = io.BytesIO()
    final.save(buf, format="JPEG", quality=94)
    frame = {"t": "image", "v": base64.b64encode(buf.getvalue()).decode(), "width": final.width, "height": final.height}
    if note:
        frame["note"] = note
    emit(frame)


def _gated(e: Exception) -> bool:
    text = f"{e.__class__.__name__} {e}"
    return any(w in text for w in ("GatedRepo", "401", "403", "gated", "RepositoryNotFound"))


def _takes_list(pipe) -> bool:
    # FLUX.2 pipelines take a list of reference images.
    return pipe.__class__.__name__.startswith("Flux2")


def _image_results(q: str, safe: bool, page: int = 1) -> list[dict]:
    """Picture search through SearXNG, engines taking turns so that no single one's order decides. Nothing is kept."""
    import urllib.parse
    import urllib.request
    engines = _tune_text("image_engines", "bing images,yandex images,pinterest,flickr,openverse,wikicommons.images,naver images,brave.images")
    ask = {"q": q, "format": "json", "categories": "images", "engines": engines, "safesearch": 2 if safe else 0, "pageno": page}
    try:
        with urllib.request.urlopen(urllib.request.Request(SEARCH_URL.rstrip("/") + "/search?" + urllib.parse.urlencode(ask),
                                                           headers={"User-Agent": "FixerDesktop/1"}), timeout=20) as r:
            data = json.loads(r.read())
    except Exception as e:                               # noqa: BLE001
        raise brain_files.Trouble("picture search isn't available right now") from e
    by: dict[str, list] = {}
    for x in data.get("results", []):
        full = str(x.get("img_src") or "")
        full = "https:" + full if full.startswith("//") else full
        small = str(x.get("thumbnail_src") or x.get("thumbnail") or "")
        small = "https:" + small if small.startswith("//") else small
        if full.startswith(("http://", "https://")):
            by.setdefault(str(x.get("engine")), []).append({
                "title": str(x.get("title") or ""), "page": str(x.get("url") or ""), "url": full,
                "thumb": small if small.startswith(("http://", "https://")) else "", "size": str(x.get("resolution") or "")[:20]})
    return [rows[i] for i in range(max(map(len, by.values()), default=0)) for rows in by.values() if i < len(rows)]


def _web_results(q: str, n: int, page: int = 1) -> list[dict]:
    """Web search through SearXNG. Nothing is kept."""
    import urllib.parse
    import urllib.request
    if not q:
        raise UserFacing("Nothing to search for.")
    # 12-23: from the NAS, Bing matches one word of the question ("best shoe" gave Best Buy) and drowned the good
    # results; these two answer the whole question. Every engine only when both have nothing.
    data: dict = {}
    for engines in (_tune_text("search_engines", "google cse,yahoo,yandex"), ""):
        ask = {"q": q, "format": "json", **({"pageno": page} if page > 1 else {}), **({"engines": engines} if engines else {})}
        url = SEARCH_URL.rstrip("/") + "/search?" + urllib.parse.urlencode(ask)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "FixerDesktop/1"}),
                                        timeout=20) as r:
                data = json.loads(r.read())
        except Exception as e:                           # noqa: BLE001
            if not engines:
                raise UserFacing("Web search isn't available right now.") from e
        if data.get("results"):
            break
    return [{"title": x.get("title") or "", "url": x.get("url") or "", "content": x.get("content") or ""}
            for x in data.get("results", [])[:n]]


def job_search(p: dict, emit, cancel):
    """The phone's own web search; results go straight back to it."""
    emit({"t": "info", "results": _web_results(str(p.get("query", "")).strip(), max(1, min(20, int(p.get("count", 6)))))})


# ---------------------------------------------------------------- ComfyUI engine (trial, 11-16)
# ComfyUI v0.45.5 (pinned, own venv in C:\FixerDesktop\comfyui) runs headless on 127.0.0.1 only, started and killed
# with this server. Pictures come back over its websocket (SaveImageWebsocket): nothing is saved; its temp / input /
# output / user folders sit in COMFY_PRIVATE, wiped at every start and by "clear everything". Trial scope: new
# pictures with the recipes below; edits, video, cut-out and upscale stay on the diffusers path.

COMFY_DIR = ROOT / "comfyui"
COMFY_PRIVATE = sec.run_folder(ROOT, "pictures")          # 12-24: a random name in a folder that can't be listed
COMFY_FIXED_PORT = int(os.environ.get("FIXER_COMFY_PORT", "0"))   # 0 = a free one, new at every start (12-24)
COMFY_PORT = COMFY_FIXED_PORT or 8188
COMFY_ON = os.environ.get("FIXER_COMFY", "1") == "1"       # 0 = old diffusers path for everything
# 11-18: ComfyUI is started through this (beside this file): it refuses any request whose Host is not 127.0.0.1,
# localhost or [::1] with ComfyUI's port, so a web page using DNS rebinding cannot read or drive it. 12-24: and any request
# without this start's key, so no other program on this PC can either. There is no way to start ComfyUI without it.
COMFY_GUARD = Path(__file__).resolve().parent / "comfy_guard.py"
COMFY_GUARD_PROBE_HOST = "fixer-guard-check.invalid"
# 12-25: a made video's frames used to come back as one PNG each, packed and unpacked on the processor. This node of
# Fixer's own sends the same pixels as they are, over the same keyed websocket. Written into ComfyUI at every start.
# One message per frame: FRAMES_EVENT, then number, count, width, height (each 4 bytes, big-endian), then RGB rows.
FRAMES_NODE, FRAMES_EVENT = "FixerFrames", 0x46580001
FRAMES_SOURCE = '''"""Written by Fixer at every start of ComfyUI (FRAMES_SOURCE in fixer_desktop.py); changes here are lost."""
import struct
import time

import comfy.model_management
import numpy as np
from server import PromptServer


class FixerFrames:
    @classmethod
    def INPUT_TYPES(s):
        return {"required": {"images": ("IMAGE",)}}

    RETURN_TYPES = ()
    FUNCTION = "send"
    OUTPUT_NODE = True
    CATEGORY = "image"

    def send(self, images):
        server = PromptServer.instance
        to = server.client_id
        if to is None:                                 # None would mean every open socket
            raise RuntimeError("nobody to send to")
        n = len(images)
        for i, image in enumerate(images):
            comfy.model_management.throw_exception_if_processing_interrupted()
            # the same sum as ComfyUI's SaveImageWebsocket, so the pixels are the same
            rgb = np.clip(255.0 * image.cpu().numpy(), 0, 255).astype(np.uint8)[..., :3]
            h, w = rgb.shape[:2]
            server.send_sync(FRAMES_EVENT, struct.pack(">4I", i, n, w, h) + rgb.tobytes(), to)
        return {}

    @classmethod
    def IS_CHANGED(s, images):
        return time.time()                             # never "cached": a cached node sends nothing


NODE_CLASS_MAPPINGS = {"FixerFrames": FixerFrames}
'''.replace("FRAMES_EVENT,", f"{FRAMES_EVENT},")


def _comfy_status(port: int, host: str | None, path: str = "/system_stats", timeout: float = 5, key: str = "") -> int:
    """One raw GET to ComfyUI with the Host header exactly as given (None = http.client's own, 127.0.0.1:port).
    Returns the HTTP status; 0 when there was no answer."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path, headers={**({"Host": host} if host is not None else {}), **({"X-Fixer-Key": key} if key else {})})
        r = conn.getresponse()
        r.read()
        return r.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


def _comfy_guard_proof(port: int, key: str):
    """11-18: True when a forged Host is refused (403), a request without the key too (12-24), and a normal one answered
    (200); otherwise a short reason (no request content) for the log line."""
    forged = _comfy_status(port, f"{COMFY_GUARD_PROBE_HOST}:{port}", key=key)
    keyless = _comfy_status(port, None)
    normal = _comfy_status(port, None, key=key)
    if forged == 403 and keyless == 403 and normal == 200:
        return True
    return f"forged Host answered {forged}, no key {keyless}, normal {normal}"


COMFY_RECIPES = {                                               # phone model id -> Create recipe
    "Comfy-Org/Qwen-Image-2.1": "qwen21",              # 11-17: Qwen-Image 2.1 Turbo (makes and edits)
    "Comfy-Org/MOSS-Image": "moss",                    # 12-19: the three new picture models
    "lodestones/Kromoss": "kromoss",
    "Comfy-Org/Krea-2": "krea2",
}
RETIRED_PICTURE_IDS = {   # old phone ids the app may still send -> the model that replaced them (NOT in COMFY_RECIPES)
    "Tongyi-MAI/Z-Image-Turbo": "lodestones/Kromoss",
    "tewea/z_image_turbo_bf16_nsfw": "lodestones/Kromoss",
    "Kandoo/Juggernaut-XL-Ragnarok": "lodestones/Kromoss",   # 12-19: Juggernaut and Chroma removed (the newer
    "lodestones/Chroma1-HD": "lodestones/Kromoss",           # models are preferred); Kromoss is Chroma's successor
}


def _snapshot(repo: str) -> Path | None:
    root = MODELS / "hub" / f"models--{repo.replace('/', '--')}"
    snaps = root / "snapshots"
    if not snaps.is_dir():
        return None
    try:                                                 # the revision the cache itself calls current (refs/main)
        cur = snaps / (root / "refs" / "main").read_text(encoding="utf-8").strip()
        if cur.parent == snaps and cur.is_dir():
            return cur
    except OSError:
        pass
    found = [d for d in snaps.glob("*") if d.is_dir()]
    return max(found, key=lambda d: (d.stat().st_mtime, d.name)) if found else None   # else the newest one


def _comfy_paths_yaml() -> str:
    """Points ComfyUI at the files already in Fixer's capped model folder (no second copy)."""
    up = _snapshot("Comfy-Org/Real-ESRGAN_repackaged")
    q21, q21te = _snapshot(QWEN21_REPO), _snapshot(QWEN21_TE_REPO)
    q21te_bf = _snapshot(QWEN21_TE_FALLBACK[0])
    q21x = _snapshot(_tune_text("qwen21_explicit_repo", QWEN21_LORA_REPO))
    wan = _snapshot(WAN14_REPO)
    wan_te = _snapshot(WAN_TE_REPO)
    wan_x = _snapshot(WAN_EXPLICIT_REPO)
    qe, qb, qa = _snapshot(QWEN_EDIT_REPO), _snapshot(QWEN_BASE_REPO), _snapshot(QWEN_AIO_REPO)
    song = _snapshot(SONG_REPO)
    ang = _snapshot(ANGLE_REPO)
    mo, km, kr = _snapshot(MOSS_REPO), _snapshot(KROMOSS_REPO), _snapshot(KREA2_REPO)
    def block(paths):
        return "|\n" + "".join(f"    {Path(x).as_posix()}\n" for x in paths if x)
    def added(kind):                                     # 12-25: what the chat put there (fixer_place.py)
        return PICTURES_ADDED / kind if (PICTURES_ADDED / kind).is_dir() else None
    _ensure_lora_store()
    COMFY_VAE.mkdir(parents=True, exist_ok=True)
    return ("fixer:\n"
            f"  diffusion_models: {block([added('diffusion_models'), wan / 'split_files' / 'diffusion_models' if wan else None, qe, q21 / 'diffusion_models' if q21 else None, *(x / 'diffusion_models' for x in (mo, km, kr) if x)])}"
            f"  text_encoders: {block([added('text_encoders'), wan_te / 'split_files' / 'text_encoders' if wan_te else None, qb / 'split_files' / 'text_encoders' if qb else None, q21te, q21te_bf, *(x / 'text_encoders' for x in (mo, kr) if x)])}"
            f"  upscale_models: {block([added('upscale_models'), up])}"
            f"  vae: {block([added('vae'), COMFY_VAE, wan / 'split_files' / 'vae' if wan else None, qb / 'split_files' / 'vae' if qb else None, q21 / 'vae' if q21 else None, *(x / 'vae' for x in (mo, kr) if x)])}"
            f"  checkpoints: {block([added('checkpoints'), *(qa / v for v in QWEN_AIO_VERSIONS if qa and (qa / v).is_dir()), song / 'checkpoints' if song else None])}"
            f"  loras: {block([COMFY_LORAS, wan / 'split_files' / 'loras' if wan else None, wan_x, q21x, ang, mo / 'loras' if mo else None, km / 'experimental' if km else None])}")


# ---- Real timings, from real use (11-17). Memory only (never disk), no prompt text, the last 100 finished
# picture / edit / video jobs. No test jobs: whatever the owner actually makes is what gets measured.
TIMINGS: collections.deque = collections.deque(maxlen=100)
_TL = threading.local()                                  # the record of the job running on this thread
_LOADER_CLASSES = frozenset({"UNETLoader", "CLIPLoader", "VAELoader", "CheckpointLoaderSimple", "LoraLoaderModelOnly",
                             "LoraLoader", "UpscaleModelLoader"})
_SAMPLER_CLASSES = frozenset({"SamplerCustomAdvanced", "KSampler", "KSamplerAdvanced"})


def _new_timing_record(kind: str) -> dict:
    return {"kind": kind, "model": None, "recipe": None, "editor": None, "explicit": False, "mp": None, "steps": None,
            "count": 1, "load_s": 0.0, "draw_s": 0.0, "engine_start_s": 0.0, "loaded": False, "runs": 0,
            "enhance": "off", "enhance_s": 0.0}


def _timing(**kw) -> None:
    """Notes what the running job is (called where its graph is chosen). A no-op outside a job."""
    r = getattr(_TL, "rec", None)
    if r is not None:
        r.update({k: v for k, v in kw.items() if v is not None})


class _TimingWatch:
    """Splits one ComfyUI run into "loading" and "drawing" from its own websocket events (nothing about the prompt).
    execution_start .. first sampler progress = loading (reading files, the text reader, weights onto the card);
    first sampler progress .. execution_success = drawing (steps, VAE decode, the PNG). `loaded` is True when ComfyUI
    had to (re)load a model: one of the workflow's loader nodes was not in execution_cached."""

    def __init__(self, workflow: dict, now=time.monotonic):
        self.now = now
        self.loaders = {str(k) for k, n in workflow.items() if (n or {}).get("class_type") in _LOADER_CLASSES}
        self.samplers = {str(k) for k, n in workflow.items() if (n or {}).get("class_type") in _SAMPLER_CLASSES}
        self.cached: set[str] = set()
        self.t_post = now()
        self.t_start = self.t_draw = self.t_end = None

    def on(self, mtype: str, d: dict) -> None:
        t = self.now()
        if mtype == "execution_start" and self.t_start is None:
            self.t_start = t
        elif mtype == "execution_cached":
            self.cached |= {str(x) for x in (d.get("nodes") or [])}
        elif mtype == "progress" and self.t_draw is None and str(d.get("node")) in self.samplers:
            self.t_draw = t
        elif mtype == "execution_success" or (mtype == "executing" and d.get("node") is None):
            self.t_end = t

    def result(self) -> dict:
        start = self.t_start if self.t_start is not None else self.t_post
        end = self.t_end if self.t_end is not None else self.now()
        draw = self.t_draw if self.t_draw is not None else start      # no sampler progress: all of it is "drawing"
        return {"load_s": max(0.0, draw - start), "draw_s": max(0.0, end - draw),
                "loaded": any(i not in self.cached for i in self.loaders)}

    def apply(self) -> None:
        r = getattr(_TL, "rec", None)
        if r is None:
            return
        x = self.result()
        r["load_s"] += x["load_s"]
        r["draw_s"] += x["draw_s"]
        r["loaded"] = bool(r["loaded"] or x["loaded"])
        r["runs"] += 1


def _timing_bucket(kind: str) -> str:
    return {"picture": "new picture", "pictures": "new picture", "edit": "edit", "change": "change"}.get(kind, kind)


def _in_room(rec: dict, room) -> bool:
    """`room`: (phone, mode), mode None = any of that phone's; room None = all (this PC's own page)."""
    got = rec.get("room")
    return room is None or got is None or (got[0] == room[0] and room[1] in (None, got[1]))


def _timing_recent(n: int = 20, room=None) -> list[dict]:
    now = time.monotonic()
    out = []
    for r in [r for r in list(TIMINGS)[::-1] if _in_room(r, room)][:n]:
        d = {k: v for k, v in r.items() if k not in ("at", "room", "chat")}
        for k in ("load_s", "draw_s", "total_s", "engine_start_s", "enhance_s", "mp"):
            if isinstance(d.get(k), float):
                d[k] = round(d[k], 2)
        d["age_s"] = int(now - r.get("at", now))
        out.append(d)
    return out


def _timing_summary(room=None) -> list[dict]:
    """Per (model, kind of job, add-on on/off): how many, average seconds PER PICTURE (a job of 4 pictures counts as
    its total divided by 4, so it compares with a 1-picture job), and loaded vs had-to-load averages. A paint "change"
    (a small crop) is its own kind, apart from full-photo edits. Failed jobs are left out. Most recently used first."""
    groups: dict[tuple, list[dict]] = {}
    for r in list(TIMINGS):
        if not r.get("ok") or r.get("total_s") is None or not _in_room(r, room):
            continue
        groups.setdefault((r.get("model") or r.get("kind"), _timing_bucket(r.get("kind", "")),
                           bool(r.get("explicit"))), []).append(r)

    def mean(xs):
        return round(sum(xs) / len(xs), 2) if xs else None

    def per(x, key):
        return x[key] / max(1, x.get("count") or 1)

    out = []
    for (model, bucket, explicit), rs in groups.items():
        warm = [per(x, "total_s") for x in rs if not x.get("loaded")]
        cold = [per(x, "total_s") for x in rs if x.get("loaded")]
        rate = [x["draw_s"] / (x["mp"] * x["steps"] * max(1, x.get("count") or 1)) for x in rs
                if x.get("mp") and x.get("steps") and x.get("draw_s")]
        out.append({"model": model, "kind": bucket, "explicit": explicit, "n": len(rs),
                    "total_s": mean([per(x, "total_s") for x in rs]), "draw_s": mean([per(x, "draw_s") for x in rs]),
                    "load_s": mean([per(x, "load_s") for x in rs]), "warm_total_s": mean(warm), "cold_total_s": mean(cold),
                    "s_per_mp_step": mean(rate), "_last": max(x.get("at", 0) for x in rs)})
    out.sort(key=lambda g: g["_last"], reverse=True)
    for g in out:
        del g["_last"]
    return out


def _secs(x) -> str:
    return f"{x:.0f} s" if x is not None and x >= 10 else f"{x:.1f} s" if x is not None else "?"


def _measured_speed_facts(room=None) -> list[str]:
    """Lines for the look-up tool: what this session's real jobs took."""
    L = ["MEASURED SPEED (this session's real jobs, newest first)"]
    rows = _timing_summary(room)
    if not rows:
        return L + ["- none yet this session"]
    for g in rows:
        bits = []
        if g["warm_total_s"] is not None:
            bits.append(f"{_secs(g['warm_total_s'])} when already loaded")
        if g["cold_total_s"] is not None:
            bits.append(f"{_secs(g['cold_total_s'])} when it had to load")
        if g["s_per_mp_step"]:
            bits.append(f"drawing {g['s_per_mp_step']:.2f} s per megapixel-step")
        L.append(f"- {g['model']}, {g['kind']}{', explicit add-on on' if g['explicit'] else ''}: "
                 f"{_secs(g['total_s'])} on average over {g['n']}" + (f" ({'; '.join(bits)})" if bits else ""))
    return L


def _recent_jobs_facts(n: int = 10, room=None) -> list[str]:
    rows = _timing_recent(n, room)
    if not rows:
        return []
    L = ["RECENT FINISHED JOBS (newest first)"]
    for r in rows:
        L.append(f"- {r.get('kind')}, {r.get('model') or 'unknown model'}, explicit add-on "
                 f"{'on' if r.get('explicit') else 'off'}"
                 + (f", {r['mp']:.1f} MP" if r.get("mp") else "") + (f", {r['steps']} steps" if r.get("steps") else "")
                 + f": total {_secs(r.get('total_s'))}, drawing {_secs(r.get('draw_s'))}, loading {_secs(r.get('load_s'))}"
                 + f", had to load the model: {'yes' if r.get('loaded') else 'no'}"
                 + ("" if r.get("ok") else ", failed"))
    return L


# ---- The words a picture is drawn from (rewritten 12-17) -----------------------------------------------------------
# Problem: requested details were ignored, and results were either over-dramatized or clinically sterile. The old
# enhancer handed every model Qwen's published rewriter instructions ("an observer reporting what is in the frame",
# 400-500 words, invent most of it) together with our own 60-word limit, so a detailed request was rewritten, squeezed
# or thrown away. Now the owner's words ARE the prompt and the brain only does what is missing:
#   - a detailed description goes to Qwen / Chroma exactly as written;
#   - a short one is kept word for word, at the front, and the brain's additions are appended after it;
#   - a long comma list for a sentence model becomes sentences, and a long text for SDXL (which reads ~75 tokens at a
#     time) is tightened; both only when a check finds every detail still there, else the owner's words are used.
# Runs while the job waits in line (outside the card's lock). Off for old phones (no "enhance" flag).
PROMPT_FORM = {"qwen21": "sentences", "chroma": "sentences", "sdxl": "phrases", "moss": "sentences",
               "kromoss": "sentences", "krea2": "sentences"}      # what each builder reads best
ENHANCE_KEEP = (
    brain_agent.owner_text("writer_rule", "- Use the person's own words for everything they asked for. Never replace or leave out "
                           "anything, and never add people, things or events they did not ask for.", plain=True) + "\n"
    "- Plain, concrete words. No drama, no praise, no mood words they did not use, no \"cinematic\", \"stunning\", "
    "\"masterpiece\" or \"highly detailed\".\n"
    "- Write in English. Reply with the text only: no quotes around it, no labels, no notes.")
ENHANCE_FILL = (
    "Someone typed a short description of a picture. It will be drawn from their words, which are kept exactly as they "
    "are. You write ONLY what is added after them: the rest of the picture, planned the way a good photographer would. "
    "Choose what makes THIS idea distinctive: the setting and specific things in it, foreground and background, the "
    "subject's pose and expression, the time of day, where the light comes from and its colour, materials and textures, "
    "the colours, how close the camera is, its angle and lens.\n"
    "Rules:\n"
    "- Never repeat or rephrase what they wrote, and never contradict it. If they already said the place, the light or "
    "the camera, leave that one out.\n"
    "- {form}\n"
    "- If nothing useful is missing, reply with the single word NONE.\n" + ENHANCE_KEEP)
ENHANCE_FILL_FORM = {"sentences": "Three to six concrete sentences, 60 to 110 words.",
                     "phrases": "Six to ten short phrases separated by commas, 35 words at most."}
ENHANCE_FILL_EDIT = (
    "Someone typed a change they want made to the attached photo. Their words are kept exactly as they are and go to a "
    "photo editor. You write ONLY one short sentence added after them, 25 words at most, that says which thing in the "
    "photo is meant and where it is, so the editor changes the right one.\n"
    "Rules:\n"
    "- Never repeat or rephrase the change, never widen it, never suggest other changes.\n"
    "- If it is already clear what is meant, reply with the single word NONE.\n" + ENHANCE_KEEP)
ENHANCE_SENTENCES = (
    "Someone described a picture as a list of short phrases. The model that draws it reads plain sentences better. "
    "Turn the list into plain sentences that say exactly the same things.\n"
    "Rules:\n"
    "- Every phrase on the list must be in your text, in the same words. Join what belongs together (who, doing what, "
    "wearing what, where, seen from where). Start with the main subject.\n"
    "- Add nothing that is not on the list.\n" + ENHANCE_KEEP)
ENHANCE_TIGHTEN = (
    "Someone wrote a long description of a picture. The model that draws it only reads about 55 words well, and pays "
    "most attention to the first ones. Tighten it into phrases separated by commas.\n"
    "Rules:\n"
    "- Keep every detail, in their words: every person and thing, every count, colour, garment, position, the place, "
    "the light, the camera angle. Drop only filler (\"I want\", \"there is\", \"and then\", \"kind of\").\n"
    "- Keep what belongs together in one phrase of three to nine words: \"holding a yellow umbrella in her right "
    "hand\", not \"holding, yellow umbrella, right hand\".\n"
    "- Order: the main subject and what they do, how they look, the camera angle, the place, the light.\n"
    "- Aim for 55 words, but go over rather than lose a detail. Add nothing.\n" + ENHANCE_KEEP)
_STOP_WORDS = frozenset(
    "a an the and or but so of to in on at by for from with into onto over as is are was were be been being am it its "
    "this that these those there their they them he him his she her hers i me my we our you your want wants wanted like "
    "would should could can will just really very some any also then than have has had do does did please make makes made "
    "making picture image photo show shows showing kind sort maybe need needs look looks looking get got where which who "
    "what when while her's it's i'd i'm let's lets such thing things bit little".split())
# Words that carry the meaning alone: losing one is losing the request, however much of the rest survives.
_HARD_WORDS = frozenset(
    "two three four five six seven eight nine ten left right above below behind beneath no not "
    "without red orange yellow green blue purple pink brown black white grey gray gold silver blonde brunette night day "
    "sunset sunrise low high close wide".split())


def _plain_words(text: str) -> list[str]:
    """The words of a prompt, lower case, weights and brackets gone."""
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)?", _strip_prompt_weighting(text or "").lower())


def _word_root(w: str) -> str:
    w = re.sub(r"['’]s?$", "", w)
    for end in ("ing", "ies", "ed", "es", "ly", "s", "e", "y"):
        if len(w) - len(end) >= 3 and w.endswith(end):
            w = w[:-len(end)]
            break
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] else w          # sitting -> sit, like sit / sits


def _lost_words(original: str, rewrite: str) -> tuple[list[str], float, bool]:
    """(the owner's content words the rewrite dropped, the share it kept, True when one of them carries meaning on its
    own: a number, colour, side, "no")."""
    have = {_word_root(w) for w in _plain_words(rewrite)}
    seen, lost, hard = set(), [], False
    for w in _plain_words(original):
        root = _word_root(w)
        if root in seen or (w in _STOP_WORDS and w not in _HARD_WORDS):
            continue
        seen.add(root)
        if root not in have:
            lost.append(w)
            hard = hard or w in _HARD_WORDS or w.isdigit()
    return lost, (1.0 - len(lost) / len(seen)) if seen else 1.0, hard


def _is_phrase_list(text: str) -> bool:
    """True for a comma list of short phrases ("woman, red coat, rain, neon street, low angle"), not for prose."""
    segs = [s for s in re.split(r"[,;\n]+", text or "") if s.strip()]
    return len(segs) >= 6 and sum(len(_plain_words(s)) for s in segs) / len(segs) <= 4


def _clean_enhanced(text: str) -> str:
    """The prompt from the brain's reply: no think block, no code fence, no JSON wrapper, no quotes around it."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    t = re.sub(r"^```[a-z]*\s*|\s*```$", "", t).strip()
    if t.startswith("{"):
        try:
            obj = json.loads(t)
            t = str(obj.get("rewritten_prompt") or obj.get("prompt") or "")
        except Exception:                                # noqa: BLE001
            m = re.search(r'"rewritten_prompt"\s*:\s*"((?:[^"\\]|\\.)*)"', t, re.S)
            if m:
                try:
                    t = json.loads('"' + m.group(1) + '"')
                except Exception:                        # noqa: BLE001
                    t = m.group(1)
            else:
                return ""                                # a cut-off wrapper: nothing usable, not half a JSON line
    t = t.strip()
    if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1].strip()
    return t[:4000]


def _enhance_port() -> int | None:
    """The running brain's port, starting it if it is off; None when it is paused or can't start."""
    if LLAMA.paused_for:
        return None
    if LLAMA.running() and LLAMA.port:
        return LLAMA.port
    try:
        choice = gguf_choice(LAST_BRAIN)
    except UserFacing:
        return None
    if choice is None:
        return None
    return LLAMA.ensure(LAST_BRAIN, choice, lambda s: None)


NO_BRAIN_NOTE = "The chat model isn't available right now, so your own words are used as they are."
NO_ENHANCE_NOTE = "Improving the description didn't work, so your own words are used as they are."


def _ask_writer(port: int, system: str, text: str, cancel, image_b64: str | None = None, max_tokens: int = 500,
                temperature: float = 0.3) -> str:
    """One reply from the brain in the prompt writer's slot (never the chat's). Think off. Raises when it fails."""
    msg = {"role": "user", "text": text[:12000]}
    if image_b64:
        msg["image"] = image_b64
    out: list[str] = []
    _chat_llama({"instructions": system, "messages": [msg], "think": False, "temperature": temperature,
                 "presence_penalty": 0.0, "max_tokens": max_tokens, "_slot": PROMPT_SLOT},
                lambda o: out.append(o.get("v", "")) if o.get("t") == "text" else None, cancel, port)
    return "".join(out)


def _joined_words(words: str, more: str, form: str = "sentences") -> str:
    """The owner's words, untouched, then the additions."""
    words, more = words.strip(), more.strip()
    if not more:
        return words
    if form == "phrases":
        return words.rstrip(" ,.;") + ", " + more.strip(" ,.;")
    return words + (" " if words[-1:] in ".!?" else ". ") + more


def _rewrite_checked(port: int, system: str, prompt: str, cancel) -> str | None:
    """The same request in another form, or None when details went missing twice."""
    ask = prompt
    for _ in range(2):
        text = _clean_enhanced(_ask_writer(port, system, ask, cancel, max_tokens=900, temperature=0.2))
        if cancel.is_set() or not text:
            return None
        lost, kept, hard = _lost_words(prompt, text)
        if kept >= 0.9 and not hard:
            return text
        ask = f"{prompt}\n\n(Your last try left these out; they must all be there: {', '.join(lost[:20])})"
    return None


def enhance_prompt(prompt: str, edit: bool, image_b64: str | None, cancel, builder: str = "") -> tuple[str | None, str]:
    """(the words to draw from, or None to use the owner's own; a plain-words note when the brain could not help).
    None with no note = nothing needed doing."""
    prompt = (prompt or "").strip()
    if not prompt:
        return None, ""
    form = PROMPT_FORM.get(builder, "sentences")
    words = len(_plain_words(prompt))
    weighted = re.search(r"\([^()]*:\s*[0-9.]+\s*\)", prompt) is not None
    if edit:
        job = "edit"
    elif form == "phrases" and words > int(_tune("sdxl_prompt_words", 55)):
        job = "tighten"
    elif form == "sentences" and words >= int(_tune("enhance_list_words", 25)) and _is_phrase_list(prompt):
        # Emphasis the owner set by hand, (phrase:1.2), would be lost in a rewrite: those lists stay as they are.
        job = "keep" if weighted else "sentences"
    elif words >= int(_tune("enhance_detailed_words", 40)):
        job = "keep"
    else:
        job = "fill"
    if job == "keep" or (job == "tighten" and weighted):
        return None, ""
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None:
        return None, NO_BRAIN_NOTE
    try:
        if job in ("tighten", "sentences"):
            return _rewrite_checked(port, ENHANCE_TIGHTEN if job == "tighten" else ENHANCE_SENTENCES, prompt, cancel), ""
        system = ENHANCE_FILL_EDIT if edit else ENHANCE_FILL.format(form=ENHANCE_FILL_FORM[form])
        more = _clean_enhanced(_ask_writer(port, system, prompt, cancel, image_b64 if edit else None, max_tokens=280,
                                           temperature=0.3 if edit else 0.7))
    except Exception:                                    # noqa: BLE001
        return None, NO_ENHANCE_NOTE
    if not more:
        return None, NO_ENHANCE_NOTE
    if more.strip(" .").upper() == "NONE" or len(_plain_words(more)) > 160:    # nothing to add, or it started a story
        return None, ""
    if more.lower().startswith(prompt.lower()):          # it repeated the request first: keep only what follows
        more = more[len(prompt):].lstrip(" .,;")
    return _joined_words(prompt, more, "phrases" if form == "phrases" and not edit else "sentences"), ""


# ---- Moving the camera (12-17) -------------------------------------------------------------------------------------
# A photo editor told "lower, further away" hands back the same picture, and drawing it again gives another person.
# fal's Multiple-Angles add-on for Qwen-Image-Edit 2511 turns the picture itself to one of 96 camera positions; it reads
# exactly "<sks> [view] [height] [distance]". Works on a picture from any model, since it is the editor that moves.
ANGLE_REPO = "fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA"
ANGLE_FILE = "qwen-image-edit-2511-multiple-angles-lora.safetensors"
ANGLE_AZIMUTHS = ("front view", "front-right quarter view", "right side view", "back-right quarter view", "back view",
                  "back-left quarter view", "left side view", "front-left quarter view")
ANGLE_ELEVATIONS = ("low-angle shot", "eye-level shot", "elevated shot", "high-angle shot")
ANGLE_DISTANCES = ("close-up", "medium shot", "wide shot")


def _angle_lora() -> tuple[str, float] | None:
    """(file, strength) of the camera add-on when its file and an editor it fits are on this computer."""
    snap = _snapshot(ANGLE_REPO)
    if snap is None or not (snap / ANGLE_FILE).is_file() or not (_qwen_edit_ready() or _qwen_edit_ready(True)):
        return None
    return ANGLE_FILE, max(0.0, min(1.5, _tune("angle_strength", 1.0)))


def _camera_words(cam) -> str:
    """The add-on's own words for a camera position, or "" when the brain's answer isn't one of its 96."""
    if not isinstance(cam, dict):
        return ""
    pick = lambda val, options: next((o for o in options if o == str(val or "").strip().lower()), None)  # noqa: E731
    view, height, dist = (pick(cam.get("view"), ANGLE_AZIMUTHS), pick(cam.get("height"), ANGLE_ELEVATIONS),
                          pick(cam.get("distance"), ANGLE_DISTANCES))
    return f"<sks> {view} {height} {dist}" if view and height and dist else ""


# ---- Changing a picture by saying what is off (12-17) --------------------------------------------------------------
# A picture keeps ONE running description: the words it was drawn from. A change is merged into it (what conflicts is
# replaced, the rest stays word for word), then the picture is either edited in place or drawn again. Before, the change
# was pasted after the ORIGINAL words ("sunny... make it night" said both) and a second change forgot the first.
OWN_WORDS = brain_agent.owner_text("change_rule", (
    "Use their own words. Never leave out anything, and never add people or objects they did not ask for. No drama and no "
    "praise words. Write in English."), plain=True)
REFINE_SYSTEM = (
    "You keep the description of one picture up to date. You get the description it was drawn from, the change the person "
    "asks for, and the picture itself when there is one. Reply with ONLY one JSON object:\n"
    '{{"description": "...", "scope": "spot" or "look" or "pose" or "camera", "instruction": "...", "avoid": "...", '
    '"camera": {{"view": "...", "height": "...", "distance": "..."}}, "also": "..."}}\n'
    "- description: the whole picture as it should be AFTER the change. Copy every part the change doesn't touch word for "
    "word. Where the change and the old words disagree, the change wins and the old words go. When something must go, "
    "leave it out; don't write \"no\" or \"without\". When they say a detail is missing or was ignored, put it near the "
    "front and say it more exactly. If no description is given, describe what the picture shows, then apply the change. "
    "{form}\n"
    "- scope: \"spot\" when one or a few things in the picture change (an object, a garment, a colour, an expression, "
    "something added or removed). \"look\" when the light, time of day, weather, colours or style change but everything "
    "stays where it is. \"pose\" when someone moves or does something else, the place changes, or people are added or "
    "removed. \"camera\" when the camera angle, its distance or the framing changes; if that is part of the change, it is "
    "always \"camera\". Short words about where the picture is seen FROM are camera changes, not something the person "
    "does: \"angle up\", \"looking up at her\", \"from looking up\", \"from below\", \"from above\", \"looking down on "
    "him\", \"from the side\", \"from behind\", \"closer\", \"zoom out\" (looking up = low-angle, looking down = "
    "high-angle). It is the person's own pose or expression only when the person is the one told to look, e.g. \"she "
    "looks up\" or \"make him look down\".\n"
    "- instruction: one to three plain sentences telling a photo editor exactly what to change in this picture: which thing, "
    "where it is, what it becomes. Only the change; don't list what stays. When someone moves, say that what they hold "
    "or have beside them moves with them.\n"
    "- avoid: things they asked to be gone, as a short comma list, else an empty string.\n"
    "- camera: only for scope \"camera\", else leave it out. Where the camera should be AFTER the change, judged from the "
    "picture: view is which side of the main subject it sees, one of: " + ", ".join(ANGLE_AZIMUTHS) + ". height is one of: "
    + ", ".join(ANGLE_ELEVATIONS) + " (low-angle = from below looking up, eye-level = level with the subject, elevated = "
    "a little above, high-angle = from high up looking down). distance is one of: " + ", ".join(ANGLE_DISTANCES) + ". Keep "
    "whichever of the three the change doesn't mention as the picture has it now.\n"
    "- also: for scope \"camera\" only: the part of the change that is NOT about the camera, as an instruction for a "
    "photo editor, else an empty string.\n"
    "Every part of the change must be in both description and instruction. " + OWN_WORDS)
REFINE_FORM = {"sentences": "Plain sentences, the main subject first.",
               "phrases": "Short phrases separated by commas, the main subject first, about 55 words if that loses nothing."}
KEEP_CLAUSE = ("Keep everything this doesn't mention exactly the same: the people, faces, bodies, pose, background, "
               "framing and light. Don't add a second copy of anything.")


def _refine_values(op: str, payload: dict | None) -> dict | None:
    """The values of a Make change that wants the running description updated ("refine"), else None (old phones)."""
    if op != "comfy_run" or not isinstance(payload, dict):
        return None
    v = payload.get("values") or {}
    return v if v.get("refine") in ("auto", "edit", "redraw") and v.get("image") and v.get("prompt") else None


def _plain_plan(v: dict) -> dict:
    """The change without the brain: the words one after the other, and an ordinary edit."""
    base, change = str(v.get("base_prompt") or "").strip(), str(v.get("prompt") or "").strip()
    return {"description": _joined_words(base, change) if base else change, "scope": "spot", "instruction": change,
            "avoid": "", "merged": False, "camera": "", "also": "", **({"area": v["area"]} if v.get("area") else {})}


def refine_plan(v: dict, builder: str, cancel) -> tuple[dict, str]:
    """(what to do with a change, a plain-words note when the brain could not help). Always returns a usable plan."""
    plain = _plain_plan(v)
    base, change = str(v.get("base_prompt") or "").strip(), plain["instruction"]
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None:
        return plain, "The chat model isn't available right now, so your change is used as it is."
    system = REFINE_SYSTEM.format(form=REFINE_FORM[PROMPT_FORM.get(builder, "sentences")])
    ask = f"Description it was drawn from:\n{base or '(none)'}\n\nThe change:\n{change}"
    if v.get("area"):
        ask += f"\n\nWhat it is about, and roughly where: {v['area']}"
    for _ in range(2):
        try:
            raw = _ask_writer(port, system, ask, cancel, v.get("image"), max_tokens=1400, temperature=0.2)
        except Exception:                                # noqa: BLE001
            break
        if cancel.is_set():
            return plain, ""
        a, b = raw.find("{"), raw.rfind("}")
        try:
            d = json.loads(raw[a:b + 1], strict=False) if 0 <= a < b else None
        except ValueError:
            d = None
        if not isinstance(d, dict):
            continue
        desc = str(d.get("description") or "").strip()[:6000]
        instr = str(d.get("instruction") or "").strip()[:2000]
        if not desc or not instr:
            continue
        # A change may replace a good part of a short description, never most of a long one: that is a rewrite.
        _, kept, _ = _lost_words(base, desc)
        if len(_plain_words(base)) >= 12 and kept < 0.6:
            ask += "\n\n(Your last try dropped much of the description. Copy every part the change doesn't touch.)"
            continue
        scope = d.get("scope") if d.get("scope") in ("spot", "look", "pose", "camera") else "spot"
        return {"description": desc, "scope": scope, "instruction": instr,
                "avoid": str(d.get("avoid") or "").strip()[:300], "merged": True,
                "camera": _camera_words(d.get("camera")) if scope == "camera" else "",
                "also": str(d.get("also") or "").strip()[:1500] if scope == "camera" else ""}, ""
    return plain, "Working out the change didn't go well, so your words are used as they are."


# ---- Changing a painted spot (12-24) -------------------------------------------------------------------------------
# Problem: a painted spot could be redrawn as an unrelated object. The few words typed for a spot
# don't say what is under the paint, so the chat model looks at the whole photo with the spot outlined
# and names it, and a photo editor gets that instruction.
PAINT_SYSTEM = (
    "Someone painted over part of a photo and asked for a change to it. You get one picture: the whole photo on the left "
    "and a close-up on the right, the painted part outlined in red on both. The outline only marks the spot: it is not "
    "part of the photo, so never mention it or ask for it to be drawn. You also get their change and, when there is one, "
    "the words describing the photo. Reply with ONLY one JSON object:\n"
    '{"now": "...", "instruction": "...", "result": "..."}\n'
    "- now: what is inside the outline, and whose or what it belongs to.\n"
    "- instruction: one to three plain sentences telling a photo editor what to do: that thing, where it is in the photo, "
    "what it becomes, and how it joins what surrounds it.\n"
    "- result: a short description of that spot after the change.\n"
    '"This", "it" and "that" mean the outlined thing. When the change and the outline disagree, the outline wins. When '
    "they only say that something is wrong there, say how the outlined thing should properly look.\n" + OWN_WORDS)
PAINT_KEEP = ("Anyone there stays the same person. Match the scale, angle and light, and join it naturally to what is "
              "around it at the edges. Don't add a second copy of anything.")
PAINT_WHOLE_WORDS = "Image 1 is a close-up of image 2; image 2 is only for understanding the scene."


def _paint_values(op: str, payload: dict | None) -> dict | None:
    """The values of a painted change that came with its mask, else None."""
    if op != "comfy_run" or not isinstance(payload, dict):
        return None
    v = payload.get("values") or {}
    spot = v.get("image_mode") == "paint" and v.get("image") and v.get("mask") and str(v.get("change") or "").strip()
    return v if spot else None


def _paint_room(photo) -> dict:
    """How much a photo editor sees around a painted spot: about three times the spot, and never a tiny window."""
    return {"context": 1.0, "min_side": max(512, int(min(photo.size) * 0.25))}


def _plain_paint(v: dict) -> dict:
    """A painted change without the chat model: the owner's words, and where in the editor's close-up the paint is."""
    change, where = str(v.get("change") or "").strip(), "middle"
    try:
        photo = _image_in(v["image"])
        _, _, box, soft = _paint_crop(photo, _image_in(v["mask"]), **_paint_room(photo))
        x0, y0, x1, y1 = soft.getbbox()
        x = ((x0 + x1) / 2 - box[0]) / (box[2] - box[0])
        y = ((y0 + y1) / 2 - box[1]) / (box[3] - box[1])
        where = " ".join(w for w in ("upper" if y < 0.4 else "lower" if y > 0.6 else "",
                                     "left" if x < 0.4 else "right" if x > 0.6 else "") if w) or "middle"
    except Exception:                                    # noqa: BLE001 - the job itself says what is wrong
        pass
    return {"now": "", "instruction": f"Change only the {where} part of the picture: {change}", "result": "",
            "merged": False}


def _paint_views(photo, mask_img) -> str:
    """What the chat model looks at, one JPEG: the whole photo beside a close-up, the paint outlined in red on both."""
    from PIL import Image, ImageFilter
    hard = mask_img.convert("L").resize(photo.size, Image.BILINEAR).point(lambda x: 255 if x > 127 else 0)
    x0, y0, x1, y1 = hard.getbbox()
    pad = int(max(x1 - x0, y1 - y0) * 0.35) + 24
    near = (max(0, x0 - pad), max(0, y0 - pad), min(photo.width, x1 + pad), min(photo.height, y1 + pad))

    def outlined(img, mask):
        scale = min(764 / img.width, 1536 / img.height)
        size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        img, mask = img.resize(size, Image.LANCZOS), mask.resize(size, Image.NEAREST)
        ring = Image.composite(Image.new("L", size, 0), mask.filter(ImageFilter.MaxFilter(9)), mask)
        img.paste((255, 0, 0), (0, 0), ring)
        return img

    left, right = outlined(photo, hard), outlined(photo.crop(near), hard.crop(near))
    sheet = Image.new("RGB", (left.width + 8 + right.width, max(left.height, right.height)), "white")
    sheet.paste(left, (0, 0))
    sheet.paste(right, (left.width + 8, 0))
    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def paint_plan(v: dict, cancel) -> tuple[dict, str]:
    """(what the spot holds and what to tell the editor, a plain-words note when the chat model could not help).
    Always returns a usable plan."""
    plain = _plain_paint(v)
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None or (LLAMA.running() and not LLAMA.vision):
        return plain, "The chat model can't look at the photo right now, so your change is used as it is."
    base = str(v.get("prompt") or "").strip()
    ask = f"Words describing the photo:\n{base or '(none)'}\n\nThe change:\n{str(v.get('change') or '').strip()}"
    try:
        views = _paint_views(_image_in(v["image"]), _image_in(v["mask"]))
    except Exception:                                    # noqa: BLE001
        return plain, ""
    for _ in range(2):
        try:
            raw = _ask_writer(port, PAINT_SYSTEM, ask, cancel, views, max_tokens=700, temperature=0.2)
        except Exception as e:                           # noqa: BLE001
            log.warning("painted spot: the chat model's look failed: %s", e.__class__.__name__)
            continue
        if cancel.is_set():
            return plain, ""
        a, b = raw.find("{"), raw.rfind("}")
        try:
            d = json.loads(raw[a:b + 1], strict=False) if 0 <= a < b else None
        except ValueError:
            d = None
        instr = str(d.get("instruction") or "").strip()[:2000] if isinstance(d, dict) else ""
        if not instr:                                    # never the reply's words: only its size and shape
            log.warning("painted spot: no instruction in the reply (%d characters, braces %s, read as %s, %d keys)",
                        len(raw), 0 <= a < b, type(d).__name__, len(d) if isinstance(d, dict) else 0)
        if instr:
            return {"now": str(d.get("now") or "").strip()[:300], "instruction": instr,
                    "result": str(d.get("result") or "").strip()[:600], "merged": True}, ""
    return plain, "Working out the painted spot didn't go well, so your words are used as they are."


def _apply_plan(payload: dict, plan: dict) -> dict:
    """The job's values for the plan. Editing in place keeps the picture and the person in it, new poses and places
    included. A photo editor hardly moves the camera though (tried 12-17: "lower, further away" came back the same), so
    a camera move goes to the camera add-on when it is here (_angle_lora); without it, or when Redraw is chosen, the
    picture's own model draws it fresh from the updated description with the same seed. A picture that came from
    the owner's own photo is never drawn fresh (it would be someone else)."""
    v = dict(payload.get("values") or {})
    how, scope = v.pop("refine", "auto"), plan["scope"]
    v.pop("base_prompt", None)
    v.pop("enhance", None)
    from_photo = v.pop("from_photo", None) is True
    can_edit = _qwen_edit_ready() or _qwen_edit_ready(True) or _qwen21_ready()
    v["description"], v["count"] = plan["description"], 1
    for k in ("check", "faces"):                         # those are for a new picture, not for a change to one
        v.pop(k, None)
    if how == "auto" and scope == "camera" and plan.get("camera") and _angle_lora():
        # The editor turns the picture itself: the same person and place from the new spot. Anything else asked in the
        # same breath ("...and no bicycles") is edited in first.
        v.update(image_mode="edit", prompt=_joined_words(plan["also"], KEEP_CLAUSE) if plan.get("also") else "",
                 camera=plan["camera"], toggles=[], realism=0, how="camera")
        v.pop("seed", None)
        return {**payload, "values": v}
    if how == "auto":
        how = "redraw" if not can_edit or (scope == "camera" and not from_photo) else "edit"
    if how == "edit":
        # Only the change goes to the editor: the brain has seen the picture and its description, so the instruction
        # already names the right thing. Sending the description too made it draw what was there a second time (12-17:
        # "make the coat green" came back with two dogs).
        words = plan["instruction"]
        if plan.get("area"):                             # (only when the chat model could not write the instruction)
            words = f"{words.rstrip(' .')}: {plan['area']}."
        words = _joined_words(words, KEEP_CLAUSE)
        # The style tips and the Realism slider already shaped the picture; here they would read as more changes.
        v.update(image_mode="edit", prompt=words, toggles=[], realism=0, how="edit")
        v.pop("seed", None)
    else:
        v["prompt"] = plan["description"]
        if plan["avoid"]:
            v["avoid"] = plan["avoid"]
        if scope in ("pose", "camera") and not from_photo:     # a redraw over the picture keeps its layout
            v["how"] = "fresh"
            for k in ("image", "images", "image_mode", "strength"):
                v.pop(k, None)
        else:
            v.update(image_mode="start", how="redraw")
            v.setdefault("strength", 0.55)
            v.pop("seed", None)                          # the picture's own noise over itself burns it
    return {**payload, "values": v}


_NOT_THINGS = frozenset("one longer more less matter doubt idea problem need way".split())


def _left_out(text: str) -> list[str]:
    """The things a description says are not there ("no cars", "without glasses"): models that have a 'Leave out' box
    draw a thing for being named, so it goes there as well. The owner's words stay as they are."""
    out = []
    for m in re.finditer(r"\b(?:no|without(?:\s+(?:any|a|an))?)\s+([a-z][a-z' -]{1,40}?)(?=\s*(?:[,.;:!?\n)]|$|\band\b|\bor\b|\bin\b|\bon\b|\bbut\b))",
                         _strip_prompt_weighting(text or ""), re.I):
        thing = m.group(1).strip().lower()
        if thing.split()[0] not in _NOT_THINGS and len(thing.split()) <= 3 and thing not in out:
            out.append(thing)
    return out[:8]


def _apply_left_out(r: dict, v: dict) -> dict:
    """"no X" in the words, and what a change asked to be gone, into 'Leave out' (only for a model that uses it)."""
    things = _left_out(v.get("prompt") or "") + [x.strip() for x in str(v.get("avoid") or "").split(",") if x.strip()]
    base = (v.get("negative") or "").strip() or r.get("default_negative", CHROMA_NEGATIVE)
    things = [t for t in dict.fromkeys(things) if t.lower() not in base.lower()]
    if not things or not r.get("negative"):
        return v
    return {**v, "negative": base.rstrip(" .,") + ", " + ", ".join(things)}


# ----- Reference photo -> prompt (11-21): "Match this photo" --------------------------------------------------------
# The owner feeds a photo they like; the local VISION brain writes the prompt that would redraw it. Slice 1 returns
# the prompt, a negative and an 18+ flag only (a later slice suggests a model and add-ons through the role map). It is
# faithful, not inventive, and replies as JSON so it parses cleanly. Runs on the brain's prompt slot, like enhance.
DESCRIBE_SYSTEM = (
    "You look at ONE photo and write the prompt that would redraw it for a text-to-image model. Describe the subject, "
    "pose, body, clothing (or none), expression, setting, light, camera angle, style and colours in plain sentences. "
    "Describe exactly what is in the photo — never invent details that are not there. "
    "Reply with ONLY a JSON object and nothing else: "
    '{"prompt": "<the full description>", "negative": "<things to avoid, or empty>", "explicit": true or false}. '
    'Set "explicit" to true only when the photo shows nudity or sex.')


def _describe_system(safe: bool) -> str:
    base = DESCRIBE_SYSTEM
    if safe:
        base += ("\nThis is a safe session: describe people as clothed, keep the description as described, and set "
                 '"explicit" to false.')
    extra = _tune_text("describe_system_extra", "")
    return base + ("\n" + extra if extra else "")


def _parse_describe(text: str) -> dict | None:
    """The brain's reply as {prompt, negative, explicit}, or None when there is no usable JSON object."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    t = re.sub(r"```[a-z]*", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:                                    # noqa: BLE001
        return None
    if not isinstance(obj, dict):
        return None
    prompt = str(obj.get("prompt") or "").strip()
    if not prompt:
        return None
    flag = obj.get("explicit")
    if isinstance(flag, str) and flag.strip().lower() in ("", "false", "no", "off", "0", "none", "null"):
        flag = False                                     # a quoted "false" from the model is false, not a non-empty string
    return {"prompt": prompt[:4000], "negative": str(obj.get("negative") or "").strip()[:1000],
            "explicit": bool(flag)}


def describe_photo(image_b64: str, safe: bool, cancel) -> tuple[dict | None, str]:
    """(described dict or None, a plain-words note when it couldn't). Uses the brain's vision slot; think off."""
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None:
        return None, (PAUSED_TEXT if LLAMA.paused_for else
                      "The chat model isn't available right now, so a photo can't be matched.")
    if not LLAMA.vision:                                 # 11-21: fail loudly; a non-vision brain silently drops images
        return None, "This computer's chat model can't see images, so it can't match a photo."
    msg = {"role": "user", "text": "Describe this photo as an image prompt.", "image": image_b64}
    out: list[str] = []
    p = {"instructions": _describe_system(safe), "messages": [msg], "think": False,
         "temperature": _tune("describe_temp", 0.3), "presence_penalty": 0.0,
         "max_tokens": int(_tune("describe_max_tokens", 1100)),
         "_slot": PROMPT_SLOT}
    try:
        _chat_llama(p, lambda o: out.append(o.get("v", "")) if o.get("t") == "text" else None, cancel, port)
    except Exception:                                    # noqa: BLE001
        return None, "Matching the photo didn't work, so nothing was filled in."
    parsed = _parse_describe("".join(out))
    if parsed is None or len(parsed["prompt"]) < 20:
        return None, "The photo couldn't be described. Try another one."
    if safe:
        parsed["explicit"] = False                       # the 18+ switch, not the photo, decides in safe mode
    return parsed, ""


# ----- Macro review & recommendations (11-21) ----------------------------------------------------------------------
# The local brain reviews a MACRO (a reusable preset: prompt add, negative add, add-on roles/LoRAs, settings, model)
# and either suggests concrete improvements (a checklist the owner picks from) or proposes a few complete starter
# macros to adopt. Everything the brain returns is allow-listed against the real models/roles/library before it goes
# back, so a hallucinated model or add-on is dropped, and 18+ is forced off in a safe session.
def _brain_chat(system: str, user_text: str, cancel, temperature: float = 0.4, max_tokens: int = 1200) -> str | None:
    """A plain text-in / text-out brain call on the prompt slot (think off). None when the brain isn't available."""
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None:
        return None
    out: list[str] = []
    p = {"instructions": system, "messages": [{"role": "user", "text": user_text[:8000]}], "think": False,
         "temperature": temperature, "presence_penalty": 0.0, "max_tokens": int(max_tokens), "_slot": PROMPT_SLOT}
    try:
        _chat_llama(p, lambda o: out.append(o.get("v", "")) if o.get("t") == "text" else None, cancel, port)
    except Exception:                                    # noqa: BLE001
        return None
    return "".join(out)


def _brain_json(text: str):
    """The first JSON object in a brain reply (think block and fences stripped), or None."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    t = re.sub(r"```[a-z]*", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:                                    # noqa: BLE001
        return None


def _macro_text(m: dict) -> str:
    """A macro as readable lines for the brain."""
    parts = [f"Name: {m.get('name') or '(unnamed)'}"]
    if m.get("prompt_add"):
        parts.append(f"Prompt: {m['prompt_add']}")
    if m.get("negative_add"):
        parts.append(f"Negative: {m['negative_add']}")
    loras = [str((it.get('role') or it.get('file') or '?')) for it in (m.get('loras') or []) if isinstance(it, dict)]
    if loras:
        parts.append("Add-ons: " + ", ".join(loras))
    s = m.get("settings") if isinstance(m.get("settings"), dict) else {}
    if s:
        parts.append("Settings: " + ", ".join(f"{k}={v}" for k, v in s.items()))
    if m.get("model"):
        parts.append(f"Model: {m['model']}")
    parts.append(f"Explicit: {bool(m.get('explicit'))}")
    return "\n".join(parts)


def _lora_catalog_for_ai(safe: bool, limit: int = 64) -> list[str]:
    """The owner's INSTALLED LoRA add-ons as lines the brain can compose from: exact file id, family, name and a few
    trigger words (what each one is for). nsfw add-ons are dropped in a safe session. (11-21: the macro AI reads the
    real library so it recommends a combination of the owner's own add-ons, not generic role names.)"""
    out: list[str] = []
    for fn, e in (_lora_lib() or {}).items():
        if not isinstance(e, dict):
            continue
        if safe and _lora_is_explicit(fn, e):
            continue
        name = str(e.get("name") or re.sub(r"\.safetensors$", "", fn))[:70]
        fam = str(e.get("family") or "unknown")
        trig = [str(t) for t in (e.get("triggers") or []) if str(t).strip()][:3]
        st = e.get("strength")
        rs = f" · rec ~{float(st):.2g}" if isinstance(st, (int, float)) and 0 < float(st) <= 3 else ""
        tg = f" · triggers: {', '.join(trig)}" if trig else " · triggers: none known (do not invent)"
        out.append(f"- {fn}  [{fam}] {name}{rs}{tg}")
        if len(out) >= limit:
            break
    return out


def _macro_vocab(safe: bool) -> str:
    models = []
    for rid, r in CREATE_RECIPES.items():
        if not _recipe_ready(r) or (safe and rid in _adult_models()):
            continue
        fam = str(r.get("lora_family") or "")
        models.append(f"{rid} (family: {fam})" if fam else rid)
    lines = [f"Model ids you may use, each with the add-on FAMILY it takes: {', '.join(models) or 'none'}."]
    cat = _lora_catalog_for_ai(safe, int(_tune("macro_lora_cap", 64))) if int(_tune("macro_lora_catalog", 1)) else []
    if cat:
        cap = int(_tune("lora_cap", 4))
        lines.append(f"The owner's INSTALLED add-ons (LoRAs). Reference each by its exact file id; '[family]' must "
                     f"match the chosen model's family; 'rec ~N' is the creator's recommended strength when known. You "
                     f"may stack up to {cap}, but 2 to 4 is usually best:")
        lines.extend(cat)
    else:
        roles = [r for r in (_macros().get("roles") or {}) if r not in RETIRED_ROLES]
        lines.append(f"Add-on role names you may use for loras (or an empty list): {', '.join(roles) or 'none'}.")
    return "\n".join(lines)


def _recipe_family(mid) -> str:
    """The add-on family a model id takes ("" when the model or its family is unknown: nothing then filters)."""
    return str(CREATE_RECIPES.get(mid, {}).get("lora_family") or "") if mid else ""


def _lora_fits(it: dict, fam: str, lib: dict) -> bool:
    """A file add-on fits a model family when its own family matches, or is unknown (the computer couldn't sort it, so
    Make offers it everywhere). Role add-ons are the owner's own mapping and always fit."""
    f = it.get("file")
    if not f or not fam:
        return True
    return str((lib.get(f) or {}).get("family") or "unknown") in (fam, "unknown")


def _fit_loras(loras: list, fam: str) -> list:
    """The rules for an add-on stack, shared by a whole macro (_sanitize_macro) and an 'apply' patch (_clean_patch with
    context): keep the add-ons that fit the model's family, honor the dynamic add-on cap, then scale file-add-on
    strengths down proportionally when their sum is over the budget. Stacking LoRAs is not additive (weights compound),
    so a summed strength much over ~1.5 "fries" the image. (Research-backed heuristics.)"""
    if fam:
        lib = _lora_lib() or {}
        loras = [it for it in loras if _lora_fits(it, fam, lib)]
    cap = int(_tune("lora_cap", 4))
    if len(loras) > cap:
        loras = loras[:cap]
    files = [it for it in loras if it.get("file")]
    total = sum(float(it.get("strength", 1.0)) for it in files)
    budget = float(_tune("macro_strength_budget", 1.6))
    if 0 < budget < total:
        k = budget / total
        for it in files:
            it["strength"] = round(max(0.1, float(it.get("strength", 1.0)) * k), 2)
    return loras


def _clean_patch(ap: dict, safe: bool, ctx: dict | None = None) -> dict:
    """Keep only valid, provided macro fields from a brain-proposed change, coerced and allow-listed.
    `ctx` (11-22, finding 21): the macro being analysed (its "model" and "loras"). With it, the patch gets the same
    family / cap / budget trimming as a saved macro (_fit_loras), against the model the macro WOULD have after the
    patch; add-ons the trimming empties are left out (never written as []). A model switch that would leave the macro's
    own add-ons on the wrong family, with no add-on list of its own in the patch, is left out (the phone's merge keeps
    the old add-ons, so the switch would break them). Without ctx nothing of this applies."""
    out: dict = {}
    # 11-22: a key whose cleaned value is empty (null, invalid, every entry dropped) is left OUT, not written as ""/[]:
    # the phone's Macro.merge overwrites whatever key is present, so an empty one would blank the owner's own text.
    if isinstance(ap.get("prompt_add"), str) and ap["prompt_add"].strip():
        out["prompt_add"] = ap["prompt_add"][:2000]
    if isinstance(ap.get("negative_add"), str) and ap["negative_add"].strip():
        out["negative_add"] = ap["negative_add"][:1000]
    if "explicit" in ap:
        out["explicit"] = bool(ap["explicit"]) and not safe
    if isinstance(ap.get("settings"), dict):
        s = {}
        for k in ("cfg", "steps", "shift"):
            if k in ap["settings"]:
                try:
                    s[k] = float(ap["settings"][k])
                except (TypeError, ValueError):
                    pass
        if s:
            out["settings"] = s
    if "model" in ap:
        mid = str(ap["model"] or "")
        if mid in CREATE_RECIPES and _recipe_ready(CREATE_RECIPES[mid]) and not (safe and mid in _adult_models()):
            out["model"] = mid
    if isinstance(ap.get("loras"), list):
        role_map = _macros().get("roles") or {}
        roles = set(role_map.keys())
        lib = _lora_lib() or {}
        kept = []
        for it in ap["loras"]:
            if not isinstance(it, dict):
                continue
            if it.get("role") and str(it["role"]) in roles:
                rn = str(it["role"])
                if safe:                                 # 11-22: a safe session takes no explicit role (name or its file)
                    rf = str((role_map.get(rn) or {}).get("file") or "")
                    if rn in EXPLICIT_ROLES or (rf and _lora_is_explicit(rf, lib.get(rf))):
                        continue
                kept.append({"role": rn})
            elif it.get("file") and str(it["file"]) in lib:
                fn = str(it["file"])
                if safe and _lora_is_explicit(fn, lib.get(fn)):
                    continue                             # 11-22: the same 18+ test as the rest of the app
                try:
                    st = float(it.get("strength", 1.0))
                except (TypeError, ValueError):
                    st = 1.0                             # null or a range like "0.5-0.8": use the default strength
                kept.append({"file": fn, "strength": max(0.0, min(2.0, st))})
        if kept:
            out["loras"] = kept
    if isinstance(ctx, dict):
        mid = out.get("model") or str(ctx.get("model") or "")
        fam = _recipe_family(mid)
        if "loras" in out:
            fitted = _fit_loras(out["loras"], fam)
            if fitted:
                out["loras"] = fitted
            else:
                del out["loras"]                         # all of them were the wrong family: leave the add-ons alone
        elif out.get("model") and fam:
            lib = _lora_lib() or {}
            have = [it for it in (ctx.get("loras") or []) if isinstance(it, dict)]
            if not all(_lora_fits(it, fam, lib) for it in have):
                del out["model"]                         # the macro's own add-ons would no longer match this model
    return out


def _sanitize_macro(raw: dict, safe: bool) -> dict | None:
    """A whole brain-proposed macro, coerced to the real schema. None when there's nothing usable."""
    if not isinstance(raw, dict):
        return None
    import uuid
    patch = _clean_patch(raw, safe)
    # 11-22: enforce add-on family against the chosen model. The AI is TOLD to match family but nothing enforced it,
    # so a suggestion could pair an sdxl add-on with a chroma model — which then reached the phone and showed up as
    # "not available here" when used. Only a model with a known family filters; an "unknown"-family add-on still
    # passes (the computer couldn't sort it, so Make offers it everywhere). Role add-ons are the owner's own mapping.
    mid = patch.get("model")
    if isinstance(patch.get("loras"), list):
        patch["loras"] = _fit_loras(patch["loras"], _recipe_family(mid))
    prompt_add = patch.get("prompt_add") or str(raw.get("prompt") or "")[:2000]
    name = str(raw.get("name") or "Suggested macro")[:80]
    if not prompt_add and not patch.get("loras"):
        return None
    return {"id": str(raw.get("id") or uuid.uuid4().hex[:8]), "name": name, "prompt_add": prompt_add,
            "negative_add": patch.get("negative_add", ""), "loras": patch.get("loras", []),
            "settings": patch.get("settings", {}), "model": patch.get("model"),
            "explicit": patch.get("explicit", False)}


def _analyze_macro_system(safe: bool) -> str:
    base = (
        "You review ONE image-generation MACRO (a reusable preset: a prompt addition, a negative addition, add-on "
        "LoRAs, picture settings like cfg/steps, and maybe a model). Suggest concrete, specific improvements for "
        "sharper, more realistic, more on-target images. Look for redundant or conflicting add-ons, prompt phrases "
        "that repeat or fight, missing detail, a cfg/steps value that is off, or trigger words worth adding. Give a "
        "SHORT list (3 to 6) of discrete suggestions. "
        "IMPORTANT: each suggestion AMENDS the macro — it does not rewrite it. So in 'apply', 'prompt_add' and "
        "'negative_add' are a SHORT piece of text to ADD (e.g. trigger words or one phrase), never a rewritten prompt, "
        "and 'loras' are add-ons to ADD to the existing stack. Only 'settings', 'model' and 'explicit' are set "
        "outright (they are single values). Keep each addition small and specific. "
        'Reply with ONLY JSON: {"suggestions": [{"title": "<short>", "detail": "<one sentence why>", '
        '"apply": {<only the fields to add/set>}}]}. Include "apply" only when the change is concrete, e.g. '
        '{"negative_add": "blurry, extra fingers"} (text to add) or {"settings": {"cfg": 3.0}}. Never invent add-ons '
        "or models not already present.")
    return base + ("\nThis is a safe session: keep every suggestion non-explicit." if safe else "")


def _recommend_macros_system(safe: bool) -> str:
    base = (
        "You are a professional image-generation prompt engineer. You design reusable MACROS — each a COMPLETE recipe: "
        "a name, a prompt addition, a negative addition, add-on LoRAs with strengths, picture settings (cfg/steps), a "
        "model, and an explicit flag. A macro is a full starting point, so ALWAYS set a real model from the list below "
        "(never null). Compose like a pro:\n"
        "- Pick ONE model first, then only add-ons whose [family] matches it (a mismatched add-on does nothing).\n"
        "- One add-on per CONCEPT SLOT (style, subject/character, detail/lighting); never stack two of the same kind, "
        "they fight. 2 to 4 add-ons is the sweet spot; use more only when each has a clearly distinct role.\n"
        "- Strength: start from an add-on's 'rec ~N' when shown and treat it as the ceiling; otherwise style 0.5-0.8, "
        "character 0.7-1.0, detail 0.3-0.5. Keep the strengths' SUM near 1.0-1.5; when stacking 3 or more, scale each "
        "down to about 60-80%. A speed/distill add-on uses its exact recommended strength and settings.\n"
        "- Put each used add-on's trigger words VERBATIM into the prompt addition. If an add-on lists no triggers, do "
        "not invent any.\n"
        "- Prompt weighting: for an sdxl model you MAY emphasise sparingly with (phrase:1.1-1.4); for qwen or chroma "
        "models do NOT use weighting syntax (they print it literally) — use natural wording.\n"
        "- Prompt shape: sdxl takes tags plus short phrases; chroma and qwen take full natural-language sentences.\n"
        "- Settings: set cfg/steps only when the add-on recommends specific ones, else omit them to keep the model's "
        "defaults. Never pair a speed/distill add-on with high cfg or many steps.\n"
        "Propose 2 to 4 distinct, genuinely useful macros the owner can adopt and tweak. "
        "STRONGLY PREFER the models and add-ons the owner ALREADY HAS: build the macros from the INSTALLED models and "
        "the INSTALLED add-on list below, and only ever put installed add-ons in a macro's 'loras'. "
        "The 'wishlist' (0 to 3 items) is OPTIONAL and only for a real improvement that the installed set genuinely "
        "can't achieve — not a nicer-sounding duplicate of something installed. Favour wishlist add-ons that fit a "
        "model family the owner already has. You MAY suggest one that needs a DIFFERENT model than the owner has, but "
        "only when the improvement is substantial, and then 'why' must say plainly that it's an upgrade requiring that "
        "model. Each wishlist item: 'find' is a 2-4 word search phrase for a REAL add-on (it will be checked against "
        "the live catalog and dropped if it doesn't exist, so describe a real, common kind), 'family' is the model "
        "family it fits (from the list below, or \"\" if unsure), 'why' is one short sentence. Never put an "
        "uninstalled add-on in a macro.\n"
        'Reply with ONLY JSON: {"macros": [{"name": "...", "prompt_add": "...", "negative_add": "...", '
        '"loras": [{"file": "<exact installed file id>", "strength": 0.8}], "settings": {"cfg": 3.5, "steps": 30}, '
        '"model": "<model id>", "explicit": false}], '
        '"wishlist": [{"find": "film grain photo", "family": "sdxl", "why": "adds analog texture these lack"}]}.\n'
        + _macro_vocab(safe))
    return base + ("\nThis is a safe session: every macro must be non-explicit (set explicit false) and use no nsfw "
                   "add-ons." if safe else "")


def job_analyze_macro(p: dict, emit, cancel):
    """Review a macro -> a short list of pickable suggestions."""
    macro = p.get("macro")
    if not isinstance(macro, dict):
        raise UserFacing("No macro to review.")
    safe = p.get("safe") is True
    emit({"t": "status", "v": "Reviewing your macro…"})
    text = _brain_chat(_analyze_macro_system(safe), _macro_text(macro), cancel,
                       temperature=_tune("macro_temp", 0.4), max_tokens=int(_tune("macro_max_tokens", 1200)))
    if text is None:
        raise UserFacing(PAUSED_TEXT if LLAMA.paused_for else "The chat model isn't available right now.")
    obj = _brain_json(text)
    if not isinstance(obj, dict) or not isinstance(obj.get("suggestions"), list):
        # 11-22: a cut-off or garbled reply is a failure, not "it looks good" (an empty list means the model reviewed it)
        raise UserFacing("Couldn't review it. Try again.")
    import uuid
    out = []
    for s in (obj.get("suggestions") or [])[:8]:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or "").strip()
        if not title:
            continue
        item = {"id": uuid.uuid4().hex[:8], "title": title[:120], "detail": str(s.get("detail") or "")[:300]}
        if isinstance(s.get("apply"), dict) and s["apply"]:
            try:
                patch = _clean_patch(s["apply"], safe, macro)
            except Exception:                            # noqa: BLE001  (one odd suggestion must not sink the rest)
                continue
            if not patch:
                continue                                 # its change was all invalid (an invented add-on...): drop it
            item["apply"] = patch                        # (advice only: no apply, or {}, is kept as plain advice)
        out.append(item)
    emit({"t": "info", "suggestions": out})


def job_recommend_macros(p: dict, emit, cancel):
    """Propose a few complete starter macros."""
    safe = p.get("safe") is True
    ctx = str(p.get("context") or "").strip()
    user = f"What I'm going for: {ctx}" if ctx else "Suggest some useful macros."
    emit({"t": "status", "v": "Thinking up some macros…"})
    text = _brain_chat(_recommend_macros_system(safe), user, cancel,
                       temperature=_tune("macro_temp", 0.6), max_tokens=int(_tune("macro_rec_max_tokens", 1600)))
    if text is None:
        raise UserFacing(PAUSED_TEXT if LLAMA.paused_for else "The chat model isn't available right now.")
    obj = _brain_json(text)
    if not isinstance(obj, dict) or not isinstance(obj.get("macros"), list):
        raise UserFacing("Couldn't come up with macros. Try again.")   # 11-22: not "no suggestions" when the reply was cut off
    macros = []
    for r in obj["macros"][:6]:
        try:
            m = _sanitize_macro(r, safe)
        except Exception:                                # noqa: BLE001  (one odd macro must not sink the others)
            m = None
        if m:
            macros.append(m)
    emit({"t": "info", "macros": macros, "wishlist": _clean_wishlist(obj.get("wishlist"), safe)})


def _catalog_lookup(query: str, family: str, safe: bool, limit: int = 2) -> list[dict]:
    """Search the REAL Civitai catalog for a concept and return a few ACTUAL add-ons (name, base model, resolved
    family, size, downloads, trigger words, source_id). Used to VERIFY an AI wishlist suggestion exists before it is
    ever shown, so the chat brain cannot invent add-ons that aren't real. `family` scopes the base models when known;
    if nothing is found in-family it retries broadly (still real hits). Returns [] on any error, so a down or blocked
    catalog drops the suggestion rather than faking one."""
    import urllib.parse
    q = (query or "").strip()
    if not q:
        return []
    try:
        bases = LORA_CIVITAI_BASE.get(family, []) if family else []
        base_params = [("types", "LORA"), ("types", "LoCon"), ("types", "DoRA"),
                       ("nsfw", "false" if safe else "true"), ("limit", "12"),
                       ("sort", "Most Downloaded"), ("query", q)]
        params = base_params + [("baseModels", b) for b in bases]
        data = _api_json(f"{CIVITAI_API}/models?" + urllib.parse.urlencode(params)) or {}
        items = data.get("items") or []
        if not items and bases:                          # nothing in that family: widen to any base (still real)
            data = _api_json(f"{CIVITAI_API}/models?" + urllib.parse.urlencode(base_params)) or {}
            items = data.get("items") or []
        out: list[dict] = []
        for m in items:
            if safe and m.get("nsfw"):
                continue
            v = (m.get("modelVersions") or [{}])[0]
            rows = _civitai_file_rows(v.get("files"))
            if not rows:
                continue
            base = v.get("baseModel", "")
            fam = _resolve_family(base or "", None)[0] or ""
            out.append({"name": str(m.get("name", ""))[:80], "base": base, "family": fam,
                        "source_id": f"civitai:{m.get('id')}@{v.get('id')}",
                        "downloads": (m.get("stats") or {}).get("downloadCount"),
                        "size_mb": round(sum(r["size"] for r in rows) / 1024 ** 2, 1),
                        "triggers": [str(t) for t in (v.get("trainedWords") or [])][:4]})
            if len(out) >= limit:
                break
        return out
    except Exception:                                    # noqa: BLE001
        return []


def _clean_wishlist(raw, safe: bool) -> list[dict]:
    """AI-proposed add-on CONCEPTS worth acquiring — each VERIFIED against the real catalog so nothing invented is
    shown. Every kept item carries its target family + model name, whether the owner already has a usable model for
    it (so the phone can say "you'd also need model X"), and the real add-ons found. At most 3."""
    if not isinstance(raw, list):
        return []
    known = set(LORA_FAMILIES)
    adult = _adult_models()
    have = {str(r.get("lora_family") or "") for rid, r in CREATE_RECIPES.items()
            if r.get("lora_family") and _recipe_ready(r) and not (safe and rid in adult)}
    out: list[dict] = []
    for it in raw[:6]:
        if not isinstance(it, dict):
            continue
        find = str(it.get("find") or "").strip()[:60]
        if not find:
            continue
        fam = str(it.get("family") or "").strip()
        fam = fam if fam in known else ""
        hits = _catalog_lookup(find, fam, safe, limit=2)
        if not hits:                                     # no real add-on exists for this -> drop it (no hallucinations)
            continue
        target = hits[0].get("family") or fam            # trust the real result's family over the AI's guess
        out.append({"find": find, "family": target, "why": str(it.get("why") or "").strip()[:160],
                    "model_label": _family_model_name(target) if target else "",
                    "have_model": target in have, "results": hits})
    # Prefer add-ons that work with a model the owner already has; upgrades (new model needed) come last. Keep 3.
    out.sort(key=lambda w: 0 if w["have_model"] else 1)
    return out[:3]


# 12-24: what chat turns have asked to be made, in memory only: {"slot", "asked", "tool", "prompt", "exact"}, and
# "enhanced" once the enhancer has rewritten it. The phone's history holds neither the call nor which message it answered.
MADE: collections.deque = collections.deque(maxlen=200)
# 12-25: how long the last chat answers took (_speed_add), for the look-up: numbers and tool names, in memory only.
SPEED: collections.deque = collections.deque(maxlen=40)
# 12-24: the phone sends back only an answer's words, so every earlier answer reached the model as one it gave without
# thinking, and after a few of those it stopped thinking (and then only talked). Kept here by the answer's own words, in
# memory only: after a restart earlier answers are bare again.
THOUGHTS: collections.OrderedDict = collections.OrderedDict()


def _answer_key(slot: str, text: str) -> str:
    return slot + ":" + hashlib.sha1("".join(brain_memory.bare(text).split()).encode()).hexdigest()


def _keep_thought(slot: str, reply: str, thought: str) -> None:
    if reply.strip() and thought.strip():
        THOUGHTS[_answer_key(slot, reply)] = (time.time(), thought.strip()[-4000:])
        while len(THOUGHTS) > 300:
            THOUGHTS.popitem(last=False)


# 12-25: which room a thing belongs to. Default is the ordinary mode; every other mode is a sealed room: nothing said, made or
# held in it reaches another mode's model, list or note. The app says the mode; see brain_memory.mode_key.
KEEP_S = 24 * 3600                                       # how long what chats left behind is held in memory
ROOMS: dict[str, dict] = {}                              # chat -> {"phone", "mode", "at"}: one chat, one mode
ROOM_LOCK = threading.Lock()
MODE_LEVELS: dict[tuple[str, str], int] = {}             # (phone, mode) -> the level the phone last said for it
SERVED: dict[str, str] = {}                              # chat -> the engine start (its key) that has read it
DREW: set[str] = set()                                   # chats whose pictures the picture engine may still hold


def _chat_of(slot) -> str:
    """The chat a place belongs to: "chat:<id>:scan" -> "chat:<id>"; any other place is itself."""
    slot = str(slot or "chat")
    return ":".join(slot.split(":")[:2]) if slot.startswith("chat:") else slot


def _says_mode(p: dict) -> bool:
    return isinstance(p.get("mode"), str) and bool(p["mode"].strip())


def _mode_of(p) -> str:
    """The mode a request belongs to. An older app doesn't say it: then the slot its chat model is named by."""
    if not isinstance(p, dict):
        return brain_memory.DEFAULT
    if p.get("_room"):
        return p["_room"]
    if _says_mode(p):
        return _room_named(p["mode"])
    said = str(p.get("model") or "")
    name = said[5:].strip().casefold() if said.casefold().startswith("slot:") else ""
    return brain_memory.DEFAULT if name in ("", "default", "sfw") else _room_named({"uncensored": "open", "nsfw": "private"}.get(name, name)[:64])


def _phone_of(p: dict) -> str:
    """The phone a chat came from ("" = not known). Only `handle` sets _loop, and _phone with it."""
    return str(p.get("_phone") or "") if p.get("_loop") is not None else ""


def _hear_level(p: dict, phone: str, mode: str) -> bool:
    """Notes how sensitive the phone says this mode is ("mode_level": 0 the ordinary one, 1 any other, 2 marked 18+). True when
    it said so in a way that can be: only then may the request move a chat up."""
    said = p.get("mode_level")
    if type(said) is not int or said not in ((0,) if mode == brain_memory.DEFAULT else (1, 2)):
        return False
    if said:
        MODE_LEVELS[(phone, mode)] = said
    return True


def _above(phone: str, mode: str, other_phone: str, other: str) -> bool:
    """Is `mode` more sensitive than `other`? He can change a mode's 18+ mark at any time, so what the phone said last counts:
    an older level must not hold back a chat the phone has already taken up."""
    level = lambda who, m: 0 if m == brain_memory.DEFAULT else MODE_LEVELS.get((who, m))  # noqa: E731
    a, b = level(phone, mode), level(other_phone, other)
    return a is not None and b is not None and a > b


def _room_of(chat: str) -> dict | None:
    """The room a chat is known to be in; after a restart from the list on disk. (ROOM_LOCK is held.)"""
    if chat not in ROOMS and (e := brain_memory.RECORDS.disk.entry(chat)):
        ROOMS[chat] = {"phone": e["phone"], "mode": e["mode"], "at": time.time()}
        if e["level"]:                                   # what the phone says from now on counts more
            MODE_LEVELS.setdefault((e["phone"], e["mode"]), e["level"])
    return ROOMS.get(chat)


def _note_room(chat: str, phone: str, mode: str, key: bytes | None = None) -> None:
    try:
        brain_memory.RECORDS.disk.note(chat, phone, mode, MODE_LEVELS.get((phone, mode), 0), key)
    except Exception as e:                               # noqa: BLE001
        log.warning("a chat's mode was not written down: %s", e.__class__.__name__)


def _move_up(chat: str, mode: str) -> None:
    """The chat belongs to `mode` from here on (ROOM_LOCK is held). What is kept by the chat's id goes with it by itself; its
    jobs, its jobs' timings and its record carry the mode they were made in, so those are rewritten."""
    brain_memory.RECORDS.move(chat, mode)
    for j in QUEUE.all():
        if _chat_of(j.slot).casefold() == chat:
            j.mode = mode
            if j.op != "chat" and isinstance(j.payload, dict) and "mode" in j.payload:
                j.payload["mode"] = mode                 # one still waiting starts in the new mode
    fixer_work.moved(chat, mode)
    fixer_fetch.moved(chat, mode)
    try:
        KEPT.moved(chat, mode)
    except Exception as e:                               # noqa: BLE001 - it stays in the mode it was kept in
        log.warning("a kept skill did not go along: %s", e.__class__.__name__)
    for r in list(TIMINGS):
        if r.get("chat") == chat:
            r["room"] = (r["room"][0], mode)


def _job_mode(p, phone: str) -> str:
    """The mode a job is filed in. A chat's job can take the chat up as its next message would, and never leaves it lower."""
    mode = _mode_of(p)
    chat = _chat_of(p.get("slot")).casefold() if isinstance(p, dict) else ""
    if not chat.startswith("chat:") or not _says_mode(p):
        return mode
    with ROOM_LOCK:
        told, was = _hear_level(p, phone, mode), _room_of(chat)
        if not was or was["mode"] == mode:
            return mode
        mine = was["mode"] == brain_memory.DEFAULT or was["phone"] == phone or KEYSTORE.get(was["phone"]) is None
        if told and mine and _above(phone, mode, was["phone"], was["mode"]):
            _move_up(chat, mode)
            was.update(phone=phone, mode=mode, at=time.time())
            _note_room(chat, phone, mode)
        elif _above(was["phone"], was["mode"], phone, mode):
            return was["mode"]
    return mode


def _enter_room(p: dict, keys: dict | None = None) -> None:
    """First thing in every chat request: its mode is settled, and a chat only ever goes up in sensitivity, never down or
    sideways. A sealed room also stays with its phone for as long as that pairing exists; pairing again gives the phone a new
    id."""
    p.pop("_room", None)
    p["_room"] = _mode_of(p)
    chat = _chat_of(p.get("slot")).casefold()
    if not _says_mode(p) or not chat.startswith("chat:"):
        return
    here = {"phone": _phone_of(p), "mode": p["_room"]}
    with ROOM_LOCK:
        told = _hear_level(p, here["phone"], here["mode"])
        was = _room_of(chat) or ROOMS.setdefault(chat, {**here, "at": time.time()})
        if was["mode"] != here["mode"] and not (told and _above(here["phone"], here["mode"], was["phone"], was["mode"])):
            raise UserFacing("This chat belongs to another mode.")
        if was["phone"] != here["phone"] and was["mode"] != brain_memory.DEFAULT and KEYSTORE.get(was["phone"]) is not None:
            raise UserFacing("This chat belongs to another phone.")
        if was["mode"] != here["mode"]:
            _move_up(chat, here["mode"])
        was.update(here, at=time.time())
        _note_room(chat, here["phone"], here["mode"], (keys or {}).get(here["mode"]))


def _served(slot) -> None:
    """The chat engine has this chat's words in memory from here until it stops."""
    key = getattr(LLAMA, "key", None)
    if key:
        SERVED[_chat_of(slot).casefold()] = key
        while len(SERVED) > 500:
            SERVED.pop(next(iter(SERVED)), None)


# 12-24: turns that asked to see what they make, parked until the phone says how it went: one per chat, a few at most, in
# memory only and never logged (they hold the conversation and its pictures).
CARRY: collections.OrderedDict = collections.OrderedDict()
CARRY_LOCK = threading.Lock()
CARRY_MOST = 4


def _carry_prune() -> None:
    old = time.monotonic() - _tune("carry_minutes", 30) * 60
    with CARRY_LOCK:
        for slot in [s for s, e in CARRY.items() if e["at"] < old]:
            del CARRY[slot]


def _carry_park(slot: str, entry: dict) -> str:
    _carry_prune()
    turn = secrets.token_hex(8)
    with CARRY_LOCK:
        CARRY.pop(slot, None)
        CARRY[slot] = {**entry, "turn": turn, "at": time.monotonic()}
        while len(CARRY) > CARRY_MOST:
            CARRY.popitem(last=False)
    return turn


def _carry_find(slot: str, turn, phone: str, repo) -> dict | None:
    """The parked turn, left where it is: only the right id, phone and chat model get it, and only in time."""
    _carry_prune()
    with CARRY_LOCK:
        e = CARRY.get(slot)
    return e if e and e["turn"] == turn and e["phone"] == phone and e["repo"] == repo else None


def _carry_drop(slot: str, entry: dict | None = None) -> bool:
    """Takes the chat's parked turn out (only that one, when `entry` is named). True when something was."""
    with CARRY_LOCK:
        if slot not in CARRY or (entry is not None and CARRY[slot] is not entry):
            return False
        del CARRY[slot]
        return True


def _enhance_inputs(op: str, payload: dict | None):
    """(prompt, is_edit, photo) when this request asks to be enhanced, else None. Paint (a spot's own words) is never, nor a
    prompt the chat wrote in the owner's own words."""
    if not isinstance(payload, dict):
        return None
    got = None
    if op == "image":
        if payload.get("enhance") is True and payload.get("prompt"):
            got = payload["prompt"], bool(payload.get("image")), payload.get("image")
    elif op == "comfy_run":
        v = payload.get("values") or {}
        if v.get("enhance") is True and v.get("prompt") and v.get("image_mode") != "paint":
            got = v["prompt"], bool(v.get("image") and v.get("image_mode") in ("edit", "reference")), v.get("image")
    if got and any(e["exact"] and e["prompt"] == str(got[0]).strip() and e["slot"] == _chat_of(payload.get("slot"))
                   for e in list(MADE)):
        return None
    return got


def _payload_builder(op: str, payload: dict) -> str:
    """Which kind of picture model will read the words ("" when it can't be told: then plain sentences)."""
    try:
        if op != "comfy_run":
            return (_picture_recipe(payload) or {}).get("builder", "")
        recipe = payload.get("recipe") or ""
        if payload.get("safe") is True and recipe in _adult_models():      # job_comfy_run swaps it: the same rule
            return (_first_ready([x for x in _auto_models().get("picture_safe") or [] if x not in _adult_models()])
                    or {}).get("builder", "")
        return (CREATE_RECIPES.get(recipe) or {}).get("builder", "")
    except Exception:                                    # noqa: BLE001
        return ""


def _with_prompt(op: str, payload: dict, text: str) -> dict:
    if op == "comfy_run":
        return {**payload, "values": {**(payload.get("values") or {}), "prompt": text}}
    return {**payload, "prompt": text}


def _enhance_job(job) -> None:
    """Runs in a thread right after the job is lined up: the job waits for it (if it reaches the front first)."""
    t0 = time.monotonic()
    try:
        _served(job.slot)                                # the prompt writer reads the picture's words
        spot = _paint_values(job.op, job.payload)
        if spot is not None:                             # 12-24: a painted spot: see what is under the paint
            if not job.cancel.is_set():
                job.plan, job.enhance_note = paint_plan(spot, job.cancel)
                job.enhance_state = "on" if job.plan["merged"] else "failed"
            return
        change = _refine_values(job.op, job.payload)
        if change is not None:                           # 12-17: a change to a picture: update its description
            if not job.cancel.is_set():
                area = (_call_behind(job.slot, job.words) or {}).get("area")
                change = {**change, "area": area} if area else change
                job.plan, job.enhance_note = refine_plan(change, _payload_builder(job.op, job.payload), job.cancel)
                job.enhance_state = "on" if job.plan["merged"] else "failed"
            return
        got = _enhance_inputs(job.op, job.payload)
        if got is None or job.cancel.is_set():
            return
        text, note = enhance_prompt(got[0], got[1], got[2], job.cancel, _payload_builder(job.op, job.payload))
        if job.cancel.is_set():
            return
        job.enhanced, job.enhance_note = text, note
        job.enhance_state = "on" if text else "failed" if note else "kept"     # kept: the words needed nothing
        if text:
            for e in list(MADE):                         # the phone records the rewrite as what the picture was drawn from
                if e["slot"] == _chat_of(job.slot) and e["prompt"] == str(got[0]).strip():
                    e["enhanced"] = text.strip()
            job.emit({"t": "enhanced", "v": text})
        elif note:
            job.emit({"t": "info", "enhance_skipped": note})
    except Exception:                                    # noqa: BLE001
        job.enhance_state = "failed"
        job.enhance_note = "Improving the description didn't work, so your own words are used as they are."
    finally:
        job.enhance_s = round(time.monotonic() - t0, 2)
        job.enhance_done.set()


def _prepare_pictures(target, p: dict | None, emit, cancel) -> None:
    """11-19: a picture job whose words are still being improved used to wait for them BEFORE starting the picture
    engine and loading the recipe's models, so the two ran one after the other. Now, while the brain writes, the
    engine starts and (when the recipe is known and isn't already loaded) a 1-step warm-up reads its models in.
    Only beside the MoE brain: it shares the card with ComfyUI, while a dense brain would be stopped for pictures
    mid-write (_room_for_pictures), and never when a picture RAM budget is set (that check may pause the brain).
    Best effort: anything that fails here simply happens again in the job itself."""
    if not isinstance(p, dict) or not _is_moe(LAST_BRAIN) or _tune("picture_ram_gb", 0) > 0:
        return
    rec, _TL.rec = getattr(_TL, "rec", None), None     # the warm-up must not count in this job's timings
    try:
        COMFY.ensure_current(lambda s: emit({"t": "status", "v": s}))
        if target is job_comfy_image:
            r = _picture_recipe(p)
        elif target is job_comfy_run and (p.get("values") or {}).get("image_mode") not in ("edit", "reference", "paint"):
            r = CREATE_RECIPES.get(p.get("recipe") or "")
        else:
            r = None                                   # edits run the editor's models: the engine start is the win
        rid = _recipe_id(r) if r else None
        if (not rid or rid == COMFY.last_recipe or (getattr(_TL, "safe", False) and rid in _adult_models())
                or not _recipe_ready(CREATE_RECIPES[rid]) or cancel.is_set()):
            return
        asyncio.run(_comfy_run(_warmup_workflow(rid), lambda obj: None, cancel))
        if not cancel.is_set():
            COMFY.last_recipe = rid
    except Exception as e:                             # noqa: BLE001
        log.info("picture prep skipped: %s", e.__class__.__name__)
    finally:
        _TL.rec = rec


def _start_words(job, loop) -> None:
    """Right after the job is lined up: has the words written while it waits. 12-25: not for a model run from memory,
    which is off the card while a job holds it (the words were lost): that job asks at its own start (_words_first)."""
    if _parked(LLAMA.repo or LAST_BRAIN):
        job.words_later = True
    else:
        loop.run_in_executor(None, _enhance_job, job)


def _words_first(job, emit) -> None:
    """12-25: a model that goes off the card for a picture (run from memory, or too big to stay beside one) finishes that
    job's words first (improve my words, a change, a painted edit); it used to be ended under them."""
    if job.words_later:
        job.words_later = False
        if not job.cancel.is_set():
            threading.Thread(target=_enhance_job, args=(job,), daemon=True, name="words-first").start()
    elif job.enhance_done.is_set():
        return
    else:
        repo = LLAMA.repo or LAST_BRAIN
        if not (_from_memory(repo) or _leaves_card(repo)):
            return
    emit({"t": "status", "v": "Working out your change…" if _refine_values(job.op, job.payload) is not None
          or _paint_values(job.op, job.payload) is not None else "Reading your description…"})
    limit = time.monotonic() + _tune("enhance_wait_s", 240)
    while not job.enhance_done.wait(0.25) and not job.cancel.is_set() and time.monotonic() < limit:
        pass


def _apply_enhance(job, payload, emit):
    """At the job's start: wait for its enhancement (usually done while it queued) and draw from the enhanced words;
    if there are none, say why in plain words and draw from the original ones."""
    sent = payload.get("values") if isinstance(payload, dict) else None
    if isinstance(sent, dict) and "paint_plan" in sent:  # only ever the computer's own
        payload = {**payload, "values": {k: x for k, x in sent.items() if k != "paint_plan"}}
    if not getattr(job, "enhance", False) or payload is None:
        return payload
    spot = _paint_values(job.op, payload)
    change = None if spot else _refine_values(job.op, payload)
    planned = lambda plan: {**payload, "values": {**payload["values"], "paint_plan": plan}}  # noqa: E731
    if not job.enhance_done.is_set():
        emit({"t": "status", "v": "Working out your change…" if change or spot else "Reading your description…"})
        limit = time.monotonic() + _tune("enhance_wait_s", 240)
        while not job.enhance_done.wait(0.5):
            if job.cancel.is_set():
                return payload
            if time.monotonic() > limit:
                if spot:
                    return planned(_plain_paint(spot))
                return _apply_plan(payload, _plain_plan(change)) if change else payload
    if spot:
        if job.enhance_note:
            emit({"t": "status", "v": job.enhance_note})
        return planned(job.plan or _plain_paint(spot))
    if change:
        if job.enhance_note:
            emit({"t": "status", "v": job.enhance_note})
        return _apply_plan(payload, job.plan or _plain_plan(change))
    if job.enhanced:
        return _with_prompt(job.op, payload, job.enhanced)
    if job.enhance_note:
        emit({"t": "status", "v": job.enhance_note})
    return payload


def _put_frames_node() -> None:
    """12-25: FRAMES_NODE's file in ComfyUI's custom_nodes, for the start that follows. Without it: PNG, as before."""
    f, source = COMFY_DIR / "custom_nodes" / "fixer_frames.py", FRAMES_SOURCE.encode()
    try:
        if not f.is_file() or f.read_bytes() != source:
            f.with_suffix(".new").write_bytes(source)
            os.replace(f.with_suffix(".new"), f)
    except OSError as e:
        log.info("video: the frames node couldn't be written (%s)", type(e).__name__)


class Comfy:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.warmed: set[str] = set()
        self._last_recipe: str | None = None  # 11-19: the recipe whose models ComfyUI last ran (so is holding now)
        self.last_picture: str | None = None  # 11-19: the last recipe it ran at all (kept by a free / stop)
        self.paths = ""
        self.reserve = 0.0                   # --reserve-vram GB this start used (0 = none)
        self.guarded: bool | None = None     # 11-18: this start went through the proven host guard
        self.key = ""                        # 12-24: this start's key; every request carries it
        self.ram_gb = 0.0                    # 12-25: RAM the picture models held at the last order to the guard
        self.frames_ok: bool | None = None   # 12-25: this start has FRAMES_NODE (None = not asked yet)

    def available(self) -> bool:
        return COMFY_ON and (COMFY_DIR / "main.py").is_file() and (COMFY_DIR / ".venv").is_dir()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _get(self, path: str, timeout: float = 3):
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{COMFY_PORT}{path}", headers={"X-Fixer-Key": self.key})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")

    def _knows_key(self, nonce: str) -> bool | None:
        """Is what answers on the port the ComfyUI we started? None = nothing answers yet. The key is not sent for this."""
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", COMFY_PORT, timeout=3)
        try:
            conn.request("GET", f"/fixer-proof?n={nonce}")
            r = conn.getresponse()
            return _proves(r.read(200).decode("ascii", "replace"), self.key, nonce) if r.status == 200 else False
        except (OSError, http.client.HTTPException):
            return None
        finally:
            conn.close()

    def _post(self, path: str, body: dict, timeout: float = 30):
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{COMFY_PORT}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Fixer-Key": self.key}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
            return json.loads(data) if data else None

    def ensure(self, status=lambda s: None):
        import shutil
        global COMFY_PORT
        with self.lock:
            if self.running():
                return
            shutil.rmtree(COMFY_PRIVATE, ignore_errors=True)
            for d in ("temp", "input", "output", "user"):
                (COMFY_PRIVATE / d).mkdir(parents=True, exist_ok=True)
            self.paths = _comfy_paths_yaml()
            (COMFY_PRIVATE / "paths.yaml").write_text(self.paths, encoding="utf-8")
            _put_frames_node()
            self.frames_ok = None
            status("Starting the picture engine…")
            if not COMFY_GUARD.is_file():
                log.warning("ComfyUI host guard missing; not starting ComfyUI")
                raise UserFacing("The picture engine on your computer couldn't start.")
            COMFY_PORT, self.key = COMFY_FIXED_PORT or _free_port(), secrets.token_hex(32)
            # 12-24: the private folders go over stdin with the key: the command line is open to every program here
            folders = ["--temp-directory", str(COMFY_PRIVATE / "temp"), "--input-directory", str(COMFY_PRIVATE / "input"),
                       "--output-directory", str(COMFY_PRIVATE / "output"), "--user-directory", str(COMFY_PRIVATE / "user"),
                       "--extra-model-paths-config", str(COMFY_PRIVATE / "paths.yaml")]
            args = [str(COMFY_DIR / ".venv" / "Scripts" / "python.exe"), "-s", str(COMFY_GUARD),
                    "--listen", "127.0.0.1", "--port", str(COMFY_PORT), "--disable-auto-launch",
                    "--disable-metadata", "--preview-method", "auto",   # live previews over the websocket
                    "--offline"]                       # 11-17 audit: no partner nodes, nothing reaches the internet
            if _comfy_version() >= (0, 49, 0):
                # 12-25: a RAM copy of every weight used, also of what is on the card: what unload_card keeps
                args.append("--disable-fast-disk")
            reserve = _tune("comfy_reserve_gb", 1.5)
            if reserve > 0 and _is_moe(LAST_BRAIN):
                # 12-23: a spare for the chat model's photo reader. The rest of what the chat holds is already taken when
                # ComfyUI looks at the card (LLAMA.lend), so it needs no 6 GB set aside on top any more.
                args += ["--reserve-vram", f"{reserve:.1f}"]
            self.reserve = reserve if "--reserve-vram" in args else 0.0
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            # 11-17 (fast switches): ComfyUI's default RAM-pressure cache drops every model of an earlier workflow as
            # soon as free RAM is under its "inactive" headroom, which defaults to ALL of the RAM (execution.py:809),
            # so every switch between picture models re-read the files. Inactive headroom 6 GB keeps earlier
            # models cached until free RAM really runs short; active headroom 3 GB (default would be 6.4) lets the
            # current job keep its big intermediates. Budget on 64 GB: MoE brain ~20 GB, Chroma 14.7 GB (fp8 model 9.2
            # + T5 fp8 5.2 + ae 0.3), Qwen 2.1 14.3 GB (int8 7.3 + heretic W4A8 reader 6.3 + VAE 0.7), Windows and
            # apps ~8-10 GB: both picture models stay, ~6-8 GB free. A third picture model pushes out the oldest
            # by ComfyUI's own score. Video still frees everything first (_room_for_video). Not --high-ram (no limit
            # at 64 GB: Windows would page) and not --cache-classic. Knobs (apply on ComfyUI's next start):
            # comfy_cache_active_gb / comfy_cache_inactive_gb in local.json.
            args += ["--cache-ram", f"{_tune('comfy_cache_active_gb', 3.0):g}",
                     f"{_tune('comfy_cache_inactive_gb', 6.0):g}"]
            t_spawn = time.monotonic()
            self.proc = subprocess.Popen(args, cwd=str(COMFY_DIR), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=flags)
            _JOB.add(self.proc)                        # dies with this server, however it exits
            _hand_over(self.proc, json.dumps({"key": self.key, "args": folders}))
            nonce = secrets.token_hex(16)
            deadline = time.time() + 180
            while time.time() < deadline:
                if self.proc.poll() is not None:
                    self.proc = None
                    raise UserFacing("The picture engine on your computer couldn't start.")
                knows = self._knows_key(nonce)
                if knows is None:                      # not up yet
                    time.sleep(0.5)
                    continue
                # 11-18: prove the guard works before anything is sent: a forged Host and a request without the key must be
                # refused (403) and a normal one answered (200). If not, stop ComfyUI and refuse to use it (fail closed).
                proof = _comfy_guard_proof(COMFY_PORT, self.key) if knows else "another program answers on its port"
                if proof is not True:
                    log.warning("ComfyUI guard check failed (%s); ComfyUI stopped", proof)
                    self._kill_locked()
                    raise UserFacing("The picture engine on your computer couldn't start.")
                (COMFY_PRIVATE / "paths.yaml").unlink(missing_ok=True)   # read at its start; it names the model folders
                self.guarded = True
                _timing(engine_start_s=round(time.monotonic() - t_spawn, 1))
                return
            log.warning("ComfyUI did not answer within 180 s; stopped so a later job starts it fresh and proven")
            self._kill_locked()                        # never leave an unproven half-started process for ensure() to trust
            raise UserFacing("The picture engine on your computer is taking too long to start.")

    def ensure_current(self, status=lambda s: None):
        """Like ensure(), but restarts first if model folders changed since start (a fresh download)."""
        if self.running() and self.paths != _comfy_paths_yaml():
            self.stop()
        self.ensure(status)

    def free(self):
        """Moves ComfyUI's models off the graphics card (the chat model or the diffusers helper needs it)."""
        if self.running():
            self.last_recipe, self.ram_gb = None, 0.0
            self.warmed.clear()                        # nothing read ahead is left: a warm-up may run again
            try:
                self._post("/free", {"unload_models": True, "free_memory": True})
            except Exception:
                return False
        return True

    @property
    def last_recipe(self) -> str | None:
        return self._last_recipe

    @last_recipe.setter
    def last_recipe(self, rid: str | None):
        self._last_recipe = rid
        if rid:
            self.last_picture = rid                    # what to bring back after a video (_after_job)

    def _order(self, card: bool, leave_gb: float) -> dict | None:
        """The guard's own page (comfy_guard.py). None = it has none, or no usable answer."""
        try:
            r = self._post("/fixer-card", {"card": card, "leave_free_mib": int(max(0.0, leave_gb) * 1024)}, timeout=15)
        except Exception:                              # noqa: BLE001
            return None
        if not isinstance(r, dict) or "done" not in r:
            return None
        if not r.get("waiting"):                       # waiting: a job runs, the order is carried out when it ends
            self.ram_gb = int(r.get("ram_mib") or 0) / 1024
            if self.ram_gb < 1:                        # nothing worth the name is left: it counts as not loaded
                self.last_recipe = None
                self.warmed.clear()
        return r

    def unload_card(self) -> bool:
        """12-25: ComfyUI's models leave the graphics card and stay in RAM, so the next picture does not read the disk.
        RAM copies go only as far as RAM is short. True = the card is free now (False: a moment later, as before)."""
        if not self.running():
            return False
        if _tune("pictures_keep_ram", 1) >= 1:
            r = self._order(True, _ram_guard_mib() / 1024 + _tune("pictures_spare_gb", 4))
            if r is not None:
                return r["done"] is True
        self.last_recipe, self.ram_gb = None, 0.0
        self.warmed.clear()
        try:
            self._post("/free", {"unload_models": True, "free_memory": False})
        except Exception:                              # noqa: BLE001
            pass
        return False

    def leave_ram(self, gb: float) -> bool:
        """Gives back only as much of the kept picture models as leaves `gb` of RAM free. True = it was carried out."""
        if not self.running() or _tune("pictures_keep_ram", 1) < 1:
            return False
        r = self._order(False, gb)
        return bool(r and r["done"])

    def raw_frames(self) -> bool:
        """12-25: does a video's frames come back as plain pixels? Asked once per start. video_raw_frames 0 = as PNG."""
        if not self.running() or _tune("video_raw_frames", 1) < 1:
            return False
        if self.frames_ok is None:
            try:
                self.frames_ok = FRAMES_NODE in (self._get(f"/object_info/{FRAMES_NODE}", timeout=15) or {})
                why = "the node isn't there"
            except Exception as e:                     # noqa: BLE001
                self.frames_ok, why = False, type(e).__name__
            if not self.frames_ok:
                self.no_raw_frames(why)
        return self.frames_ok

    def no_raw_frames(self, why: str) -> None:
        """Until ComfyUI's next start. `why` is a fixed phrase or an error's class name, never its text."""
        self.frames_ok = False
        log.info("video: the picture engine can't send plain frames (%s); they come as PNG", why)

    def guard_state(self) -> bool | None:
        """11-18: for /local/state: True = started through the proven guard, None = not running."""
        return self.guarded if self.running() else None

    def _kill_locked(self):
        """Kills ComfyUI and wipes its private folders; the caller holds self.lock."""
        import shutil
        if self.running():
            self.proc.kill()
            try:
                self.proc.wait(10)
            except Exception:
                pass
        self.proc = None
        self.guarded = None
        self.warmed.clear()
        self.last_recipe, self.ram_gb = None, 0.0
        LLAMA.room_off = 0.0                             # its share of the card is free: try the drafter again
        shutil.rmtree(COMFY_PRIVATE, ignore_errors=True)

    def stop(self):
        with self.lock:
            self._kill_locked()


COMFY = Comfy()


# Photo edits (11-17): Qwen-Image-Edit-2511 replaces FLUX.2 klein, which ignored pose changes ("make them sit") and
# toned explicit edits down. Up to three photos ("the shirt from image 2"). Stock 2511 with the 4-step Lightning
# merge for ordinary edits; Phr00t's Rapid-AIO NSFW merge (one checkpoint: model, text encoder and VAE) for explicit.
QWEN_EDIT_REPO = "lightx2v/Qwen-Image-Edit-2511-Lightning"
QWEN_EDIT_UNET = "qwen_image_edit_2511_fp8_e4m3fn_scaled_lightning_comfyui_4steps_v1.0.safetensors"
QWEN_BASE_REPO = "Comfy-Org/Qwen-Image"          # its text encoder (Qwen2.5-VL 7B fp8) and VAE
QWEN_TE = "qwen_2.5_vl_7b_fp8_scaled.safetensors"
QWEN_VAE = "qwen_image_vae.safetensors"
QWEN_AIO_REPO = "Phr00t/Qwen-Image-Edit-Rapid-AIO"
QWEN_AIO_VERSIONS = ("v23", "v19")             # 12-19: v23 tried against v19; local.json "aio_version" picks
QWEN_AIO_DIR = "v19"                              # the folder layout: one sub-folder per version


def _aio() -> tuple[str, str]:
    """(folder, file) of the Rapid-AIO NSFW merge to use: local.json "aio_version" (default v23) when its file is on
    this computer, otherwise whichever version is."""
    a = _snapshot(QWEN_AIO_REPO)
    want = _tune_text("aio_version", "v23")
    for v in (want,) + tuple(x for x in QWEN_AIO_VERSIONS if x != want):
        f = f"Qwen-Rapid-AIO-NSFW-{v}.safetensors"
        if a and (a / v / f).is_file():
            return v, f
    return want, f"Qwen-Rapid-AIO-NSFW-{want}.safetensors"
QWEN_EXPLICIT_RECIPES: set = set()        # no Make model is explicit-by-default now (explicit comes from the words)


# Off until it is measured on this PC (11-17: switched on untested, its first load clogged the card and every
# request waited). Turn on with "qwen_edit": true in local.json or FIXER_QWEN_EDIT=1.
QWEN_EDIT_ON = os.environ.get("FIXER_QWEN_EDIT") == "1" or bool(LOCAL.get("qwen_edit"))


def _qwen_edit_ready(explicit: bool = False) -> bool:
    if not QWEN_EDIT_ON:
        return False
    if explicit:
        a = _snapshot(QWEN_AIO_REPO)
        d, f = _aio()
        return bool(a and (a / d / f).is_file())
    e, b = _snapshot(QWEN_EDIT_REPO), _snapshot(QWEN_BASE_REPO)
    return bool(e and b and (e / QWEN_EDIT_UNET).is_file()
                and (b / "split_files" / "text_encoders" / QWEN_TE).is_file()
                and (b / "split_files" / "vae" / QWEN_VAE).is_file())


def _qwen_explicit(prompt: str, recipe_id: str | None = None) -> bool:
    """Explicit words, or an explicit Make model, and the explicit editor is here."""
    return (_is_explicit(prompt) or (recipe_id or "") in QWEN_EXPLICIT_RECIPES) and _qwen_edit_ready(True)


def _qwen_edit_workflow(prompt: str, images: list, seed: int, w: int, h: int, explicit: bool,
                        steps: int = 4, loras: list | None = None) -> dict:
    """Qwen-Image-Edit-2511 as ComfyUI's own template builds it: each photo (image 1 is the base and sets the shape)
    goes to the vision model and as a reference latent; 4 steps, CFG 1. `loras` chain after the model output."""
    import re
    # The node labels the photos "Picture 1/2/3"; the phone says "photo 2", people say "image 3" or "pic 1".
    prompt = re.sub(r"\b(?:photo|image|pic|picture)\s*#?\s*([123])\b", r"Picture \1", prompt, flags=re.IGNORECASE)
    if explicit:
        wf = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _aio()[1]}}}
        model, clip, vae = ["1", 0], ["1", 1], ["1", 2]
        sampler, scheduler = "euler_ancestral", "beta"      # the merge's own recommendation
    else:
        wf = {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": QWEN_EDIT_UNET, "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": QWEN_TE, "type": "qwen_image", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": QWEN_VAE}},
            "30": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.1}},
            "31": {"class_type": "CFGNorm", "inputs": {"model": ["30", 0], "strength": 1.0}},
        }
        model, clip, vae = ["31", 0], ["2", 0], ["3", 0]
        sampler, scheduler = "euler", "simple"
    for i, (name, strength) in enumerate(loras or []):            # LoRAs chain on the model, before the sampler
        nid = f"7{i}0"
        wf[nid] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": model, "lora_name": name, "strength_model": float(strength)}}
        model = [nid, 0]
    enc = {"clip": clip, "vae": vae}
    for i, name in enumerate(images[:3]):
        wf[f"1{i}0"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        enc[f"image{i + 1}"] = [f"1{i}0", 0]
    wf.update({
        "20": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {**enc, "prompt": prompt}},
        "21": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {**enc, "prompt": ""}},
        "22": {"class_type": "FluxKontextMultiReferenceLatentMethod",
               "inputs": {"conditioning": ["20", 0], "reference_latents_method": "index_timestep_zero"}},
        "23": {"class_type": "FluxKontextMultiReferenceLatentMethod",
               "inputs": {"conditioning": ["21", 0], "reference_latents_method": "index_timestep_zero"}},
        "40": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "50": {"class_type": "KSampler", "inputs": {"model": model, "seed": seed, "steps": int(steps), "cfg": 1.0,
                                                    "sampler_name": sampler, "scheduler": scheduler,
                                                    "positive": ["22", 0], "negative": ["23", 0],
                                                    "latent_image": ["40", 0], "denoise": 1.0}},
        "60": {"class_type": "VAEDecode", "inputs": {"samples": ["50", 0], "vae": vae}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["60", 0]}},
    })
    return wf



# ---- Qwen-Image 2.1 Turbo (11-17): one clean base model for making AND editing, plus an explicit add-on (a LoRA)
# switched on per request. Make and edit share loader nodes with identical ids and inputs, so ComfyUI's output cache
# keeps the model, text reader and VAE loaded between a make and an edit (no reload). The add-on is a LoraLoaderModelOnly
# in the graph only when asked for; off = not in the graph at all, so ordinary pictures use the clean base.
QWEN21_REPO = "Comfy-Org/Qwen-Image-2.1"
QWEN21_UNET = "qwen_image_2.1_turbo_int8_convrot.safetensors"      # diffusion_models/
QWEN21_VAE = "qwen_image_2.1_vae_bf16.safetensors"                 # vae/
QWEN21_TE_REPO = "pottokao/Qwen-Image-2.1-Text-Encoder-Heretic-W4A8"   # uncensored text reader (stock CLIPLoader)
QWEN21_TE = "qwen3vl_8b_w4a8_heretic.safetensors"
QWEN21_TE_FALLBACK = ("pottokao/Qwen-Image-2.1-Text-Encoder-Heretic", "qwen3vl_8b_bf16_heretic.safetensors")
QWEN21_SIGMAS = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"   # Turbo's own 8 steps
QWEN21_LORA_REPO = "chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1"
QWEN21_LORA_FILE = "chatrlabs-omni-lora-v0.1-bf16.safetensors"
QWEN21_NAME = "Qwen-Image 2.1 Turbo"


def _qwen21_te() -> str | None:
    """The text reader file to load: the live-tuned one ("qwen21_te" in local.json) if it exists, else the W4A8
    heretic reader, else the bf16 one if downloaded. No automatic switch when a load fails (see _comfy_run)."""
    a, b = _snapshot(QWEN21_TE_REPO), _snapshot(QWEN21_TE_FALLBACK[0])
    named = _tune_text("qwen21_te", "")
    if named and any(x is not None and (x / named).is_file() for x in (a, b)):
        return named
    if a is not None and (a / QWEN21_TE).is_file():
        return QWEN21_TE
    if b is not None and (b / QWEN21_TE_FALLBACK[1]).is_file():
        return QWEN21_TE_FALLBACK[1]
    return None


def _qwen21_ready() -> bool:
    """Model file, VAE and a text reader are on this computer. Independent of QWEN_EDIT_ON: 2.1 is opt-in by choice."""
    q = _snapshot(QWEN21_REPO)
    return bool(q is not None and (q / "diffusion_models" / QWEN21_UNET).is_file()
                and (q / "vae" / QWEN21_VAE).is_file() and _qwen21_te() is not None)


def _qwen21_lora() -> tuple[str, float] | None:
    """(file, strength) of the explicit add-on, or None when its file isn't here. 11-21: the 'qwen-explicit-addon'
    ROLE in macros.json wins when set (reassignable from Settings, no rebuild); otherwise the live-tunable local.json
    path: qwen21_explicit_lora (file), qwen21_explicit_repo (Hugging Face repo), qwen21_explicit_strength."""
    role = _role_lora("qwen-explicit-addon")
    if role is not None:
        return role
    name = _tune_text("qwen21_explicit_lora", QWEN21_LORA_FILE)
    strength = max(0.0, min(2.0, _tune("qwen21_explicit_strength", 1.0)))
    snap = _snapshot(_tune_text("qwen21_explicit_repo", QWEN21_LORA_REPO))
    found = sec.addon_file(COMFY_LORAS, name).is_file() or bool(snap is not None and (snap / name).is_file())
    return (name, strength) if found else None


def _qwen21_refs(prompt: str, n: int) -> str:
    """2.1 labels the photos <image1>, <image2>...: "photo 2" / "image 2" / "picture 2" in the words become <image2>
    (only for photos that exist). A label fix, not a rewrite; the same rule the 2511 editor applies ("Picture N")."""
    def fix(m):
        k = int(m.group(1))
        return f"<image{k}>" if k <= n else m.group(0)
    return re.sub(r"\b(?:photo|image|pic|picture)\s*#?\s*([1-3])\b", fix, prompt or "", flags=re.IGNORECASE)


def _qwen21_explicit(mode, brain_flag=None, base_recipe=None) -> tuple[str, float] | None:
    """The add-on to load, or None. mode: Make's "Auto"/"On"/"Off" (any case; None = not sent). brain_flag: the chat
    brain's "explicit" true/false (None = not sent). Auto: the brain's flag, else (a change to a picture) the
    explicit-model rule. Never decided from the words. Raises UserFacing when the add-on is wanted but not here.
    11-19: Qwen-Image 2.1 is an everyday model, so it is always safe: no add-on, unless phone_config lists it as an
    adult model."""
    if "qwen21" not in _adult_models():
        return None
    m = str(mode or "auto").lower()
    want = (m == "on") or (m == "auto" and (brain_flag is True
                                            or (brain_flag is None and (base_recipe or "") in QWEN_EXPLICIT_RECIPES)))
    if m == "off" or not want:
        return None
    lora = _qwen21_lora()
    if lora is None:
        raise UserFacing("The explicit add-on for Qwen-Image 2.1 isn't on your computer yet, so nothing was made. "
                         "Switch it Off, or pick another model.")
    return lora


def _qwen21_head(explicit_lora=None, loras=None, sigmas: str | None = None) -> tuple[dict, list]:
    """Nodes shared by make and edit (same ids, same inputs): "1" model, "2" text reader, "3" VAE, "7" sigmas, "8"
    sampler. The explicit add-on is node "5" (only when on); phone style add-ons chain as "20<i>"; "4" is Turbo's
    cache node, last before the guider. Returns (graph, model link)."""
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": QWEN21_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": _qwen21_te() or QWEN21_TE, "type": "qwen_image",
                                                     "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": QWEN21_VAE}},
    }
    model = ["1", 0]
    if explicit_lora:                                  # off = not in the graph at all
        name, strength = explicit_lora
        wf["5"] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": model, "lora_name": name, "strength_model": float(strength)}}
        model = ["5", 0]
    for i, (name, strength) in enumerate(loras or []):
        nid = f"20{i}"
        wf[nid] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": model, "lora_name": name, "strength_model": float(strength)}}
        model = [nid, 0]
    wf["4"] = {"class_type": "QwenImage21Cache", "inputs": {"model": model, "device": "auto", "dtype": "default"}}
    wf["7"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": sigmas or QWEN21_SIGMAS}}
    wf["8"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    return wf, ["4", 0]


def _qwen21_workflow(prompt: str, w: int, h: int, seed: int, cfg: float = 1.0, negative: str = "",
                     explicit_lora=None, loras=None, start=None, sigmas: str | None = None) -> dict:
    """Qwen-Image 2.1 Turbo text to picture, as ComfyUI's own template builds it (no prompt enhancer): 8 fixed sigmas,
    euler, cfg 1. `start` = (photo file, strength 0.05..1, w, h): redraw that fraction of the photo (SplitSigmasDenoise
    keeps the later part of the 8 sigmas)."""
    w, h = max(256, w // 32 * 32), max(256, h // 32 * 32)
    wf, model = _qwen21_head(explicit_lora, loras, sigmas)
    wf.update({
        "20": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["2", 0], "prompt": prompt,
                                                                 "negative_prompt": negative or "", "resolution": 1024}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "11": {"class_type": "CFGGuider", "inputs": {"model": model, "positive": ["20", 0], "negative": ["20", 1],
                                                     "cfg": float(cfg)}},
        "12": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["11", 0],
                                                                 "sampler": ["8", 0], "sigmas": ["7", 0],
                                                                 "latent_image": ["6", 0]}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["13", 0]}},
    })
    if start:
        image, strength, sw, sh = start
        wf["40"] = {"class_type": "LoadImage", "inputs": {"image": image}}
        wf["41"] = {"class_type": "ImageScale", "inputs": {"image": ["40", 0], "upscale_method": "lanczos",
                                                           "width": max(256, sw // 32 * 32),
                                                           "height": max(256, sh // 32 * 32), "crop": "center"}}
        wf["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["41", 0], "vae": ["3", 0]}}
        wf["14"] = {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": ["7", 0],
                                                                   "denoise": max(0.05, min(1.0, float(strength)))}}
        wf["12"]["inputs"]["sigmas"] = ["14", 1]
    return wf


def _qwen21_edit_workflow(prompt: str, images: list, seed: int, explicit_lora=None, resolution: int | None = None,
                          loras=None, reference_size: tuple | None = None, sigmas: str | None = None) -> dict:
    """Qwen-Image 2.1 Turbo photo edit with 1 to 3 photos (image 1 is the one being changed and sets the shape),
    using the same loaded model, reader and VAE as the pictures. `resolution` is the pixel budget per side
    (1024 = about 1 MP, 0 = each photo's own size). `reference_size` (w, h): a new picture that borrows from the
    photos, in its own shape, instead of the photo's."""
    wf, model = _qwen21_head(explicit_lora, loras, sigmas)
    n = len(images[:3])
    res = int(resolution if resolution is not None else _tune("qwen21_edit_resolution", 1024))
    enc = {"clip": ["2", 0], "vae": ["3", 0], "prompt": _qwen21_refs(prompt, n), "negative_prompt": "",
           "resolution": res}
    for i, name in enumerate(images[:3]):
        wf[f"3{i}0"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        enc[f"images.image_{i + 1}"] = [f"3{i}0", 0]
    latent = ["20", 2]                                 # the template: an empty latent on image 1's resized shape
    if reference_size:
        wf["6"] = {"class_type": "EmptyLatentImage", "inputs": {"width": max(256, reference_size[0] // 32 * 32),
                                                                 "height": max(256, reference_size[1] // 32 * 32),
                                                                 "batch_size": 1}}
        latent = ["6", 0]
    wf.update({
        "20": {"class_type": "TextEncodeQwenImage21", "inputs": enc},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "11": {"class_type": "CFGGuider", "inputs": {"model": model, "positive": ["20", 0], "negative": ["20", 1],
                                                     "cfg": 1.0}},
        "12": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["11", 0],
                                                                 "sampler": ["8", 0], "sigmas": ["7", 0],
                                                                 "latent_image": latent}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["13", 0]}},
    })
    return wf


CHROMA_NEGATIVE = ("This low quality greyscale unfinished sketch is inaccurate and flawed. The image is very blurred "
                   "and lacks detail with excessive chromatic aberrations and artifacts. The image is overly saturated "
                   "with excessive bloom. It has a toony aesthetic with bold outlines and flat colors.")


# ---- MOSS-Image, Kromoss and Krea 2 (12-19: each is wired into Make for every mode and
# capability). Graphs are ComfyUI 0.49's own templates (image_moss_image_t2i / _edit, image_krea2_turbo_t2i); they
# need ComfyUI >= 0.46, where both are native. Node ids follow the SDXL layout (blank canvas "6", VAE ["3", 0],
# sampler "8") so start-from-a-photo, More like this and paint work through the same code.
#   MOSS-Image SFT (OpenMOSS, Apache-2.0): 25 steps, CFG 2.5, er_sde; its 8-step DMD needs a data-space sampler
#     ComfyUI does not have, so it is not used. Edits with MOSS's own edit LoRA (TextEncodeMOSSImageEdit, 30 / 4).
#   Kromoss (lodestones, Chroma's author; MOSS-Image-Base finetune, v3 OPD-priming): its turbo LoRA always on,
#     8 steps, CFG 1, euler / simple; the model's default shift is already 5.
#   Krea 2 Turbo (Krea community licence: personal use): 8 steps, CFG 1, zeroed negative; NVFP4 on a CUDA 13
#     ComfyUI (the 5080 runs it natively), FP8 otherwise. Its training was filtered (like FLUX): add-ons for 18+.
MOSS_REPO = "Comfy-Org/MOSS-Image"
MOSS_UNET = "moss_image_sft_int8_convrot.safetensors"
MOSS_TE = "qwen3.5_9b_int8_convrot.safetensors"
MOSS_VAE = "flux2-vae.safetensors"
MOSS_EDIT_LORA = "moss_image_edit_lora_rank_64_bf16.safetensors"
MOSS_NEGATIVE = "worst quality, bad anatomy, watermark, jpeg artifact"    # the template's, minus "nsfw" (added in safe jobs)
KROMOSS_REPO = "lodestones/Kromoss"
KROMOSS_UNET = "kromoss_int8_convrot_OPD-priming.safetensors"
KROMOSS_TURBO = "opd-priming-8-steps-dmd-lora_cfg-static_46000.safetensors"
KREA2_REPO = "Comfy-Org/Krea-2"
KREA2_UNETS = {"nvfp4": "krea2_turbo_nvfp4.safetensors", "fp8": "krea2_turbo_fp8_scaled.safetensors",
               "int8": "krea2_turbo_int8_convrot.safetensors"}
KREA2_INT8 = (13_492_686_496, "8e4eeda70dd5037ab1ba2bef6b417f9f901e26093117cf397f741fc1fdaaf3f1")   # size, SHA-256
KREA2_TE = "qwen3vl_4b_int8_convrot.safetensors"
KREA2_VAE = "qwen_image_vae.safetensors"


def _comfy_version() -> tuple:
    try:
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", (COMFY_DIR / "comfyui_version.py").read_text(encoding="utf-8"))
        return tuple(int(x) for x in m.group(1).split(".")[:3])
    except Exception:                                    # noqa: BLE001
        return (0, 0, 0)


def _has(repo: str, *files: str) -> bool:
    snap = _snapshot(repo)
    return bool(snap and all((snap / f).is_file() for f in files))


def _moss_ready() -> bool:
    return _comfy_version() >= (0, 46, 0) and _has(MOSS_REPO, f"diffusion_models/{MOSS_UNET}",
                                                  f"text_encoders/{MOSS_TE}", f"vae/{MOSS_VAE}")


def _kromoss_ready() -> bool:
    return (_comfy_version() >= (0, 46, 0) and _has(MOSS_REPO, f"text_encoders/{MOSS_TE}", f"vae/{MOSS_VAE}")
            and _has(KROMOSS_REPO, f"diffusion_models/{KROMOSS_UNET}", f"experimental/{KROMOSS_TURBO}"))


def _moss_edit_ready() -> bool:
    return _moss_ready() and _has(MOSS_REPO, f"loras/{MOSS_EDIT_LORA}")


def _krea2_unet() -> str | None:
    """local.json "krea2_precision", read at every picture: "int8" (the default), "nvfp4" (needs a ComfyUI built for CUDA 13),
    "fp8" or "int8". A file that is not here gives way to the next one."""
    want = _tune_text("krea2_precision", "int8")      # 12-25: measured here, 7.7 s a picture against 8.6 (nvfp4) and 9.7 (fp8)
    four = ["nvfp4"] if _comfy_version() >= (0, 49, 0) else []
    order = {"nvfp4": [*four, "fp8"], "int8": ["int8", *four, "fp8"]}.get(want, ["fp8"])
    for k in order:
        if _has(KREA2_REPO, f"diffusion_models/{KREA2_UNETS[k]}"):
            return KREA2_UNETS[k]
    return None


def _krea2_files(precision: str) -> list[tuple[str, int]]:
    """Every Krea 2 file a download must name: a new revision gets a new folder, so asking for one file alone would leave
    the others behind in the old one and Krea 2 would vanish from the list. Nothing calls this by itself."""
    sizes = {"nvfp4": 7_673_668_448, "fp8": 13_141_730_784, "int8": KREA2_INT8[0]}
    have = [k for k in KREA2_UNETS if _has(KREA2_REPO, f"diffusion_models/{KREA2_UNETS[k]}")]
    return [*((f"diffusion_models/{KREA2_UNETS[k]}", sizes[k]) for k in dict.fromkeys([*have, precision])),
            (f"text_encoders/{KREA2_TE}", 4_858_559_240), (f"vae/{KREA2_VAE}", 253_806_246)]


_KREA2_SAID = ""                                        # the Krea 2 file last named in the log


def _krea2_file() -> str:
    """The file the next graph uses; named in the log each time it changes."""
    global _KREA2_SAID
    name = _krea2_unet() or KREA2_UNETS["fp8"]
    if name != _KREA2_SAID:
        _KREA2_SAID = name
        log.info("Krea 2 file: %s", name)
    return name


def _krea2_ready() -> bool:
    return (_comfy_version() >= (0, 46, 0) and _krea2_unet() is not None
            and _has(KREA2_REPO, f"text_encoders/{KREA2_TE}", f"vae/{KREA2_VAE}"))


def _chain_loras(wf: dict, model: list, loras, first: int = 0) -> list:
    for i, (name, strength) in enumerate(loras or [], start=first):
        nid = f"20{i}"
        wf[nid] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": model, "lora_name": name, "strength_model": float(strength)}}
        model = [nid, 0]
    return model


def _moss_workflow(prompt: str, negative: str, w: int, h: int, seed: int, steps: int = 25, cfg: float = 2.5,
                   sampler: str = "er_sde", scheduler: str = "simple", loras: list | None = None,
                   kromoss: bool = False) -> dict:
    """MOSS-Image SFT (or Kromoss + its turbo LoRA) text to image, as ComfyUI's template builds it."""
    neg = negative or ""
    if getattr(_TL, "safe", False) and "nsfw" not in neg.lower():
        neg = ("nsfw, " + neg).strip(", ")              # 18+ off: the template's own "nsfw" negative comes back
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": KROMOSS_UNET if kromoss else MOSS_UNET,
                                                     "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": MOSS_TE, "type": "moss_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": MOSS_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["2", 0]}},
        "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "seed": seed, "steps": int(steps), "cfg": float(cfg),
                                                   "sampler_name": sampler, "scheduler": scheduler,
                                                   "positive": ["4", 0], "negative": ["5", 0],
                                                   "latent_image": ["6", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["9", 0]}},
    }
    first = [(KROMOSS_TURBO, 1.0)] if kromoss else []
    wf["8"]["inputs"]["model"] = _chain_loras(wf, ["1", 0], first + list(loras or []))
    return wf


def _moss_edit_workflow(prompt: str, negative: str, images: list, w: int, h: int, seed: int, steps: int = 30,
                        cfg: float = 4.0, loras: list | None = None) -> dict:
    """MOSS-Image's own editor (its edit LoRA on the SFT model), template image_moss_image_edit: each photo goes to
    the reader and as a reference; the result is drawn at w x h."""
    neg = negative or MOSS_NEGATIVE
    if getattr(_TL, "safe", False) and "nsfw" not in neg.lower():
        neg = "nsfw, " + neg
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": MOSS_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": MOSS_TE, "type": "moss_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": MOSS_VAE}},
        "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["9", 0]}},
    }
    pos = {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "edit_format": "Moss-Image-Edit", "image_strength": 1.0}
    negn = {"clip": ["2", 0], "vae": ["3", 0], "prompt": neg, "edit_format": "Moss-Image-Edit", "image_strength": 1.0}
    for i, name in enumerate(images[:4]):
        wf[f"3{i}0"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf[f"3{i}1"] = {"class_type": "ImageScaleToTotalPixels",
                        "inputs": {"image": [f"3{i}0", 0], "upscale_method": "lanczos", "megapixels": 1.0,
                                   "resolution_steps": 16}}
        pos[f"images.image_{i}"] = [f"3{i}1", 0]
        negn[f"images.image_{i}"] = [f"3{i}1", 0]
    wf["4"] = {"class_type": "TextEncodeMOSSImageEdit", "inputs": pos}
    wf["5"] = {"class_type": "TextEncodeMOSSImageEdit", "inputs": negn}
    model = _chain_loras(wf, ["1", 0], [(MOSS_EDIT_LORA, 1.0)] + list(loras or []))
    wf["8"] = {"class_type": "KSampler", "inputs": {"model": model, "seed": seed, "steps": int(steps), "cfg": float(cfg),
                                                    "sampler_name": "euler", "scheduler": "normal",
                                                    "positive": ["4", 0], "negative": ["5", 0],
                                                    "latent_image": ["6", 0], "denoise": 1.0}}
    return wf


def _krea2_workflow(prompt: str, w: int, h: int, seed: int, steps: int = 8, sampler: str = "euler",
                    scheduler: str = "simple", loras: list | None = None) -> dict:
    """Krea 2 Turbo, template image_krea2_turbo_t2i: 8 steps, CFG 1, the negative is the positive zeroed out."""
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": _krea2_file(),
                                                     "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": KREA2_TE, "type": "krea2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": KREA2_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "seed": seed, "steps": int(steps), "cfg": 1.0,
                                                   "sampler_name": sampler, "scheduler": scheduler,
                                                   "positive": ["4", 0], "negative": ["5", 0],
                                                   "latent_image": ["6", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["9", 0]}},
    }
    wf["8"]["inputs"]["model"] = _chain_loras(wf, ["1", 0], loras)
    return wf


# ---- Create screen: recipes the phone shows as a form (controls built from ComfyUI's own option lists)

SHAPES = {"square": (1024, 1024), "portrait": (832, 1216), "landscape": (1216, 832), "wallpaper": (704, 1472)}
COMFY_LORAS = sec.at(ROOT, ".fixer-private")      # LoRA files, kept in a hidden store OUTSIDE the models/HF cache so nothing
                                           # else on this PC browses or indexes them; still size-capped (accounted below)
SKILLS_DIR = sec.skills_folder(ROOT)       # my skills (brain_skills.py): a hidden folder of their own, ordinary files I edit
COMFY_VAE = MODELS / "comfy-vae"           # ae.safetensors, copied out of the old Z-Image repo (inside the capped folder)


def _ensure_lora_store() -> None:
    """Create the LoRA store and lock it down on Windows, idempotently, every start:
      - hidden+system, so it stays out of Explorer and default search;
      - EFS-encrypted (the directory is marked, so files created in it inherit encryption): only THIS Windows
        account can read the contents; every other account, administrators included, sees ciphertext;
      - an ACL restricted to this account + SYSTEM, so no other account can even list it.
    None of this blocks this account's own reads, so ComfyUI loads the files normally. Each step is best-effort:
    a failure never stops the store working (we are its owner). EFS keys live with this user's profile — back the
    cert up once (`cipher /x`) or a lost profile means lost LoRAs."""
    COMFY_LORAS.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        return
    d = str(COMFY_LORAS)

    def _run(cmd: list[str]) -> None:
        try:
            subprocess.run(cmd, check=False, creationflags=0x08000000,     # CREATE_NO_WINDOW: no console flash
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:                                                  # noqa: BLE001
            pass

    _run(["attrib", "+h", "+s", d])
    _run(["cipher", "/e", d])                      # mark the folder EFS-encrypted; new files inherit it
    user = os.environ.get("USERNAME") or ""
    if user:                                       # ACL: only this account + SYSTEM (*S-1-5-18, locale-safe)
        _run(["icacls", d, "/inheritance:r",
              "/grant:r", f"{user}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"])

CREATE_RECIPES = {
    "moss": {
        # 12-19: an everyday model listed under 18+ too ("both modes").
        "name": "MOSS-Image", "kind": "image", "builder": "moss", "lora_family": "moss",
        "note": "New. Photo-real and fine with explicit pictures, follows long descriptions and lettering, and edits "
                "its own pictures (Editor: MOSS). Uses 'Leave out'. 25 steps.",
        "needs": [MOSS_REPO], "ready": lambda: _moss_ready(),
        "defaults": {"steps": 25, "cfg": 2.5, "sampler": "er_sde", "scheduler": "simple", "shift": 5.0},
        "negative": True, "default_negative": MOSS_NEGATIVE, "detail_pass": False, "uses_shift": False,
        "both_modes": True,
        "cfg_help": "How strictly it follows your words. 2.5 is what it was made for; above 4 gets harsh.",
    },
    "kromoss": {
        # 12-19: Chroma's successor by the same author, 8 steps with its turbo LoRA (always on).
        "name": "Kromoss", "kind": "image", "builder": "kromoss", "lora_family": "moss",
        "note": "New, by Chroma's author: Chroma's natural detail in 8 steps instead of 40. Fine with explicit "
                "pictures, edits its own pictures (Editor: MOSS). No 'Leave out'.",
        "needs": [MOSS_REPO, KROMOSS_REPO], "ready": lambda: _kromoss_ready(),
        "defaults": {"steps": 8, "cfg": 1.0, "sampler": "euler", "scheduler": "simple", "shift": 5.0},
        "negative": False, "detail_pass": False, "uses_shift": False, "uses_cfg": False, "both_modes": True,
    },
    "krea2": {
        # 12-19: rated best for photoreal, but its training was filtered: explicit only with add-ons.
        "name": "Krea 2 Turbo", "kind": "image", "builder": "krea2", "lora_family": "krea2",
        "note": "New. The most photo-real of the new models. It wasn't trained on explicit pictures, so for those it "
                "leans on add-ons. 8 steps. Personal use only (its licence).",
        "needs": [KREA2_REPO], "ready": lambda: _krea2_ready(),
        "defaults": {"steps": 8, "cfg": 1.0, "sampler": "euler", "scheduler": "simple", "shift": 1.15},
        "negative": False, "detail_pass": False, "uses_shift": False, "uses_cfg": False, "both_modes": True,
    },
    "qwen21": {
        # 11-17: Qwen-Image 2.1 Turbo. Opt-in until the owner's real use (the Queue screen's timings) shows it is at
        # least as good: it is NOT in AUTO_MODELS_DEFAULT. Makes and edits with the same loaded model.
        "name": QWEN21_NAME, "kind": "image", "builder": "qwen21", "lora_family": "qwen21",
        "note": "New. Follows long, exact descriptions and lettering well, and makes and edits photos with the same "
                "model, so nothing reloads between them. Explicit add-on below. 8 steps.",
        "needs": [QWEN21_REPO],
        "ready": lambda: _qwen21_ready(),
        "defaults": {"steps": 8, "cfg": 1.0, "sampler": "euler", "scheduler": "simple", "shift": 1.0,
                     "explicit": "Auto"},
        "negative": False, "detail_pass": False, "uses_shift": False, "uses_scheduler": False,
        "uses_steps": False, "uses_sampler": False,           # the 8 sigmas are fixed (the template's note)
        "cfg_help": "Made for 1 (fastest). Above 1 takes about twice as long and changes little.",
    },
}


_START_POINTS = {   # builder -> (blank-canvas node, vae output, node whose denoise sets the strength)
    "moss": ("6", ["3", 0], "8"),
    "kromoss": ("6", ["3", 0], "8"),
    "krea2": ("6", ["3", 0], "8"),
}


def _start_from(wf: dict, builder: str, image: str, w: int, h: int, strength: float):
    """Replaces the recipe's blank canvas with the photo (fitted to w x h) and redraws `strength` of it
    (0.2 = barely touched, 1.0 = only the rough layout survives)."""
    latent, vae, denoise_node = _START_POINTS[builder]
    wf["40"] = {"class_type": "LoadImage", "inputs": {"image": image}}
    wf["41"] = {"class_type": "ImageScale", "inputs": {"image": ["40", 0], "upscale_method": "lanczos",
                                                       "width": w, "height": h, "crop": "center"}}
    wf[latent] = {"class_type": "VAEEncode", "inputs": {"pixels": ["41", 0], "vae": vae}}
    wf[denoise_node]["inputs"]["denoise"] = max(0.05, min(1.0, float(strength)))


PAINT_STRENGTH = {"qwen21": 1.0, "moss": 0.9, "kromoss": 0.9, "krea2": 0.9}   # "Auto" on the phone's Change slider


def _paint_crop(photo, mask_img, context: float = 0.5, min_side: int = 0):
    """Crop-and-stitch, step 1: the painted spot grown a little and feathered, plus context around it (`context` times
    its longer side on each side, and at least `min_side` across), scaled to about 1 MP so even a small spot is redrawn
    at full detail. Returns (crop, crop mask, box, soft full mask)."""
    from PIL import Image, ImageFilter
    W, H = photo.size
    hard = mask_img.convert("L").resize((W, H), Image.BILINEAR).point(lambda x: 255 if x > 127 else 0)
    if not hard.getbbox():
        raise UserFacing("Paint over the spot to change first.")
    grow = max(6, round(min(W, H) * 0.012))
    grown = hard.filter(ImageFilter.GaussianBlur(grow)).point(lambda x: 255 if x > 8 else 0)   # fast dilation
    soft = grown.filter(ImageFilter.GaussianBlur(max(3, grow // 2)))
    x0, y0, x1, y1 = soft.getbbox()
    bw, bh = x1 - x0, y1 - y0
    pad = int(max(bw, bh) * context) + 32                 # enough surroundings for the model to match them
    cw, ch = min(W, max(bw + 2 * pad, min_side)), min(H, max(bh + 2 * pad, min_side))
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    left = max(0, min(W - cw, cx - cw // 2))
    top = max(0, min(H - ch, cy - ch // 2))
    box = (left, top, left + cw, top + ch)
    scale = min(4.0, (1_000_000 / max(1, cw * ch)) ** 0.5)
    tw, th = max(256, int(cw * scale) // 16 * 16), max(256, int(ch * scale) // 16 * 16)
    crop = photo.crop(box).resize((tw, th), Image.LANCZOS)
    crop_mask = soft.crop(box).resize((tw, th), Image.BILINEAR)
    return crop, crop_mask, box, soft


def _paint_workflow(r: dict, v: dict, w: int, h: int, seed: int, loras: list, crop_name: str, mask_name: str,
                    strength: float) -> dict:
    """The recipe's own graph redrawing only the masked part of the crop: the crop is encoded as the starting
    latent, SetLatentNoiseMask limits the noise to the spot, Differential Diffusion follows the soft edge."""
    builder = r["builder"]
    if builder == "qwen21":
        # The crop is image 1 of the 2.1 editor at its own size (resolution 0, so the mask lines up); only the masked
        # part is redrawn, at full strength (the 8 sigmas are fixed).
        wf = _qwen21_edit_workflow(v.get("prompt") or "", [crop_name], seed,
                                   _qwen21_explicit(v.get("explicit"), None, None), resolution=0, loras=loras)
        wf["42"] = {"class_type": "LoadImageMask", "inputs": {"image": mask_name, "channel": "red"}}
        wf["43"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["300", 0], "vae": ["3", 0]}}
        wf["6"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["43", 0], "mask": ["42", 0]}}
        wf["12"]["inputs"]["latent_image"] = ["6", 0]
        wf["44"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": wf["11"]["inputs"]["model"],
                                                                      "strength": 1.0}}
        wf["11"]["inputs"]["model"] = ["44", 0]
        return wf
    wf = _recipe_workflow(r, {**v, "detail": "Off"}, w, h, seed, loras)
    latent, vae, denoise_node = _START_POINTS[builder]
    wf["40"] = {"class_type": "LoadImage", "inputs": {"image": crop_name}}
    wf["42"] = {"class_type": "LoadImageMask", "inputs": {"image": mask_name, "channel": "red"}}
    wf["43"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["40", 0], "vae": vae}}
    wf[latent] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["43", 0], "mask": ["42", 0]}}
    wf["44"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": wf["8"]["inputs"]["model"],
                                                                  "strength": 1.0}}
    wf["8"]["inputs"]["model"] = ["44", 0]
    wf[denoise_node]["inputs"]["denoise"] = max(0.05, min(1.0, float(strength)))
    return wf


def _paint_edit_workflow(kind: str, explicit: bool, prompt: str, images: list, mask_name: str, seed: int, w: int,
                         h: int, loras: list, lora21, strength: float) -> dict:
    """A photo editor's own graph redrawing only the masked part of image 1 (the close-up, w x h): its starting latent
    is that picture instead of an empty one, noised only under the mask, so nothing outside can shift."""
    if kind == "qwen21":
        wf = _qwen21_edit_workflow(prompt, images, seed, lora21, resolution=0, loras=loras)
        sampler, latent, pixels, vae = "11", "6", ["300", 0], ["3", 0]
        wf["12"]["inputs"]["latent_image"] = ["6", 0]
    elif kind == "moss":
        wf = _moss_edit_workflow(prompt, "", images, w, h, seed, loras=loras)
        sampler, latent, pixels, vae = "8", "6", ["300", 0], ["3", 0]
    else:
        wf = _qwen_edit_workflow(prompt, images, seed, w, h, explicit, loras=loras)
        sampler, latent, pixels, vae = "50", "40", ["100", 0], wf["60"]["inputs"]["vae"]
    wf["42"] = {"class_type": "LoadImageMask", "inputs": {"image": mask_name, "channel": "red"}}
    wf["43"] = {"class_type": "VAEEncode", "inputs": {"pixels": pixels, "vae": vae}}
    wf[latent] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["43", 0], "mask": ["42", 0]}}
    wf["44"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": wf[sampler]["inputs"]["model"],
                                                                  "strength": 1.0}}
    wf[sampler]["inputs"]["model"] = ["44", 0]
    if kind != "qwen21":                                   # 2.1's 8 steps are fixed: always the full change
        wf[sampler]["inputs"]["denoise"] = max(0.05, min(1.0, float(strength)))
    return wf


def _paint_editor(v: dict, recipe_id: str | None) -> tuple[str, bool] | None:
    """The photo editor for a painted spot, chosen as for any edit and judged from the owner's words, or None when
    this computer has none that fits."""
    kind, explicit = _pick_editor(v, recipe_id, str(v.get("change") or ""))
    if kind == "qwen" and not (explicit or _qwen_edit_ready()):
        return ("moss", False) if _moss_edit_ready() else None
    if kind == "qwen21" and not _qwen21_ready():
        return None
    return kind, explicit


def _editor_loras(v: dict, kind: str, explicit: bool, recipe_id: str | None) -> tuple:
    """(the editor's own add-ons, their trigger words, 2.1's explicit add-on or None)."""
    if kind == "qwen":
        return (*_job_loras(v.get("loras"), "qwen-edit", allow_explicit=explicit), None)      # plain editor: never 18+
    lora21 = _qwen21_explicit(v.get("explicit"), v.get("brain_explicit"), recipe_id) if kind == "qwen21" else None
    return (*_job_loras(v.get("loras"), kind), lora21)


def _paint_picture(r, v, seed, loras, photo, mask_b64, emit, cancel):
    """Paint to change: only the painted spot is redrawn, by a photo editor when there is one, else by the picture's
    own model; every other pixel is kept."""
    out = _paint_spot(r, v, seed, loras, photo, _image_in(mask_b64), emit, cancel, v.get("spot_editor"))
    if out is None:
        return
    buf = io.BytesIO()
    if max(out.size) > 2048:                             # a big photo as PNG is too much to send back
        out.save(buf, format="JPEG", quality=95)
    else:
        out.save(buf, format="PNG")
    emit({"t": "image", "v": base64.b64encode(buf.getvalue()).decode(), "seed": seed, "index": 0,
          "words": v.get("words") or "", "how": "paint"})
    emit({"t": "progress", "v": 1.0})


def _paint_spot(r, v, seed, loras, photo, mask_img, emit, cancel, editor=None):
    """The picture with only the masked spot redrawn (None when stopped): by the picture's own model, or by the photo
    editor `editor` (kind, explicit), which sees more around the spot."""
    import uuid
    from PIL import Image
    crop, crop_mask, box, soft = _paint_crop(photo, mask_img, **(_paint_room(photo) if editor else {}))
    if (editor[0] if editor else r.get("builder")) == "qwen21":   # 2.1 reads in 32s: keep the crop and mask lined up
        nw, nh = max(256, crop.width // 32 * 32), max(256, crop.height // 32 * 32)
        if (nw, nh) != crop.size:
            crop, crop_mask = crop.resize((nw, nh), Image.LANCZOS), crop_mask.resize((nw, nh), Image.BILINEAR)
    tag = uuid.uuid4().hex
    crop_name, mask_name, whole_name = f"pc_{tag}.png", f"pm_{tag}.png", f"pw_{tag}.png"
    folder = COMFY_PRIVATE / "input"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        crop.save(folder / crop_name, format="PNG")
        crop_mask.convert("RGB").save(folder / mask_name, format="PNG")
        builder = r["builder"]
        strength = v.get("strength")
        strength = float(strength) if strength not in (None, "") else None
        if editor:
            kind, explicit = editor
            eloras, etrig, lora21 = _editor_loras(v, kind, explicit, _recipe_id(r))
            words, images = v.get("prompt") or "", [crop_name]
            # "paint_whole" (live, off until a real test): the whole photo as a second image when the close-up shows
            # less than 60% of it. Off, because a second picture may get copied into the spot.
            W, H = photo.size
            if _tune("paint_whole", 0) >= 1 and (box[2] - box[0]) * (box[3] - box[1]) < 0.6 * W * H:
                scale = min(1.0, (500_000 / (W * H)) ** 0.5)
                photo.resize((max(256, int(W * scale) // 32 * 32), max(256, int(H * scale) // 32 * 32)),
                             Image.LANCZOS).save(folder / whole_name, format="PNG")
                words, images = _joined_words(words, PAINT_WHOLE_WORDS), [crop_name, whole_name]
            eprompt, _ = _model_prompt_grammar("qwen21" if kind == "qwen21" else "qwen-edit" if kind == "qwen" else kind,
                                               _with_triggers(words, etrig), None)
            wf = _paint_edit_workflow(kind, explicit, eprompt, images, mask_name, seed, crop.width, crop.height,
                                      eloras, lora21, 1.0 if strength is None else strength)
        else:
            wf = _paint_workflow(r, v, crop.width, crop.height, seed, loras, crop_name, mask_name,
                                 PAINT_STRENGTH.get(builder, 0.9) if strength is None else strength)
        png = asyncio.run(_comfy_run(wf, emit, cancel, previews=True))
    finally:
        for n in (crop_name, mask_name, whole_name):
            (folder / n).unlink(missing_ok=True)
    if cancel.is_set() or not png:
        return None
    patch = Image.open(io.BytesIO(png)).convert("RGB").resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
    out = photo.copy()
    out.paste(patch, box[:2], soft.crop(box))
    return out


WAN14_REPO = "Comfy-Org/Wan_2.2_ComfyUI_Repackaged"
WAN_TE_REPO = "Comfy-Org/Wan_2.1_ComfyUI_repackaged"
WAN14_FILES = {
    "high": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
    "low": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
    "lora_high": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    "lora_low": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
    "vae": "wan_2.1_vae.safetensors",
    "te": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
}
# Explicit-motion add-on (community "NSFW-22", one file per expert). Loaded only when the request uses explicit
# words (phone_config.json "explicit_pattern", editable without an app update), so ordinary clips are untouched.
WAN_EXPLICIT_REPO = "lopi999/Wan2.2-I2V_General-NSFW-LoRA"
WAN_EXPLICIT = ("NSFW-22-H-e8.safetensors", "NSFW-22-L-e8.safetensors", "nsfwsks")   # high, low, trigger word
_EXPLICIT_WORDS = (r"\b(nsfw|nude|nudes|nudity|naked|topless|explicit|porn\w*|sex|sexy|sexual\w*|erotic\w*|lewd|"
                   r"undress\w*)\b")
EXPLICIT_PATTERN_DEFAULT = brain_agent.owner_text("explicit_pattern", _EXPLICIT_WORDS)
try:
    re.compile(EXPLICIT_PATTERN_DEFAULT)
except re.error:                                         # a filter that can't be read must not let everything through
    brain_agent.WORDING_NOTES.append("explicit_pattern")
    EXPLICIT_PATTERN_DEFAULT = _EXPLICIT_WORDS


def _is_explicit(text: str) -> bool:
    """True when the words are explicit (phone_config "explicit_pattern", editable without an app update). Always
    False inside a job the phone sent with Explicit off (11-19), so nothing explicit is picked from the words."""
    if getattr(_TL, "safe", False):
        return False
    return _words_explicit(text)


def _words_explicit(text: str) -> bool:
    """The explicit-words check itself, with no regard to the job's safe flag (add-on names, 11-19)."""
    return bool(re.search(_explicit_rule()[0], text or "", re.IGNORECASE))


def _explicit_rule() -> tuple[str, bool]:
    """(the explicit-words pattern, whether it is the owner's own). One that can't be read counts as missing."""
    try:
        own = sec.load_settings(PHONE_CONFIG).get("explicit_pattern")
        if own:
            re.compile(own)
            return own, True
    except Exception:                                    # noqa: BLE001
        pass
    return EXPLICIT_PATTERN_DEFAULT, EXPLICIT_PATTERN_DEFAULT != _EXPLICIT_WORDS


def _name_is_explicit(text: str) -> bool:
    """For names nobody has marked: without the owner's own words no name is known to be fine, so it counts as 18+."""
    return _words_explicit(text) or not _explicit_rule()[1]


# The chat picks models by itself (11-17: the chat is only an alternative route; the Make tab is where the choosing happens). Editable
# in phone_config "auto_models"; a missing or not-installed choice falls back down each list.
AUTO_MODELS_DEFAULT = {                                # 12-19: the new models (Chroma and Juggernaut are gone)
    "picture_explicit": ["kromoss", "moss"],
    "picture": ["krea2", "kromoss", "moss"],            # the most photo-real first; Kromoss for explicit words
    "picture_safe": ["krea2", "kromoss", "qwen21"],     # 11-19: with 18+ off, only the everyday models
}

# 11-19: the 18+ picture models. Every other model is an everyday one: it never loads an explicit add-on or an 18+
# LoRA, whatever the switch says. phone_config "adult_models" may override the list.
ADULT_MODELS_DEFAULT: tuple = ()                      # 12-19: none left; the new models are listed in both modes


def _adult_models() -> set:
    try:
        cfg = sec.load_settings(PHONE_CONFIG).get("adult_models")
    except Exception:
        cfg = None
    return set(cfg) if isinstance(cfg, list) and cfg else set(ADULT_MODELS_DEFAULT)


def _auto_models() -> dict:
    try:
        cfg = sec.load_settings(PHONE_CONFIG).get("auto_models") or {}
    except Exception:
        cfg = {}
    # 12-19: a configured list that names no model this computer has (Chroma and Juggernaut were removed while the
    # PC's phone_config still listed only them: every chat picture failed) gives way to the built-in list.
    out = dict(AUTO_MODELS_DEFAULT)
    for k, v in cfg.items():
        if isinstance(v, list) and any(x in CREATE_RECIPES for x in v):
            out[k] = [x for x in v if x in CREATE_RECIPES]
    return out


def _first_ready(ids: list) -> dict | None:
    for rid in ids or []:
        r = CREATE_RECIPES.get(rid)
        if r and _recipe_ready(r):
            return r
    return None


def _picture_recipe(p: dict) -> dict | None:
    """The recipe for a chat picture: the phone's explicit choice (newer builds send "model_choice"), otherwise
    chosen from the brain's "explicit" flag (or, on old phones, the words): explicit -> the explicit model, anything
    else -> the default picture model. A saved choice that is gone (bigASP, FLUX klein) falls through to this."""
    choice = p.get("model_choice")
    a = _auto_models()
    if p.get("safe") is True:                          # 11-19: 18+ off -> an everyday model, never an 18+ one
        if choice and choice != "auto" and choice not in _adult_models():
            r = CREATE_RECIPES.get(choice)
            if r and _recipe_ready(r):
                return r
        return _first_ready([x for x in a.get("picture_safe") or [] if x not in _adult_models()])
    if choice and choice != "auto":
        r = CREATE_RECIPES.get(choice) or _chat_recipe(choice)
        if r and _recipe_ready(r):
            return r
    flag = p.get("explicit")                           # 11-17: the brain's own call (newer phones); old ones: the words
    # 12-23: its call stands both ways; the word list only when it didn't say
    explicit = flag if isinstance(flag, bool) else _is_explicit(p.get("prompt") or "")
    return _first_ready(a["picture_explicit"] if explicit else a["picture"])


def _explicit_video(prompt: str, mode: str | None = None) -> float:
    """Strength for the explicit add-on (0 = not loaded). The phone's "Explicit videos" switch decides: "on" every
    video, "off" never, "auto" (and builds without the switch) only when the request's words are explicit."""
    import re
    try:
        cfg = sec.load_settings(PHONE_CONFIG)
    except Exception:
        cfg = {}
    snap = _snapshot(WAN_EXPLICIT_REPO)
    if snap is None or not all((snap / f).is_file() for f in WAN_EXPLICIT[:2]):
        return 0.0
    mode = str(mode or "auto").lower()
    if mode == "off":
        return 0.0
    if mode != "on" and not _is_explicit(prompt):
        return 0.0
    return max(0.0, min(2.0, float(cfg.get("video_explicit_strength", 1.0))))


COMFY_VIDEO = os.environ.get("FIXER_COMFY_VIDEO", "1") != "0"         # 0 = back to the 5B diffusers video
WAN14_AREA = int(os.environ.get("FIXER_WAN_AREA", str(832 * 480)))   # pixels per frame; 1280*720 = HD, ~2.5x slower
WAN14_FPS = 16                                                         # trained rate: 81 frames = 5 s
WAN14_PART = 81                                                        # 11-18: frames per part of a longer clip (4k+1)


def _video_parts(seconds, max_seconds: float | None = None) -> tuple[int, list[int]]:
    """11-18: (frames in the whole clip, frames per part) for a clip of `seconds`. Wan 2.2 is trained on 81-frame
    (5 s) clips, so a longer clip is made as parts of at most 81 frames, each starting from the previous part's last
    frame; that shared frame is dropped when joining, so the clip has 1 + sum(part - 1) frames. Every part is 4k+1
    frames (the model's own rule), the parts are as even as possible (no tiny last part), and the length is clamped to
    1 s .. video_max_seconds (local.json knob, default 30)."""
    top = max(5.0, float(_tune("video_max_seconds", 30) if max_seconds is None else max_seconds))
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        s = 5.0
    s = max(1.0, min(top, s if s == s else 5.0))         # (s == s: not NaN)
    total = int(round(s * WAN14_FPS / 4)) * 4 + 1
    units = (total - 1) // 4                             # 4-frame steps after the first frame
    per = (WAN14_PART - 1) // 4
    n = max(1, -(-units // per))
    base, extra = divmod(units, n)
    return total, [(base + (1 if i < extra else 0)) * 4 + 1 for i in range(n)]


def _part_seed(seed: int, i: int) -> int:
    """11-18: part 1 keeps the job's seed (a 5 s clip is unchanged); later parts derive theirs from it, so a fixed
    seed still reproduces the whole clip."""
    return (int(seed) + i * 0x9E3779B1) % (2 ** 32)


def _wan14_ready() -> bool:
    w, te = _snapshot(WAN14_REPO), _snapshot(WAN_TE_REPO)
    if w is None or te is None:
        return False
    sf = w / "split_files"
    return all((sf / d / WAN14_FILES[k]).is_file() for k, d in
               (("high", "diffusion_models"), ("low", "diffusion_models"), ("lora_high", "loras"),
                ("lora_low", "loras"), ("vae", "vae"))) \
        and (te / "split_files" / "text_encoders" / WAN14_FILES["te"]).is_file()


def _wan14_workflow(prompt: str, image: str, w: int, h: int, length: int, seed: int, steps: int = 4,
                    split: int = 2, shift: float = 5.0, explicit: float = 0.0, loras: list | None = None) -> dict:
    """Wan 2.2 image-to-video A14B as ComfyUI's own template builds it: the high-noise expert draws the motion for the
    first half of the steps, the low-noise expert the detail for the rest, each with its lightx2v 4-step LoRA, cfg 1.
    `loras` are [(high, low, strength)] pairs, chained after the explicit add-on, high on the high expert, low on low."""
    f = WAN14_FILES
    if explicit > 0:
        prompt = f"{WAN_EXPLICIT[2]}, {prompt}"
    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": image}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": f["te"], "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": f["vae"]}},
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": f["high"], "weight_dtype": "default"}},
        "5": {"class_type": "UNETLoader", "inputs": {"unet_name": f["low"], "weight_dtype": "default"}},
        "6": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["4", 0], "lora_name": f["lora_high"],
                                                              "strength_model": 1.0}},
        "7": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["5", 0], "lora_name": f["lora_low"],
                                                              "strength_model": 1.0}},
        "8": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["6", 0], "shift": float(shift)}},
        "9": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["7", 0], "shift": float(shift)}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "11": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ""}},
        "12": {"class_type": "WanImageToVideo", "inputs": {"positive": ["10", 0], "negative": ["11", 0],
                                                           "vae": ["3", 0], "width": w, "height": h,
                                                           "length": length, "batch_size": 1,
                                                           "start_image": ["1", 0]}},
        "13": {"class_type": "KSamplerAdvanced", "inputs": {
            "model": ["8", 0], "add_noise": "enable", "noise_seed": seed, "steps": steps, "cfg": 1.0,
            "sampler_name": "euler", "scheduler": "simple", "positive": ["12", 0], "negative": ["12", 1],
            "latent_image": ["12", 2], "start_at_step": 0, "end_at_step": split,
            "return_with_leftover_noise": "enable"}},
        "14": {"class_type": "KSamplerAdvanced", "inputs": {
            "model": ["9", 0], "add_noise": "disable", "noise_seed": 0, "steps": steps, "cfg": 1.0,
            "sampler_name": "euler", "scheduler": "simple", "positive": ["12", 0], "negative": ["12", 1],
            "latent_image": ["13", 0], "start_at_step": split, "end_at_step": steps,
            "return_with_leftover_noise": "disable"}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["3", 0]}},
        "16": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["15", 0]}},
    }
    if explicit > 0:                                   # each expert gets its own half of the add-on, after lightx2v
        wf["60"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["6", 0], "lora_name": WAN_EXPLICIT[0],
                                                                    "strength_model": float(explicit)}}
        wf["70"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["7", 0], "lora_name": WAN_EXPLICIT[1],
                                                                    "strength_model": float(explicit)}}
        wf["8"]["inputs"]["model"] = ["60", 0]
        wf["9"]["inputs"]["model"] = ["70", 0]
    high_model, low_model = wf["8"]["inputs"]["model"], wf["9"]["inputs"]["model"]
    for i, (hi, lo, strength) in enumerate(loras or []):   # user LoRA pairs, after the explicit add-on
        if hi:
            wf[f"80{i}"] = {"class_type": "LoraLoaderModelOnly",
                            "inputs": {"model": high_model, "lora_name": hi, "strength_model": float(strength)}}
            high_model = [f"80{i}", 0]
        if lo:
            wf[f"90{i}"] = {"class_type": "LoraLoaderModelOnly",
                            "inputs": {"model": low_model, "lora_name": lo, "strength_model": float(strength)}}
            low_model = [f"90{i}", 0]
    wf["8"]["inputs"]["model"], wf["9"]["inputs"]["model"] = high_model, low_model
    return wf


def _wan14_size(w: int, h: int) -> tuple[int, int]:
    """The photo's shape at WAN14_AREA pixels, sides divisible by 16."""
    ar = h / max(1, w)
    return (max(256, int(round((WAN14_AREA / ar) ** 0.5)) // 16 * 16),
            max(256, int(round((WAN14_AREA * ar) ** 0.5)) // 16 * 16))


def _room_for_pictures() -> None:
    """11-17: the MoE brain keeps its card share (ComfyUI reserves it). Only the dense brain still takes turns."""
    if LLAMA.running() and LLAMA.on_gpu and not LLAMA.moe:
        LLAMA.stop()
    if _tune("picture_ram_gb", 0) > 0 and LLAMA.moe and _ram()[0] < _tune("picture_ram_gb", 0):
        COMFY.free()                        # drop cached picture models first; the brain only if still short
        if _ram()[0] < _tune("picture_ram_gb", 0):
            LLAMA.pause("picture", lambda s: None)


def _brain_ram_gb() -> float:
    """What the MoE brain takes from RAM when it starts: its weights file (the card share is small)."""
    return BASALT_RAM_GB if _basalt_files() else 0.0


def _room_for_video(status) -> None:
    """11-17: Wan 2.2 14B holds ~38 GB of RAM in ComfyUI; the MoE brain's experts ~17 GB; 64 GB can't always hold
    both plus Windows. Check what is free; first drop ComfyUI's cached picture models, then (only if still short)
    pause the brain for this video and say so. Dense brain: stops as before (it can't share the card with a video)."""
    if not _is_moe(LLAMA.repo or LAST_BRAIN):
        if LLAMA.running() and LLAMA.on_gpu:
            status("Freeing memory…")
            LLAMA.stop()
        return
    if LLAMA.paused_for:                 # the video before this one already made room; keep it that way
        return
    need = _tune("video_ram_gb", 42)
    brain_gb = 0.0 if LLAMA.running() else _brain_ram_gb()      # an idle brain would come back mid-video
    if _ram()[0] - brain_gb >= need:
        return
    held = getattr(COMFY, "ram_gb", 0)
    COMFY.free()
    end = time.monotonic() + (15 if held else 0)        # kept picture models leave RAM a moment after the answer
    while _ram()[0] - brain_gb < need and time.monotonic() < end:
        time.sleep(0.25)
    if _ram()[0] - brain_gb >= need:
        return
    LLAMA.pause("video", status)


def _part_frames(wf: dict, emit, cancel, label: str) -> list:
    """One part's frames in order: arrays from FRAMES_NODE, or PNGs (bytes) when that can't be had. If it fails after
    the drawing, the part is asked for again as PNG: ComfyUI still holds what it drew unless RAM ran short."""
    if COMFY.raw_frames():
        try:
            return asyncio.run(_comfy_run({**wf, "16": {**wf["16"], "class_type": FRAMES_NODE}}, emit, cancel,
                                          frames=True, label=label))
        except _NoRawFrames as e:
            COMFY.no_raw_frames(str(e))
            if cancel.is_set():
                return []
    return asyncio.run(_comfy_run(wf, emit, cancel, frames=True, label=label))


def job_comfy_video(p: dict, emit, cancel):
    VIDEO_BUSY.set()                                   # a chat meanwhile answers from RAM, not the full card
    try:
        _comfy_video(p, emit, cancel)
    finally:
        VIDEO_BUSY.clear()
        if LLAMA.running() and not LLAMA.on_gpu:
            LLAMA.stop()                               # next chat starts on the card again


def _comfy_video(p: dict, emit, cancel):
    """A clip of 1-30 s ("seconds", default 5) with Wan 2.2 A14B in ComfyUI. From a photo it animates that photo; from
    words alone it first draws the opening frame with a picture model, then animates it (the 14B model only works from
    a picture). 11-18: longer than 5 s = 5-second parts, each continuing from the previous part's last frame (see
    _video_parts); same words, add-ons, strength and size for every part, a seed per part derived from the job's.
    Frames are encoded part by part, so peak RAM is one part's frames (~100 MB) plus the MP4 so far (and,
    while the card encodes, every frame so far: see _Mp4Writer; ~0.6 GB at 30 s)."""
    import uuid
    import numpy as np
    from PIL import Image
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    prompt = p.get("prompt") or "natural motion, the camera holds steady"
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big")) % (2 ** 32)
    total, parts = _video_parts(p.get("seconds", 5))
    n = len(parts)
    _room_for_video(status)
    if _worker_alive():
        WORKER.stop()
    COMFY.ensure_current(status)
    name = f"vid_{uuid.uuid4().hex}.png"
    folder = COMFY_PRIVATE / "input"
    folder.mkdir(parents=True, exist_ok=True)
    names = [name]                                     # every start picture written for this job: all deleted below
    writer = _Mp4Writer(WAN14_FPS)
    mp4 = b""
    try:
        if p.get("image"):
            start = _image_in(p["image"])
            w, h = _wan14_size(*start.size)
            writer.open(w, h)                          # before the video model takes the card
        else:
            w, h = _wan14_size(16, 9) if p.get("aspect") != "portrait" else _wan14_size(9, 16)
            writer.open(w, h)                          # before any model takes the card
            a = _auto_models()
            if p.get("safe") is True:                   # 11-19: 18+ off -> the everyday model draws the first frame
                first = _first_ready([x for x in a.get("picture_safe") or [] if x not in _adult_models()])
            else:
                first = (_first_ready(a["picture_explicit"]) if _explicit_video(prompt, p.get("explicit")) > 0
                         else _first_ready(a["picture"]))
            if first is None:
                raise UserFacing("No picture model is on your computer to draw the first frame.")
            v = {**first["defaults"], "prompt": prompt, "detail": "Off"}
            fw, fh = (1344, 768) if p.get("aspect") != "portrait" else (768, 1344)   # ~1 MP in the clip's shape
            status("Drawing the first frame…")
            png = asyncio.run(_comfy_run(_recipe_workflow(first, v, fw, fh, seed), lambda o: None, cancel))
            if cancel.is_set() or not png:
                writer.discard()
                return
            start = Image.open(io.BytesIO(png)).convert("RGB")
        start.resize((w, h), Image.LANCZOS).save(folder / name, format="PNG")
        del start
        status("Loading the video model…")
        strength = _explicit_video(prompt, p.get("explicit"))
        vloras, vtrig = _job_loras(p.get("loras"), "wan22")
        words = _with_triggers(prompt, vtrig)
        # count = every frame of the clip: the timing averages are per frame, so a 30 s clip's estimate scales with it
        _timing(model="Wan 2.2 14B", explicit=strength > 0, mp=w * h / 1e6, steps=4, count=total)
        weights = [x / sum(parts) for x in parts]     # one bar over the whole job, each part by its share of frames
        shown = [0.0]

        def bar(v: float):
            v = round(min(0.98, v), 3)                 # 1.0 only once the clip is finished
            if v > shown[0]:
                shown[0] = v
                emit({"t": "progress", "v": v})

        cur = name
        for i, length in enumerate(parts):
            if cancel.is_set():
                writer.discard()
                return
            label = "Creating video…" if n == 1 else f"Creating video… part {i + 1} of {n}"
            if i:
                status(label)
            done_w = sum(weights[:i])

            def part(o, _done=done_w, _w=weights[i]):
                if o.get("t") != "progress":
                    emit(o)
                elif o.get("node") in ("13", "14"):    # the two experts: first and second half of this part's share
                    bar((_done + _w * ((0.0 if o["node"] == "13" else 0.5) + o["v"] * 0.5)) * 0.96)
            wf = _wan14_workflow(words, cur, w, h, length, _part_seed(seed, i), explicit=strength, loras=vloras)
            frames = _part_frames(wf, part, cancel, label)
            (folder / cur).unlink(missing_ok=True)     # this part's start picture is not needed any more
            if cancel.is_set() or not frames:
                writer.discard()
                return
            if i + 1 < n:                              # the next part starts from this part's last frame
                nxt = f"vid_{uuid.uuid4().hex}.png"
                names.append(nxt)
                last = (Image.open(io.BytesIO(frames[-1])).convert("RGB") if isinstance(frames[-1], bytes)
                        else Image.fromarray(frames[-1]))
                (last if last.size == (w, h) else last.resize((w, h), Image.LANCZOS)).save(folder / nxt, format="PNG")
                del last
                cur = nxt
            for b in frames[1 if i else 0:]:           # a later part's first frame repeats the previous last one
                if isinstance(b, bytes):
                    writer.add(np.asarray(Image.open(io.BytesIO(b)).convert("RGB")), png=b)
                else:
                    writer.add(b)
            del frames
            bar((done_w + weights[i]) * 0.96)
        if cancel.is_set():
            writer.discard()
            return
        status("Finishing video…")
        made = writer.n
        mp4 = writer.finish()
    except BaseException:
        writer.discard()
        raise
    finally:
        for x in names:
            (folder / x).unlink(missing_ok=True)
    if cancel.is_set() or not mp4:
        return
    emit({"t": "progress", "v": 1.0})
    emit({"t": "video", "v": base64.b64encode(mp4).decode(), "seconds": round((made - 1) / WAN14_FPS, 2),
          "width": w, "height": h, "seed": seed})


# ---- Songs (11-20: a music maker inside Make that develops a song from prompts). ACE-Step 1.5
# turbo in ComfyUI (its own all-in-one file: the song model, its two text readers and its audio decoder). The chat
# model first turns the idea into style tags and lyrics (the prompt writer's slot, never the chat's), then ACE-Step
# sings it. 8 steps; about a minute of card for a 2-minute song.
SONG_REPO = "Comfy-Org/ACE-Step-1.5"
SONG_FILE = "checkpoints/ace_step_1.5_turbo_aio.safetensors"
SONG_CKPT = "ace_step_1.5_turbo_aio.safetensors"
SONG_SECONDS = (15, 360)
SONG_AUTO_DEFAULT = 150                                # Auto length when the writer gives none and there are no lyrics
SONG_KEYS = [f"{root} {q}" for q in ("major", "minor")
             for root in ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B")]
# The singing languages the phone offers (ACE-Step 1.5 knows more; these are the ones it sings well).
SONG_LANGS = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
              "nl": "Dutch", "sv": "Swedish", "pl": "Polish", "ru": "Russian", "uk": "Ukrainian", "tr": "Turkish",
              "ar": "Arabic", "hi": "Hindi", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "yue": "Cantonese",
              "vi": "Vietnamese", "th": "Thai", "id": "Indonesian", "tl": "Tagalog"}
ALBUM_TRACKS = (2, 12)


def _song_ready() -> bool:
    snap = _snapshot(SONG_REPO)
    return snap is not None and (snap / SONG_FILE).is_file()


def _song_workflow(tags: str, lyrics: str, seconds: float, seed: int, bpm: int, key: str,
                   language: str = "en", reference: str | None = None, keep: float = 0.45,
                   match: str = "start", revoice: float = 0.6) -> dict:
    """The ComfyUI template's graph (audio_ace_step_1_5_checkpoint), saved as MP3 and read back by _comfy_run.
    11-20 `reference` (a file in ComfyUI's private input folder): the recording is the starting point. The song is
    still planned from these tags and lyrics (the model's audio codes), then drawn starting from the recording with
    `keep` of it left (denoise 1 - keep): more keep stays closer to the recording's melody, groove and sound.
    (The first version used ACE-Step's reference input; in ComfyUI that switches off the audio codes, so the
    owner's lyrics, picks and artists were all ignored as soon as a link was added.)"""
    wf = _song_graph(tags, lyrics, seconds, seed, bpm, key, language)
    if reference:
        wf["9"] = {"class_type": "LoadAudio", "inputs": {"audio": reference}}
        wf["10"] = {"class_type": "TrimAudioDuration", "inputs": {"audio": ["9", 0], "start_index": 0.0,
                                                                   "duration": float(seconds)}}
        wf["11"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["10", 0], "vae": ["1", 2]}}
        if match in ("start", "both"):                 # the recording is where the song starts
            wf["6"]["inputs"]["latent_image"] = ["11", 0]
            wf["6"]["inputs"]["denoise"] = round(1.0 - max(0.1, min(0.8, keep)), 2)
        if match in ("voice", "both"):                 # ACE-Step's own voice-and-sound reference
            wf["3"]["inputs"]["generate_audio_codes"] = False   # ComfyUI drops the codes with a reference anyway
            wf["12"] = {"class_type": "ReferenceTimbreAudio", "inputs": {"conditioning": ["3", 0], "latent": ["11", 0]}}
            wf["6"]["inputs"]["positive"] = ["12", 0]
        if match == "revoice":
            # 11-20: two passes. The first sings the lyrics as planned (the audio codes on); the second redraws that
            # song from part way with the recording's voice and sound (ACE-Step's reference), so the words stay.
            wf["12"] = {"class_type": "ReferenceTimbreAudio", "inputs": {"conditioning": ["3", 0], "latent": ["11", 0]}}
            wf["13"] = {"class_type": "KSampler",
                        "inputs": {"model": ["2", 0], "positive": ["12", 0], "negative": ["4", 0],
                                   "latent_image": ["6", 0], "seed": seed + 1, "steps": 8, "cfg": 1.0,
                                   "sampler_name": "euler", "scheduler": "simple",
                                   "denoise": round(max(0.2, min(0.9, revoice)), 2)}}
            wf["7"]["inputs"]["samples"] = ["13", 0]
    return wf


# How much of a recording a song keeps. 11-20, tuned by ear with the owner: from 0.5 up the original singer's voice
# survives (0.45 sounded like a different singer); 0.55 kept her voice with 73% of the new words clear, 0.6 only 46%.
SONG_KEEP = {"loose": 0.3, "balanced": 0.45, "close": 0.55}


def _keep_of(p: dict) -> float:
    """The named strength, or an exact one (0.1-0.8) for tuning from this PC."""
    try:
        if p.get("reference_keep_value") is not None:
            return max(0.1, min(0.8, float(p["reference_keep_value"])))
    except (TypeError, ValueError):
        pass
    return SONG_KEEP.get(str(p.get("reference_keep") or "balanced"), SONG_KEEP["balanced"])


def _song_graph(tags: str, lyrics: str, seconds: float, seed: int, bpm: int, key: str, language: str) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SONG_CKPT}},
        "2": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
        "3": {"class_type": "TextEncodeAceStepAudio1.5",
              "inputs": {"clip": ["1", 1], "tags": tags, "lyrics": lyrics, "seed": seed, "bpm": bpm,
                         "duration": float(seconds), "timesignature": "4",
                         "language": language if language in SONG_LANGS else "en", "keyscale": key,
                         "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9,
                         "top_k": 0, "min_p": 0.0}},
        "4": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["3", 0]}},
        "5": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}},
        "6": {"class_type": "KSampler",
              "inputs": {"model": ["2", 0], "positive": ["3", 0], "negative": ["4", 0], "latent_image": ["5", 0],
                         "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                         "denoise": 1.0}},
        "7": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveAudioMP3",
              "inputs": {"audio": ["7", 0], "filename_prefix": "fixer-song/song", "quality": "V0"}},
    }


def _song_seconds(v) -> int | None:
    """The asked length in seconds, or None for Auto (0, "auto", missing)."""
    if v in (None, "", 0, "auto"):
        return None
    try:
        return max(SONG_SECONDS[0], min(SONG_SECONDS[1], int(v)))
    except (TypeError, ValueError):
        return None


def _lyrics_seconds(lyrics: str) -> int:
    """Auto length from the lyrics: about 4 s a sung line, plus room for an intro, breaks and an outro."""
    lines = [x for x in lyrics.splitlines() if x.strip() and not x.strip().startswith("[")]
    return max(60, min(300, 25 + 4 * len(lines)))


def _artists_text(artists) -> str:
    """11-20 (artists guide the inspiration, the sound and the voice): the phone's picks, found on MusicBrainz, as
    "Name (genre, genre); ..." for the writer. At most 5, plain text only."""
    out = []
    for a in (artists if isinstance(artists, list) else [])[:5]:
        if isinstance(a, str):
            a = {"name": a}
        if not isinstance(a, dict):
            continue
        name = " ".join(str(a.get("name") or "").split())[:80]
        if not name:
            continue
        g = [" ".join(str(x).split())[:40] for x in (a.get("genres") or [])[:6] if str(x).strip()]
        out.append(name + (f" ({', '.join(g)})" if g else ""))
    return "; ".join(out)


def _inspired(artists: str) -> str:
    return (f" Inspired by: {artists}. Capture their sound in the tags in plain musical words: genre and era, "
            "signature instruments, production and rhythm. Describe their lead singer's voice in \"voice\" as exactly "
            "as you can: the range, the timbre, the texture, the way they deliver a line, their accent (e.g. for a "
            'deep country storyteller: "male, deep bass-baritone, resonant, gravelly, steady talk-sung delivery, '
            'little vibrato, Southern drawl"). Never put an artist\'s name in the tags, voice, title or lyrics, and '
            "never copy their lyrics.") if artists else ""


def _song_system(seconds: int | None, instrumental: bool, has_lyrics: bool, safe: bool | str, style: str = "",
                 language: str = "en", album: str = "", artists: str = "") -> str:
    lines = max(8, min(60, (seconds or 180) // 4))
    lyr = ('"[Instrumental]"' if instrumental else
           "the owner's lyrics exactly as given (only add section labels if they have none)" if has_lyrics else
           (f"new lyrics, about {lines} short singable lines in all" if seconds else
            "new lyrics for a full song (two or three verses, a chorus that comes back, a bridge, an outro)") +
           ", with section labels on their own lines ([Intro], [Verse 1], [Chorus], [Verse 2], [Bridge], [Outro])")
    lang = SONG_LANGS.get(language, "English")
    parts = ["You write songs for a music model. From the owner's idea, answer with one JSON object and nothing else: "
             '{"title": a short song title, '
             '"tags": 8-20 comma-separated style tags: genre, era, mood, lead instruments, rhythm feel, vocal type '
             '(e.g. "female vocal", "male vocal", "duet", "choir") and production, '
             + ('' if instrumental else
                '"voice": the lead voice in 6-12 comma-separated musical words: gender, range (e.g. bass-baritone, '
                'tenor, alto, soprano), timbre and texture (e.g. deep, resonant, gravelly, breathy, nasal, warm), '
                'delivery (e.g. talk-sung, belted, crooned, laid-back, staccato), vibrato and accent, ')
             + f'"lyrics": {lyr}, '
             '"bpm": a whole number 60-180 that suits the style, '
             '"key": a key like "A minor" or "Eb major"'
             + (', "seconds": the song\'s length in seconds (60-300) that suits its structure' if not seconds else "")
             + "}. Keep any names, places, phrases and lines the owner gave."]
    if style:
        parts.append(f" The owner chose this sound; start the tags from it and keep all of it: {style[:600]}.")
    if album:
        parts.append(f" This song is one track of an album; it shares the album's sound: {album[:600]}.")
    parts.append(_inspired(artists))
    if not instrumental and not has_lyrics and lang != "English":
        parts.append(f" Write the lyrics in {lang} (the title too); the tags stay in English.")
    parts.append(LYRIC_RULES.get(safe if isinstance(safe, str) else ("clean" if safe else "strong"), ""))
    return "".join(parts)


# 11-20: the song form's Explicit lyrics switch, with the
# session's 18+ switch: off = clean; on with 18+ off = strong language but nothing sexual; on with 18+ on = explicit.
LYRIC_RULES = {
    "clean": " Keep the lyrics clean: no swearing, nothing sexual or explicit.",
    "strong": " Strong language and mature themes are fine where they suit the song; nothing sexual.",
    "explicit": brain_agent.owner_text("lyrics_rule", " Explicit lyrics are fine: strong language and mature themes where they "
                                       "suit the song."),
}


def _lyric_rating(p: dict) -> str:
    if p.get("explicit_lyrics") is not True:
        return "clean"
    return "strong" if p.get("safe") is True else "explicit"


def _llm_json(system: str, text: str, cancel, max_tokens: int = 1800, temperature: float = 0.8) -> dict | None:
    """One JSON object from the chat model in the prompt writer's slot (never the chat's); None when it can't."""
    try:
        port = _enhance_port()
    except Exception:                                    # noqa: BLE001
        port = None
    if port is None:
        return None
    p = {"instructions": system, "messages": [{"role": "user", "text": text}], "think": False,
         "temperature": temperature, "presence_penalty": 0.0, "max_tokens": max_tokens, "_slot": PROMPT_SLOT}
    # 11-20: right after a start the brain answers "loading" for up to a minute; wait for it rather than give up
    # (that made a song instrumental).
    until = time.monotonic() + 90
    while True:
        out: list[str] = []
        try:
            _chat_llama(p, lambda o: out.append(o.get("v", "")) if o.get("t") == "text" else None, cancel, port)
            break
        except Exception:                                # noqa: BLE001
            if cancel.is_set() or time.monotonic() > until:
                return None
            time.sleep(3)
    raw = "".join(out).strip()
    a, b = raw.find("{"), raw.rfind("}")
    try:
        # strict=False: the model writes real line breaks inside the lyrics string. Strict parsing refused those and
        # every refused answer became an instrumental (11-20: many songs came out without lyrics).
        d = json.loads(raw[a:b + 1], strict=False) if a >= 0 and b > a else None
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _write_song(idea: str, lyrics: str, instrumental: bool, seconds: int | None, safe: bool | str, cancel,
                style: str = "", language: str = "en", album: str = "", artists: str = "") -> dict | None:
    """The chat model's take on the idea as {title, tags, lyrics, bpm, key, seconds}; None when it can't."""
    text = idea[:4000] + (("\n\nMy lyrics:\n" + lyrics[:6000]) if lyrics and not instrumental else "")
    system = _song_system(seconds, instrumental, bool(lyrics), safe, style, language, album, artists)
    d = None
    for _ in range(2):                                 # once more when the answer is unusable or has no lyrics
        d = _llm_json(system, text, cancel)
        if cancel.is_set():
            return None
        if (d is not None and str(d.get("tags") or "").strip()
                and (instrumental or lyrics or len(str(d.get("lyrics") or "").strip()) > 20)):
            break
        d = None
    if d is None:
        return None
    try:
        bpm = max(60, min(180, int(d.get("bpm"))))
    except (TypeError, ValueError):
        bpm = None
    key = str(d.get("key") or "").strip()
    tags = str(d["tags"]).strip()[:600]
    voice = " ".join(str(d.get("voice") or "").split())[:240] if not instrumental else ""
    if voice:
        # 11-20 (the style matched but the voice did not): the voice goes first, where the model weighs it most
        tags = f"{voice}, {tags}"
    if not instrumental and not any(w in tags.lower() for w in ("vocal", "voice", "choir", "singer", "rap")):
        tags += ", vocals"                             # ACE-Step leaves the singing out when no voice is named
    return {"title": str(d.get("title") or "").strip()[:80], "tags": tags,
            "lyrics": str(d.get("lyrics") or "").strip()[:8000], "bpm": bpm,
            "key": key if key in SONG_KEYS else None, "seconds": _song_seconds(d.get("seconds"))}


def _song_inputs(p: dict) -> dict:
    idea = str(p.get("prompt") or "").strip()
    lyrics = str(p.get("lyrics") or "").strip()
    instrumental = p.get("instrumental") is True or lyrics == "[Instrumental]"
    lang = p.get("language") if p.get("language") in SONG_LANGS else "en"
    return {"idea": idea, "lyrics": "" if instrumental else lyrics, "instrumental": instrumental,
            "style": str(p.get("tags") or "").strip()[:600], "language": lang,
            "seconds": _song_seconds(p.get("seconds")), "safe": p.get("safe") is True,
            "artists": _artists_text(p.get("artists")), "rating": _lyric_rating(p)}


def job_song_write(p: dict, emit, cancel):
    """11-20: "write the lyrics first": the writer's plan only (title, style, lyrics, length), for the owner to read
    and change before anything is sung. Uses no graphics card."""
    s = _song_inputs(p)
    if not s["idea"] and not s["lyrics"]:
        raise UserFacing("Say what the song should be.")
    emit({"t": "status", "v": "Writing the song…"})
    w = _write_song(s["idea"] or "a song with these lyrics", s["lyrics"], s["instrumental"], s["seconds"], s["rating"],
                    cancel, s["style"], s["language"], artists=s["artists"])
    if cancel.is_set():
        return
    if w is None:
        raise UserFacing("The chat model couldn't write it just now. Try again in a moment.")
    if s["lyrics"]:
        w["lyrics"] = s["lyrics"]
    if s["instrumental"]:
        w["lyrics"] = "[Instrumental]"
    emit({"t": "song_plan", **w})


def _sing(tags: str, lyrics: str, seconds: int, seed: int, bpm: int, key: str, language: str, emit, cancel,
          label: str = "Making the song…", reference: str | None = None, keep: float = 0.45,
          match: str = "start", revoice: float = 0.6) -> bytes:
    return asyncio.run(_comfy_run(_song_workflow(tags, lyrics, seconds, seed, bpm, key, language, reference, keep,
                                                 match, revoice),
                                  emit, cancel, audio=True, label=label))


SONG_REF_MAX = 30 * 1024 * 1024                         # a reference recording: 30 MB at most
SONG_REF_EXT = {"mp3", "m4a", "wav", "aac", "flac", "ogg", "caf", "aiff", "aif", "mp4"}


_KEY_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]   # Krumhansl-Kessler profiles
_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def _analyse_audio(path: Path, seconds: float = 90.0) -> tuple[int | None, str | None]:
    """11-20: a recording's tempo (BPM) and key ("A minor"), so a song made from it keeps them. Plain numpy on the
    first 90 s: tempo from the autocorrelation of the onset strength, key from a chroma profile matched against
    the major and minor key profiles. (None, None) when it can't be read."""
    try:
        import av
        import numpy as np
    except ImportError:
        return None, None
    sr = 22050
    try:
        with av.open(str(path)) as c:
            rs = av.AudioResampler(format="s16", layout="mono", rate=sr)
            chunks, total = [], 0
            for frame in c.decode(audio=0):
                for f in rs.resample(frame):
                    a = f.to_ndarray().reshape(-1)
                    chunks.append(a)
                    total += a.size
                if total >= sr * seconds:
                    break
        y = np.concatenate(chunks).astype(np.float32) / 32768.0 if chunks else None
    except Exception as e:                             # noqa: BLE001
        log.info("audio analysis skipped: %s", e.__class__.__name__)
        return None, None
    if y is None or y.size < sr * 8:
        return None, None
    n, hop = 2048, 512
    frames = 1 + (y.size - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    spec = np.abs(np.fft.rfft(y[idx] * np.hanning(n), axis=1))
    # tempo: onset strength (positive spectral flux), its autocorrelation, the strongest lag in 60-180 BPM
    flux = np.maximum(0.0, np.diff(np.log1p(spec), axis=0)).sum(axis=1)
    flux -= flux.mean()
    ac = np.correlate(flux, flux, mode="full")[flux.size - 1:]
    fps = sr / hop
    lags = np.arange(ac.size)
    ok = (lags >= fps * 60 / 180) & (lags <= fps * 60 / 60)
    bpm = None
    if ok.any():
        best = lags[ok][np.argmax(ac[ok])]
        bpm = int(round(60 * fps / best))
    # key: energy per pitch class from 55 Hz to 2 kHz, matched against every major and minor key
    freqs = np.fft.rfftfreq(n, 1 / sr)
    band = (freqs >= 55) & (freqs <= 2000)
    pcs = (np.round(12 * np.log2(freqs[band] / 440.0)) + 9).astype(int) % 12
    energy = spec[:, band].sum(axis=0)
    chroma = np.bincount(pcs, weights=energy, minlength=12)
    if chroma.sum() <= 0:
        return bpm, None
    best_key, best_r = None, -2.0
    for mode, prof in (("major", _MAJOR), ("minor", _MINOR)):
        for k in range(12):
            r = np.corrcoef(chroma, np.roll(prof, k))[0, 1]
            if r > best_r:
                best_key, best_r = f"{_KEY_NAMES[k]} {mode}", r
    return bpm, best_key if best_key in SONG_KEYS else None


def _song_reference(p: dict, followed: str | None = None) -> tuple[str, Path] | None:
    """11-20: the owner's own recording or one of their songs ("reference", base64), written to ComfyUI's private
    input folder for this one job (job_song deletes it). None when there is none. `followed`: see _song_reference_url."""
    url = str(p.get("reference_url") or "").strip()
    if url:
        return _song_reference_url(url, p, followed)
    b64 = p.get("reference")
    if not isinstance(b64, str) or not b64:
        return None
    try:
        data = base64.b64decode(b64, validate=False)
    except (ValueError, TypeError):
        raise UserFacing("That recording couldn't be read.")
    if not data or len(data) > SONG_REF_MAX:
        raise UserFacing("That recording is too large (30 MB at most).")
    ext = str(p.get("reference_ext") or "m4a").lower().strip(".")
    ext = ext if ext in SONG_REF_EXT else "m4a"
    import uuid
    folder = COMFY_PRIVATE / "input"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"songref_{uuid.uuid4().hex}.{ext}"
    (folder / name).write_bytes(data)
    return name, folder / name


SONG_URL_MAX_S = 15 * 60                                # a linked recording: 15 minutes at most


def _song_check_url(url: str) -> str:
    """11-22: the cheap part of a link, no download: its scheme, then every redirect hop and what it resolves to must
    be public. Returns the URL after its redirects. job_song runs it BEFORE the (slow) picture-engine start."""
    import urllib.parse
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise UserFacing("That link isn't a web address.")
    return _song_follow(url)


def _checked_ydl_cls():
    """12-20: yt-dlp with every request's host (and the end of any redirect it follows itself) checked public; the
    friendly first line in front of _SongNetGuard. Shared by song links and video scans."""
    import urllib.parse
    import yt_dlp

    class _Silent:                                     # 12-24: "quiet" still prints errors, with the video's address and id,
        def debug(self, msg):                          # to stderr, which is server.log. A failure is raised all the same.
            pass
        info = warning = error = debug

    class _CheckedDL(yt_dlp.YoutubeDL):
        def __init__(self, params=None, *a, **kw):
            super().__init__({"logger": _Silent(), **(params or {})}, *a, **kw)

        def urlopen(self, req):                        # every request yt-dlp itself makes: its host must be public
            _song_host_public(urllib.parse.urlsplit(getattr(req, "url", None) or str(req)).hostname)
            res = super().urlopen(req)
            final = getattr(res, "url", None)          # a redirect yt-dlp followed itself: refuse to read from a private end
            try:
                if final:
                    _song_host_public(urllib.parse.urlsplit(final).hostname)
            except UserFacing:
                try:
                    res.close()
                except Exception:                      # noqa: BLE001
                    pass
                raise
            return res
    return _CheckedDL


def _song_reference_url(url: str, p: dict, followed: str | None = None) -> tuple[str, Path]:
    """11-20 (old recordings already online are used from their link, with no manual download): the
    audio of a web link (YouTube and the other sites yt-dlp knows), fetched for this one job into ComfyUI's private
    input folder and deleted after it, like a sent recording. Its length is put in p["reference_seconds"].
    `followed`: the URL job_song already checked with _song_check_url (a value from this process, never from the phone);
    without it the link is checked here."""
    import urllib.parse
    import uuid
    url = followed or _song_check_url(url)             # 11-22: every hop (and what it resolves to) must be public
    try:
        import yt_dlp
    except ImportError:
        raise UserFacing("Your computer needs yt-dlp for links (it's in requirements.txt).")
    folder = COMFY_PRIVATE / "input"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"songref_{uuid.uuid4().hex}"

    def short(info, *, incomplete):
        d = info.get("duration")
        return "too long" if d and d > SONG_URL_MAX_S else None
    opts = {"format": "bestaudio[ext=m4a]/bestaudio/best", "outtmpl": str(folder / (stem + ".%(ext)s")),
            "quiet": True, "no_warnings": True, "noplaylist": True, "max_filesize": SONG_REF_MAX,
            "hls_prefer_native": True,                  # 12-24: never ffmpeg with the address on its command line
            "match_filter": short, "noprogress": True, "cachedir": False, "socket_timeout": 20, "retries": 2,
            "proxy": ""}                               # "" = direct (yt-dlp's no-proxy setting; not tried here)
    # 11-22: no external downloader is asked for here. The real check is _SongNetGuard below (connect level, see
    # _song_follow for what it does not cover); _CheckedDL is the friendly first line.
    _CheckedDL = _checked_ydl_cls()
    try:
        with _SongNetGuard():                          # extract AND download: no connection to a private address
            with _CheckedDL(opts) as y:
                info = y.extract_info(url, download=True)
    except Exception as e:                             # noqa: BLE001
        for f in folder.glob(stem + ".*"):
            f.unlink(missing_ok=True)
        log.info("song link failed: %s", e.__class__.__name__)
        raise UserFacing("Couldn't get the audio from that link. Check it opens, is public or unlisted, and is "
                         "under 15 minutes.")
    files = sorted(folder.glob(stem + ".*"))
    if not files:
        raise UserFacing("That link has no audio Fixer can use (or it's over 15 minutes).")
    for extra in files[1:]:
        extra.unlink(missing_ok=True)
    if isinstance(info, dict) and info.get("duration"):
        p["reference_seconds"] = int(info["duration"])
    return files[0].name, files[0]


def _is_private_host(host: str) -> bool:
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved


def _ip_not_public(ip) -> bool:
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped                            # ::ffff:127.0.0.1 is 127.0.0.1
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified or not ip.is_global)  # not is_global also covers 100.64.0.0/10 (Tailscale, CGNAT)


def _song_host_public(host: str | None) -> None:
    """11-22: refuse a link host that is, or RESOLVES to, a private / loopback / link-local / reserved address. Numeric
    forms (2130706433, 127.1, 0x7f000001) are read the way the network stack reads them, and a name is resolved, so
    127.0.0.1.nip.io or a LAN hostname is caught too. A name that does not resolve at all is let through: yt-dlp then
    fails on its own with the plain 'couldn't get the audio' message."""
    import ipaddress
    import socket
    h = (host or "").strip().strip("[]").rstrip(".").lower()
    if not h:
        raise UserFacing("That link isn't a web address.")
    inside = UserFacing("That link points inside your own network.")
    if h == "localhost" or h.endswith((".localhost", ".local", ".lan", ".internal")):
        raise inside
    try:
        if _ip_not_public(ipaddress.ip_address(socket.inet_aton(h))):
            raise inside
    except (OSError, ValueError):
        pass                                           # not a numeric IPv4 form
    try:
        infos = socket.getaddrinfo(h, None)
    except (OSError, ValueError):                      # ValueError: a malformed name (empty or over-long label)
        return
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        except ValueError:
            continue
        if _ip_not_public(ip):
            raise inside


import socket as _socket_for_guard
# 11-22: .depth > 0 in a thread = a song-link fetch is running there. Kept on the socket module, beside the wrappers
# that read it, so a second copy of this module (run as __main__ and imported) shares the one the wrappers use.
_SONG_NET = getattr(_socket_for_guard, "_fixer_song_net", None) or threading.local()
_socket_for_guard._fixer_song_net = _SONG_NET


class _SongNetGuard:
    """Context manager: while it is open, THIS thread may not connect a socket to a private, loopback, link-local,
    reserved, multicast or unspecified address (see _install_song_net_guard). Nests; cleared on the way out."""

    def __enter__(self):
        _SONG_NET.depth = getattr(_SONG_NET, "depth", 0) + 1
        return self

    def __exit__(self, *exc):
        _SONG_NET.depth = max(0, getattr(_SONG_NET, "depth", 1) - 1)
        return False


class _PrivatePeer(OSError):
    """The guard's refusal (an OSError, so every caller's own error handling already copes with it)."""


def _checked_peer(family: int, address):
    """The address to connect to, or OSError when it is not a public one. A literal is checked as it stands (IPv6
    scope ids cut off, IPv4-mapped IPv6 read as the IPv4 inside). A NAME (connect accepts them) is resolved here, once,
    and the checked answer is what gets connected to, so DNS cannot change between the check and the connect."""
    import errno
    import ipaddress
    import socket
    if family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple) or len(address) < 2:
        return address                                 # AF_UNIX and the like: not a link's business
    host = address[0]
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("latin-1")
    host = str(host)
    refused = _PrivatePeer(errno.EACCES, "A song link may not connect to an address inside your own network.")
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        if host in ("", "<broadcast>"):                # INADDR_ANY / broadcast
            raise refused
        infos = [i for i in socket.getaddrinfo(host, address[1], family, socket.SOCK_STREAM) if i[0] == family]
        if not infos:
            raise OSError(errno.EADDRNOTAVAIL, "That link's host has no usable address.")
        address = infos[0][4]
        ip = ipaddress.ip_address(str(address[0]).split("%")[0])
    if _ip_not_public(ip):
        raise refused
    return address


def _install_song_net_guard() -> None:
    """11-22 (finding 25/79): thin wrappers around socket.socket.connect and connect_ex, installed once at import.
    ONLY in a thread with a _SongNetGuard open do they refuse a private peer address (raise OSError); in every other
    thread (the asyncio loop, ComfyUI and llama traffic, localhost) they pass straight through. This is the real
    check: it sees the address actually connected to, after DNS and after any redirect, whoever follows it. ssl's
    SSLSocket.connect / connect_ex reach socket.socket.connect through super() (Lib/ssl.py, _real_connect), so https
    is covered too."""
    import socket
    if getattr(socket.socket.connect, "_fixer_song_guard", False):
        return
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self, address):
        if getattr(_SONG_NET, "depth", 0):
            address = _checked_peer(self.family, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        if getattr(_SONG_NET, "depth", 0):
            try:
                address = _checked_peer(self.family, address)
            except _PrivatePeer as e:
                return e.errno                         # connect_ex reports a refusal as an error number, never raises it
        return real_connect_ex(self, address)
    connect._fixer_song_guard = connect_ex._fixer_song_guard = True
    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex


_install_song_net_guard()


def _song_follow(url: str, max_redirects: int = 5) -> str:
    """11-22: the URL after its redirects, followed by hand so each hop is checked (scheme, then host via
    _song_host_public) BEFORE anything is fetched from it. yt-dlp is then given the last hop. The walk uses a GET (its
    body is never read), since a server can answer HEAD and GET differently. A server that errors just ends the walk:
    that URL goes to yt-dlp as it is. No proxy from the environment is used (it would hide the real peer).
    The host checks are the friendly first line (they say why). The strict line is _SongNetGuard, held here and around
    the whole yt-dlp run: a connection to a private address is refused at connect time, so a redirect yt-dlp follows
    itself is never sent and DNS that changes between the check and the connect cannot get through.
    NOT covered: an external downloader subprocess (ffmpeg, which yt-dlp can pick by itself for some HLS streams;
    this code passes no external-downloader option, so it never asks for one), a request handler that does not use
    Python sockets (curl_cffi), and a thread yt-dlp starts itself (the guard is per thread; these options start none)."""
    import urllib.error
    import urllib.parse
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):            # a 3xx surfaces as HTTPError below instead of being followed
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    for _ in range(max_redirects + 1):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.netloc:
            raise UserFacing("That link isn't a web address.")
        _song_host_public(u.hostname)
        try:
            with _SongNetGuard():
                opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Range": "bytes=0-0"}),
                            timeout=8).close()
            return url
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            code = e.code
            e.close()
            if code in (301, 302, 303, 307, 308) and loc:
                url = urllib.parse.urljoin(url, loc)
                continue
            return url
        except Exception as e:                         # noqa: BLE001
            if isinstance(e, _PrivatePeer) or isinstance(getattr(e, "reason", None), _PrivatePeer):
                raise UserFacing("That link points inside your own network.")   # it resolved inward after the check
            return url
    raise UserFacing("That link redirected too many times.")


def _song_card(status) -> None:
    if _worker_alive():
        WORKER.stop()                                  # the diffusers helper holds graphics memory too
    COMFY.ensure_current(status)
    _room_for_pictures()


def job_song(p: dict, emit, cancel):
    """A song from an idea ("prompt") and the owner's chosen sound ("tags"), with their lyrics, written ones or none
    ("instrumental"); 15-360 s or Auto. "write": false (Another take) sings the given tags and lyrics as they are."""
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    if not _song_ready():
        raise UserFacing("The song model isn't on your computer yet.")
    s = _song_inputs(p)
    if not s["idea"] and not s["lyrics"] and not s["style"]:
        raise UserFacing("Say what the song should be.")
    lyrics, seconds = s["lyrics"], s["seconds"]
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big")) % (2 ** 32)
    title = str(p.get("title") or "").strip()[:80]
    tags = s["style"] or s["idea"] or "pop song"
    try:
        bpm = max(60, min(180, int(p.get("bpm") or 0))) if p.get("bpm") else 120
    except (TypeError, ValueError):
        bpm = 120
    key = p.get("key") if p.get("key") in SONG_KEYS else "C major"
    as_is = p.get("write") is False and bool(s["style"]) and (bool(lyrics) or s["instrumental"])
    if not as_is:
        status("Writing the song…")
        w = _write_song(s["idea"] or "a song with these lyrics", lyrics, s["instrumental"], seconds, s["rating"],
                        cancel, s["style"], s["language"], artists=s["artists"])
        if cancel.is_set():
            return
        if w:
            title, tags = title or w["title"], w["tags"]
            bpm, key = w["bpm"] or bpm, w["key"] or key
            if not lyrics and not s["instrumental"]:
                lyrics = w["lyrics"]
            seconds = seconds or w["seconds"]
        elif not lyrics and not s["instrumental"]:
            emit({"t": "note", "v": "The chat model couldn't write lyrics just now, so this one is instrumental."})
    if s["instrumental"] or not lyrics:
        lyrics = "[Instrumental]"
    carded = False
    link = str(p.get("reference_url") or "").strip()
    followed = None
    if link:
        # 11-22: the cheap link check (scheme, redirects, where it resolves; nothing is downloaded) comes BEFORE the
        # engine start, which can take minutes: a bad link is refused at once
        status("Checking the link…")
        followed = _song_check_url(link)
        if cancel.is_set():
            return
    if p.get("reference_url") or p.get("reference"):
        # 11-22: ComfyUI starts BEFORE the recording is written into its private input folder (Comfy.ensure wipes that
        # folder when it starts the engine, which used to delete the file); the later _song_card is then a no-op
        _song_card(status)
        carded = True
        if cancel.is_set():
            return
    if p.get("reference_url"):
        status("Getting the recording from the link…")
    ref = _song_reference(p, followed)                 # a link sets p["reference_seconds"]
    try:
        if ref:
            # 11-20: the recording's own tempo and key, so the song made from it keeps them
            status("Listening to the recording…")
            r_bpm, r_key = _analyse_audio(ref[1])
            while r_bpm and r_bpm > 180:
                r_bpm //= 2
            while r_bpm and r_bpm < 60:
                r_bpm *= 2
            if r_bpm:
                bpm = r_bpm
            if r_key:
                key = r_key
        if not seconds:
            ref_s = _song_seconds(p.get("reference_seconds")) if ref else None
            seconds = ref_s or (SONG_AUTO_DEFAULT if lyrics == "[Instrumental]" else _lyrics_seconds(lyrics))
        ref_len = _song_seconds(p.get("reference_seconds")) if ref else None
        if ref_len and seconds > ref_len:
            seconds = ref_len                          # the song starts from the recording: no longer than it
        if cancel.is_set():
            return
        if not carded:
            _song_card(status)
        _timing(model="ACE-Step 1.5", steps=8, count=1)
        status("Loading the song model…")
        mp3 = _sing(tags, lyrics, seconds, seed, bpm, key, s["language"], emit, cancel,
                    reference=ref[0] if ref else None,
                    keep=_keep_of(p),
                    match=p.get("reference_match") if p.get("reference_match") in ("start", "voice", "both", "revoice")
                    else "start", revoice=float(p.get("revoice") or 0.6))
    finally:
        if ref:
            ref[1].unlink(missing_ok=True)             # the recording never outlives the job
    if cancel.is_set() or not mp3:
        return
    art_id = secrets.token_hex(6) if p.get("artwork") is True else None
    emit({"t": "progress", "v": 1.0})
    emit({"t": "audio", "v": base64.b64encode(mp3).decode(), "format": "mp3", "seconds": seconds, "seed": seed,
          "title": title, "tags": tags, "lyrics": lyrics, "bpm": bpm, "key": key, "language": s["language"],
          **({"art_id": art_id} if art_id else {})})
    if art_id and not cancel.is_set():                 # 11-20: artwork after the song, so the song comes first
        status("Painting the artwork…")
        png = _album_cover(_art_prompt(title, tags, lyrics, s["idea"], s["safe"], cancel), seed, cancel)
        if png and not cancel.is_set():
            emit({"t": "cover", "v": base64.b64encode(png).decode(), "art_id": art_id})
        elif not cancel.is_set():
            emit({"t": "note", "v": "The song is done; its artwork couldn't be painted this time."})


def _art_prompt(title: str, tags: str, lyrics: str, idea: str, safe: bool, cancel, wish: str = "") -> str:
    """One vivid sentence for a song's cover picture, from the song (and the owner's own wish, when given)."""
    sys_ = ("You design cover art for songs. Answer with one JSON object and nothing else: "
            '{"cover": one vivid sentence describing a striking square cover picture: subject, setting, colours, '
            "light and style, matching the song's mood and genre, with no words, letters or logos in it}."
            + (" The owner described what they want; follow it closely." if wish else "")
            + (" Keep it clean: nothing sexual or explicit." if safe else ""))
    text = (f"Owner's wish: {wish[:600]}\n" if wish else "") + (
        f"Song: {title[:80]}\nIdea: {idea[:600]}\nSound: {tags[:400]}\nLyrics:\n{lyrics[:1500]}")
    d = _llm_json(sys_, text, cancel, max_tokens=300, temperature=0.8)
    cover = str((d or {}).get("cover") or "").strip()[:500]
    return cover or wish or f"{title}, {tags}".strip(", ")[:500] or "abstract colourful music artwork"


def job_artwork(p: dict, emit, cancel):
    """11-20 (artwork can be added during or after the making of a song or album): a new square picture for
    a song or an album ("art_id" is the phone's key, sent back with it). "prompt" is the owner's own description;
    without one it is designed from the song's title, sound and lyrics."""
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    art_id = str(p.get("art_id") or "").strip()[:64]
    if not art_id:
        raise UserFacing("Which song is that for?")
    wish = str(p.get("prompt") or "").strip()
    status("Designing the artwork…")
    prompt = _art_prompt(str(p.get("title") or ""), str(p.get("tags") or ""), str(p.get("lyrics") or ""),
                         str(p.get("idea") or ""), p.get("safe") is True, cancel, wish)
    if cancel.is_set():
        return
    _song_card(status)
    status("Painting the artwork…")
    seed = int.from_bytes(os.urandom(4), "big")
    png = _album_cover(prompt, seed, cancel)
    if cancel.is_set():
        return
    if not png:
        try:
            have_model = _cover_model() is not None
        except Exception:                              # noqa: BLE001
            have_model = False
        if have_model:                                 # 11-22: the model is there; the painting itself failed
            raise UserFacing("The picture engine couldn't paint the artwork this time. Try again in a moment.")
        raise UserFacing("No everyday picture model is on your computer to paint it.")
    emit({"t": "progress", "v": 1.0})
    emit({"t": "cover", "v": base64.b64encode(png).decode(), "art_id": art_id, "prompt": prompt})


def _album_system(n: int, instrumental: bool, safe: bool, style: str, language: str, artists: str = "") -> str:
    lang = SONG_LANGS.get(language, "English")
    return ("You plan albums for a music model. From the owner's theme, answer with one JSON object and nothing else: "
            '{"title": the album title, '
            '"sound": 10-20 comma-separated style tags every track shares: genre, era, mood, instruments, vocal type '
            '(or "instrumental") and production, '
            '"cover": a vivid one-sentence description of the album cover picture, with no words or letters in it, '
            f'"tracks": exactly {n} objects in running order, each {{"title": the track title, "idea": one or two '
            'sentences: what this track is about and how it differs (tempo, energy, mood) from its neighbours}}}. '
            "Give the album a shape: a strong opener, variety in the middle, a closer that lands."
            + (f" The owner chose this sound; build the shared tags from it and keep all of it: {style[:600]}." if style else "")
            + (" It is an instrumental album." if instrumental else "")
            + _inspired(artists).replace("in the tags", 'in "sound"').replace(", title or lyrics", ", the titles or the cover")
            + (f" Titles in {lang}." if lang != "English" and not instrumental else "")
            + (" Keep everything clean: nothing sexual or explicit." if safe else ""))


def _cover_model():
    """The everyday picture model ready for a cover, or None when there is none."""
    a = _auto_models()
    return _first_ready([x for x in a.get("picture_safe") or [] if x not in _adult_models()])


def _album_cover(prompt: str, seed: int, cancel) -> bytes | None:
    """A square cover from the everyday picture model; None when there is none or it fails (the songs still come)."""
    first = _cover_model()
    if first is None or not prompt:
        return None
    try:
        v = {**first["defaults"], "prompt": prompt + ", album cover art, no text, no letters", "detail": "Off"}
        png = asyncio.run(_comfy_run(_recipe_workflow(first, v, 1024, 1024, seed), lambda o: None, cancel))
    except Exception as e:                             # noqa: BLE001
        log.info("album cover skipped: %s", e.__class__.__name__)
        return None
    return png or None


def job_album(p: dict, emit, cancel):
    """11-20 (full albums): a theme -> the chat model plans a tracklist with one shared sound and a cover;
    then each track is written and sung in turn, sent as it finishes, so the first ones play while the rest are made.
    Stop ends it at once; the tracks already sent are kept."""
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    if not _song_ready():
        raise UserFacing("The song model isn't on your computer yet.")
    s = _song_inputs(p)
    if not s["idea"] and not s["style"]:
        raise UserFacing("Say what the album should be.")
    try:
        n = max(ALBUM_TRACKS[0], min(ALBUM_TRACKS[1], int(p.get("tracks") or 6)))
    except (TypeError, ValueError):
        n = 6
    base_seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big")) % (2 ** 32)
    status("Planning the album…")
    plan = _llm_json(_album_system(n, s["instrumental"], s["rating"] == "clean" or s["safe"], s["style"], s["language"],
                                   s["artists"]),
                     s["idea"] or "an album in this sound", cancel, max_tokens=2200)
    if cancel.is_set():
        return
    tracks = [t for t in (plan or {}).get("tracks") or [] if isinstance(t, dict) and t.get("title")][:n]
    if not plan or not tracks:
        raise UserFacing("The chat model couldn't plan the album just now. Try again in a moment.")
    album_id = secrets.token_hex(6)
    title = str(plan.get("title") or "Album").strip()[:80]
    sound = str(plan.get("sound") or s["style"] or s["idea"]).strip()[:600]
    head = {"album_id": album_id, "album_title": title, "tracks": len(tracks)}
    emit({"t": "album", **head, "sound": sound,
          "titles": [str(t.get("title")).strip()[:80] for t in tracks]})
    _song_card(status)
    status("Painting the cover…")
    cover = _album_cover(str(plan.get("cover") or "").strip()[:500], base_seed, cancel)
    if cancel.is_set():
        return
    if cover:
        emit({"t": "cover", "v": base64.b64encode(cover).decode(), **head})
    _timing(model="ACE-Step 1.5", steps=8, count=len(tracks))
    made = 0
    for i, t in enumerate(tracks):
        if cancel.is_set():
            break
        k = len(tracks)
        tt = str(t.get("title")).strip()[:80]
        status(f"Writing track {i + 1} of {k}…")
        idea = (f'Track {i + 1} of {k} of the album "{title}" ({s["idea"]}). This track: "{tt}": '
                f'{str(t.get("idea") or "").strip()[:600]}')
        w = _write_song(idea, "", s["instrumental"], s["seconds"], s["rating"], cancel, s["style"], s["language"],
                        album=sound, artists=s["artists"])
        if cancel.is_set():
            break
        tags = w["tags"] if w else sound
        lyrics = "[Instrumental]" if s["instrumental"] or not w or not w["lyrics"] else w["lyrics"]
        bpm, key = (w["bpm"] or 120, w["key"] or "C major") if w else (120, "C major")
        seconds = s["seconds"] or (w or {}).get("seconds") or (
            SONG_AUTO_DEFAULT if lyrics == "[Instrumental]" else _lyrics_seconds(lyrics))
        seed = _part_seed(base_seed, i + 1)

        def part(o, _i=i, _k=k):
            if o.get("t") == "progress":
                emit({"t": "progress", "v": round(min(0.99, (_i + o["v"]) / _k), 3)})
            elif o.get("t") != "status":
                emit(o)
        mp3 = _sing(tags, lyrics, seconds, seed, bpm, key, s["language"], part, cancel,
                    label=f"Making track {i + 1} of {k}…")
        if cancel.is_set() or not mp3:
            break
        made += 1
        emit({"t": "audio", "v": base64.b64encode(mp3).decode(), "format": "mp3", "seconds": seconds, "seed": seed,
              "title": tt, "tags": tags, "lyrics": lyrics, "bpm": bpm, "key": key, "language": s["language"],
              "track": i + 1, **head})
    if made:
        emit({"t": "progress", "v": 1.0})


def _photo_size(img, megapixels: float = 1.0) -> tuple[int, int]:
    """The photo's own shape at about `megapixels`, sides divisible by 16."""
    w, h = img.size
    scale = (megapixels * 1_000_000 / max(1, w * h)) ** 0.5
    return max(256, int(w * scale) // 16 * 16), max(256, int(h * scale) // 16 * 16)


def _strip_prompt_weighting(text: str) -> str:
    r"""Remove ComfyUI emphasis/attention weighting while keeping the words: '(phrase:1.3)' -> 'phrase' (any float
    weight), '(phrase)' / '((phrase))' emphasis -> 'phrase', '[phrase]' de-emphasis -> 'phrase'. Escaped '\(' '\)'
    (and '\[' '\]') survive as the literal characters. Char-scan, no dependencies, robust to multiple and nested
    groups. Used only for the Qwen text encoders, which ignore this syntax and would otherwise read the parentheses
    and numbers as part of the prompt; CLIPTextEncode (Chroma/SDXL) honours it, so those are left alone."""
    if not text:
        return text
    s = str(text)
    out: list[str] = []
    opens: list[int] = []                      # index in `out` where each still-open ( or [ group's content begins
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in "()[]":
            out.append(s[i + 1])               # an escaped bracket is a literal character, not a group delimiter
            i += 2
            continue
        if c in "([":
            opens.append(len(out))             # drop the delimiter itself; remember where its content starts
        elif c == ")":
            if opens:
                start = opens.pop()
                tail = "".join(out[start:])
                m = re.search(r":\s*[0-9]+(?:\.[0-9]+)?\s*$", tail)   # a trailing (phrase:1.3) weight, if any
                if m:
                    del out[start + m.start():]
            else:
                out.append(c)                  # an unmatched ) stays literal
        elif c == "]":
            if opens:
                opens.pop()                    # [de-emphasis]: drop the brackets, keep the words
            else:
                out.append(c)
        else:
            out.append(c)
        i += 1
    r = "".join(out)
    r = re.sub(r"[ \t]+", " ", r)               # collapse the doubled spaces a removed group can leave
    r = re.sub(r"\s+,", ",", r)                 # no space before a comma
    r = re.sub(r",\s*(?=,)", "", r)             # collapse commas doubled by an emptied group
    r = re.sub(r",(?=\S)", ", ", r)             # one space after each comma
    return r.strip(" \t\n,")                    # no dangling commas or space at the ends


def _model_prompt_grammar(builder: str, prompt: str, negative: str | None) -> tuple[str, str | None]:
    """The single place per-model prompt grammar lives. Today it only strips the ComfyUI weighting the Qwen text
    encoders ignore (qwen21 text-to-image, and the Qwen edit encoders); SDXL/Chroma use CLIPTextEncode, which honours
    the weighting, so they pass through untouched. Future per-model phrasing (tag-vs-prose rewriting, etc.) belongs
    here too, keyed off `builder`."""
    if str(builder or "").startswith("qwen"):
        prompt = _strip_prompt_weighting(prompt)
        if negative:
            negative = _strip_prompt_weighting(negative)
    return prompt, negative


def _recipe_workflow(r: dict, v: dict, w: int, h: int, seed: int, loras: list | None = None) -> dict:
    """The ComfyUI workflow for recipe `r` with values `v` (the recipe's defaults filled in by the caller)."""
    prompt = v.get("prompt") or "high quality photo"
    builder = r.get("builder", "")
    # Builder identity and the finished prompt (after _apply_toggles and the LoRA-trigger appends upstream) meet here,
    # just before the per-builder workflow is built, so this is where per-model grammar is applied.
    prompt, negative = _model_prompt_grammar(builder, prompt, v.get("negative"))
    if builder == "qwen21":
        return _qwen21_workflow(prompt, w, h, seed, v.get("cfg", 1.0), negative or "",
                                _qwen21_explicit(v.get("explicit"), v.get("brain_explicit"), v.get("base_recipe")),
                                loras)
    if builder in ("moss", "kromoss"):
        return _moss_workflow(prompt, negative or "", w, h, seed, v["steps"], v["cfg"], v["sampler"], v["scheduler"],
                              loras, kromoss=builder == "kromoss")
    if builder == "krea2":
        return _krea2_workflow(prompt, w, h, seed, v["steps"], v["sampler"], v["scheduler"], loras)
    raise UserFacing("That picture model isn't available.")


def _chat_recipe(model: str) -> dict | None:
    """The Create recipe behind a phone picture-model id, if its files are on this computer. A retired id
    (an old phone still asking for Z-Image) resolves to the model that replaced it."""
    model = RETIRED_PICTURE_IDS.get(model or "", model or "")
    r = CREATE_RECIPES.get(COMFY_RECIPES.get(model, ""))
    return r if r and _recipe_ready(r) else None


def _recipe_ready(r: dict) -> bool:
    """All repos there, and the recipe's own model file (when it names one) actually downloaded."""
    if not all(_snapshot(n) is not None for n in r["needs"]):
        return False
    if "ready" in r and not r["ready"]():
        return False
    if "file" in r:
        snap = _snapshot(r["file"][0])
        return snap is not None and (snap / r["file"][1]).is_file()
    return True


def _comfy_options(node: str, field: str) -> list[str]:
    try:
        req = COMFY._get(f"/object_info/{node}")[node]["input"]["required"][field]
        return list(req[0]) if isinstance(req[0], list) else []
    except Exception:
        return []


# Sampler / schedule menus in plain words: only the few that suit each model, the recommended one first and marked.
# The phone sends the whole label back; _menu_value() turns it back into ComfyUI's name.
SAMPLER_WORDS = {
    "res_multistep": "clean and fast",
    "euler": "clean and predictable, the safe choice",
    "euler_ancestral": "looser, more variety, less exact",
    "dpmpp_2m": "sharp and detailed, a great all-rounder",
    "dpmpp_2m_sde": "more fine texture and grain, a little random",
    "dpmpp_sde": "rich detail, slower",
    "uni_pc": "fast, good with few steps",
}
SCHEDULE_WORDS = {
    "simple": "even spacing",
    "beta": "extra care on fine detail at the end",
    "karras": "the classic SDXL choice, crisp",
    "exponential": "softer, smoother",
    "sgm_uniform": "smooth and balanced",
    "normal": "standard spacing",
}
RECIPE_CHOICES = {   # builder -> (samplers, schedules), recommended first
    "qwen21": (["euler"], ["simple"]),
    "moss": (["er_sde", "euler", "dpmpp_2m"], ["simple", "beta", "normal"]),
    "kromoss": (["euler"], ["simple", "beta"]),
    "krea2": (["euler"], ["simple", "beta"]),
}


def _labelled(names: list[str], words: dict, default: str) -> list[str]:
    return [f"{n} ({'recommended: ' if n == default else ''}{words.get(n, '')})" for n in names]


def _menu_value(choice) -> str:
    """'dpmpp_2m (sharp and detailed...)' -> 'dpmpp_2m' (old builds send the bare name, which passes through)."""
    return str(choice or "").split(" (", 1)[0].strip()


def _recipe_controls(r: dict) -> list[dict]:
    d = r["defaults"]
    samplers, schedules = RECIPE_CHOICES.get(r["builder"], (["euler"], ["simple"]))
    c = [
        {"key": "prompt", "label": "Describe the picture", "kind": "text",
         "help": r.get("prompt_help", "Say what's in it, where, the light and the style. Your words go to the model "
                                      "exactly as written.")},
        {"key": "shape", "label": "Shape", "kind": "shape", "options": list(SHAPES), "default": "square",
         "help": "Square, tall (phone screen) or wide (TV). Changes the layout, not the quality."},
        {"key": "count", "label": "How many", "kind": "int", "min": 1, "max": 4, "step": 1, "default": 1,
         "help": "Pictures from one press, each a little different. Each one adds the same time again."},
        {"key": "cfg", "label": "Guidance", "kind": "float", "min": 1.0, "max": 10.0, "step": 0.1, "default": d["cfg"],
         "left": "Looser, more creative", "right": "Stricter, follows your words",
         "help": r.get("cfg_help", "How strictly to follow your words.")},
        {"key": "steps", "label": "Steps", "kind": "int", "min": 1, "max": 50, "step": 1, "default": d["steps"],
         "advanced": True, "left": "Faster", "right": "More detail",
         "help": f"How many passes the model makes. Recommended: {d['steps']}. Fewer is quicker but rougher; more "
                 "takes longer and past the recommended number rarely looks better."},
        {"key": "sampler", "label": "Sampler (how it draws)", "kind": "menu",
         "options": _labelled(samplers, SAMPLER_WORDS, d["sampler"]),
         "default": _labelled([d["sampler"]], SAMPLER_WORDS, d["sampler"])[0], "advanced": True,
         "help": "Changes the look slightly: cleaner vs more texture. The recommended one is right for this model."},
        {"key": "scheduler", "label": "Schedule (where effort goes)", "kind": "menu",
         "options": _labelled(schedules, SCHEDULE_WORDS, d["scheduler"]),
         "default": _labelled([d["scheduler"]], SCHEDULE_WORDS, d["scheduler"])[0], "advanced": True,
         "help": "Small effect. Leave on the recommended one unless a picture looks too soft or too harsh."},
        {"key": "shift", "label": "Shift", "kind": "float", "min": 1.0, "max": 10.0, "step": 0.5, "default": d["shift"],
         "advanced": True, "left": "Finer detail", "right": "Bolder layout",
         "help": "Where the model spends its effort: low favours small detail, high favours the big shapes and "
                 "composition. Leave on the recommended value unless faces or layouts look off."},
        {"key": "seed", "label": "Seed", "kind": "seed", "advanced": True,
         "help": "The starting point of a picture. Random gives a new picture each time; the same seed with the same "
                 "settings gives the same picture again, so you can change one thing and compare."},
    ]
    if r.get("builder") in ("qwen21", "moss", "kromoss", "krea2"):   # 11-21: the Realism slider (candid <-> studio), main setting
        c.insert(next(i for i, x in enumerate(c) if x["key"] == "cfg") + 1,
                 {"key": "realism", "label": "Realism", "kind": "float", "min": 0.0, "max": 1.0, "step": 0.1,
                  "default": 0.0, "left": "Studio-clean", "right": "Candid, real",
                  "help": "Slide right for phone-snapshot looks: real skin, flash, uneven light, not a studio shot. "
                          "0 leaves your picture exactly as it was."})
    if r.get("builder") == "qwen21" and "qwen21" in _adult_models():   # 11-19: an everyday model has no add-on menu
        lora = _qwen21_lora()
        ctl = {"key": "explicit", "label": "Explicit add-on", "kind": "menu", "options": ["Auto", "On", "Off"],
               "default": "Auto",
               "help": "On loads the explicit add-on for nudity and sex. Off never does. Auto: only when you change a "
                       "picture that was made with it on. Your words are never changed."}
        if lora is None:
            ctl.update({"options": ["Off"], "default": "Off",
                        "help": "The explicit add-on isn't on your computer yet."})
        c.insert(next(i for i, x in enumerate(c) if x["key"] == "count") + 1, ctl)
    if r.get("negative"):
        c.insert(1, {"key": "negative", "label": "Leave out", "kind": "text", "advanced": True,
                     "help": "Things to keep out of the picture (e.g. 'text, blurry, extra fingers'). Empty uses the "
                             "model's own recommended list."})
    if not r.get("uses_shift", True):
        c = [x for x in c if x["key"] != "shift"]
    if not r.get("uses_scheduler", True):
        c = [x for x in c if x["key"] != "scheduler"]
    if not r.get("uses_steps", True):
        c = [x for x in c if x["key"] != "steps"]
    if not r.get("uses_sampler", True):
        c = [x for x in c if x["key"] != "sampler"]
    if not r.get("uses_cfg", True):                    # 12-19: distilled models (Kromoss, Krea 2): no guidance to set
        c = [x for x in c if x["key"] != "cfg"]
    return c


PROMPT_TOGGLES = ROOT / "prompt_toggles.json"     # the Create screen's prompt helpers; read fresh every time
PHONE_CONFIG = ROOT / "phone_config.json"         # texts / word lists the phone uses (no app update needed)


def _phone_config_for_send() -> dict:
    try:
        cfg = sec.load_settings(PHONE_CONFIG)
    except Exception:
        cfg = {}
    if SEARCH_URL:
        cfg["search_url"] = SEARCH_URL                 # the phone's own search when the computer is off
    cfg["default_personality"] = _default_personality()      # what Custom Instructions and Reset show is what is used
    if SPEAKER.available():
        cfg["speech"] = _speech_said()            # 12-25: absent = this computer doesn't speak
    cfg["modes"] = 1                                     # 12-25: this computer keeps the modes apart (and knows forget_chat)
    if not cfg.get("history_chars"):                     # his own value in the file wins
        cfg["history_chars"] = _history_chars()
    cfg["mode_up"] = 1                                   # 12-25: a chat may go on in a more sensitive mode
    if own := [g for g in PICK_PRIORITY if g not in PICKS]:
        cfg["make_explicit_groups"] = own                # 12-25: Make's Explicit section: the owner's own groups
    if _tune("chat_record", 1) >= 1:
        cfg["record"] = 1                                # 12-25: takes the phone's keys and the short request
        cfg["casebook"] = 1                              # and shows a mode's casebook ("casebook" 0 stops only the chats' use of it)
    if _tune("code_projects", 1) >= 1:
        cfg["code"] = 1                                  # 12-26: knows a slot of kind code, and the page's op "code"
    return cfg


def _history_chars() -> str:
    """How many characters of a chat the phone sends along (text: the app keeps only text). By the largest window
    installed, so the phone is never the one that cuts; "36000" without a record, since the app keeps its last value."""
    if _tune("chat_record", 1) < 1:
        return "36000"
    if (said := int(_tune("chat_history_chars", 0))) > 0:
        return str(said)
    try:
        window = max((int(_model_settings(pack=x)["start"]["context"]) for x in _chat_packs().values()), default=0)
    except Exception as e:                               # noqa: BLE001
        log.warning("history size: %s", e.__class__.__name__)
        window = 0
    return str(max(36_000, window * 4))


def job_config(p: dict, emit, cancel):
    """The phone's tunable texts and lists (it keeps the last copy for when the computer is off)."""
    # "paint_mask": a painted spot may come as the whole photo and its mask; the phone sends an older computer a crop.
    emit({"t": "info", "config": _phone_config_for_send(), "paint_mask": COMFY.available()})


def _prompt_style(r: dict) -> str:
    """Which phrasing a recipe's toggles use: Chroma / SDXL sentences with negatives, or the positive-only sentences
    (the legacy "zimage" style) that Qwen-Image 2.1 uses at guidance 1, where negatives do nothing."""
    return {"chroma": "chroma", "sdxl": "sdxl"}.get(r.get("builder", ""), "zimage")


def _toggle_phrase(it: dict, style: str) -> dict:
    """One toggle's wording for a style. 11-22: SDXL models get their own short tag wording ("sdxl" in
    prompt_toggles.json); a toggle that has none falls back to the Chroma sentences it used before."""
    phr = it.get(style)
    if style == "sdxl" and not isinstance(phr, dict):
        phr = it.get("chroma")
    return phr if isinstance(phr, dict) else {}


def _toggle_library() -> list[dict]:
    try:
        return sec.load_settings(PROMPT_TOGGLES).get("groups", [])
    except Exception:
        return []


# 11-19: style tips that are 18+ although their words don't say so outright (the explicit-words check catches the
# rest). Hidden on the phone and never applied while 18+ is off. phone_config "adult_toggles" adds more ids; an item
# can also carry "explicit": true / false in prompt_toggles.json (false wins over every guess).
ADULT_TOGGLES_DEFAULT = brain_agent.owner_text("adult_toggles", ())


def _toggle_is_adult(it: dict) -> bool:
    if isinstance(it.get("explicit"), bool):
        return it["explicit"]
    try:
        extra = sec.load_settings(PHONE_CONFIG).get("adult_toggles") or []
    except Exception:
        extra = []
    if it.get("id") in ADULT_TOGGLES_DEFAULT or it.get("id") in extra:
        return True
    words = " ".join([str(it.get("label") or "")]
                     + [str((it.get(s) or {}).get("p") or "") for s in ("chroma", "sdxl", "zimage")])
    return _words_explicit(words)


def _recipe_toggles(r: dict) -> list[dict]:
    """The toggle groups for one recipe: label + the phrasing for its model (only items that have one)."""
    style = _prompt_style(r)
    out = []
    for g in _toggle_library():
        items = [{"id": it["id"], "label": it["label"], "explicit": _toggle_is_adult(it)} for it in g.get("items", [])
                 if _toggle_phrase(it, style).get("p") or _toggle_phrase(it, style).get("n")]
        if items:
            out.append({"name": g.get("name", ""), "items": items})
    return out


def _apply_toggles(r: dict, v: dict) -> dict:
    """Adds the chosen toggles to the prompt (and their negatives to 'Leave out' where the model uses one)."""
    ids = set(v.get("toggles") or [])
    if not ids:
        return v
    style = _prompt_style(r)
    pos, neg = [], []
    safe = getattr(_TL, "safe", False)                   # 11-19: 18+ off -> no 18+ style tips
    for g in _toggle_library():
        for it in g.get("items", []):
            if it.get("id") in ids and not (safe and _toggle_is_adult(it)):
                phr = _toggle_phrase(it, style)
                if phr.get("p"):
                    pos.append(phr["p"])
                if phr.get("n"):
                    neg.append(phr["n"])
    sep = ", " if style == "sdxl" else ". "              # tag wording joins with commas, sentences with full stops
    prompt = (v.get("prompt") or "").strip().rstrip(".")
    v = {**v, "prompt": sep.join([x for x in [prompt] + pos if x])}
    if neg and r.get("negative"):
        base = (v.get("negative") or "").strip()
        v["negative"] = ", ".join([base or r.get("default_negative", CHROMA_NEGATIVE)] + neg)
    return v


# ----- Realism (11-21) -------------------------------------------------------------------------------------------
# A single "Realism" slider (0..1) nudges a picture from studio-clean toward a candid phone snapshot. It is a built-in
# MACRO (see the roles & macros store): candid phrasing is added to the prompt, anti-studio terms to the negative, CFG
# is lowered, and a LoRA assigned to the "realism" role rides along through _job_loras (so 18+ filtering and the cap
# still apply). 0, or any non-photo model, leaves the picture exactly as it was. Tiers are cumulative. The owner can
# edit every number/phrase by saving a macro id "realism" (merged key-by-key over this default) or deleting it to reset.
REALISM_DEFAULT = {
    "id": "realism", "name": "Realism (candid <-> studio)", "builtin": True,
    "lora_role": "realism", "lora_scale": 1.0, "cfg_drop": 0.8, "cfg_floor": 1.5,
    "prompt": [
        [0.15, {"p": "Phone snapshot. Uneven natural light",
                "z": "A phone snapshot in uneven natural light"}],
        [0.45, {"p": "On-camera flash. Visible film grain. Real skin texture with pores",
                "z": "on-camera flash, visible grain, real skin texture with pores"}],
        [0.75, {"p": "Slightly off-centre, unposed, cluttered background. Not a studio shot",
                "z": "slightly off-centre, unposed, cluttered everyday background, not a studio shot"}],
    ],
    "negative": [
        [0.15, "studio lighting, softbox, backdrop"],
        [0.45, "professional photography, retouched, airbrushed, flawless skin, perfect lighting"],
        [0.75, "bokeh, cinematic, glossy, magazine, dslr, 85mm portrait"],
    ],
}


def _realism_macro() -> dict:
    """REALISM_DEFAULT with any owner edits (a macro id 'realism' in macros.json) merged over it, key by key."""
    try:
        for m in (_macros().get("macros") or []):
            if m.get("id") == "realism":
                return {**REALISM_DEFAULT, **{k: val for k, val in m.items() if val is not None}}
    except Exception:                                    # noqa: BLE001
        pass
    return dict(REALISM_DEFAULT)


def _apply_realism(r: dict, v: dict) -> dict:
    """Fold the Realism slider (v['realism'], 0..1) into prompt / negative / cfg / loras. No-op at <0.05 or on a
    non-photo model, so a picture is only ever touched when the owner asks for it."""
    try:
        t = float(v.get("realism") or 0)
    except (TypeError, ValueError):
        t = 0.0
    builder = r.get("builder", "")
    if t < 0.05 or builder not in ("qwen21", "moss", "kromoss", "krea2"):
        return v
    macro = _realism_macro()
    key = "z" if _prompt_style(r) == "zimage" else "p"   # qwen21 uses positive-only phrasing at guidance 1
    v = dict(v)
    have = (v.get("prompt") or "").lower()
    adds = []
    for thr, phr in (macro.get("prompt") or []):
        if t + 1e-9 >= float(thr):
            text = (phr or {}).get(key) or ""
            if text and text.lower() not in have:
                adds.append(text)
                have += " " + text.lower()
    if adds:
        base = (v.get("prompt") or "").strip().rstrip(".")
        v["prompt"] = ". ".join([x for x in [base] + adds if x])
    if builder == "moss":                                # 12-19 (was Chroma / SDXL); qwen21 at cfg 1.0: negatives do nothing, cfg must stay
        if r.get("negative"):
            negs = [n for thr, n in (macro.get("negative") or []) if t + 1e-9 >= float(thr) and n]
            if negs:
                base = (v.get("negative") or "").strip() or r.get("default_negative", CHROMA_NEGATIVE)
                v["negative"] = ", ".join([base] + negs)
        try:
            cfg = float(v.get("cfg", r["defaults"].get("cfg", 3.5)))
            v["cfg"] = max(float(macro.get("cfg_floor", 1.5)), cfg - float(macro.get("cfg_drop", 0.8)) * t)
        except (TypeError, ValueError, KeyError):
            pass
    rl = _role_lora(str(macro.get("lora_role", "realism")))   # None until the owner assigns a realism LoRA in Settings
    if rl:
        file, strength = rl
        if not any(x.get("name") == file for x in (v.get("loras") or [])):
            scaled = round(strength * float(macro.get("lora_scale", 1.0)) * t, 2)
            v["loras"] = [{"name": file, "strength": scaled}] + list(v.get("loras") or [])   # first so the cap keeps it
    return v


def job_comfy_recipes(p: dict, emit, cancel):
    """The Create screen's list: recipes whose files are on this computer, their controls, and the LoRA files.
    11-19: answers at once. It used to start ComfyUI first (COMFY.ensure(), a 25-110 s cold start) before sending a
    list it already had, so opening Make sat on "Asking your computer…" for up to two minutes. The engine now starts
    in the background, warming for the first picture while the owner fills in the form."""
    if not COMFY.running():
        threading.Thread(target=_quietly, args=(COMFY.ensure,), daemon=True, name="comfy-start").start()
    adult = _adult_models()
    recipes = [{"id": k, "name": r["name"], "kind": r["kind"], "note": r.get("note"),
                "lora_family": r.get("lora_family"), "controls": _recipe_controls(r),
                "toggles": _recipe_toggles(r), "adult": k in adult,          # 11-19: an 18+ model
                "both": bool(r.get("both_modes")) and k not in adult}         # 12-19: everyday AND listed under 18+
               for k, r in CREATE_RECIPES.items() if _recipe_ready(r)]
    loras = sec.addons(COMFY_LORAS)
    threading.Thread(target=_lora_nsfw_backfill, daemon=True, name="lora-nsfw").start()   # 11-19: Make opened
    emit({"t": "info", "recipes": recipes, "loras": loras, "lora_library": _lora_entries()})


# ---------------------------------------------------------------- Make's style recipes (11-17)


# The recipes and quick picks live in a PRIVATE file beside the server (never in git; the owner edits it, and an
# edit shows the next time Make opens). The public example below is the fallback when it is missing.
RECIPE_FILE = ROOT / "recipes.json"
RECIPE_EXAMPLE = Path(__file__).with_name("recipes.example.json")


def _shape_name(size) -> str | None:
    """'832x1216' -> the closest of SHAPES by aspect ratio."""
    try:
        w, h = (int(x) for x in str(size).lower().split("x"))
    except (TypeError, ValueError):
        return None
    ratio = w / max(1, h)
    return min(SHAPES, key=lambda k: abs(ratio - SHAPES[k][0] / SHAPES[k][1]))


# 11-21: quick-pick priority — the order the models want (front = most attention). Scene-defining first (who,
# framing, act, setting), cosmetic last (hair). Turn off with auto_order_picks=0 in local.json.
PICKS = ("subject", "camera", "act", "setting", "pose", "anatomy_f", "anatomy_m", "body_size", "body", "fitness", "height",
         "undress", "outfit", "age", "heritage", "expression", "features", "lighting", "accessories", "props", "hair", "hair_color")
PICK_PRIORITY = brain_agent.owner_text("pick_priority", PICKS)     # the owner's own list names groups of his own too


def _quickselect_groups() -> list:
    src = RECIPE_FILE if RECIPE_FILE.is_file() else RECIPE_EXAMPLE
    try:
        data = sec.load_settings(src)
        return (data.get("quickselect") or {}).get("groups") or []
    except Exception:                                    # noqa: BLE001
        return []


def _order_picks(prompt: str) -> str:
    """Reorder the quick-pick phrases at the end of a prompt by category priority (scene-defining first, cosmetic
    last). Free-typed words keep their place at the front; a pick's weight wrapper (phrase:1.2) is preserved. Off
    when auto_order_picks is 0 in local.json."""
    if not prompt or not int(_tune("auto_order_picks", 1)):
        return prompt
    opt2pri = {}
    for g in _quickselect_groups():
        gid = g.get("id") or ""
        pri = PICK_PRIORITY.index(gid) if gid in PICK_PRIORITY else len(PICK_PRIORITY)
        for o in (g.get("options") or []) + (g.get("explicit_options") or []):
            opt2pri[str(o).strip().lower()] = pri
    if not opt2pri:
        return prompt
    # 12-17: only the run of picks at the END moves (the chips add theirs there). A pick's words inside the owner's own
    # sentence ("a woman, smiling, in the rain") used to be pulled out of it and put last.
    segs = prompt.split(",")
    picks: list[tuple[int, str]] = []
    cut = len(segs)
    while cut:
        s = segs[cut - 1].strip()
        core = re.sub(r"^\((.*):[0-9.]+\)$", r"\1", s).strip().lower()
        if s and core not in opt2pri:
            break
        if s:
            picks.insert(0, (opt2pri[core], s))
        cut -= 1
    if len(picks) < 2:
        return prompt
    picks.sort(key=lambda x: x[0])
    free = ",".join(segs[:cut]).strip()
    return ", ".join(([free] if free else []) + [s for _, s in picks])


def _make_catalog() -> dict:
    """recipes.json in the shape the phone's Make screen reads (recipes for models that aren't here are left out)."""
    src = RECIPE_FILE if RECIPE_FILE.is_file() else RECIPE_EXAMPLE
    try:
        data = sec.load_settings(src)
    except (OSError, ValueError):
        data = {}
    recipes = []
    for d in data.get("recipes") or []:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        kind = "video" if d.get("kind") == "video" else "picture"
        # 11-19: a style is 18+ because of what it is (the "Explicit" group, or a video with the explicit add-on), never
        # because of the model it names. (Marking every Chroma / Juggernaut style 18+ put a dozen everyday photo
        # styles in the 18+ row, ahead of the real ones, and hid them with 18+ off.) An everyday style that names an 18+ model runs on the everyday model instead, below.
        item = {"id": str(d["id"]), "name": d.get("name") or d["id"], "group": d.get("group") or "", "kind": kind,
                "explicit": d.get("group") == "Explicit" or (kind == "video" and bool(d.get("explicit_addon"))),
                "prefix": d.get("prompt_prefix") or "", "suffix": d.get("prompt_suffix") or "",
                "chips": d.get("chips") or [], "note": d.get("note"), "shape": _shape_name(d.get("shape"))}
        if kind == "video":
            item.update({"model": "video", "numbers": {}, "menus": {},
                         "explicit_video": "on" if d.get("explicit_addon") else "off"})
        else:
            model_id = d.get("model") or ""
            if item["explicit"] != (model_id in _adult_models()):
                # 11-19: an 18+ recipe on an everyday model (always safe) moves to an 18+ model, and an everyday recipe
                # on an 18+ model moves to the everyday one, each with that model's own settings: the old model's
                # numbers and its add-on menu would mean nothing there.
                alt = _first_ready(_auto_models().get("picture_explicit" if item["explicit"] else "picture_safe") or [])
                if alt is None:
                    continue
                model_id = _recipe_id(alt)
                d = {k: x for k, x in d.items()
                     if k not in ("steps", "cfg", "shift", "sampler", "scheduler", "negative", "explicit_addon")}
            r = CREATE_RECIPES.get(model_id)
            if not r or not _recipe_ready(r):
                continue
            dflt = r["defaults"]
            nums = {}
            try:
                if d.get("steps") is not None and r.get("uses_steps", True):
                    nums["steps"] = float(d["steps"])
                if d.get("cfg") is not None:
                    nums["cfg"] = float(d["cfg"])
                if d.get("realism") is not None:
                    nums["realism"] = float(d["realism"])
                if d.get("shift") is not None and r.get("uses_shift", True):
                    nums["shift"] = float(d["shift"])
            except (TypeError, ValueError):             # one bad number in recipes.json must not take down every style
                log.warning("recipes.json: the style %r has a number that isn't a number; left out", item["id"])
                continue
            menus = {}
            if r.get("uses_sampler", True) and d.get("sampler") in SAMPLER_WORDS:
                menus["sampler"] = _labelled([d["sampler"]], SAMPLER_WORDS, dflt["sampler"])[0]
            if r.get("uses_scheduler", True) and d.get("scheduler") in SCHEDULE_WORDS:
                menus["scheduler"] = _labelled([d["scheduler"]], SCHEDULE_WORDS, dflt["scheduler"])[0]
            if "explicit" in dflt:
                menus["explicit"] = "On" if d.get("explicit_addon") else "Auto"
            item.update({"model": model_id, "numbers": nums, "menus": menus,
                         "negative": (d.get("negative") or None) if r.get("negative") else None})
        recipes.append(item)
    qs = data.get("quickselect") or {}
    return {"recipes": recipes, "quickselect": {"groups": qs.get("groups") or []},
            "lora_cap": int(_tune("lora_cap", 4))}


def job_make_recipes(p: dict, emit, cancel):
    """Make's recipe row and quick picks (op `make_recipes`). Read fresh on every call."""
    emit({"t": "info", **_make_catalog()})


def job_comfy_run(p: dict, emit, cancel):
    """One Create request: `count` pictures from a recipe and the phone's values, with live previews."""
    recipe = p.get("recipe") or ""
    if recipe in ("zimage", "zimage-nsfw", "juggernaut", "chroma"):   # an old Make screen / saved pick: Kromoss (12-19)
        recipe = "kromoss"
        vals = {k: val for k, val in (p.get("values") or {}).items()
                if k not in ("steps", "cfg", "sampler", "scheduler", "shift", "detail")}
        p = {**p, "recipe": recipe, "values": vals}
    if p.get("safe") is True and recipe in _adult_models():
        # 11-19: 18+ off -> an 18+ model is quietly swapped for the everyday one (with that model's own settings).
        alt = _first_ready([x for x in _auto_models().get("picture_safe") or [] if x not in _adult_models()])
        if alt is None:
            raise UserFacing("No everyday picture model is on your computer, and 18+ is off.")
        recipe = _recipe_id(alt)
        vals = {k: val for k, val in (p.get("values") or {}).items()
                if k not in ("steps", "cfg", "sampler", "scheduler", "shift", "detail", "negative", "loras")}
        p = {**p, "recipe": recipe, "values": vals}
    r = CREATE_RECIPES.get(recipe)
    if not r:
        raise UserFacing("That recipe isn't on your computer.")
    v = {**r["defaults"], **(p.get("values") or {})}
    plan = v.pop("paint_plan", None)
    v.pop("spot_editor", None)
    spot = None
    if v.get("image_mode") == "paint" and v.get("mask") and str(v.get("change") or "").strip():
        # 12-24: a painted change goes to a photo editor with the chat model's instruction for that spot, not to a
        # text-to-image model with only the few words typed (which can draw an unrelated object there).
        plan = plan if isinstance(plan, dict) and plan.get("instruction") else _plain_paint(v)
        change, result = str(v["change"]).strip(), str(plan.get("result") or "").strip()
        old = str(v.get("prompt") or v.get("description") or "").strip()
        spot = _paint_editor(v, recipe)
        # No description to add to: send none, and the phone keeps its own.
        v["description"] = _joined_words(old, result or change) if old else ""
        v["prompt"] = _joined_words(plan["instruction"], PAINT_KEEP) if spot else result or change
        v["spot_editor"] = spot
    elif v.get("image_mode") == "paint" and str(v.get("change") or "").strip():
        # Paint: the prompt describes what goes in the spot (the surroundings come from the picture itself); the
        # original prompt's words would fight a change like "smaller" or "red instead of blue".
        painted = _joined_words(str(v.get("prompt") or ""), str(v["change"])) if v.get("prompt") else str(v["change"])
        v["prompt"] = str(v["change"]).strip()
        v["description"] = painted                       # 12-17: the next change must know about this one
    # 12-17: the words this picture is drawn from, sent back with it, so "same seed" and the next change start from them.
    v["words"] = str(v.get("description") or ("" if "spot_editor" in v else v.get("prompt")) or "")
    editing = v.get("image_mode") in ("edit", "reference")
    if not spot:                                        # style switches describe a whole scene, never one spot
        v = _apply_toggles(r, v)
    v["sampler"], v["scheduler"] = _menu_value(v.get("sampler")), _menu_value(v.get("scheduler"))
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    if not spot:
        v = _apply_realism(r, v)                        # 11-21: the Realism slider's candid push (no-op at 0)
        if float(v.get("realism") or 0) >= 0.05:
            status("Candid look on")
    if not editing and not spot:
        v["prompt"] = _order_picks(v.get("prompt") or "")   # 11-21: quick-picks in category-priority order
        v = _apply_left_out(r, v)                           # 12-17: "no cars" also goes to 'Leave out'
    COMFY.ensure_current(status)                        # a freshly downloaded model, add-on, reader or LoRA shows up
    _room_for_pictures()
    if _worker_alive():
        WORKER.stop()
    shapes = {**SHAPES, **r.get("shapes", {})}          # a recipe may override a shape (SDXL draws wallpaper at ~1 MP)
    w, h = shapes.get(v.get("shape") or "square", shapes["square"])
    count = max(1, min(4, int(v.get("count") or 1)))
    seed = v.get("seed")
    seed = int(seed) if seed not in (None, "", -1) else int.from_bytes(os.urandom(4), "big")
    loras, triggers = _job_loras(v.get("loras"), r.get("lora_family"))
    if v.get("image_mode") not in ("edit", "reference") and not spot:   # an editor adds its own triggers later
        v["prompt"] = _with_triggers(v.get("prompt"), triggers)
    photo, photo_name, mode = None, None, str(v.get("image_mode") or "start")
    extra_names = []                                  # photos 2 and 3 for a multi-photo edit
    try:                                               # any failure before the drawing starts removes every photo written so far
        for b64 in (v.get("images") or [])[:2]:
            import uuid
            n = f"cr_{uuid.uuid4().hex}.png"
            extra_names.append(n)
            (COMFY_PRIVATE / "input").mkdir(parents=True, exist_ok=True)
            _image_in(b64).save(COMFY_PRIVATE / "input" / n, format="PNG")
        if v.get("image"):
            import uuid
            photo = _image_in(v["image"])
            photo_name = f"cr_{uuid.uuid4().hex}.png"
            (COMFY_PRIVATE / "input").mkdir(parents=True, exist_ok=True)
            photo.save(COMFY_PRIVATE / "input" / photo_name, format="PNG")
            if mode == "paint" and not v.get("mask"):
                raise UserFacing("Paint over the spot to change first.")
            if mode in ("edit", "reference") and not (_qwen_edit_ready() or _qwen_edit_ready(True) or _qwen21_ready()):
                raise UserFacing("Editing a photo needs a photo editor model on your computer.")
        if v.get("image_mode") == "paint" and photo is None:
            raise UserFacing("Paint to change needs the picture; try again from the viewer.")
    except BaseException:
        for n in ([photo_name] if photo_name else []) + extra_names:
            (COMFY_PRIVATE / "input" / n).unlink(missing_ok=True)
        raise
    try:
        _create_pictures(r, v, w, h, count, seed, loras, photo, photo_name, mode, emit, cancel, status,
                         extra_names, p.get("recipe"))
    finally:
        for n in ([photo_name] if photo_name else []) + extra_names:
            (COMFY_PRIVATE / "input" / n).unlink(missing_ok=True)


def _recipe_id(r: dict) -> str | None:
    return next((k for k, x in CREATE_RECIPES.items() if x is r), None)


def _camera_picture(v, seed, photo, photo_name, editor, recipe_id, emit, cancel):
    """The picture from a new camera position (the 2511 editor with the camera add-on). When the change asked for more
    than the camera, that is edited in first and the result is what gets turned."""
    import uuid
    lora = _angle_lora()
    if lora is None:
        raise UserFacing("The camera add-on isn't on your computer, so the camera wasn't moved.")
    explicit = (not _qwen_edit_ready()) or (editor == "qwen-explicit" and _qwen_edit_ready(True)) or (
        editor != "qwen" and (_qwen_edit_ready(True) and v["brain_explicit"] if isinstance(v.get("brain_explicit"), bool)
                              else _qwen_explicit(str(v.get("description") or ""), recipe_id)))
    qw, qh = _photo_size(photo)
    eloras, etrig = _job_loras(v.get("loras"), "qwen-edit", allow_explicit=explicit)
    also = str(v.get("prompt") or "").strip()
    name, made = photo_name, None
    _timing(model="Qwen Rapid-AIO" if explicit else "Qwen Edit 2511", recipe=recipe_id,
            editor="qwen-explicit" if explicit else "qwen", explicit=explicit, mp=qw * qh / 1e6, steps=4, count=1)
    half = lambda obj, k: emit({**obj, "v": round((k + obj["v"]) / (2 if also else 1), 3)}  # noqa: E731
                               if obj.get("t") == "progress" else obj)
    try:
        if also:
            eprompt, _ = _model_prompt_grammar("qwen-edit", _with_triggers(also, etrig), None)
            first = asyncio.run(_comfy_run(_qwen_edit_workflow(eprompt, [photo_name], seed, qw, qh, explicit, loras=eloras),
                                           lambda o: half(o, 0), cancel, previews=True))
            if cancel.is_set() or not first:
                return
            made = f"cr_{uuid.uuid4().hex}.png"
            (COMFY_PRIVATE / "input" / made).write_bytes(first)
            name = made
        # Only the camera add-on here: the picture's style add-ons were trained for other words and fight its trigger.
        png = asyncio.run(_comfy_run(_qwen_edit_workflow(v["camera"], [name], seed + 1, qw, qh, explicit, loras=[lora]),
                                     lambda o: half(o, 1 if also else 0), cancel, previews=True))
    finally:
        if made:
            (COMFY_PRIVATE / "input" / made).unlink(missing_ok=True)
    if cancel.is_set() or not png:
        return
    COMFY.last_recipe = None
    emit({"t": "image", "v": base64.b64encode(png).decode(), "seed": seed, "index": 0, "recipe": recipe_id,
          "words": v.get("words") or "", "how": "camera"})
    emit({"t": "progress", "v": 1.0})


# ---- The look afterwards (12-17): two switches on the Make form, each off unless the owner turns it on. ---------------
# Check: the brain compares the finished picture with the words; when something asked for is plainly missing or wrong,
# the photo editor fixes that one thing and BOTH pictures are sent (the untouched one first), so it can be judged.
# Faces: a face too small for the model to draw well is redrawn on its own crop at full size and pasted back.
LOOK_SYSTEM = (
    "You get one picture and the words it was drawn from. Reply with ONLY one JSON object:\n"
    '{"faces": [[x1, y1, x2, y2], ...], "missing": "...", "fix": "..."}\n'
    "- faces: a box around every human face you can see, coordinates from 0 to 1000 relative to the picture (0,0 top-left, "
    "1000,1000 bottom-right). [] when there is none.\n"
    "- missing: the ONE most important thing the words ask for that the picture plainly does not show or shows wrong: a "
    "person or thing that is not there, a wrong count, colour, garment, side (left/right), action or place. A few words. "
    "Leave it empty when the picture matches, when you are not sure, and for anything about style, quality, mood or the "
    "camera angle.\n"
    "- fix: when missing is not empty, one or two plain sentences telling a photo editor exactly what to add or change "
    "to make the picture match, in the words the description uses, exactly as explicit as they are. Else empty.")


def look_at_picture(png: bytes, words: str, cancel) -> dict | None:
    """What the brain sees: {"faces": [boxes 0..1 as (x1, y1, x2, y2)], "missing", "fix"}; None when it can't look.
    Only a brain that is already running beside the picture engine is asked (never started or moved for this)."""
    from PIL import Image
    if not (LLAMA.running() and LLAMA.port and LLAMA.vision and not LLAMA.paused_for):
        return None
    img = Image.open(io.BytesIO(png)).convert("RGB")
    px = max(256, min(2048, int(_tune("look_image_px", 1024))))
    img.thumbnail((px, px))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    try:
        raw = _ask_writer(LLAMA.port, LOOK_SYSTEM, "The words it was drawn from:\n" + (words or "")[:6000], cancel,
                          base64.b64encode(buf.getvalue()).decode(), max_tokens=500, temperature=0.1)
        a, b = raw.find("{"), raw.rfind("}")
        d = json.loads(raw[a:b + 1], strict=False) if 0 <= a < b else None
    except Exception:                                    # noqa: BLE001
        return None
    if not isinstance(d, dict):
        return None
    faces = []
    for box in d.get("faces") or []:
        try:
            x1, y1, x2, y2 = (max(0.0, min(1.0, float(n) / 1000)) for n in box)
        except (TypeError, ValueError):
            continue
        if x2 - x1 > 0.005 and y2 - y1 > 0.005:
            faces.append((x1, y1, x2, y2))
    missing = str(d.get("missing") or "").strip()[:200]
    return {"faces": faces[:12], "missing": missing, "fix": str(d.get("fix") or "").strip()[:1200] if missing else ""}


FACE_WORDS = ("Redraw this face sharp and natural, with clear eyes. The same person, the same expression, the same "
              "direction of gaze, the same hair and the same light.")


def _fix_small_faces(r, v, png: bytes, faces: list, seed: int, loras, emit, cancel) -> bytes:
    """Each face smaller than face_small (share of the picture's height) redrawn on its own crop; the rest untouched."""
    from PIL import Image, ImageDraw
    img = Image.open(io.BytesIO(png)).convert("RGB")
    W, H = img.size
    small = [f for f in faces if 0.015 <= f[3] - f[1] < _tune("face_small", 0.16)][:int(_tune("face_max", 3))]
    if not small:
        return png
    builder = r.get("builder")
    # 2.1 redraws a spot with its editor, which takes an instruction; the others redraw from the picture's own words,
    # lightly, so the face keeps its look.
    fv = {**v, "prompt": FACE_WORDS} if builder == "qwen21" else {**v, "strength": _tune("face_strength", 0.4)}
    done = False
    for k, (x1, y1, x2, y2) in enumerate(small):
        if cancel.is_set():
            break
        mask = Image.new("L", (W, H), 0)
        gx, gy = (x2 - x1) * W * 0.25, (y2 - y1) * H * 0.3          # hair, chin and a little neck
        ImageDraw.Draw(mask).ellipse((x1 * W - gx, y1 * H - gy, x2 * W + gx, y2 * H + gy), fill=255)
        out = _paint_spot(r, fv, seed + 101 + k, loras, img, mask, lambda o: None, cancel)
        if out is not None:
            img, done = out, True
    if not done:
        return png
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _after_draw(r, v, png: bytes, seed: int, loras, recipe_id, emit, cancel, status) -> list:
    """[(picture, how, note)] to send for one new picture. Never fails the job: on any trouble the picture goes as it is."""
    import uuid
    plain = [(png, v.get("how") or "", "")]
    try:
        status("Checking it against your words…" if v.get("check") is True else "Looking at the faces…")
        seen = look_at_picture(png, str(v.get("words") or ""), cancel)
        if seen is None or cancel.is_set():
            return plain
        shots, final, how, note = [], png, v.get("how") or "", ""
        can_edit = _qwen_edit_ready() or _qwen_edit_ready(True) or _qwen21_ready()
        if v.get("check") is True and seen["fix"] and can_edit:
            status("Fixing: " + seen["missing"])
            name = f"cr_{uuid.uuid4().hex}.png"
            folder = COMFY_PRIVATE / "input"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(png)
            got: list = []
            from PIL import Image
            ev = {**v, "image_mode": "edit", "prompt": _joined_words(seen["fix"], KEEP_CLAUSE), "toggles": [], "realism": 0,
                  "editor": "auto"}
            for k in ("check", "faces", "camera", "base_prompt"):
                ev.pop(k, None)
            try:
                _create_pictures(r, ev, 0, 0, 1, seed + 7, loras, Image.open(io.BytesIO(png)).convert("RGB"), name,
                                 "edit", lambda o: got.append(o) if o.get("t") == "image" else
                                 (emit(o) if o.get("t") in ("status", "preview") else None), cancel, status, (), recipe_id)
            finally:
                (folder / name).unlink(missing_ok=True)
            if got and not cancel.is_set():
                shots.append((png, how, ""))             # the untouched one first, to compare
                final, how, note = base64.b64decode(got[-1]["v"]), "checked", "Checked: " + seen["missing"]
        if v.get("faces") is True and not cancel.is_set():
            faces = seen["faces"]
            if final is not png:                         # the fix may have moved them: look again
                again = look_at_picture(final, str(v.get("words") or ""), cancel)
                faces = again["faces"] if again else []
            if any(f[3] - f[1] < _tune("face_small", 0.16) for f in faces):
                status("Sharpening small faces…")
                final = _fix_small_faces(r, v, final, faces, seed, loras, emit, cancel)
        return shots + [(final, how, note)]
    except UserFacing:
        return plain
    except Exception as e:                               # noqa: BLE001
        log.info("the look afterwards was skipped: %s", e.__class__.__name__)
        return plain


def _has_addon(wf: dict) -> bool:
    """True when a 2.1 graph carries the explicit add-on (node "5" is only ever that)."""
    return (wf.get("5") or {}).get("class_type") == "LoraLoaderModelOnly"


def _editor_menu(v: dict) -> str:
    """Make's Editor menu (11-17): auto, qwen, qwen-explicit, qwen21, moss."""
    editor = str(v.get("editor") or "auto")
    if editor in ("flux", "klein"):                      # a phone build from before 11-17: FLUX klein is gone
        editor = "auto"
    if editor == "moss" and not _moss_edit_ready():
        editor = "auto"                                  # 12-19: the MOSS editor isn't on this computer
    return editor


def _pick_editor(v: dict, recipe_id: str | None, words: str) -> tuple[str, bool]:
    """(which editor changes a photo: "moss", "qwen21" or "qwen"; for "qwen", whether it is the explicit merge).
    `words` decide explicit only when neither the menu nor the chat model has said."""
    editor = _editor_menu(v)
    # 12-25: "edit_of" (the chat, on Auto) is what is being changed: "photo", or the maker that drew it. `recipe_id` is there
    # only the maker a NEW picture would get, and it sent an explicit edit of a photo to the MOSS editor.
    recipe_id = v.get("edit_of") or recipe_id
    # 12-19: MOSS-Image's own editor, for MOSS-Image / Kromoss pictures (Auto) or when picked (Editor "moss").
    if _moss_edit_ready() and (editor == "moss" or (editor == "auto" and recipe_id in ("moss", "kromoss"))):
        return "moss", False
    # Same model for making and editing: the 2.1 editor is picked by choice, or by "Auto" for a picture that was
    # made with 2.1 (so make -> edit never reloads). Every other Auto edit prefers 2511 / Rapid-AIO.
    # 11-28: but if the Qwen-Edit model isn't installed and 2.1 IS, an Auto (or plain/explicit Qwen) edit falls back
    # to 2.1 instead of failing with "needs a photo editor model" — so editing an uploaded photo actually works and
    # follows the instruction with whatever editor is here (and its compatible add-ons).
    if (editor == "qwen21" or (editor == "auto" and recipe_id == "qwen21")
            or (editor in ("auto", "qwen", "qwen-explicit")
                and not (_qwen_edit_ready() or _qwen_edit_ready(True)) and _qwen21_ready())):
        return "qwen21", False
    if editor == "qwen-explicit" and _qwen_edit_ready(True):
        return "qwen", True
    if editor == "qwen":
        return "qwen", False
    said = v.get("brain_explicit")
    return "qwen", bool(_qwen_edit_ready(True) and said if isinstance(said, bool) else _qwen_explicit(words, recipe_id))


def _create_pictures(r, v, w, h, count, seed, loras, photo, photo_name, mode, emit, cancel, status,
                     extra_names=(), recipe_id=None):
    recipe_id = recipe_id or _recipe_id(r)
    spot = v.get("spot_editor") if mode == "paint" else None
    if recipe_id != COMFY.last_recipe or spot or (photo_name and mode in ("edit", "reference")):   # 11-19: only when it
        status("Loading image model…")                                   # really loads (an edit uses the editor's)
    builder = r["builder"]
    own_explicit = recipe_id in QWEN_EXPLICIT_RECIPES
    if photo is not None and mode == "paint":
        if spot:
            kind, explicit = spot
            if kind == "qwen21":
                explicit = bool(_editor_loras(v, kind, explicit, recipe_id)[2])
            _timing(model=QWEN21_NAME if kind == "qwen21" else "MOSS-Image edit" if kind == "moss" else
                    "Qwen Rapid-AIO" if explicit else "Qwen Edit 2511", recipe=recipe_id,
                    editor="qwen-explicit" if kind == "qwen" and explicit else kind, explicit=explicit, mp=None,
                    steps={"qwen21": 8, "moss": 30}.get(kind, 4))
        else:
            _timing(model=r["name"], recipe=recipe_id, explicit=own_explicit, mp=None, steps=r["defaults"].get("steps"))
        _paint_picture(r, v, seed, loras, photo, v["mask"], emit, cancel)
        if spot:
            COMFY.last_recipe = None                     # the editor's models replaced the recipe's
        return
    prompt = v.get("prompt") or "high quality photo"
    # 11-22: an "edit" used to send only the bare instruction to a literal instruction-editor, which then ignored the
    # original make's requirements (the edit drifted from the original picture and showed no understanding of it).
    # The phone now sends the make's own words as base_prompt; fold them in as the scene to preserve,
    # then state the change, so the editor edits a picture it understands instead of guessing from a one-line delta.
    base_prompt = str(v.get("base_prompt") or "").strip()
    if base_prompt and str(v.get("image_mode")) == "edit":
        instr = str(v.get("prompt") or "").strip()
        prompt = f"{base_prompt}. Change: {instr}." if instr else base_prompt
    editor = _editor_menu(v)
    if v.get("camera") and photo_name and mode == "edit":
        _camera_picture(v, seed, photo, photo_name, editor, recipe_id, emit, cancel)
        return
    for i in range(count):
        s_i = (seed + i) % (2 ** 32)
        editing = bool(photo_name and mode in ("edit", "reference"))
        kind, explicit = _pick_editor(v, recipe_id, prompt) if editing else ("", False)
        use21, use_moss = kind == "qwen21", kind == "moss"
        if use_moss:
            eloras, etrig = _job_loras(v.get("loras"), "moss")
            mw, mh = _photo_size(photo, 1.0) if mode == "edit" else (w, h)
            eprompt, _ = _model_prompt_grammar("moss", _with_triggers(prompt, etrig), None)
            wf = _moss_edit_workflow(eprompt, "", [photo_name, *extra_names], mw, mh, s_i, loras=eloras)
            _timing(model="MOSS-Image edit", recipe=recipe_id, editor="moss", explicit=False, steps=30,
                    count=count, mp=mw * mh / 1e6)
        elif use21:
            if not _qwen21_ready():
                raise UserFacing("Qwen-Image 2.1 isn't all on your computer yet, so nothing was changed.")
            eloras, etrig = _job_loras(v.get("loras"), "qwen21")
            lora = _qwen21_explicit(v.get("explicit"), v.get("brain_explicit"), recipe_id)
            eprompt, _ = _model_prompt_grammar("qwen21", _with_triggers(prompt, etrig), None)
            wf = _qwen21_edit_workflow(eprompt, [photo_name, *extra_names], s_i, lora,
                                       loras=eloras, reference_size=(w, h) if mode == "reference" else None)
            budget = int(_tune("qwen21_edit_resolution", 1024))
            _timing(model=QWEN21_NAME, recipe=recipe_id, editor="qwen21", explicit=bool(lora), steps=8, count=count,
                    mp=(w * h / 1e6) if mode == "reference" else (None if budget else
                                                                  photo.size[0] * photo.size[1] / 1e6))
        elif editing:
            if not (explicit or _qwen_edit_ready()):
                raise UserFacing("Editing a photo needs a photo editor model on your computer.")
            qw, qh = _photo_size(photo) if mode == "edit" else (w, h)
            eloras, etrig = _job_loras(v.get("loras"), "qwen-edit", allow_explicit=explicit)   # plain editor: never 18+
            eprompt, _ = _model_prompt_grammar("qwen-edit", _with_triggers(prompt, etrig), None)
            wf = _qwen_edit_workflow(eprompt, [photo_name, *extra_names], s_i, qw, qh,
                                     explicit, loras=eloras)
            _timing(model="Qwen Rapid-AIO" if explicit else "Qwen Edit 2511", recipe=recipe_id,
                    editor="qwen-explicit" if explicit else "qwen", explicit=explicit, mp=qw * qh / 1e6, steps=4,
                    count=count)
        elif photo_name:
            pw, ph = _photo_size(photo)
            if builder == "qwen21":
                qprompt, qneg = _model_prompt_grammar("qwen21", prompt, v.get("negative") or "")
                wf = _qwen21_workflow(qprompt, pw, ph, s_i, v.get("cfg", 1.0), qneg or "",
                                      _qwen21_explicit(v.get("explicit"), v.get("brain_explicit"), recipe_id), loras,
                                      start=(photo_name, float(v.get("strength") or 0.6), pw, ph))
            else:
                wf = _recipe_workflow(r, v, pw, ph, s_i, loras)
                _start_from(wf, builder, photo_name, pw, ph, float(v.get("strength") or 0.6))
            _timing(model=r["name"], recipe=recipe_id, explicit=_has_addon(wf) or own_explicit, mp=pw * ph / 1e6,
                    steps=v.get("steps"), count=count)
        else:
            if builder == "qwen21":
                v = {**v, "base_recipe": recipe_id}
            wf = _recipe_workflow(r, v, w, h, s_i, loras)
            _timing(model=r["name"], recipe=recipe_id, explicit=_has_addon(wf) or own_explicit, mp=w * h / 1e6,
                    steps=v.get("steps"), count=count)
        # (a reference is a new picture that borrows from the photo, whatever draws it)
        came = "redrawn" if photo_name and not editing else "edited" if editing and mode == "edit" else "made"
        drew = _ran()
        part = lambda obj, i=i: emit({**obj, "v": round((i + obj["v"]) / count, 3)} if obj.get("t") == "progress"
                                     else obj)  # noqa: E731
        png = asyncio.run(_comfy_run(wf, part, cancel, previews=True))
        if cancel.is_set() or not png:
            return
        COMFY.last_recipe = None if editing else recipe_id   # an edit ran the editor's models, not the recipe's
        shots = [(png, v.get("how") or "", "")]
        if not photo_name and (v.get("check") is True or v.get("faces") is True):
            shots = _after_draw(r, v, png, s_i, loras, recipe_id, emit, cancel, status)   # 12-17: the look afterwards
            if cancel.is_set():
                return
        for shot, how, note in shots:
            emit({"t": "image", "v": base64.b64encode(shot).decode(), "seed": s_i, "index": i,
                  "recipe": recipe_id,                   # so a picture the phone adopts later can still be changed
                  "words": v.get("words") or "", "how": how, "note": note,
                  **({"origin": "edited", "tool": _ran()} if how == "checked" else {"origin": came, "tool": drew})})
    emit({"t": "progress", "v": 1.0})


@contextlib.asynccontextmanager
async def _comfy_forgets(s):
    """12-24: however a job ends (done, stopped, failed, timed out), ComfyUI's list of past jobs, which holds the words of
    the picture, is emptied and nothing stays in its output folder."""
    try:
        yield
    finally:
        async def tidy():
            try:
                async with s.post(f"http://127.0.0.1:{COMFY_PORT}/history", json={"clear": True}):
                    pass
            except Exception:                              # noqa: BLE001
                pass
            for f in [p for p in (COMFY_PRIVATE / "output").rglob("*") if p.is_file()]:
                try:
                    f.unlink()
                except OSError:
                    pass
        await asyncio.shield(tidy())


class _NoRawFrames(RuntimeError):
    """FRAMES_NODE didn't deliver. Its text is for the log: a fixed phrase or an error's class name."""


def _raw_frame(data: bytes, at: int):
    """(frames in all, frame number `at` as H x W x 3 uint8) from one FRAMES_EVENT message."""
    import numpy as np
    if len(data) > 20:
        i, n, w, h = struct.unpack_from(">4I", data, 4)
        if i == at < n and len(data) == 20 + w * h * 3:
            return n, np.frombuffer(data, np.uint8, offset=20).reshape(h, w, 3)
    raise _NoRawFrames("a frame arrived broken")


async def _comfy_run(workflow: dict, emit, cancel, previews: bool = False, frames: bool = False,
                     label: str = "Creating image…", audio: bool = False):
    """Queues one workflow, relays progress (and live previews when asked), returns the PNG bytes sent over the
    websocket. audio=True (songs): the saved audio file's bytes instead, read back and deleted from the output folder.
    A workflow that ends in FRAMES_NODE gives its frames as arrays instead of PNGs, or raises _NoRawFrames."""
    import uuid
    import aiohttp
    cid = uuid.uuid4().hex
    png = None
    pngs: list = []
    raw, count = next((k for k, x in workflow.items() if (x or {}).get("class_type") == FRAMES_NODE), None), 0
    last_preview = 0.0
    watch = _TimingWatch(workflow)                     # 11-17: seconds loading vs drawing, from ComfyUI's own events
    is21 = (workflow.get("4") or {}).get("class_type") == "QwenImage21Cache"
    async with aiohttp.ClientSession(headers={"X-Fixer-Key": COMFY.key}) as s, _comfy_forgets(s):
        async with s.ws_connect(f"ws://127.0.0.1:{COMFY_PORT}/ws?clientId={cid}", max_msg_size=0) as ws:
            async with s.post(f"http://127.0.0.1:{COMFY_PORT}/prompt",
                              json={"prompt": _addons_as_files(workflow), "client_id": cid}) as r:
                body = await r.json(content_type=None)
                if r.status != 200 or "prompt_id" not in body:
                    if raw is not None:
                        raise _NoRawFrames("the job was refused")
                    raise UserFacing("The picture engine refused the job: " + str(body.get("error", body))[:200])
                pid = body["prompt_id"]
            started = False
            deadline = time.monotonic() + (2400 if frames else 900)   # a video's first load reads ~34 GB
            while True:
                if time.monotonic() > deadline:
                    await s.post(f"http://127.0.0.1:{COMFY_PORT}/interrupt")
                    raise UserFacing("That took too long on your computer and was stopped.")
                if cancel.is_set():
                    await s.post(f"http://127.0.0.1:{COMFY_PORT}/interrupt")
                    return b""
                try:
                    msg = await ws.receive(timeout=1)
                except asyncio.TimeoutError:
                    continue
                if msg.type == aiohttp.WSMsgType.BINARY:
                    data = msg.data
                    kind = struct.unpack(">I", data[4:8])[0] if len(data) > 8 else 0
                    if raw is not None and data[:4] == struct.pack(">I", FRAMES_EVENT):
                        count, frame = _raw_frame(data, len(pngs))
                        pngs.append(frame)
                    elif kind == 2:                                                # PNG: the final picture
                        png = bytes(data[8:])
                        pngs.append(png)
                    elif kind == 1 and previews and time.monotonic() - last_preview > 0.4:   # JPEG: a live preview
                        last_preview = time.monotonic()
                        emit({"t": "preview", "v": base64.b64encode(bytes(data[8:])).decode()})
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    m = json.loads(msg.data)
                    d = m.get("data", {})
                    if d.get("prompt_id") not in (None, pid):
                        continue
                    watch.on(m["type"], d)
                    if m["type"] == "progress":
                        if not started:
                            started = True
                            emit({"t": "status", "v": label})
                        emit({"t": "progress", "v": round(d["value"] / max(1, d["max"]), 3), "node": d.get("node")})
                    elif m["type"] == "execution_error":
                        if raw is not None and str(d.get("node_id")) == raw:
                            raise _NoRawFrames(str(d.get("exception_type") or "its node failed")[:60])
                        if is21 and str(d.get("node_id")) == "2":
                            raise UserFacing("The Qwen-Image 2.1 text reader didn't load on your computer. "
                                             "Nothing was made.")
                        raise UserFacing("The picture engine failed: " + str(d.get("exception_message", ""))[:200])
                    elif m["type"] in ("execution_success",) or (m["type"] == "executing" and d.get("node") is None):
                        break
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    raise UserFacing("Lost the connection to the picture engine.")
        sound = b""
        if audio and not cancel.is_set():
            sound = await _comfy_audio_out(s, pid)
    if cancel.is_set():
        return [] if frames else b""
    watch.apply()
    if audio:
        if not sound:
            raise UserFacing("The song engine returned no song.")
        return sound
    if raw is not None:
        if not pngs or len(pngs) != count:
            raise _NoRawFrames("frames were missing")
        return pngs
    if not png:
        raise UserFacing("The picture engine returned no picture.")
    return pngs if frames else png


async def _comfy_audio_out(s, pid: str) -> bytes:
    """The audio file a finished prompt saved: read through /view, then deleted (nothing is kept on the computer)."""
    async with s.get(f"http://127.0.0.1:{COMFY_PORT}/history/{pid}") as r:
        hist = await r.json(content_type=None)
    data = b""
    for out in ((hist.get(pid) or {}).get("outputs") or {}).values():
        for a in out.get("audio") or []:
            fn, sub = a.get("filename") or "", a.get("subfolder") or ""
            if not fn:
                continue
            async with s.get(f"http://127.0.0.1:{COMFY_PORT}/view",
                             params={"filename": fn, "subfolder": sub, "type": a.get("type") or "output"}) as v:
                if v.status == 200 and not data:
                    data = await v.read()
            base = (COMFY_PRIVATE / "output").resolve()
            f = (base / sub / fn).resolve()
            if f.is_relative_to(base):
                f.unlink(missing_ok=True)
    return data


def _quietly(fn):
    try:
        fn()
    except Exception:
        pass


def job_comfy_image(p: dict, emit, cancel):
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    r = _picture_recipe(p)
    if r is None:
        raise UserFacing("No everyday picture model is on your computer, and 18+ is off." if p.get("safe") is True
                         else "No picture model is on your computer.")
    COMFY.ensure_current(status)                        # a freshly downloaded model, add-on, reader or LoRA shows up
    _room_for_pictures()                               # dense brain: the card goes to the picture; the MoE brain stays
    if _worker_alive():
        WORKER.stop()                                  # the diffusers helper holds graphics memory too
    w, h = _fit(int(p.get("width", 1024)), int(p.get("height", 1024)), int(p.get("longest", 1024)))
    if False and w * h > 1_100_000:                    # 12-19: was SDXL (removed)   # SDXL is trained near 1 MP; a chat picture may ask for more
        sc = (1_100_000 / (w * h)) ** 0.5
        w, h = int(w * sc), int(h * sc)
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big")) % (2 ** 32)
    rid = _recipe_id(r)
    aloras, atrig = _job_loras(None, r.get("lora_family"))     # chat pictures: only the family's always-on LoRAs
    flag = p.get("explicit") if isinstance(p.get("explicit"), bool) else None     # the brain's own call (new phones)
    v = {**r["defaults"], "prompt": _with_triggers(p.get("prompt"), atrig), "detail": "Off", "brain_explicit": flag,
         "words": str(p.get("prompt") or ""),           # 12-17: sent back with the picture: its running description
         "check": p.get("check") is True, "faces": p.get("faces") is True}
    v = _apply_left_out(r, v)                           # "no cars" also goes to 'Leave out' where the model has one
    wf = _recipe_workflow(r, v, w // 16 * 16, h // 16 * 16, seed, aloras)
    on = _has_addon(wf) or rid in QWEN_EXPLICIT_RECIPES
    _timing(model=r["name"], recipe=rid, explicit=on, mp=(w // 16 * 16) * (h // 16 * 16) / 1e6,
            steps=r["defaults"].get("steps"), count=1)
    if rid != COMFY.last_recipe:                       # 11-19: only when it really has to load something
        status("Loading image model…")
    png = asyncio.run(_comfy_run(wf, emit, cancel))
    if cancel.is_set() or not png:
        return
    COMFY.last_recipe = rid
    if v["check"] or v["faces"]:                       # 12-17: the look afterwards; the chat gets the finished one
        png = _after_draw(r, v, png, seed, aloras, rid, emit, cancel, status)[-1][0]
        if cancel.is_set():
            return
    emit({"t": "progress", "v": 1.0})
    emit({"t": "image", "v": base64.b64encode(png).decode(), "seed": seed, "recipe": rid, "explicit": on,
          "words": v["words"], "how": "", "tool": r["name"]})


def job_comfy_edit(p: dict, emit, cancel):
    """An instruction edit of a photo in ComfyUI: Qwen-Image 2.1 when the chat chose it, otherwise Qwen-Image-Edit
    2511 (or the Rapid-AIO merge for explicit edits). The phone's "remove" and painted edits crop a window around the
    marked area, send only that, and paste the result back softly, so this is a plain edit. The photo sits in
    ComfyUI's private input folder only for this job."""
    import uuid
    status = lambda s: emit({"t": "status", "v": s})  # noqa: E731
    want21 = p.get("model_choice") == "qwen21"
    want_moss = p.get("model_choice") in ("moss", "kromoss", "Comfy-Org/MOSS-Image", "lodestones/Kromoss") \
        and _moss_edit_ready()                                   # 12-19: a MOSS / Kromoss picture is edited by MOSS
    if want21 or want_moss:
        COMFY.ensure_current(status)
    else:
        COMFY.ensure(status)
    _room_for_pictures()
    if _worker_alive():
        WORKER.stop()
    start = _image_in(p["image"])
    longest = int(p.get("longest", 1024))
    name = f"fx_{uuid.uuid4().hex}.png"
    path = COMFY_PRIVATE / "input" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    start.save(path, format="PNG")
    seed = int(p.get("seed") or int.from_bytes(os.urandom(4), "big")) % (2 ** 32)
    words = p.get("prompt") or "improve the photo"
    flag = p.get("explicit") if isinstance(p.get("explicit"), bool) else None     # the brain's call; old phones: words
    COMFY.last_recipe = None                           # 11-19: the editor's models replace the last recipe's
    try:
        status("Loading image model…")
        if want_moss:
            aloras, atrig = _job_loras(None, "moss")
            pw, ph = _photo_size(start, min(2.0, max(0.25, longest * longest / 1_000_000)))
            wf = _moss_edit_workflow(_with_triggers(words, atrig), "", [name], pw, ph, seed, loras=aloras)
            _timing(model="MOSS-Image edit", recipe="moss", editor="moss", explicit=False, steps=30, count=1,
                    mp=pw * ph / 1e6)
            explicit = flag is True
        elif want21:
            if not _qwen21_ready():
                raise UserFacing("Qwen-Image 2.1 isn't all on your computer yet, so nothing was changed.")
            aloras, atrig = _job_loras(None, "qwen21")
            lora = _qwen21_explicit(None, flag)
            wf = _qwen21_edit_workflow(_with_triggers(words, atrig), [name], seed, lora, loras=aloras)
            budget = int(_tune("qwen21_edit_resolution", 1024))
            _timing(model=QWEN21_NAME, recipe="qwen21", editor="qwen21", explicit=bool(lora), steps=8, count=1,
                    mp=None if budget else start.size[0] * start.size[1] / 1e6)
            explicit = bool(lora)
        else:
            explicit = _qwen_edit_ready(True) and flag if isinstance(flag, bool) else _qwen_explicit(words)
            if not (explicit or _qwen_edit_ready()):
                raise UserFacing("Editing a photo needs a photo editor model on your computer.")
            pw, ph = _photo_size(start, min(2.0, max(0.25, longest * longest / 1_000_000)))
            aloras, atrig = _job_loras(None, "qwen-edit", allow_explicit=explicit)            # plain editor: never 18+
            wf = _qwen_edit_workflow(_with_triggers(words, atrig), [name], seed, pw, ph, explicit, loras=aloras)
            _timing(model="Qwen Rapid-AIO" if explicit else "Qwen Edit 2511",
                    editor="qwen-explicit" if explicit else "qwen", explicit=explicit, mp=pw * ph / 1e6, steps=4,
                    count=1)
        png = asyncio.run(_comfy_run(wf, emit, cancel))
    finally:
        path.unlink(missing_ok=True)
    if cancel.is_set() or not png:
        return
    emit({"t": "progress", "v": 1.0})
    emit({"t": "image", "v": base64.b64encode(png).decode(), "seed": seed, "explicit": explicit})


def _comfy_edits_ready() -> bool:
    return COMFY.available() and (_qwen_edit_ready() or _qwen_edit_ready(True) or _qwen21_ready() or _moss_edit_ready())


def _warmup_workflow(recipe: str) -> dict:
    """A 1-step 64x64 picture: makes ComfyUI read the recipe's models from disk into memory."""
    r = CREATE_RECIPES[recipe]
    if r.get("builder") == "qwen21":
        # No add-on; one short step (only the loaders matter: node "7" differs from a real job, the models do not).
        return _qwen21_workflow("warm-up", 64, 64, 0, sigmas="1.0, 0")
    return _recipe_workflow(r, {**r["defaults"], "prompt": "warm-up", "steps": 1, "detail": "Off"}, 64, 64, 0)


def job_comfy_warm(p: dict, emit, cancel):
    """The phone opened Fixer: get the chosen ComfyUI recipe's models into memory now, so the first picture doesn't
    wait for the disk. The chat model is left alone.
    11-19: this used to end with COMFY.free(), whose free_memory also emptied ComfyUI's RAM cache, so the warm-up
    threw away what it had just loaded. Now, beside a chat model that stays for pictures, the models simply stay put,
    as they do after a real picture; beside one that leaves the card they are unloaded from it."""
    model = RETIRED_PICTURE_IDS.get(p.get("model") or "", p.get("model") or "")
    recipe = COMFY_RECIPES.get(model)
    if p.get("model_choice") in CREATE_RECIPES:        # the picture model picked in Options
        recipe = p["model_choice"]
    if p.get("safe") is True and recipe in _adult_models():
        recipe = None                                  # 11-19: 18+ off -> never preload an 18+ model
    if recipe and _recipe_ready(CREATE_RECIPES[recipe]) and recipe not in COMFY.warmed and not cancel.is_set():
        COMFY.ensure_current()
        try:
            asyncio.run(_comfy_run(_warmup_workflow(recipe), lambda obj: None, cancel))
            done = not cancel.is_set()
        except Exception:
            done = False                               # a failed warm-up costs nothing: the picture loads as before
        COMFY.last_recipe = recipe if done else COMFY.last_recipe
        if done:
            COMFY.warmed.add(recipe)
        if _leaves_card(LAST_BRAIN):
            COMFY.unload_card()                        # off the card; what was read stays in RAM (12-25)
    emit({"t": "info", "warm": True})


def _warm_ups_aside(limit: float = 20) -> None:
    """A picture model being read ahead of time makes way for a chat model that has to load: there is one disk."""
    job = QUEUE.running() if "QUEUE" in globals() else None
    if job is None or not getattr(job, "hidden", False) or job.loop is None:
        return
    job.loop.call_soon_threadsafe(QUEUE.cancel, job, "replaced")
    end = time.monotonic() + limit                       # a file read can't be stopped midway
    while QUEUE.running() is job and time.monotonic() < end:
        time.sleep(0.1)


def _wait_for_the_card(repo: str, status, cancel) -> None:
    """12-23: a chat on a whole-card model that is not loaded, while a picture is being made: it can't load beside a picture under
    way, so the chat waits those few seconds instead of being refused. Never for a video (minutes): that is said."""
    memory = _parked(repo)                               # 12-25: it is back in seconds, so it is worth the wait too
    if not ((_shares_card(repo) or memory) and _card_busy(repo)) or (LLAMA.running() and LLAMA.repo == repo):
        return
    if memory and VIDEO_BUSY.is_set():
        return                                           # minutes: ensure says why at once
    _warm_ups_aside()
    if not _card_busy(repo):
        return                                           # it was only a warm-up: nothing to say
    status("Finishing another job first…")      # a picture, an edit, a voice being made: whatever has the card
    end = time.monotonic() + _tune("glimmer_wait_s", 90)
    while _card_busy(repo) and not VIDEO_BUSY.is_set() and not cancel.is_set() and time.monotonic() < end:
        time.sleep(0.25)


def job_brain_warm(p: dict, emit, cancel):
    """The phone opened Fixer: start the chat model now (6-9 s from memory), so the first message doesn't wait.
    11-17: this used to warm the PICTURE model on every app open; ComfyUI's cold start and model load (25-110 s)
    then sat in front of the first chat. Pictures warm when the Make tab opens ("for": "make")."""
    global LAST_BRAIN
    repo = _chat_model(p.get("brain") or LAST_BRAIN)
    LAST_BRAIN = repo or LAST_BRAIN                      # an enhance or a resume then uses the same one
    # 11-19: say at once whether the chat model is already up, before any load. A phone that hears anything but
    # "ready" answers on itself straight away instead of sitting behind this load (20-60 s cold), and switches back
    # to this computer when the closing frame below says "ready". Read without the lock: a load in progress holds it.
    choice = gguf_choice(repo) if _basalt_files(repo) else None

    def brain_state() -> str:
        if _basalt_files(repo) is None:
            return "off"                               # no model or no engine: nothing to be ready
        s = LLAMA.state()
        if s == "ready" and LLAMA.repo != repo:
            return "off"                               # another model is up: this one still has to load
        return s

    # 11-19: app open is ONE request: this first frame also carries the phone's config (was a separate "config"
    # call) and how many finished results are held for this phone (its inbox fetches the line only when > 0).
    phone = p.get("_phone")
    held = sum(1 for j in QUEUE.held() + [j for j in QUEUE.side if j.state == "running"] if j.state in ("ready", "running") and not j.hidden and (phone is None or j.phone == phone))
    emit({"t": "info", "brain_state": brain_state(), "config": _phone_config_for_send(), "held": held})
    if choice is not None and not LLAMA.paused_for and (_is_moe(repo) or not VIDEO_BUSY.is_set()):
        try:
            LLAMA.ensure(repo, choice, lambda s: None)
        except Exception:
            pass                                       # a failed warm-up costs nothing: the chat loads as before
    said = brain_state()
    emit({"t": "info", "warm": True, "brain_state": said})
    if said == "ready" and _tune("warm_pictures", 0) >= 1:       # only once the chat model is in: one disk
        try:
            last = COMFY.last_picture
            _warm_pictures(last if last and last not in _adult_models()
                           else _recipe_id(_picture_recipe({"safe": True}) or {}))
        except Exception as e:                         # noqa: BLE001
            log.info("picture warm-up skipped: %s", e.__class__.__name__)


def job_warm_skip(p: dict, emit, cancel):
    emit({"t": "info", "warm": False})


def job_warm(p: dict, emit, cancel):
    """(In the helper.) Loads the chosen diffusers picture model into RAM ahead of the first picture; it moves to
    the card only while drawing, so the chat model keeps its place."""
    repo = p.get("model")
    if _local_complete(repo):
        ENGINE.pipe(repo, "make", lambda s: None)      # only models already here: a warm-up never downloads
    emit({"t": "info", "warm": True})


def _schedule_uninstall(tmp_script: Path, task: str) -> None:
    """Runs the uninstaller as a one-off scheduled task: Task Scheduler starts it outside this server's job object,
    so it lives on when it stops the tray and this server, which it does first."""
    # A task's command is capped at 261 characters: a short launcher beside the copy carries the long arguments.
    launcher = tmp_script.with_name(f"fxu-{task[-8:]}.ps1")
    launcher.write_text(f"& '{tmp_script}' -HomeDir '{ROOT}' -Wait 5 -Task '{task}'\n"
                        f"Remove-Item -LiteralPath '{tmp_script}', $PSCommandPath -Force -ErrorAction SilentlyContinue\n",
                        encoding="utf-8")
    tr = f'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{launcher}"'
    for args in (["schtasks", "/Create", "/TN", task, "/TR", tr, "/SC", "ONCE", "/ST", "23:59", "/F"],
                 ["schtasks", "/Run", "/TN", task]):
        r = subprocess.run(args, capture_output=True, text=True, timeout=30, creationflags=0x08000000)
        if r.returncode != 0:
            raise UserFacing("Windows wouldn't start the uninstaller: " + (r.stderr or r.stdout).strip()[:200])


def job_uninstall(p: dict, emit, cancel):
    """11-20 (one convenient action deletes both ends when Fixer is no longer wanted): the phone's "Remove
    Fixer everywhere". A clean wipe of this computer's side, nothing kept (uninstall.ps1): it answers first, then the
    uninstaller stops everything and deletes the install. Only with the phone's explicit confirmation word."""
    if p.get("confirm") != "remove-everything":
        raise UserFacing("Not confirmed.")
    src = ROOT / "uninstall.ps1"
    if not src.is_file():
        raise UserFacing("This computer's Fixer Desktop is too old to remove itself. Update it, or delete "
                         f"{ROOT} by hand.")
    tag = secrets.token_hex(4)
    tmp = WINDOWS_TEMP / f"fixer-uninstall-{tag}.ps1"
    shutil.copyfile(src, tmp)
    _schedule_uninstall(tmp, f"FixerUninstall-{tag}")
    log.warning("uninstall requested by a paired phone; the uninstaller starts in 5 s")
    emit({"t": "info", "uninstalling": True, "home": str(ROOT)})


def _clear_log() -> bool:
    """server.log emptied. The tray writes what this server prints, so what is under way is let through first."""
    try:
        if sys.stderr:
            sys.stderr.flush()
    except Exception:                                    # noqa: BLE001
        pass
    time.sleep(0.5)
    for _ in range(5):
        try:
            with open(ROOT / "server.log", "r+b") as f:
                f.truncate(0)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.2)
    return False


def job_forget(p: dict, emit, cancel):
    """The phone wiped its history: drop everything this PC holds in memory about it. The chat model keeps the last
    conversation in its prompt cache for as long as it runs, and the helper holds the last photo's job; stopping
    both releases it. What was written to disk (sealed records of code work, marks, the log) goes too. Runs at once, even
    mid-job (ending that job is the point)."""
    answers = _stop_answers()                          # 12-25: every record is dead, every answer told to stop
    LLAMA.stop()
    end = time.monotonic() + 20                        # their threads end before the erasing: none writes again after it
    for _, e in answers:
        e["done"].wait(max(0.0, end - time.monotonic()))
    MEMORY.empty("stopped")
    ENGINE.unload()                                    # also ends the helper process
    COMFY.stop()                                       # and ComfyUI, with its private folder; it restarts on next use
    SHELF.clear()                                      # pictures, frames and files the chat could refer back to
    with CARRY_LOCK:
        CARRY.clear()                                  # answers waiting to go on, with their conversation
    MADE.clear()                                       # what pictures were described as
    SPEED.clear()                                      # how long answers took
    THOUGHTS.clear()                                   # and the chat model's thinking behind earlier answers
    with ROOM_LOCK:
        ROOMS.clear()                                  # which mode each chat was in
        MODE_LEVELS.clear()
    EFFORT_READ.clear()
    SERVED.clear()
    DREW.clear()
    sealed_gone = brain_memory.RECORDS.disk.forget_all()   # and what is on disk of them, under the phone's key
    voices_gone = _forget_voices()                     # made voices, their masters and recordings, takes that wait
    unread_kept = not fixer_self.forget_reading()      # 12-25: what chats read of its own code, and their notes
    records = fixer_self.forget_records()             # 12-25: hand-over files, request text, marks, approval requests
    projects_gone, projects_stay = fixer_work.forget_all()   # the sealed modes' code projects; the ordinary mode's stay
    fixer_code.forget(None)
    fetched_gone = fixer_links.forget(None) & fixer_term.forget(None) & fixer_fetch.forget(None) & fixer_place.forget(None) & fixer_yes.forget(None)      # files from the web that were not put anywhere, open questions
    TIMINGS.clear()                                    # the speed numbers hold no words, but "nothing is held" means nothing
    for f in (SCAN_MEMORY, SCAN_MEMORY.with_suffix(".tmp")):   # 12-21: what video scans learned from corrections
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass
    erased = ["the chat model's memory of your conversations",
              "the computer's record of your chats",
              "the casebook",
              "what video scans learned from your corrections",
              "pictures, frames and files the chat was holding for you",
              "the picture and video engine, with any photo, prompt or result it held",
              "its private temporary folder",
              "the line of pictures and videos, and any finished results it was holding",
              "work that went on by itself: its plans, notes and reports"]
    reading = "what the chat read of its own code, and its notes about it"
    erased.append(reading)
    held = "hand-over files and request text of changes to Fixer's code"
    marks = "the list of chats that read outside things, and an open approval request"
    erased += [x for x in (held, marks) if x not in records and not (x == held and "the request text in update records" in records)]
    # Then check, rather than assume: nothing running that could hold a conversation, the private folder gone.
    left = ([reading] if unread_kept else []) + records
    if any(not e["done"].is_set() for _, e in answers):
        left.append("an answer that is still stopping")
    if not sealed_gone:
        for x in ("the computer's record of your chats", "the casebook"):
            erased.remove(x)
            left.append(x)
    (erased if voices_gone else left).append("voices you made, with their recordings")
    (erased if KEPT.forget_chats(None) else left).append("skills saved in your other modes")
    (erased if fetched_gone else left).append("files fetched from the web that were not put anywhere yet")
    if not projects_gone:
        left.append("code projects of your other modes, or records of work that went on by itself")
        erased.remove("work that went on by itself: its plans, notes and reports")
    elif projects_stay:                                  # (not "left": he deletes a project by name)
        erased.append(f"code projects of your other modes ({projects_stay} in Default stay)")
    if LLAMA.alive():
        left.append("the chat model is still running")
    if _worker_alive():
        left.append("the picture helper is still running")
    if COMFY.running():
        left.append("the picture engine is still running")
    if COMFY_PRIVATE.exists() and any(COMFY_PRIVATE.rglob("*")):
        left.append("files in the private temporary folder")
    if SCAN_MEMORY.exists():
        left.append("what video scans learned from your corrections")
    if QUEUE.has_work():                               # (QUEUE.clear() ran on the loop just before this)
        left.append("work still in the line")
    if unread_kept:
        erased.remove(reading)
    if _clear_log():                                   # last: the steps above write to it
        erased.append("the log")
    else:
        left.append("the log")
    emit({"t": "info", "forgot": True, "erased": erased, "left": left})


# ---------------------------------------------------------------- LoRA library (add-ons)
# An add-on is called "<clean-name>-<sha8>.safetensors" everywhere here and on the phone; its details are in
# COMFY_LORAS/library.json. 12-24: its file has a random name instead (sec.addon_file finds it), and ComfyUI is only ever
# told that one (_addons_as_files). All of
# this runs on the PC; the phone only ever sees results. Nothing about a search (words, links, thumbnails) is written
# to disk, links are never logged, and the Civitai key is sent only to civitai.com / civitai.red.

LORA_UA = "Fixer/1.0"                                   # Cloudflare rejects Python's default agent
LORA_MAX_BYTES = 2 * 1024 ** 3
SAFE_HEADER_MAX = 16 * 1024 * 1024
LORA_LOCK = threading.Lock()                            # one download at a time, off the picture queue
CIVITAI_API = "https://civitai.com/api/v1"
CIVITAI_TOKEN = ROOT / "civitai_token"
LORA_FAMILIES = ("moss", "krea2", "qwen21", "qwen-edit", "wan22")     # 12-19: SDXL and Chroma removed
LORA_CIVITAI_BASE = {                                   # family -> Civitai baseModel labels (a superset per engine, so the
    "moss": ["MOSS-Image", "Moss Image", "Kromoss"],       # 12-19: Kromoss is a MOSS-Image-Base finetune
    "krea2": ["Krea 2", "Krea-2", "Krea2"],
    "qwen21": ["Qwen", "Qwen 2.1"], "qwen-edit": ["Qwen", "Qwen 2.1"],   # Civitai labels Qwen LoRAs both ways
    "wan22": ["Wan Video 2.2 I2V-A14B", "Wan Video 2.2 T2V-A14B"],   # the 14B experts; the 5B model is not installed
}
LORA_WARN_RELATED = "Made for a related model, may look wrong."
LORA_NO_FIT = "This add-on doesn't fit any model on your computer."
LORA_WAN_5B = "This add-on was made for a smaller Wan video model that isn't on this computer."


def _civitai_token() -> str:
    try:
        return (sec.read_text(CIVITAI_TOKEN) or "").strip()   # sealed, or a legacy plaintext file
    except Exception:                                    # noqa: BLE001
        return ""


def _is_civitai_host(host: str) -> bool:
    h = (host or "").lower()
    return h in ("civitai.com", "civitai.red") or h.endswith(".civitai.com") or h.endswith(".civitai.red")


def _lora_headers(url: str) -> dict:
    import urllib.parse
    h = {"User-Agent": LORA_UA}
    tok = _civitai_token()
    if tok and _is_civitai_host(urllib.parse.urlsplit(url).hostname or ""):   # key only to Civitai, never a redirect host
        h["Authorization"] = f"Bearer {tok}"
    if (urllib.parse.urlsplit(url).hostname or "").lower() == "huggingface.co" and os.environ.get("HF_TOKEN"):     # the same: only there
        h["Authorization"] = f"Bearer {os.environ['HF_TOKEN']}"
    return h


def _public_host(host: str) -> None:
    """Refuse a host that resolves to a non-public address (SSRF guard)."""
    import ipaddress
    import socket
    if not host:
        raise UserFacing("That link has no address.")
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception as e:                               # noqa: BLE001
        raise UserFacing("Couldn't resolve that address.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified):
            raise UserFacing("That link points inside a private network and was refused.")


def _open_checked(url: str, timeout: float = 60, max_redirects: int = 6, headers: dict | None = None, data: bytes | None = None, method: str = "",
                  watch=None):
    """An https GET with every redirect re-checked: scheme https only, host must be public (looked up here for the words, and
    again at the connection itself, so the address that was checked is the one connected to), a key only on its own
    site. `headers`: more of them (Range). `method`: a request of a connection he added (fixer_links.py), with `data`: never
    redirected, with no key but the one in `headers`, and a refusal has what the site said in `body`. Returns the response for the
    caller to read. `watch`: called with the socket once it is connected, before anything is sent; it may raise. Raises UserFacing on
    any refusal, with the site's number for it in `code`."""
    import http.client
    import urllib.error
    import urllib.parse
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):            # don't auto-follow: a 3xx surfaces as HTTPError below
            return None

    class _Watched(http.client.HTTPSConnection):
        def connect(self):
            super().connect()
            watch(self.sock)

    class _Handler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(_Watched, req, context=self._context)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect, *([_Handler] if watch else []))
    seen = 0
    while True:
        p = urllib.parse.urlsplit(url)
        if p.scheme != "https":
            raise UserFacing("Only secure (https) links are allowed.")
        _public_host(p.hostname or "")
        own = {"User-Agent": LORA_UA} if method else _lora_headers(url)
        req = urllib.request.Request(url, data=data, headers={**(headers or {}), **own}, method=method or "GET")
        try:
            with _SongNetGuard():
                return opener.open(req, timeout=timeout)     # 2xx
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location")
                e.close()
                if method:
                    raise UserFacing("That address sends on to another one, which a connection never follows.") from None
                if not loc or seen >= max_redirects:
                    raise UserFacing("That link redirected too many times.") from None
                url = urllib.parse.urljoin(url, loc)
                seen += 1
                continue
            body = b""
            if method:
                try:
                    body = e.read(65536)
                except (OSError, ValueError):            # (ValueError: closed already)
                    pass
            e.close()
            if e.code in (401, 403) and _is_civitai_host(p.hostname or ""):
                raise UserFacing("A free Civitai key is needed for this one. Add one in Settings; it stays on your "
                                 "computer.") from None
            refused = UserFacing(f"That link returned an error ({e.code}).")
            refused.code, refused.body = e.code, body
            raise refused from None
        except (urllib.error.URLError, OSError) as e:
            if isinstance(e, _PrivatePeer) or isinstance(getattr(e, "reason", None), _PrivatePeer):
                raise UserFacing("That link points inside a private network and was refused.") from None
            raise UserFacing("Couldn't reach that link.") from e


def _api_json(url: str, timeout: float = 30):
    r = _open_checked(url, timeout=timeout)
    try:
        return json.loads(r.read(SAFE_HEADER_MAX) or b"null")
    finally:
        r.close()


def _api_text(url: str, timeout: float = 30, limit: int = 2_000_000) -> str:
    r = _open_checked(url, timeout=timeout)
    try:
        return r.read(limit).decode("utf-8", "replace")
    finally:
        r.close()


def _clean_lora_name(name: str) -> str:
    """A file-system-safe stem: no path separators, no leading dots, so a name can never leave the folder."""
    base = re.sub(r"\.safetensors$", "", (name or "").strip(), flags=re.I)
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-._")
    return (base or "lora")[:60]


def _lora_path(fn) -> Path | None:
    """COMFY_LORAS / fn for a file name that came from the phone, or None when it is not a plain add-on file name:
    a bare '<name>.safetensors' (no folders, '..', drive, colon or absolute path) whose resolved parent is the add-on
    folder itself. Every place that joins a phone-supplied name to the folder goes through this."""
    if not isinstance(fn, str) or not fn or fn != fn.strip() or not fn.lower().endswith(".safetensors"):
        return None
    if any(c in fn for c in "/\\:\0") or ".." in fn or Path(fn).is_absolute() or Path(fn).name != fn:
        return None
    try:
        if (COMFY_LORAS / fn).resolve().parent != COMFY_LORAS.resolve():
            return None
        f = sec.addon_file(COMFY_LORAS, fn)
    except (OSError, ValueError):
        return None
    return f


def _lora_lib() -> dict:
    try:
        d = json.loads(sec.read_text(COMFY_LORAS / "library.json") or "null")
        return d if isinstance(d, dict) else {}          # missing file / wrong shape: an empty library, never None
    except Exception:                                    # noqa: BLE001
        return {}


LIB_LOCK = threading.RLock()                            # 31: held for each library.json read-change-write, in every writer
                                                        # (jobs run on executor threads). Held only for that short step,
                                                        # never across a download, a ComfyUI stop or an await. Lock order:
                                                        # LORA_LOCK first, then this one.


def _lora_lib_for_update() -> dict:
    """The library for a read-change-write, to be called inside LIB_LOCK. Unlike _lora_lib it does not turn an
    unreadable file into {}: a file that exists but can't be unsealed or parsed is refused, so the change is not
    written over it as an empty library. A missing or empty file is a fresh library."""
    try:
        return sec.load_json_object(COMFY_LORAS / "library.json")
    except sec.ConfigUnreadable as e:
        log.warning("add-on list can't be read: %s", e)
        raise UserFacing("The list of your add-ons couldn't be read, so nothing was changed. On the PC, run "
                         "\"python pair.py --reset library\" in the Fixer folder: it renames the old list (kept, not "
                         "deleted) and starts an empty one, then add your add-ons again.") from e


def _lora_lib_write(lib: dict) -> None:
    _ensure_lora_store()
    sec.write_text(COMFY_LORAS / "library.json", json.dumps(lib))   # sealed at rest (DPAPI)


# ----- Roles & macros (11-21) ------------------------------------------------------------------------------------
# A phone-editable macros.json maps named ROLES (realism, skin-detail, undress-helper, ...) to a
# LoRA file + strength, and user MACROS bundle prompt/negative/LoRAs/settings. A feature asks for a ROLE instead of
# naming a file, so the owner can reassign any add-on from Settings with no code change. Read fresh like library.json;
# a missing or corrupt file falls back to a built-in default so startup never breaks and nothing is ever auto-written.
MACROS_FILE = ROOT / "macros.json"
BUILTIN_ROLES = ("realism", "skin-detail", "undress-helper")
RETIRED_ROLES = ("qwen-explicit-addon",)                 # no longer offered; one in a saved file still works (_qwen21_lora)
EXPLICIT_ROLES = ("undress-helper", "qwen-explicit-addon")


def _macros_defaults() -> dict:
    """What a fresh install sees before anything is saved: every built-in role present but unset."""
    return {"roles": {r: {"file": "", "strength": 1.0, "enabled": False} for r in BUILTIN_ROLES}, "macros": []}


def _macros() -> dict:
    """macros.json as {roles, macros}, read fresh every use. Absent or corrupt -> built-in defaults (never raises,
    never writes). Missing sections are filled so callers index safely."""
    try:
        data = json.loads(sec.read_text(MACROS_FILE) or "null")
        if not isinstance(data, dict):
            raise ValueError
    except Exception:                                    # noqa: BLE001  (absent / corrupt -> defaults)
        return _macros_defaults()
    d = _macros_defaults()
    if isinstance(data.get("roles"), dict):
        d["roles"].update({k: v for k, v in data["roles"].items() if isinstance(v, dict)})
    if isinstance(data.get("macros"), list):
        d["macros"] = [m for m in data["macros"] if isinstance(m, dict)]
    return d


def _macros_write(data: dict) -> None:
    """Atomic write (tmp + replace), like _lora_lib_write."""
    sec.write_text(MACROS_FILE, json.dumps(data, indent=2, ensure_ascii=False))   # sealed at rest (DPAPI)


def _role_lora(name: str) -> tuple[str, float] | None:
    """(file, strength) assigned to a role, or None when it is unset/disabled or its file is gone from the library.
    Silent None is the fail-safe for cosmetic roles; a caller that must be loud (the explicit add-on) checks itself."""
    r = (_macros().get("roles") or {}).get(name)
    if not isinstance(r, dict) or not r.get("enabled"):
        return None
    fn = str(r.get("file") or "")
    f = _lora_path(fn)
    if f is None or not (fn in (_lora_lib() or {}) or f.is_file()):
        return None
    return (fn, max(0.0, min(2.0, float(r.get("strength", 1.0)))))


def _macro_loras(macro: dict) -> list[tuple[str, float]]:
    """A macro's LoRA stack as (file, strength): {role:...} refs resolved through _role_lora, {file,strength} refs
    taken directly; unresolved refs dropped, files deduped (first strength wins)."""
    out: list[tuple[str, float]] = []
    seen: set[str] = set()
    for item in (macro.get("loras") or []):
        if not isinstance(item, dict):
            continue
        if item.get("role"):
            got = _role_lora(str(item["role"]))
            if got is None:
                continue
            fn, st = got
        elif item.get("file"):
            fn = str(item["file"])
            st = max(0.0, min(2.0, float(item.get("strength", 1.0))))
        else:
            continue
        if fn in seen:
            continue
        seen.add(fn)
        out.append((fn, st))
    return out


def _lora_is_explicit(fn: str, e: dict | None) -> bool:
    """Is this add-on 18+? The owner's own mark wins ("explicit", the per-LoRA toggle they flip to show/hide); so an
    add-on is auto-hidden by default when 18+ is off and can be flipped visible any time. Otherwise it's guessed from
    Civitai's NSFW flag ("nsfw", recorded when added or looked up since) or explicit words in its name/file/triggers."""
    e = e or {}
    if isinstance(e.get("explicit"), bool):
        return e["explicit"]
    if e.get("nsfw") is True:
        return True
    if e.get("source") == "civitai" and "nsfw" not in e:
        return True                                      # not looked up yet: counted as 18+ until it is (fail safe)
    words = " ".join([str(e.get("name") or ""), fn, *[str(t) for t in (e.get("triggers") or [])]])
    words = re.sub(r"[_\-.]+", " ", words)
    return _words_explicit(words) if e.get("nsfw") is False else _name_is_explicit(words)


def _macro_is_explicit(m: dict, lib: dict, roles: dict) -> bool:
    """Is this macro 18+? Its own switch, else an 18+ add-on or role in it, or the words of its name and prompt."""
    if m.get("explicit"):
        return True
    for it in (m.get("loras") or []):
        if not isinstance(it, dict):
            continue
        role = str(it.get("role") or "")
        fn = str(((roles.get(role) or {}) if role else it).get("file") or "")
        if role in EXPLICIT_ROLES or (fn and _lora_is_explicit(fn, lib.get(fn))):
            return True
    return _name_is_explicit(re.sub(r"[_\-.]+", " ", f"{m.get('name') or ''} {m.get('prompt_add') or ''}"))


def _macros_for_phone() -> dict:
    """The roles and macros, each macro with "adult": the phone lists those only where 18+ is on."""
    doc, lib = _macros(), _lora_lib() or {}
    doc["macros"] = [{**m, "adult": _macro_is_explicit(m, lib, doc["roles"])} for m in doc["macros"]]
    return doc


def _lora_entries() -> list[dict]:
    """The library: one row per .safetensors file. A file with no record is listed with family 'unknown'."""
    lib = _lora_lib()
    out = []
    for fn in sec.addons(COMFY_LORAS):
        e = lib.get(fn)
        if e:
            out.append({"file": fn, "name": e.get("name") or fn, "family": e.get("family") or "unknown",
                        "triggers": e.get("triggers") or [], "strength": e.get("strength", 1.0),
                        "always_on": bool(e.get("always_on")), "pair": e.get("pair"), "role": e.get("role"),
                        "source": e.get("source", ""), "size": e.get("size") or sec.addon_file(COMFY_LORAS, fn).stat().st_size,
                        "explicit": _lora_is_explicit(fn, e)})
        else:
            out.append({"file": fn, "name": re.sub(r"\.safetensors$", "", fn), "family": "unknown", "triggers": [],
                        "strength": 1.0, "always_on": False, "pair": None, "role": None, "source": "",
                        "size": sec.addon_file(COMFY_LORAS, fn).stat().st_size, "explicit": _lora_is_explicit(fn, None)})
    return out


_NSFW_LOOKUP_BUSY = threading.Lock()


def _lora_nsfw_backfill(limit: int = 40) -> None:
    """11-19: add-ons added from Civitai before the 18+ mark existed get Civitai's NSFW flag, looked up once each, in
    the background (off the phone's request). Never raises; one that can't be looked up is tried again next time."""
    if not _NSFW_LOOKUP_BUSY.acquire(blocking=False):
        return
    try:
        todo = [(fn, e) for fn, e in _lora_lib().items()
                if e.get("source") == "civitai" and "nsfw" not in e
                and re.match(r"civitai:\d*@\d+$", str(e.get("source_id") or ""))][:limit]
        found = {}
        for fn, e in todo:
            version = str(e["source_id"]).split("@", 1)[1]
            try:
                v = _api_json(f"{CIVITAI_API}/model-versions/{version}", timeout=15)
                found[fn] = bool((v.get("model") or {}).get("nsfw"))
            except Exception:                            # noqa: BLE001 - offline, removed from Civitai: try later
                continue
        if not found or not LORA_LOCK.acquire(timeout=30):
            return
        try:
            with LIB_LOCK:
                lib = _lora_lib_for_update()             # fresh read: the lookups above took a while
                for fn, flag in found.items():
                    if isinstance(lib.get(fn), dict):
                        lib[fn]["nsfw"] = flag
                _lora_lib_write(lib)
        finally:
            LORA_LOCK.release()
    except Exception as e:                               # noqa: BLE001
        log.warning("add-on NSFW lookup failed: %s", e.__class__.__name__)
    finally:
        _NSFW_LOOKUP_BUSY.release()


def _family_model_name(family: str) -> str:
    for r in CREATE_RECIPES.values():
        if r.get("lora_family") == family:
            return r["name"]
    return {"qwen-edit": "Qwen photo edits", "wan22": "Wan 2.2 video"}.get(family, family)


def _cap_pairs(picked: list, limit: int = 4) -> list:
    """Keep add-ons in order while they fit `limit`: a video pair (both files) weighs 2 and is never split, anything
    else weighs 1. One that does not fit is left out and the walk goes on. `picked` is [(file, strength, entry)]."""
    kept, total, done = [], 0, set()
    for item in picked:
        pid = item[2].get("pair")
        if pid:
            if pid in done:
                continue
            done.add(pid)
            group = [x for x in picked if x[2].get("pair") == pid]
            weight = 2
        else:
            group, weight = [item], 1
        if total + weight <= limit:
            kept.extend(group)
            total += weight
    return kept


def _job_loras(requested, family, extra_always_on: bool = True, allow_explicit: bool | None = None):
    """The LoRAs to use for a job of `family`, plus their trigger words. `requested` is the phone's list
    ([{name, strength}] or file names). Keeps installed LoRAs of the right family (plus 'unknown' ones the user
    chose), adds the family's always-on LoRAs, caps a job at 4 and strength at 0-2. Returns (loras, triggers):
    loras is [(file, strength)] for a picture/edit, or [(high, low, strength)] pairs for wan22 video."""
    if not family:
        return ([], [])
    lib = {e["file"]: e for e in _lora_entries()}
    want, strengths, trig_over = [], {}, {}
    for item in requested or []:
        if isinstance(item, dict):
            nm, st = item.get("name") or item.get("file"), item.get("strength")
            if nm in lib and isinstance(item.get("triggers"), list):   # the phone edited this add-on's words:
                trig_over[nm] = [str(t) for t in item["triggers"] if str(t).strip()]   # use exactly these (may be none)
        else:
            nm, st = item, None
        if nm in lib:
            want.append(nm)
            if st is not None:
                strengths[nm] = st
    picked, seen = [], set()

    # 11-19: no 18+ add-ons with 18+ off on the phone, nor ever on an everyday model (Qwen-Image 2.1, the plain
    # editor: a caller passes allow_explicit=False for those, or True for the explicit editor).
    if allow_explicit is None:
        allow_explicit = not (family == "qwen21" and "qwen21" not in _adult_models())
    safe = getattr(_TL, "safe", False) or not allow_explicit

    def add(fn):
        if fn in seen or fn not in lib:
            return
        seen.add(fn)
        e = lib[fn]
        if safe and e.get("explicit"):
            return
        s = max(0.0, min(2.0, float(strengths.get(fn, e.get("strength", 1.0)))))
        picked.append((fn, s, e))
    for fn in want:                                      # the user's chosen ones, of this family or unknown
        if lib[fn].get("family") in (family, "unknown"):
            add(fn)
            pid = lib[fn].get("pair")
            if pid:                                      # the phone names one file of a video pair: use both
                for other, e in lib.items():
                    if other != fn and e.get("pair") == pid:
                        if fn in strengths:
                            strengths.setdefault(other, strengths[fn])
                        add(other)
    if extra_always_on:
        for fn, e in lib.items():
            if e.get("always_on") and e.get("family") == family:
                add(fn)
    picked = _cap_pairs(picked, int(_tune("lora_cap", 4)))
    triggers: list[str] = []
    for fn, _, e in picked:
        for t in (trig_over[fn] if fn in trig_over else (e.get("triggers") or [])):
            if t and t not in triggers:
                triggers.append(t)
    if family == "wan22":
        pairs, bypair = [], {}
        for fn, s, e in picked:
            pid = e.get("pair")
            if not pid:
                pairs.append((fn, fn, s))                # a single-file Wan LoRA loads on both experts
                continue
            d = bypair.setdefault(pid, {"high": None, "low": None, "strength": s})
            role = e.get("role")
            if role == "high" or (role not in ("high", "low") and d["high"] is None):
                d["high"] = fn
            else:
                d["low"] = fn
            d["strength"] = s
        for d in bypair.values():
            pairs.append((d["high"], d["low"], d["strength"]))
        return pairs, triggers
    return [(fn, s) for fn, s, _ in picked], triggers


def _with_triggers(prompt: str, triggers: list) -> str:
    """Add each trigger word to the prompt unless it is already there (case-insensitive)."""
    p = (prompt or "").strip()
    low = p.lower()
    extra = [t for t in (triggers or []) if t and t.lower() not in low]
    if not extra:
        return p or prompt or ""
    return (p.rstrip(".") + ((". " if p else "") + ", ".join(extra))).strip()


def _header_is_qwen21(header: dict | None) -> bool:
    """True only when a parsed safetensors header positively says Qwen-Image 2.1."""
    if not isinstance(header, dict):
        return False
    meta = header.get("__metadata__", {})
    meta = meta if isinstance(meta, dict) else {}
    kj = " ".join(k for k in header if k != "__metadata__").lower()
    arch = str(meta.get("modelspec.architecture") or "").lower()
    base = str(meta.get("ss_base_model_version") or "").lower()
    return bool("qwen-image-2.1/lora" in kj or "qwen_image_21" in kj or "qwen-image-2.1" in arch
                or ("2.1" in base and "qwen" in base))


def _read_lora_header(path: Path) -> dict | None:
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n <= 0 or n > SAFE_HEADER_MAX:
                return None
            h = json.loads(f.read(n).decode("utf-8"))
        return h if isinstance(h, dict) else None
    except Exception:                                    # noqa: BLE001
        return None


def _resort_qwen_loras() -> None:
    """Add-ons saved before the 2.1 check worked were all filed as qwen-edit. Look once at each one's file and move
    it to qwen21 on positive evidence only. Changes nothing but family and family_checked; never raises."""
    if not LORA_LOCK.acquire(blocking=False):
        return
    try:
        with LIB_LOCK:                                   # 31: read, change, write as one step
            lib = _lora_lib_for_update()
            changed = False
            for fn, e in lib.items():
                if not isinstance(e, dict) or e.get("family") != "qwen-edit" or "family_checked" in e:
                    continue
                path = sec.addon_file(COMFY_LORAS, fn)
                if not path.is_file():
                    continue
                if _header_is_qwen21(_read_lora_header(path)):
                    e["family"] = "qwen21"
                e["family_checked"] = True
                changed = True
            if changed:
                _lora_lib_write(lib)
    except Exception:                                    # noqa: BLE001
        pass
    finally:
        LORA_LOCK.release()


def _resolve_family(label: str, header: dict | None) -> tuple[str | None, str | None]:
    """(family, warning) from a source label then the file header (metadata, then key names), in that order.
    (None, reason) when it doesn't fit any model here; (None, None) when it stays unknown and the card must ask."""
    meta = (header or {}).get("__metadata__", {}) if isinstance(header, dict) else {}
    keys = [k for k in (header or {}) if k != "__metadata__"]
    kj = " ".join(keys).lower()
    arch = str(meta.get("modelspec.architecture") or "").lower()
    base = str(meta.get("ss_base_model_version") or "").lower()
    qwen21_file = _header_is_qwen21(header)
    L = (label or "").strip().lower()
    if L:
        if L in ("sdxl 1.0", "chroma") or L in ("pony", "illustrious", "noobai"):
            return None, LORA_NO_FIT                     # 12-19: SDXL and Chroma models removed
        if "moss" in L:
            return "moss", None
        if "krea" in L and "2" in L:
            return "krea2", None
        if "wan" in L and "2.2" in L:
            if "5b" in L:
                return None, LORA_WAN_5B
            return "wan22", None
        if "qwen" in L:
            return ("qwen21", None) if ("2.1" in L or qwen21_file) else ("qwen-edit", None)
        return None, LORA_NO_FIT
    if "qwen-image-2.1/lora" in kj or "qwen_image_21" in kj:
        return "qwen21", None
    if any(k.startswith("diffusion_model.blocks.") and ".cross_attn" in k for k in keys):
        return "wan22", None
    if (any(s in kj for s in ("lora_unet_input_blocks", "lora_te1_", "lora_te2_")) or "sdxl" in arch
            or "sdxl" in base or "xl-base" in base or "chroma" in arch or "chroma" in base):
        return None, LORA_NO_FIT                         # 12-19: SDXL and Chroma models removed
    if "moss" in arch or "moss" in base:
        return "moss", None
    if "krea2" in arch.replace("-", "").replace(" ", "") or "krea2" in base.replace("-", "").replace(" ", ""):
        return "krea2", None
    if "qwen" in arch or "qwen" in base:
        return ("qwen21" if ("2.1" in base or "2.1" in arch) else "qwen-edit"), None
    if "wan" in arch or "wan" in base:
        return "wan22", None
    return None, None


def _wan_role(name: str) -> str | None:
    n = (name or "").lower()
    if "high" in n or re.search(r"(?:^|[^a-z])(?:hn|h)(?:[^a-z]|$)", n):
        return "high"
    if "low" in n or re.search(r"(?:^|[^a-z])(?:ln|l)(?:[^a-z]|$)", n):
        return "low"
    return None


def _stream_lora(url: str, dest: Path, emit, cancel, max_bytes: int = LORA_MAX_BYTES, opened=None):
    """Download a safetensors file to `dest`, parsing and validating its header as it arrives. Returns
    (header dict, sha256 hex, size). Raises UserFacing on anything that isn't a safetensors file within the limits."""
    import hashlib
    r = (opened or _open_checked)(url)
    try:
        cl = r.headers.get("Content-Length")
        if cl and int(cl) > max_bytes:
            r.close()                                    # not yet inside the try/finally below
            raise UserFacing("That add-on is too large (over 2 GB).")
    except (TypeError, ValueError):
        pass
    h = hashlib.sha256()
    head = bytearray()
    header = None
    head_len = 8
    total = None
    try:
        total = int(r.headers.get("Content-Length") or 0) or None
    except (TypeError, ValueError):
        total = None
    got, last = 0, 0.0
    try:
        with open(dest, "wb") as f:
            while True:
                if cancel.is_set():
                    raise UserFacing("Stopped.")
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > max_bytes:
                    raise UserFacing("That add-on is too large (over 2 GB).")
                h.update(chunk)
                f.write(chunk)
                if header is None:
                    head += chunk
                    if len(head) >= 8:
                        n = struct.unpack("<Q", bytes(head[:8]))[0]
                        if n <= 0 or n > SAFE_HEADER_MAX:
                            raise UserFacing("That file isn't a valid safetensors add-on.")
                        if len(head) >= 8 + n:
                            try:
                                header = json.loads(bytes(head[8:8 + n]).decode("utf-8"))
                            except Exception as e:       # noqa: BLE001
                                raise UserFacing("That file isn't a valid safetensors add-on.") from e
                            if not isinstance(header, dict):   # 'null' or a list: reject now, don't keep buffering
                                raise UserFacing("That file isn't a valid safetensors add-on.")
                            head_len = 8 + n
                now = time.monotonic()
                if total and now - last > 0.3:
                    last = now
                    emit({"t": "progress", "v": round(min(0.99, got / total), 3)})
    finally:
        r.close()
    if header is None:
        raise UserFacing("That file isn't a valid safetensors add-on.")
    if total and got != total:                           # the connection closed early: a cut-off file looks fine up front
        raise UserFacing("The download stopped before it finished. Please try again.")
    try:                                                 # the header says where the last tensor ends: the file must reach it
        end = max([int(v["data_offsets"][1]) for k, v in header.items()
                   if k != "__metadata__" and isinstance(v, dict) and v.get("data_offsets")] or [0])
    except (TypeError, ValueError, KeyError, IndexError):
        end = 0
    if got < head_len + end:
        raise UserFacing("The download stopped before it finished. Please try again.")
    return header, h.hexdigest(), got


def _parse_lora_link(link: str) -> dict:
    """A pasted link / urn / search-result id -> a source descriptor. Raises UserFacing on an unusable one."""
    import urllib.parse
    s = (link or "").strip()
    m = re.match(r"urn:air:[^:]*:[^:]*:civitai:(\d+)@(\d+)", s, re.I) or re.match(r"civitai:(\d+)@(\d+)$", s)
    if m:
        return {"kind": "civitai_version", "model": m.group(1), "version": m.group(2)}
    m = re.match(r"hf:(.+)$", s)
    if m:
        return {"kind": "hf_repo", "repo": m.group(1)}
    p = urllib.parse.urlsplit(s if "://" in s else "https://" + s)
    host, path = (p.hostname or "").lower(), p.path or ""
    qs = urllib.parse.parse_qs(p.query or "")
    if _is_civitai_host(host):
        m = re.search(r"/api/download/models/(\d+)", path) or re.search(r"/model-versions/(\d+)", path)
        if m:
            return {"kind": "civitai_version", "version": m.group(1)}
        m = re.search(r"/models/(\d+)", path)
        if m:
            return {"kind": "civitai_model", "model": m.group(1), "version": (qs.get("modelVersionId") or [None])[0]}
    if host in ("huggingface.co", "www.huggingface.co"):
        m = re.search(r"/([^/]+/[^/]+)/(?:blob|resolve)/[^/]+/(.+\.safetensors)$", path)
        if m:
            rev = re.search(r"/(?:blob|resolve)/([^/]+)/", path).group(1)   # the branch / tag / commit in the link
            return {"kind": "hf_file", "repo": m.group(1), "file": m.group(2), "rev": rev}
        m = re.match(r"/([^/]+/[^/]+)/?$", path)
        if m:
            return {"kind": "hf_repo", "repo": m.group(1)}
    if p.scheme in ("http", "https") and path.lower().endswith(".safetensors"):
        return {"kind": "direct", "url": "https://" + s.split("://", 1)[-1] if "://" in s else "https://" + s}
    if p.scheme in ("http", "https") and ("." in host):
        return {"kind": "page", "url": "https://" + s.split("://", 1)[-1] if "://" in s else "https://" + s}
    raise UserFacing("That doesn't look like a link to an add-on.")


def _civitai_file_rows(files: list) -> list[dict]:
    rows = []
    for f in files or []:
        if not str(f.get("name", "")).lower().endswith(".safetensors"):
            continue
        rows.append({"name": f.get("name"), "url": f.get("downloadUrl"),
                     "size": int((f.get("sizeKB") or 0) * 1024),
                     "sha256": str((f.get("hashes") or {}).get("SHA256") or "").lower(),
                     "pickle": f.get("pickleScanResult"), "virus": f.get("virusScanResult")})
    return rows


def _suggested_strength(text: str) -> float | None:
    """Best-effort guess at a LoRA's suggested weight, pulled from its Civitai description. Civitai has no
    structured field for this, so creators write it in free text -- this scans for it and is never
    authoritative. Returns a value in 0.1..2.0 rounded to the slider's 0.05 step, or None when nothing
    convincing is found. Looks for the <lora:name:0.8> prompt syntax first (the most reliable signal), then a
    number sitting next to the words "weight" or "strength"."""
    if not text:
        return None
    import html as _html
    raw = _html.unescape(str(text))                            # entities decoded; <lora:...> tags still intact
    t = re.sub(r"<[^>]+>", " ", raw)                           # tags stripped, for the keyword scans below

    def snap(x) -> float | None:
        try:
            v = float(x)
        except (TypeError, ValueError):
            return None
        return round(round(v / 0.05) * 0.05, 2) if 0.1 <= v <= 2.0 else None

    num = r"([012](?:\.\d+)?)"                                  # 0.x / 1.x / 2(.0); first digit capped so steps/CFG don't match
    kw = r"(?:recommended\s+|suggested\s+)?(?:lora\s+)?(?:weight|strength)"
    # 1) explicit prompt syntax, e.g. <lora:someStyle:0.8> -- scanned on raw text, before tags are stripped
    for m in re.finditer(rf"<lora:[^:>\s]+:\s*{num}\s*>", raw, re.I):
        v = snap(m.group(1))
        if v is not None:
            return v
    # 2) a range next to the keyword, e.g. "weight 0.6-0.8" or "0.6 to 0.8 strength" -> midpoint
    for pat in (rf"{kw}\D{{0,14}}{num}\s*(?:-|–|—|to)\s*{num}",
                rf"{num}\s*(?:-|–|—|to)\s*{num}\D{{0,14}}{kw}"):
        m = re.search(pat, t, re.I)
        if m:
            a, b = snap(m.group(1)), snap(m.group(2))
            if a is not None and b is not None:
                return round(round((a + b) / 2 / 0.05) * 0.05, 2)
    # 3) a single number next to the keyword, e.g. "weight: 0.8", "strength of 0.7", "0.8 weight"
    for pat in (rf"{kw}\D{{0,14}}{num}", rf"{num}\s*{kw}"):
        m = re.search(pat, t, re.I)
        if m:
            v = snap(m.group(1))
            if v is not None:
                return v
    return None


def _civitai_description(model_id: str, v: dict) -> str:
    """The free text where a suggested weight might live: the version notes, plus the model's own description
    (one extra read, guarded -- a failure here must never break an add)."""
    parts = [str(v.get("description") or "")]
    try:
        if model_id:
            parts.append(str(_api_json(f"{CIVITAI_API}/models/{model_id}").get("description") or ""))
    except Exception:
        pass
    return "\n".join(parts)


def _civitai_model(model_id: str) -> dict:
    """The model's own record (description, stats, creator, tags). Guarded — a failure must never break a lookup."""
    try:
        return _api_json(f"{CIVITAI_API}/models/{model_id}") if model_id else {}
    except Exception:                                    # noqa: BLE001
        return {}


def _civitai_text(html: str, cap: int = 2000) -> str:
    """A Civitai description (HTML) as plain text: block tags -> newlines, <li> -> '- ', the rest stripped, blank
    runs collapsed, length capped. Untrusted creator text — the phone must show it as plain text, never as markup."""
    import html as _htmlmod
    s = re.sub(r"(?i)<br\s*/?>", "\n", html or "")
    s = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = _htmlmod.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", s).strip()
    return (s[:cap].rstrip() + "…") if len(s) > cap else s


def _civitai_gallery(images: list, safe: bool, cap: int = 12) -> list:
    """Example images for the card: url, size, BlurHash placeholder and nsfw level. In safe mode only PG images
    (nsfwLevel <= 1) are kept, matching the existing thumbnail filter. Per-image generation meta is not in this
    payload (a separate withMeta call), so it is omitted here."""
    out = []
    for im in (images or []):
        if not isinstance(im, dict) or not im.get("url"):
            continue
        lvl = int(im.get("nsfwLevel") or 0)
        if safe and lvl > 1:
            continue
        out.append({"url": im["url"], "w": im.get("width"), "h": im.get("height"),
                    "nsfw_level": lvl, "hash": im.get("hash")})
        if len(out) >= cap:
            break
    return out


def _plan_from_descriptor(d: dict) -> dict:
    """A source descriptor -> a download plan {source, source_id, name, base, triggers, files:[...]} or a
    {choices:[...]} when the user must pick one of several files."""
    import urllib.parse
    k = d["kind"]
    if k in ("civitai_version", "civitai_model"):
        version = d.get("version")
        model = d.get("model")
        if k == "civitai_model" and not version:
            m = _api_json(f"{CIVITAI_API}/models/{model}")
            version = str(((m.get("modelVersions") or [{}])[0]).get("id") or "")
        v = _api_json(f"{CIVITAI_API}/model-versions/{version}")
        model = model or str(v.get("modelId") or "")
        rows = _civitai_file_rows(v.get("files"))
        if not rows:
            raise UserFacing("That add-on has no safetensors file.")
        name = (v.get("model") or {}).get("name") or v.get("name") or f"civitai-{version}"
        mj = _civitai_model(model)                       # 11-21: one guarded read, reused for description + card fields
        desc_raw = "\n".join([str(v.get("description") or ""), str(mj.get("description") or "")])
        st = mj.get("stats") or {}
        return {"source": "civitai", "source_id": f"civitai:{model}@{version}", "name": name,
                "nsfw": bool((v.get("model") or {}).get("nsfw")),      # 11-19: Civitai's own 18+ flag
                "base": v.get("baseModel", ""), "triggers": v.get("trainedWords") or [], "files": rows,
                "strength": _suggested_strength(desc_raw),
                "images": v.get("images") or [], "version": v.get("name") or "", "description": desc_raw,
                "url": f"https://civitai.com/models/{model}" if model else "",
                "rating": {"up": int(st.get("thumbsUpCount") or 0), "down": int(st.get("thumbsDownCount") or 0),
                           "downloads": int(st.get("downloadCount") or 0)},
                "creator": (mj.get("creator") or {}).get("username") or "",
                "tags": [str(t) for t in (mj.get("tags") or [])][:12]}
    if k in ("hf_repo", "hf_file"):
        repo = d["repo"]
        rev = urllib.parse.quote(urllib.parse.unquote(str(d.get("rev") or "main")), safe="")    # a link to a pinned version downloads that version
        if k == "hf_file":
            files = [d["file"]]
        else:
            info = _api_json(f"https://huggingface.co/api/models/{urllib.parse.quote(repo)}")
            files = [s["rfilename"] for s in (info.get("siblings") or [])
                     if str(s.get("rfilename", "")).lower().endswith(".safetensors")]
            if not files:
                raise UserFacing("That page has no safetensors add-on.")
            if len(files) > 1:
                return {"choices": files, "repo": repo, "source": "hf"}
        rows = [{"name": f.split("/")[-1],
                 "url": f"https://huggingface.co/{repo}/resolve/{rev}/" + urllib.parse.quote(f),
                 "size": None, "sha256": "", "pickle": None, "virus": None} for f in files]
        return {"source": "hf", "source_id": f"hf:{repo}", "name": repo.split("/")[-1], "base": "",
                "triggers": [], "files": rows}
    if k == "direct":
        url = d["url"]
        nm = urllib.parse.unquote(urllib.parse.urlsplit(url).path.split("/")[-1]) or "lora.safetensors"
        return {"source": "link", "source_id": url, "name": re.sub(r"\.safetensors$", "", nm, flags=re.I),
                "base": "", "triggers": [], "files": [{"name": nm, "url": url, "size": None, "sha256": "",
                                                       "pickle": None, "virus": None}]}
    if k == "page":
        html = _api_text(d["url"])
        links = list(dict.fromkeys(re.findall(r'https://[^\s"\'<>]+\.safetensors', html)))
        if not links:
            raise UserFacing("No add-on file was found on that page.")
        if len(links) > 1:
            return {"choices": [l.split("/")[-1] for l in links], "links": links, "source": "link"}
        return _plan_from_descriptor({"kind": "direct", "url": links[0]})
    raise UserFacing("That doesn't look like a link to an add-on.")


def job_lora_key(p: dict, emit, cancel):
    """Saves (or clears) the Civitai key. Never returns it."""
    key = str(p.get("key") or "").strip()
    if key:
        sec.write_text(CIVITAI_TOKEN, key)               # sealed at rest (DPAPI)
    else:
        CIVITAI_TOKEN.unlink(missing_ok=True)
    emit({"t": "info", "civitai_key": bool(key)})


def job_lora_list(p: dict, emit, cancel):
    _resort_qwen_loras()
    threading.Thread(target=_lora_nsfw_backfill, daemon=True, name="lora-nsfw").start()   # 11-19, once per add-on
    emit({"t": "info", "library": _lora_entries(), "civitai_key": bool(_civitai_token())})


def job_lora_set(p: dict, emit, cancel):
    """Change strength, always_on or family for one file (and, for a pair, both halves)."""
    fn = str(p.get("file") or "")
    f = _lora_path(fn)                                   # the phone's name: a bare add-on file name only
    if f is None:
        raise UserFacing("That add-on isn't on your computer.")
    with LIB_LOCK:                                       # 31: a fresh read, the change and the write as one step
        lib = _lora_lib_for_update()
        if fn not in lib and not f.is_file():
            raise UserFacing("That add-on isn't on your computer.")
        e = lib.get(fn) or {"name": re.sub(r"\.safetensors$", "", fn), "family": "unknown", "triggers": [],
                            "strength": 1.0, "always_on": False, "pair": None, "role": None, "source": "", "source_id": "",
                            "sha256": "", "size": f.stat().st_size}
        if "strength" in p:
            try:
                st = float(p["strength"]) if p["strength"] is not None else 1.0   # a strength of 0 is real (add-on off)
            except (TypeError, ValueError):
                st = 1.0
            e["strength"] = max(0.0, min(2.0, st))
        if "always_on" in p:
            e["always_on"] = bool(p.get("always_on"))
        if "family" in p and p.get("family") in LORA_FAMILIES:
            e["family"] = p["family"]
            e["family_checked"] = True                   # chosen by hand: the Qwen re-sort leaves it alone
        if isinstance(p.get("explicit"), bool):          # 11-19: the owner's own 18+ mark beats any guess
            e["explicit"] = p["explicit"]
        lib[fn] = e
        pair = e.get("pair")
        if pair:                                         # keep both halves of a Wan pair in step
            for k, v in lib.items():
                if v.get("pair") == pair and k != fn:
                    for field in ("strength", "always_on", "family", "explicit"):
                        if field in p:
                            v[field] = e[field]
        _lora_lib_write(lib)
    emit({"t": "info", "library": _lora_entries()})


def job_macros_get(p: dict, emit, cancel):
    """The role map + macros (read fresh), plus the LoRA library so the phone can offer choices."""
    emit({"t": "info", "macros": _macros_for_phone(), "library": _lora_entries()})


def job_macros_set(p: dict, emit, cancel):
    """Replace the whole roles/macros document (the phone sends its full edited copy). Validates that every named
    file is on the computer and strengths are in range, and that macro ids are unique; writes atomically and echoes
    the stored copy back. Mirrors job_lora_set's shape."""
    roles_in, macros_in = p.get("roles"), p.get("macros")
    if not isinstance(roles_in, dict) or not isinstance(macros_in, list):
        raise UserFacing("That didn't look like a valid roles/macros document.")
    lib = _lora_lib() or {}

    def known(fn: str) -> bool:
        return _lora_path(fn) is not None and (fn in lib or _lora_path(fn).is_file())

    stored = {str(x.get("id") or "").strip(): x for x in (_macros().get("macros") or [])}   # the copy on disk now

    roles = {}
    for name, r in roles_in.items():
        if not isinstance(r, dict):
            continue
        fn = str(r.get("file") or "")
        if fn and not known(fn):
            fn = ""                                       # 11-21: a role pointing at a LoRA that isn't installed must
                                                          # NOT block saving macros (the built-in explicit role defaults
                                                          # to a file the owner may never have downloaded) -- unset it.
        roles[str(name)] = {"file": fn, "strength": max(0.0, min(2.0, float(r.get("strength", 1.0)))),
                            "enabled": bool(r.get("enabled")) and bool(fn)}
    macros, seen_ids = [], set()
    for m in macros_in:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip()
        if not mid or mid in seen_ids:
            raise UserFacing("Each macro needs its own name.")
        seen_ids.add(mid)
        old = stored.get(mid)
        had = {str(x.get("file")) for x in ((old or {}).get("loras") or []) if isinstance(x, dict) and x.get("file")}
        loras = []
        for it in (m.get("loras") or []):
            if not isinstance(it, dict):
                continue
            if it.get("role"):
                loras.append({"role": str(it["role"])})
            elif it.get("file"):
                if not known(str(it["file"])) and str(it["file"]) not in had:
                    continue                              # 11-21: drop a NEWLY added add-on that isn't installed rather
                                                          # than refusing the whole save; one the macro already had stays
                                                          # (it may just be removed or not installed yet).
                loras.append({"file": str(it["file"]), "strength": max(0.0, min(2.0, float(it.get("strength", 1.0))))})
        macros.append({**(old or {}),                     # keep keys the phone does not edit (the Realism macro's tuning)
                       "id": mid, "name": str(m.get("name") or mid),
                       "prompt_add": str(m.get("prompt_add") or ""), "negative_add": str(m.get("negative_add") or ""),
                       "loras": loras, "settings": m.get("settings") if isinstance(m.get("settings"), dict) else {},
                       "model": (str(m["model"]) if m.get("model") else None), "explicit": bool(m.get("explicit")),
                       "pinned": bool(m.get("pinned"))})   # 11-22: one-tap favourite in Make
    _macros_write({"roles": roles, "macros": macros})
    emit({"t": "info", "macros": _macros_for_phone(), "library": _lora_entries()})


def job_describe_photo(p: dict, emit, cancel):
    """"Match this photo": a photo in -> the prompt that would redraw it. The image is downscaled on the computer
    before it reaches the vision brain, to stay within its context window."""
    b64 = p.get("image")
    if not isinstance(b64, str) or not b64:
        raise UserFacing("No photo to match.")
    try:
        img = _image_in(b64)
    except Exception:                                    # noqa: BLE001
        raise UserFacing("That photo couldn't be read.")
    px = max(256, min(2048, int(_tune("describe_image_px", 1280))))
    img.thumbnail((px, px))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    emit({"t": "status", "v": "Looking at your photo…"})
    parsed, note = describe_photo(base64.b64encode(buf.getvalue()).decode(), p.get("safe") is True, cancel)
    if parsed is None:
        raise UserFacing(note or "The photo couldn't be described.")
    emit({"t": "info", "described": parsed})


def job_lora_remove(p: dict, emit, cancel):
    """Delete add-ons (each file, or a whole pair) and their library entries. "file" removes one; 12-19: "files"
    removes many in one request (the phone's Manage add-ons screen), with one library write at the end."""
    names = [str(x) for x in (p.get("files") or []) if str(x)] or [str(p.get("file") or "")]
    if not names or any(_lora_path(fn) is None for fn in names):   # the phone's names: bare add-on file names only
        raise UserFacing("That add-on isn't on your computer." if len(names) == 1 else
                         "One of those add-ons isn't on your computer, so nothing was removed.")
    with LIB_LOCK:                                       # an unreadable library refuses here, BEFORE any file is deleted.
        lib = _lora_lib_for_update()                     # No LORA_LOCK: removing while another add-on downloads is allowed;
                                                         # a row left for a file deleted under an add is never listed (_lora_entries)
    targets: list[str] = []
    for fn in names:
        pair = (lib.get(fn) or {}).get("pair")           # only to find the pair; entries are removed from a fresh read below
        for t in ([k for k, v in lib.items() if v.get("pair") == pair] if pair else []) + [fn]:
            if t not in targets:
                targets.append(t)
    freed, stopped = 0, False
    for t in targets:                                # files first, outside the library lock (COMFY.stop can take a while)
        if cancel.is_set():
            break
        f = _lora_path(t)
        if f is None or not f.is_file():
            continue
        size = f.stat().st_size
        try:
            f.unlink()
        except PermissionError:
            if not stopped:                          # ComfyUI may hold the file open on Windows; release it
                COMFY.stop()
                stopped = True
            f.unlink(missing_ok=True)
        sec.addon_gone(COMFY_LORAS, t)
        freed += size
    with LIB_LOCK:                                   # 31: drop the entries from a fresh read, so a concurrent edit stays
        lib = _lora_lib_for_update()
        for t in targets:
            if _lora_path(t) is None or not _lora_path(t).is_file():
                lib.pop(t, None)                     # only entries whose file is really gone (a stop part-way keeps the rest)
        _lora_lib_write(lib)
    COMFY.warmed.clear()
    emit({"t": "info", "removed": names[0] if len(names) == 1 else names, "count": len(names),
          "freed_gb": round(freed / 1024 ** 3, 2), "library": _lora_entries()})

def job_lora_search(p: dict, emit, cancel):
    """Browse Civitai or Hugging Face for LoRAs that fit `family`. Nothing is kept on disk."""
    import urllib.parse
    source = str(p.get("source") or "civitai").lower()
    family = str(p.get("family") or "")
    query = str(p.get("query") or "").strip()
    cursor = p.get("cursor")
    if source == "hf":
        base = {"sdxl": "stabilityai/stable-diffusion-xl-base-1.0"}.get(family)
        params = [("filter", "lora"), ("limit", "20"), ("sort", "downloads"), ("direction", "-1")]
        if base:
            params.append(("filter", f"base_model:adapter:{base}"))
        if query:
            params.append(("search", query))
        elif not base:
            params.append(("search", family))
        data = _api_json("https://huggingface.co/api/models?" + urllib.parse.urlencode(params))
        items = [{"source": "hf", "source_id": f"hf:{m.get('id')}", "name": m.get("id", ""),
                  "downloads": m.get("downloads"), "thumb": None, "triggers": []} for m in (data or [])
                 if not (p.get("safe") is True and _words_explicit(re.sub(r"[_\-./]+", " ", m.get("id") or "")))]
        emit({"t": "info", "loras": items, "cursor": None})
        return
    # Engine-scoped: browse AND typed search both stay inside the model family's Civitai base models, so a search on
    # Chroma returns Chroma add-ons, not Juggernaut. `families` (optional list from the phone) widens the scope to
    # several engines at once; it defaults to the one in use. The strict title `query` is kept broad by a tag fallback.
    fams = [f for f in (p.get("families") or [family]) if f in LORA_FAMILIES] or ([family] if family else [])
    bases, seen = [], set()
    for f in fams:
        for b in LORA_CIVITAI_BASE.get(f, []):
            if b not in seen:
                seen.add(b)
                bases.append(b)
    famset = set(fams)
    # Discovery facets (all optional, safe defaults): how to order, over what window, and a Civitai category tag.
    sort = {"popular": "Most Downloaded", "rated": "Highest Rated", "new": "Newest"}.get(
        str(p.get("sort") or "popular"), "Most Downloaded")
    period = {"day": "Day", "week": "Week", "month": "Month", "year": "Year",
              "all": "AllTime"}.get(str(p.get("period") or "").lower())
    category = str(p.get("category") or "").strip()        # a Civitai tag to browse (e.g. "character", "style")

    def _fits(base: str) -> bool:                          # which chosen engine a result belongs to (for a badge)
        f = _resolve_family(base or "", None)[0]
        if f in famset:
            return True
        return bool(f and f.startswith("qwen") and any(x.startswith("qwen") for x in famset))

    safe = p.get("safe") is True                         # 11-19: 18+ off on the phone -> no NSFW results or previews

    def _page(mode: str, term: str, cur) -> dict:
        params = [("types", "LORA"), ("types", "LoCon"), ("types", "DoRA"),   # 11-21: LoCon/DoRA were invisible before
                  ("nsfw", "false" if safe else "true"), ("limit", "20"), ("sort", sort)]
        if period:
            params.append(("period", period))              # a window turns a sort into "trending this week/month"
        if term:
            params.append((mode, term))                    # "query" matches the title, "tag" matches the concept
        if cur:
            params.append(("cursor", str(cur)))
        for b in bases:                                    # always scope to the chosen engine(s)
            params.append(("baseModels", b))
        return _api_json(f"{CIVITAI_API}/models?" + urllib.parse.urlencode(params))

    def _rows(data: dict) -> list:
        out = []
        for m in data.get("items", []):
            if safe and m.get("nsfw"):
                continue
            v = (m.get("modelVersions") or [{}])[0]
            rows = _civitai_file_rows(v.get("files"))
            if not rows:
                continue
            thumb = next((im.get("url") for im in (v.get("images") or [])
                          if im.get("url") and not (safe and (im.get("nsfwLevel") or 0) > 1)), None)
            base = v.get("baseModel", "")
            out.append({"source": "civitai", "source_id": f"civitai:{m.get('id')}@{v.get('id')}",
                        "name": m.get("name", ""), "base": base, "fits": _fits(base),
                        "size_mb": round(sum(r["size"] for r in rows) / 1024 ** 2, 1),
                        "downloads": (m.get("stats") or {}).get("downloadCount"),
                        "thumb": thumb, "triggers": v.get("trainedWords") or []})
        return out

    # The cursor carries the search mode across "load more", so a tag browse/fallback keeps paging as a tag search.
    mode, real_cursor = "query", cursor
    if isinstance(cursor, str) and cursor.startswith("tag::"):
        mode, real_cursor = "tag", cursor[5:]
    if mode == "tag":
        term = query or category                           # whichever drove this tag page (recomputed on load-more)
    elif query:
        term = query
    elif category:                                         # a category with no words is a tag browse
        mode, term = "tag", category
    else:
        term = ""                                          # nothing typed: just the engine's most-popular
    data = _page(mode, term, real_cursor)
    items = _rows(data)
    # A typed title search that finds nothing on the first page is retried as a concept tag (loose, like the website).
    if query and mode == "query" and not items and not real_cursor:
        mode, data = "tag", _page("tag", query, None)
        items = _rows(data)
    items.sort(key=lambda it: 0 if it.get("fits") else 1)  # family-appropriate first; the add step still checks fit
    next_cursor = (data.get("metadata") or {}).get("nextCursor")
    if next_cursor and mode == "tag":
        next_cursor = f"tag::{next_cursor}"
    emit({"t": "info", "loras": items, "cursor": next_cursor})


def job_lora_thumb(p: dict, emit, cancel):
    """Fetch a preview image through the PC and return a JPEG (kept in memory only). 11-21: `max` (128..1600) sets the
    longest side for a bigger preview or a gallery image; the default 256 keeps older phones' small thumbnails."""
    from PIL import Image
    url = str(p.get("url") or "")
    if not url:
        raise UserFacing("No preview to show.")
    try:
        mx = max(128, min(1600, int(p.get("max") or 256)))
    except (TypeError, ValueError):
        mx = 256
    r = _open_checked(url, timeout=20)
    try:
        raw = r.read((16 if mx >= 640 else 8) * 1024 * 1024)
    finally:
        r.close()
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((mx, mx), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88 if mx >= 640 else 85)
    emit({"t": "info", "thumb": base64.b64encode(buf.getvalue()).decode()})


def job_lora_inspect(p: dict, emit, cancel):
    """A link or a search result -> the confirmation card (name, size, which model it fits, triggers, warnings)."""
    d = _parse_lora_link(str(p.get("link") or p.get("source_id") or ""))
    plan = _plan_from_descriptor(d)
    if "choices" in plan:
        emit({"t": "info", "choices": plan["choices"], "repo": plan.get("repo"), "links": plan.get("links")})
        return
    fam, warn = _resolve_family(plan.get("base", ""), None)
    size = sum((f.get("size") or 0) for f in plan["files"])
    safe = p.get("safe") is True                         # 11-21: a safe-mode card hides R+ example images
    emit({"t": "info", "card": {
        "name": plan["name"], "source": plan["source"], "source_id": plan["source_id"],
        "size_mb": round(size / 1024 ** 2, 1) if size else None,
        "family": fam, "fits": _family_model_name(fam) if fam else None,
        "triggers": plan.get("triggers") or [], "files": [f["name"] for f in plan["files"]],
        "warning": warn, "needs_pick": fam is None and warn is None,
        # 11-21: richer discovery — old phone builds ignore these keys
        "description": _civitai_text(plan.get("description") or ""), "version": plan.get("version") or "",
        "gallery": _civitai_gallery(plan.get("images"), safe), "rating": plan.get("rating"),
        "creator": plan.get("creator"), "tags": plan.get("tags") or [], "url": plan.get("url"),
        "strength": plan.get("strength")}})


def _addons_covered() -> bool:
    """May add-ons have random file names? Only when going back to an older version can undo it."""
    return sec._AVAILABLE and sec.recovery_knows(ROOT, 4)


def _addons_away(names: list) -> None:
    """Takes back add-ons that were just put in place."""
    for name in names:
        sec.addon_file(COMFY_LORAS, name).unlink(missing_ok=True)
        sec.addon_gone(COMFY_LORAS, name)


def _addons_as_files(workflow: dict) -> dict:
    """The workflow with each of my add-ons under its file's name, which is all ComfyUI knows. Others stay as they are."""
    out = {}
    for k, n in workflow.items():
        name = ((n or {}).get("inputs") or {}).get("lora_name")
        if isinstance(name, str):
            n = {**n, "inputs": {**n["inputs"], "lora_name": sec.addon_file(COMFY_LORAS, name).name}}
        out[k] = n
    return out


def job_lora_add(p: dict, emit, cancel, plan: dict | None = None, opened=None):
    """Download and install a LoRA. One at a time (its own lock), off the picture queue, streaming progress. `plan`, `opened`: one that
    was fetched already (_HandsEnv.add_on)."""
    with LORA_LOCK:
        plan = plan or _plan_from_descriptor(_parse_lora_link(str(p.get("link") or p.get("source_id") or "")))
        if "choices" in plan:
            raise UserFacing("That page has several files — choose one first.")
        files = plan["files"]
        if _resolve_family(plan.get("base", ""), None)[1] == LORA_WAN_5B:
            raise UserFacing(LORA_WAN_5B)
        picked = str(p.get("family") or "")              # the model the user chose on the card, if any
        is_pair = picked == "wan22" and len(files) >= 2
        if not is_pair and len(files) > 1:
            files = files[:1]
        if is_pair and len(files) > 2:                   # a pair is exactly two files: the high-noise and low-noise half
            hi = next((x for x in files if _wan_role(x["name"]) == "high"), None)
            lo = next((x for x in files if _wan_role(x["name"]) == "low"), None)
            files = [hi, lo] if hi and lo else files[:2]
        pair_id = secrets.token_hex(4) if is_pair else None
        _ensure_lora_store()
        added = []                                       # 31: the library is read fresh AFTER the download, not held from here
        warn_out = None
        for f in files:                                  # check every file before downloading any
            if plan["source"] == "civitai" and (f.get("pickle") not in (None, "Success")
                                                or f.get("virus") not in (None, "Success")):
                raise UserFacing("That file hasn't passed Civitai's safety scan, so nothing was added.")
            if f.get("size") and f["size"] > LORA_MAX_BYTES:
                raise UserFacing("That add-on is too large (over 2 GB).")
            if not str(f["name"]).lower().endswith(".safetensors"):
                raise UserFacing("Only .safetensors add-ons are allowed.")
        staged = []                                      # (part file, the add-on's name, row, family, sha, size): nothing is
        for f in files:                                  # installed until every file of the add-on has arrived
            clean = _clean_lora_name(f["name"])
            part = COMFY_LORAS / f"{secrets.token_hex(16)}.part"
            try:
                emit({"t": "status", "v": "Downloading the add-on…"})
                header, sha, size = _stream_lora(f["url"], part, emit, cancel, **({"opened": opened} if opened else {}))
                if cancel.is_set():
                    raise UserFacing("Stopped.")
                if f.get("sha256") and f["sha256"] != sha:
                    raise UserFacing("The download didn't match its checksum, so nothing was added.")
                fam, fam_warn = _resolve_family(plan.get("base", ""), header)
                fam = "qwen21" if (fam == "qwen21" and picked == "qwen-edit") else (picked or fam)
                if fam is None:
                    part.unlink(missing_ok=True)
                    raise UserFacing(fam_warn or "Pick the model this add-on is for, then add it again.")
                warn_out = warn_out or fam_warn
                staged.append((part, f"{clean}-{sha[:8]}.safetensors", f, fam, sha, size))
            except BaseException:
                part.unlink(missing_ok=True)
                for sp in staged:                        # a later file failed: the earlier halves go too
                    sp[0].unlink(missing_ok=True)
                raise
        placed = []
        try:
            for part, name, f, fam, sha, size in staged:
                final = sec.addon_file(COMFY_LORAS, name)
                existed = final.exists()
                if _addons_covered() and not (existed and final.name == name):   # 12-24: a random file name, nothing
                    if not existed:                                              # readable inside (one still under its
                        final = sec.addon_new(COMFY_LORAS, name)                 # own name gets both at the next start)
                    try:
                        sec.blank_notes(part)
                        kept = part.with_suffix(".inside")
                        if kept.is_file():
                            kept.replace(final.with_suffix(".inside"))
                    except Exception as e:               # noqa: BLE001
                        log.warning("an add-on's notes could not be blanked: %s; tried again at the next start", e.__class__.__name__)
                if not existed:
                    placed.append(name)
                part.replace(final)
        except BaseException:
            for sp in staged:
                sp[0].unlink(missing_ok=True)
                sp[0].with_suffix(".inside").unlink(missing_ok=True)
            _addons_away(placed)
            raise
        new_rows = {}
        for part, name, f, fam, sha, size in staged:
            role = _wan_role(f["name"]) if fam == "wan22" and is_pair else None
            seed = plan.get("strength")                  # a weight guessed from the Civitai description, if any
            new_rows[name] = {"name": plan["name"], "family": fam, "source": plan["source"],
                                    "source_id": plan.get("source_id", ""), "sha256": sha, "size": size,
                                    "triggers": plan.get("triggers") or [],
                                    "strength": float(seed) if seed else 1.0, "pair": pair_id,
                                    "role": role, "always_on": False}
            if plan["source"] == "civitai":
                new_rows[name]["nsfw"] = bool(plan.get("nsfw"))
            added.append({"file": name, "family": fam})
        try:
            with LIB_LOCK:                               # 31: merge into the current library, so an edit or a removal
                lib = _lora_lib_for_update()             # made while this downloaded is kept
                lib.update(new_rows)
                _lora_lib_write(lib)
        except BaseException:                            # the list can't be saved: don't leave files it doesn't know
            _addons_away(placed)
            raise
        if not QUEUE.busy():                             # never under a picture or video that is being drawn
            COMFY.stop()                                 # so the next job's ComfyUI sees the new file
        emit({"t": "info", "added": added, "warning": warn_out, "library": _lora_entries()})


def _no_job(p: dict, emit, cancel):
    raise RuntimeError("answered on the event loop")


# ------------------------------------------------------------------------------------------------ 12-20: video scan
import weakref  # noqa: E402
SCAN_FINISH: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()   # a job's cancel Event -> its finish Event
SCAN_CHANGES: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # a job's cancel Event -> its changes queue
SCAN_TMP = sec.run_folder(ROOT) / "scan"                           # inside the EFS-encrypted install; emptied after every scan
SCAN_MEMORY = ROOT / "scan_memory.json"                # 12-21: what scans learned a thing gets mistaken for (words only)
_SCAN_MEMORY_LOCK = threading.Lock()


class ScanMemory:
    """What video scans learned from corrections (the owner's no on a suspect, the brain's own rejections): for a
    thing asked for, the names of what it was mistaken for. WORDS ONLY (never a picture, a link or a title), in the
    encrypted install; erased by Clear everything (job_forget). OFF unless local.json scan_remember is 1: on
    12-21 both ways of using these names made scans worse, so for now they are only collected when asked to."""

    @staticmethod
    def _read() -> dict:
        try:
            d = sec.load_settings(SCAN_MEMORY)
            return d if isinstance(d, dict) else {}
        except Exception:                              # noqa: BLE001 - no file yet, or unreadable: nothing learned
            return {}

    @staticmethod
    def _key(thing: str) -> str:
        return " ".join(str(thing or "").lower().split())[:60]

    def get(self, thing: str) -> list[str]:
        with _SCAN_MEMORY_LOCK:
            names = self._read().get(self._key(thing)) or {}
        return [n for n, _ in sorted(names.items(), key=lambda kv: -kv[1])][:8] if isinstance(names, dict) else []

    def add(self, thing: str, name: str) -> None:
        key, name = self._key(thing), " ".join(str(name or "").lower().split())[:40]
        if not key or not name or name == key:
            return
        with _SCAN_MEMORY_LOCK:
            d = self._read()
            names = d.get(key) if isinstance(d.get(key), dict) else {}
            names[name] = int(names.get(name, 0)) + 1
            d[key] = dict(sorted(names.items(), key=lambda kv: -kv[1])[:20])
            if len(d) > 300:                           # the oldest things go first
                d = dict(list(d.items())[-300:])
            try:
                tmp = SCAN_MEMORY.with_suffix(".tmp")
                sec.save_settings(tmp, json.dumps(d, ensure_ascii=False), ROOT)
                tmp.replace(SCAN_MEMORY)
            except OSError:
                pass
SCAN_DETECTOR = "IDEA-Research/grounding-dino-base"     # Apache 2.0, ungated; local.json scan_detector_repo overrides


def _scan_ask_image(system: str, text: str, image_b64: str | None, cancel) -> str:
    """One look by the brain; "" when it can't answer (one failed look out of dozens must not end the scan)."""
    if cancel.is_set():
        return ""
    try:
        port = _enhance_port()
        if not port:
            return ""
        return _ask_writer(port, system, text, cancel, image_b64 or None, max_tokens=400, temperature=0.1)
    except Exception as e:                             # noqa: BLE001
        log.info("scan look failed: %s", e.__class__.__name__)
        return ""


def job_video_scan(p: dict, emit, cancel):
    """Watch the videos at a link and find what was asked (see video_scan.py). Frames out: status lines, one
    {"t": "scan_video"} per video (its result and contact sheets), one {"t": "file"} with the full report as a zip
    (report.json + thumbs/*.jpg, the paths in the JSON), then {"t": "info", "scan": text for the chat brain}.
    Nothing is kept: the video goes to scan-tmp and is deleted as soon as it is read."""
    import zipfile
    try:
        import video_scan as vs
    except ImportError:
        raise UserFacing("Your computer is missing the video scan part. Reinstall or redeploy Fixer Desktop.")
    try:
        import cv2  # noqa: F401
    except ImportError:
        raise UserFacing("Your computer needs opencv for video scans (it's in requirements.txt).")
    url = str(p.get("url") or "").strip()
    if not url:
        raise UserFacing("Which video or channel should I watch? Send its link or name it.")
    by_name = re.match(r"^\s*(channel|search|person)\s*:\s*(.+)$", url, re.I)
    if not by_name:
        _song_check_url(url)                           # every redirect hop and what it resolves to must be public
    try:
        ydl_cls = _checked_ydl_cls()
    except ImportError:
        raise UserFacing("Your computer needs yt-dlp for video links (it's in requirements.txt).")

    def stop_download(d):                              # Stop on the phone ends a download mid-way
        if cancel.is_set():
            raise vs.ScanError("Stopped.")
    ydl_opts = {"quiet": True, "no_warnings": True, "noprogress": True, "cachedir": False, "socket_timeout": 20,
                "retries": 2, "proxy": "", "js_runtimes": {"node": {}}, "progress_hooks": [stop_download],
                "hls_prefer_native": True}     # no ffmpeg download subprocess (the network guard can't see one)
    repo = _tune_text("scan_detector_repo", SCAN_DETECTOR)

    def make_detector():
        COMFY.unload_card()                            # the picture engine's models leave the card first
        _room_for_chat()                               # drops the cached models only when RAM is really short
        path = ensure_model(repo, ["*.json", "*.safetensors", "*.txt"], lambda s: emit({"t": "status", "v": s}),
                            "object finder")
        try:
            return vs.GroundingDino(str(path), float(_tune("scan_box_threshold", 0.30)),
                                    float(_tune("scan_text_threshold", 0.25)), "cuda")
        except Exception as e:                         # noqa: BLE001
            log.info("scan detector failed to load: %s", e.__class__.__name__)
            raise UserFacing("The object finder couldn't start on your graphics card.")

    files: dict[str, bytes] = {}
    kept: list[dict] = []                              # 12-23: the frames, for "show me those" (see SHELF)

    def emit_video(result, pictures):
        said = {x.get("thumb"): str(x.get("event") or x.get("label") or x.get("note") or "") for coll in
                (result.get("events", []), result.get("frames", [])) for x in coll if x.get("thumb")}
        for k, b in pictures["thumbs"].items():
            if m := re.fullmatch(r".*@([\d.]+)", k):
                t = float(m.group(1))
                kept.append({"title": vs._plain(f"{result.get('title') or 'Video'} at {vs.ts(t)} {said.get(k) or ''}")[:160],
                             "page": vs.moment_link(result, t), "data": base64.b64decode(b)})
        for k, b in pictures["thumbs"].items():
            name = "thumbs/" + re.sub(r"[^\w@.-]", "_", k) + ".jpg"
            files[name] = base64.b64decode(b)
        for coll in (result.get("events", []), result.get("frames", [])):
            for x in coll:
                if x.get("thumb"):
                    x["thumbnail_path"] = "thumbs/" + re.sub(r"[^\w@.-]", "_", x["thumb"]) + ".jpg"
                if x.get("crop"):
                    x["crop_path"] = "thumbs/" + re.sub(r"[^\w@.-]", "_", x["crop"]) + ".jpg"
                if x.get("strip"):
                    x["strip_path"] = "thumbs/" + re.sub(r"[^\w@.-]", "_", x["strip"]) + ".jpg"
        for a in result.get("appearances", []):
            for x in a.get("frames", []):
                key = f"{result['id']}@{x['t']:.2f}"
                if key in pictures["thumbs"]:
                    x["thumbnail_path"] = "thumbs/" + re.sub(r"[^\w@.-]", "_", key) + ".jpg"
        emit({"t": "scan_video", "video": {k: v for k, v in result.items() if k != "frames"},
              "sheets": pictures["sheets"]})

    SCAN_TMP.mkdir(parents=True, exist_ok=True)
    try:
        report = vs.scan(p, ydl_cls=ydl_cls, ydl_opts=ydl_opts, guard=_SongNetGuard, tmp_root=SCAN_TMP,
                         state=lambda st: emit({"t": "scan_state", **st}),
                         # 12-21: the suspect's own "t" (its time) used to overwrite the frame's type here, so no
                         # close-up ever reached the phone as a "scan_find". The time travels as "at".
                         preview=lambda f: emit({**f, "t": "scan_find", "at": f.get("t")}),
                         finish=SCAN_FINISH.get(cancel) or threading.Event(),
                         emit_candidates=lambda c: emit({"t": "scan_candidates", **c}),
                         chat_busy=lambda: CHATS_ACTIVE > 0,
                         changes=SCAN_CHANGES.get(cancel),
                         # off unless local.json scan_remember is 1: using what was learned made results worse (12-21)
                         memory=ScanMemory() if p.get("learn") is not False and _tune("scan_remember", 0) and _mode_of(p) == brain_memory.DEFAULT else None,
                         make_detector=make_detector, ask_image=lambda sy, tx, im: _scan_ask_image(sy, tx, im, cancel),
                         tune=_tune,
                         status=lambda s: emit({"t": "status", "v": s}), emit_video=emit_video, cancel=cancel,
                         bar=lambda v: emit({"t": "progress", "v": v}))
    except vs.ScanError as e:
        raise UserFacing(str(e))
    except UserFacing:
        raise
    except Exception as e:                             # noqa: BLE001
        log.info("video scan failed: %s", e.__class__.__name__)
        raise UserFacing("The video scan didn't work. Check the link opens and is public or unlisted.")
    if report.get("choose"):
        emit({"t": "info", "scan": vs.candidates_text(report)})
        return
    SHELF.keep_scan(str(p.get("slot") or ""), kept)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.json", json.dumps(report, indent=1, ensure_ascii=False))
        for name, data in files.items():
            z.writestr(name, data)
    stamp = time.strftime("%Y%m%d-%H%M")
    emit({"t": "file", "name": f"video-scan-{stamp}.zip", "v": base64.b64encode(buf.getvalue()).decode()})
    emit({"t": "info", "scan": vs.summary_text(report)})


# skills other people wrote: their list, their records, and the check before one is kept
STORE = skill_store.Store(SKILLS_DIR, COMFY_LORAS / "skill-store", ROOT / "community_skills.json", ROOT, guard=_SongNetGuard)
KEPT = brain_skills.Kept(SKILLS_DIR, ROOT / "self" / "skills.json")     # 12-26: the skills the chat keeps itself


JOBS = {"status": job_status, "chat": job_chat, "image": job_image, "video": job_video, "search": job_search,
        "cutout": job_cutout, "upscale": job_upscale, "forget": job_forget,
        "remove_model": job_remove_model, "installed": job_installed, "warm": job_warm, "model_settings": job_model_settings,
        "chat_slots": job_chat_slots, "skills": job_skills, "skills_search": job_skills_search,
        "skills_inspect": job_skills_inspect, "skills_get": job_skills_get, "skills_update": job_skills_update,
        "skills_options": job_skills_options,
        "comfy_recipes": job_comfy_recipes, "comfy_run": job_comfy_run, "config": job_config,
        "make_recipes": job_make_recipes,
        "lora_search": job_lora_search, "lora_thumb": job_lora_thumb, "lora_inspect": job_lora_inspect,
        "lora_add": job_lora_add, "lora_list": job_lora_list, "lora_set": job_lora_set,
        "lora_remove": job_lora_remove, "lora_key": job_lora_key,
        "macros_get": job_macros_get, "macros_set": job_macros_set, "describe_photo": job_describe_photo,
        "analyze_macro": job_analyze_macro, "recommend_macros": job_recommend_macros, "song": job_song,
        "song_write": job_song_write, "album": job_album, "artwork": job_artwork, "video_scan": job_video_scan,
        "voices": job_voices, "voice": job_voice, "speak": _no_job, "casebook": job_casebook, "code": job_code,
        "stop_all": _no_job, "queue": _no_job, "free_memory": _no_job, "forget_chat": _no_job,   # these answer on the event loop
        "leave": _no_job, "uninstall": job_uninstall}
# 11-17: never wait for the line, stream as before. (comfy_recipes never needed the card: it waited behind videos and
# left Make on "Asking your computer..." for minutes.)
IMMEDIATE = {"status", "search", "forget", "config", "comfy_recipes", "make_recipes", "chat", "installed", "model_settings", "chat_slots", "skills",
             "skills_search", "skills_inspect", "skills_get", "skills_update", "skills_options",
             "song_write", "uninstall", "macros_get", "voices", "casebook", "code",
             "lora_search", "lora_thumb", "lora_inspect",   # 11-21: read-only lookups, never queue behind a job
             "describe_photo", "analyze_macro", "recommend_macros"}   # brain prompt slot, like chat
ASYNC_OPS = {"queue", "stop_all", "free_memory", "leave", "forget_chat", "speak"}


def _comfy_stop_now():
    """ComfyUI drops its queue and stops the picture or video it is drawing."""
    if "COMFY" not in globals() or not COMFY.running():
        return
    import urllib.request
    for path, body in (("/queue", b'{"clear": true}'), ("/interrupt", b"{}")):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{COMFY_PORT}{path}", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-Fixer-Key": COMFY.key})
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass


# ---------------------------------------------------------------- HTTP

GPU = asyncio.Lock()
KEYSTORE = Keys(KEYS)
REPLAY = ReplayGuard()
LAST_USE = time.monotonic()
LAST_CHAT = time.monotonic()          # the chat model holds the last conversation in memory until it stops
CHATS_ACTIVE = 0                      # chats answering right now (the idle stop never cuts one off)


# ---------------------------------------------------------------- the line (11-17)

LAST_SEEN = time.monotonic()          # 11-17: the last request of any kind from a phone (chat, job, warm-up, queue)
LEFT_AT: float | None = None          # 11-18: when a phone said "leave" (app went to the background); None = someone is here
KEPT_OPS = {"work": fixer_work, "fetch": fixer_fetch}      # they go on by themselves; what the phone has not collected is on disk
SIDE_OPS = {"chat", "hunt", *KEPT_OPS}   # 12-23: run beside the line (they need the chat model, not the card), phone there or not
CHAT_TYPES = {"text", "thought", "step", "ask", "agent", "plan", "started", "info", "memory", "read"}      # a reply's frames, all kept until it is collected
HIDDEN_OPS = {"warm"}                 # make warm-ups: never listed, never noted, never wait
QUEUED_OPS = {"image", "video", "cutout", "upscale", "comfy_run", "remove_model", "warm", "song", "album", "artwork",
              "video_scan", "voice"}   # warm: for "make" only
RESULT_TYPES = {"image", "video", "mask", "audio", "cover", "album", "voice_take",
                "scan_video", "file", "scan_candidates"}      # 12-20: a video scan's pictures and report, kept for a phone that was away
STOP_TEXT = {"replaced": "Stopped: a newer request from the same place replaced it.", "cancelled": "Stopped.",
             "stop_all": "Stopped: everything on your computer was stopped.",
             "cleared": "Stopped: the work on your computer was cleared."}
_END = object()


def _ordinal(k: int) -> str:
    return "%d%s" % (k, "th" if 10 <= k % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th"))


def _job_prompt(p: dict) -> str:
    v = p.get("values") or {}
    text = p.get("prompt") or v.get("change") or v.get("prompt") or ""
    return text if isinstance(text, str) else ""


def _job_kind(op: str, p: dict) -> str:
    if op == "fetch":                                    # 12-25: to the phone a large download is work, with its card
        return "work"
    if op in ("video", "cutout", "upscale", "warm", "song", "album", "artwork", "video_scan", "chat", "hunt", "voice", "work"):
        return op
    if op == "remove_model":
        return "remove"
    if op == "image":
        return "edit" if p.get("image") else "picture"
    v = p.get("values") or {}                            # comfy_run
    if v.get("image_mode") == "paint":
        return "change"
    if v.get("image") or v.get("images"):
        return "edit"
    try:
        return "pictures" if int(v.get("count") or 1) > 1 else "picture"
    except (TypeError, ValueError):
        return "picture"


def _job_label(op: str, p: dict) -> str:
    """A short plain label for the line; memory only. <= 60 chars + an ellipsis."""
    text = p.get("label") if isinstance(p.get("label"), str) else ""
    if not text and op == "remove_model":
        text = _clean_model_name(p.get("model") or "")
    text = " ".join((text or _job_prompt(p)).split())
    return text if len(text) <= 60 else text[:60] + "…"


class Job:
    """One picture/edit/video request. Lives in memory only, from submit until collected, stopped or 30 min after it
    finished (11-17: the phone may be suspended in the background when it ends)."""

    def __init__(self, op, payload, phone):
        self.id = secrets.token_hex(3)                       # 6 hex; re-rolled on a clash in submit
        self.op, self.payload, self.phone = op, payload, phone
        self.slot = payload.get("slot") or (None if op in ("warm", "remove_model") else f"legacy:{phone}")
        # the room it was asked for in, or its chat's (a chat message's own _enter_room decides, and can refuse)
        self.mode = _mode_of(payload) if op == "chat" else _job_mode(payload, phone)
        self.kind = _job_kind(op, payload)
        self.label = _job_label(op, payload)                 # memory only
        self.words = _job_prompt(payload)                    # full prompt; sent back only to the same phone
        self.hidden = op in HIDDEN_OPS
        # "Enhance my prompt" (11-17), or a change that updates the picture's description (12-17)
        self.enhance = (_enhance_inputs(op, payload) is not None or _refine_values(op, payload) is not None
                        or _paint_values(op, payload) is not None)
        self.enhance_done = threading.Event()
        self.words_later = False                             # 12-25: asked at the job's start, not at submit
        self.on_card = False                                 # True once the chat model has made way (_card_taken)
        if not self.enhance:
            self.enhance_done.set()
        self.enhanced: str | None = None                     # the brain's improved prompt (memory only)
        self.enhance_note: str | None = None                 # plain words when it could not
        self.plan: dict | None = None                        # what to do with a change (refine_plan), memory only
        self.enhance_s = 0.0
        self.enhance_state = "off"                           # off, on, failed
        self.acks = bool(payload.get("ack"))
        self.state = "waiting"                               # waiting, running, ready, failed, gone
        self.cancel = threading.Event()
        self.finish = threading.Event()                      # 12-20: "stop and show me" (a video scan wraps up)
        SCAN_FINISH[self.cancel] = self.finish
        import queue as _queue
        self.changes = _queue.Queue()                        # 12-20: chat changes to a running video scan
        SCAN_CHANGES[self.cancel] = self.changes
        self.stop_reason: str | None = None
        self.created = time.monotonic()
        self.started = self.finished = None
        self.progress: float | None = None
        self.status = ""
        self.results: list[dict] = []                        # result frames (with "n"), dropped on ack/expiry
        self.count = 0                                       # results so far; the numbers stay when old ones are dropped
        self.error: str | None = None
        self.acked = False
        self.subs: set = set()
        self.loop = None                                     # set by submit
        self._pos: int | None = None                         # last position announced

    def emit(self, obj):                                     # from the job's thread
        self.loop.call_soon_threadsafe(self.publish, obj)

    def publish(self, obj):                                  # on the loop
        if self.stop_reason:                                 # stopped: nothing more goes out (or is kept)
            return
        t = obj.get("t")
        if t == "progress":
            self.progress = obj.get("v")
        elif t == "status":
            self.status = obj.get("v") or ""
        if t in RESULT_TYPES or (t == "info" and self.op in ("remove_model", "video_scan", "hunt", *KEPT_OPS)) or (
                self.op == "chat" and t in CHAT_TYPES):
            self.count += 1
            obj = {**obj, "n": self.count}
            self.results.append(obj)
        for q in list(self.subs):
            q.put_nowait(obj)


class JobQueue:
    """The line of picture/edit/video jobs. Every change happens on the event loop thread."""

    def __init__(self):
        self.jobs: list[Job] = []            # in line order; held (ready/failed) ones are skipped by the views
        self.side: list[Job] = []            # 12-23: chat replies and picture hunts, never in the line (see start_side)
        self.gone: dict[str, tuple[str, float]] = {}   # id -> (plain reason, when): ids only, no content, 2 h, <= 200
        self.wake: asyncio.Event | None = None
        self.loop = None                     # the runner's event loop, once it is up (_warm_pictures)

    # -- views
    def running(self) -> Job | None:
        return next((j for j in self.jobs if j.state == "running"), None)

    def waiting(self) -> list[Job]:
        return [j for j in self.jobs if j.state == "waiting"]

    def held(self) -> list[Job]:
        return [j for j in self.all() if j.state in ("ready", "failed")]

    def all(self) -> list[Job]:
        return self.jobs + self.side

    def start_side(self, job: Job, loop) -> None:
        """Runs at once, beside the line. A new one from the same place replaces that place's unfinished one."""
        job.loop = loop
        if job.op == "hunt":
            job.mode = _job_mode(job.payload, job.phone)     # its chat may have moved since the job was made
        for j in list(self.side):
            if j.phone == job.phone and j.slot == job.slot and j.op == job.op and j.state == "running":
                self.cancel(j, "replaced", _announce=False)
        job.state, job.started = "running", time.monotonic()
        self.side.append(job)
        job.task = loop.create_task(_run_side(job))

    def busy(self) -> bool:
        return self.running() is not None

    def has_work(self) -> bool:
        return any(not j.hidden and j.op != "fetch" and j.state in ("waiting", "running", "ready", "failed")
                   and (j.op != "work" or (j.state == "running" and fixer_work.active())) for j in self.all())   # (a paused one, or a report on disk, holds nothing)

    def position(self, job: Job) -> int | None:
        if job.state == "running":
            return 0
        w = self.waiting()
        return w.index(job) + 1 if job in w else None

    def find(self, id_: str) -> Job | None:
        return next((j for j in self.all() if j.id == id_), None)

    def next_kind(self) -> str | None:
        w = self.waiting()
        return w[0].kind if w else None

    def eta_running(self) -> int | None:
        j = self.running()
        if j is None or j.started is None or j.progress is None or j.progress < 0.05:
            return None
        return max(1, int((time.monotonic() - j.started) / j.progress * (1 - j.progress)))

    def snapshot(self, phone=None, mode=None) -> list[dict]:
        """The line for one phone (its own rows; in another mode than `mode`, without their words). No phone: every row with whose
        it is, for the chat model: _jobs_for cuts that down to its own room."""
        now = time.monotonic()
        keep = _tune("keep_minutes", 30) * 60
        out = []
        ordered = [j for j in self.all() if j.state == "running"] + self.waiting() + self.held()
        for j in ordered:
            if j.hidden:
                continue
            d = {"id": j.id, "kind": j.kind, "label": j.label, "state": j.state, "position": self.position(j),
                 "progress": j.progress if j.state == "running" else None, "status": j.status, "slot": j.slot,
                 "mine": phone is None or j.phone == phone, "age_s": int(now - j.created)}
            if j.state == "waiting":
                d["status"] = f"In line: {_ordinal(d['position'])}"
            if j.state == "running" and j.op not in SIDE_OPS:
                eta = self.eta_running()
                if eta:
                    d["eta_s"] = eta
            if j.state in ("ready", "failed") and j.finished is not None and j.op not in KEPT_OPS:
                d["keep_s"] = max(0, int(j.finished + keep - now))
            if j.state == "failed":
                d["error"] = j.error
            if phone is None:
                d.update(phone=j.phone, mode=j.mode)
            else:
                if j.phone != phone:
                    d["slot"] = None
                else:
                    d["mode"] = j.mode
                if j.phone != phone or (mode and j.mode != mode):
                    d.update(label="", status="", **({"error": ""} if "error" in d else {}))
            out.append(d)
        return out

    # -- changes
    def _drop(self, job: Job, why: str | None):
        if job in self.jobs:
            self.jobs.remove(job)
        if job in self.side:
            self.side.remove(job)
        if why and not job.hidden:
            self.gone[job.id] = (why, time.monotonic())

    def _insert_waiting(self, job: Job, k: int | None):
        """Puts `job` at place k (0-based) among the waiting jobs; None = after the last."""
        w = self.waiting()
        if k is None or k >= len(w):
            self.jobs.append(job)
        else:
            self.jobs.insert(self.jobs.index(w[k]), job)

    def submit(self, job: Job, loop) -> list[Job]:
        """Returns the jobs it replaced. Raises UserFacing when the line is full."""
        _filing_stop()
        job.loop = loop
        if not job.hidden and len([j for j in self.waiting() if not j.hidden]) >= int(_tune("queue_max", 30)):
            raise UserFacing("Your computer already has 30 things waiting. Stop some first.")
        while self.find(job.id) is not None or job.id in self.gone:
            job.id = secrets.token_hex(3)
        replaced: list[Job] = []
        place = None
        if not job.hidden:
            for j in list(self.jobs):                        # a warm-up never stands in anyone's way
                if j.hidden and j.state in ("waiting", "running"):
                    self.cancel(j, "replaced", _announce=False)
            if job.slot:
                w_before = self.waiting()
                replaced = [j for j in self.jobs if j.phone == job.phone and j.slot == job.slot and not j.hidden
                            and j.state in ("waiting", "running")]
                waiting_places = [w_before.index(j) for j in replaced if j.state == "waiting"]
                for j in replaced:
                    self.cancel(j, "replaced", _announce=False)
                if waiting_places:
                    place = min(waiting_places)              # it takes the replaced waiting job's place
                elif replaced:
                    place = 0                                # the running one went: the new one is first of the waiting
        if job.op == "remove_model":
            place = 0                                        # quick, and the owner is watching the model list
        self._insert_waiting(job, place)
        self._announce()
        if self.wake is not None:
            self.wake.set()
        return replaced

    def cancel(self, job: Job, reason: str = "cancelled", _announce: bool = True):
        if job.state == "gone" or job.stop_reason:
            return
        was = job.state
        job.stop_reason = reason
        job.results = []
        job.cancel.set()
        text = STOP_TEXT[reason] if reason in ("replaced", "stop_all", "cleared") else "It was stopped."
        if was == "running":
            # the runner removes it when its thread returns; ComfyUI runs one prompt at a time, so the interrupt
            # only hits this job
            if job.loop is not None and job.op not in SIDE_OPS:
                job.loop.run_in_executor(None, lambda: _comfy_stop_now())
            if not job.hidden:
                self.gone[job.id] = (text, time.monotonic())
        else:
            job.state = "gone"
            self._drop(job, text)
        for q in list(job.subs):
            q.put_nowait(_END)
        if _announce:
            self._announce()

    def cancel_slot(self, phone: str, slot: str) -> int:
        n = 0
        for j in self.all():
            if j.phone == phone and j.slot == slot and not j.hidden and j.state in ("waiting", "running"):
                self.cancel(j, "cancelled", _announce=False)
                n += 1
        self._announce()
        return n

    def move(self, job: Job, to: int) -> int:
        w = self.waiting()
        if job not in w:
            raise UserFacing("That job isn't waiting any more.")
        to = max(1, min(int(to), len(w)))
        self.jobs.remove(job)
        self._insert_waiting(job, to - 1)
        self._announce()
        return self.position(job)

    def stop_all(self, reason: str = "stop_all", drop_held: bool = True) -> int:
        n = 0
        for j in self.all():
            if j.state in ("waiting", "running"):
                self.cancel(j, reason, _announce=False)
                n += not j.hidden
            elif drop_held and j.state in ("ready", "failed"):
                self.cancel(j, reason, _announce=False)
        self._announce()
        return n

    def ack(self, job: Job):
        if job.state == "running":
            job.acked = True                                 # dropped the moment it ends
        elif job.state in ("ready", "failed"):
            self._drop(job, "Already collected.")
            if job.op in KEPT_OPS:
                KEPT_OPS[job.op].collected(job.id)

    def expire(self):
        now = time.monotonic()
        for j in list(self.held()):
            if j.op in KEPT_OPS:                             # kept on disk until the phone has it
                continue
            # 12-20: a video scan runs while the phone is away; its findings wait hours, not minutes
            mins = _tune("scan_keep_minutes", 360) if j.op == "video_scan" or j.op in SIDE_OPS else _tune("keep_minutes", 30)
            if j.finished is not None and j.finished + mins * 60 < now:
                self._drop(j, "It finished, but your computer only keeps finished work for "
                              f"{int(mins)} minutes and it wasn't collected in time.")
        for k, (_, when) in list(self.gone.items()):
            if now - when > 7200:
                del self.gone[k]
        while len(self.gone) > 200:
            del self.gone[next(iter(self.gone))]

    def clear(self):
        """forget: everything, gone ids included."""
        self.stop_all("cleared", True)
        self.gone.clear()

    def _announce(self):
        for k, j in enumerate(self.waiting(), 1):
            if j._pos is None:
                j._pos = k                                   # first sight: the watcher's first frame says it
            elif j._pos != k:
                j._pos = k
                j.publish({"t": "queued", "id": j.id, "position": k})
                j.publish({"t": "status", "v": f"In line: {_ordinal(k)}"})

    def _finished(self, job: Job, err):
        """The job's thread has returned (on the loop). Decides: dropped now, or held for the phone to collect."""
        job.finished = time.monotonic()
        if job.op not in SIDE_OPS and job.op != "voice" and str(job.slot or "").startswith("chat:"):
            DREW.add(_chat_of(job.slot).casefold())          # the picture engine may still hold its words and pictures
        if job.stop_reason:                                  # stopped: cancel() already told everyone
            job.state = "gone"
            self._drop(job, None)
            job.results = []
            return
        watching = bool(job.subs)
        if err is not None:
            job.state, job.error = "failed", _plain(err)
        else:
            job.state = "ready"
        if job.hidden or (job.state == "ready" and not job.results):
            drop, why = True, None
        elif job.state == "failed":
            drop, why = watching, "It didn't work, and the reason was already shown."
        elif job.acks:
            drop, why = job.acked, "Already collected."
            if drop and job.op in KEPT_OPS:
                KEPT_OPS[job.op].collected(job.id)
        else:
            drop, why = watching, "Already collected."
        if drop:
            self._drop(job, why)
        for q in list(job.subs):
            q.put_nowait(_END)
        self._announce()


QUEUE = JobQueue()
SIDE_POOL = concurrent.futures.ThreadPoolExecutor(12, thread_name_prefix="side")
WORK_POOL = concurrent.futures.ThreadPoolExecutor(fixer_work.SESSIONS, thread_name_prefix="work")   # (one that waits or is paused holds its thread)
FETCH_POOL = concurrent.futures.ThreadPoolExecutor(3, thread_name_prefix="fetch")      # large downloads at once


class _Pieces:
    """Joins the words of a reply that come within a moment into one frame (the model writes ~300 pieces a second, and the
    phone redraws the reply for each). The moment grows with the reply. On the loop only."""

    def __init__(self, publish, loop):
        self.publish, self.loop, self.held, self.sent, self.timer = publish, loop, None, 0, None

    def add(self, obj: dict) -> None:
        if obj.get("t") not in ("text", "thought"):
            self.flush()
            self.publish(obj)
            return
        if self.held and self.held["t"] != obj["t"]:
            self.flush()
        self.held = {**self.held, "v": self.held["v"] + (obj.get("v") or "")} if self.held else {**obj, "v": obj.get("v") or ""}
        if self.timer is None:
            self.timer = self.loop.call_later(min(0.35, 0.08 + self.sent / 40_000) if self.sent else 0, self.flush)

    def flush(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if self.held:
            obj, self.held = self.held, None
            self.sent += len(obj["v"])
            self.publish(obj)


async def _run_side(job: Job) -> None:
    """12-23 (work runs completely in the background by itself): one chat reply or hunt, from start to end, whether or
    not the phone stays connected. What it produced waits for the phone."""
    global CHATS_ACTIVE, LAST_CHAT
    loop, err = asyncio.get_running_loop(), None
    pieces = _Pieces(job.publish, loop)
    chat = job.op not in KEPT_OPS                        # work that goes on by itself is no chat: it waits for them
    CHATS_ACTIVE += chat                                 # keeps the chat model loaded, and the computer from freeing it
    LAST_CHAT = time.monotonic() if chat else LAST_CHAT
    try:
        await loop.run_in_executor(SIDE_POOL if chat else FETCH_POOL if job.op == "fetch" else WORK_POOL, JOBS[job.op], job.payload,
                                   lambda obj: loop.call_soon_threadsafe(pieces.add, obj), job.cancel)
    except Exception as e:                               # noqa: BLE001
        log.warning("%s job failed: %s", job.op, e.__class__.__name__)
        err = e
    finally:
        CHATS_ACTIVE -= chat
        LAST_CHAT = time.monotonic() if chat else LAST_CHAT
        job.payload = None
    await asyncio.sleep(0)                               # pieces queued just before the end arrive first
    pieces.flush()
    QUEUE._finished(job, err)


def job_hunt(p: dict, emit, cancel):
    """A picture hunt of its own (brain_files.Desk): sends each find as it comes and ends with a line on how it went."""
    desk = brain_files.Desk(SHELF, str(p.get("chat") or "chat"), _HandEnv(_tune("hunt_long_s", 7200)), emit, cancel,
                            safe=p.get("safe") is True, quiet=True)
    try:
        said = desk.hunt(p.get("args") or {}, most=300)
        found = said.split("\n", 1)[0]
        n = re.match(r"Delivered (\d+) pictures?.*?\((\d+) looked at on (\d+) pages, \d+ turned down; (.*?)\)", found)
        text = (f"The hunt is done: {n.group(1)} pictures, from {n.group(2)} I looked at on {n.group(3)} pages ({n.group(4)})."
                if n else found)
    except brain_files.Trouble as e:
        text = f"The hunt found nothing that fits. {str(e)[:1].upper()}{str(e)[1:]}."
    emit({"t": "info", "hunt": text})


JOBS["hunt"] = job_hunt
JOBS["work"] = job_work
JOBS["fetch"] = job_fetch


def _tool_words(tools: list[dict]) -> str:
    """Tools as a person reads them: name, what the model is told, and each thing it can fill in."""
    out = []
    for t in tools:
        f = t["function"]
        lines = [f"{f['name']}\n{f['description']}"]

        def fields(props, depth):
            for k, v in props.items():
                kinds = v.get("enum") or (v.get("items") or {}).get("enum")
                lines.append("  " * depth + f"• {k}: {v.get('description') or v.get('type') or ''}"
                             + (f" ({', '.join(map(str, kinds))})" if kinds else ""))
                fields((v.get("items") or v).get("properties") or {}, depth + 1)
        fields(f["parameters"].get("properties") or {}, 1)
        out.append("\n".join(lines))
    return "\n\n".join(out)


def instruction_sections() -> list[dict]:
    """12-23 (one page shows every instruction Fixer is given): the texts themselves, read from where they are
    used, so the page can't drift from the truth. instructions_test fails when one is missing here."""
    import video_scan as vs
    cfg = _phone_cfg()
    every: dict[str, dict] = {}
    for t in (brain_agent.toolbox(True, False, True, True, original=True) + brain_agent.toolbox(True, True, True, True) + brain_files.TOOLS + brain_memory.TOOLS
              + brain_agent.RECORD + brain_memory.CASEBOOK + brain_skills.TOOLS + skill_store.TOOLS + capabilities.extra_tools({"browser"}) + [VOICE_TOOL] + fixer_hands.tools() + fixer_work.tools()
              + fixer_work._start_tools()):
        every.setdefault(t["function"]["name"], t)
    S = lambda group, title, note, text: {"group": group, "title": title, "note": note, "text": str(text)}  # noqa: E731
    out = [
        S("Chat", "Personality", "Used unless Custom Instructions holds your own words or is off.", _default_personality()),
        S("Chat", "Your word is final", "Sent with every message.", brain_agent.MY_WORD),
        S("Chat", "How it thinks and answers", "Sent with every message.", brain_agent.GUIDE.replace(brain_agent.MY_WORD, "")),
        S("Chat", "Pictures from my words", "Used instead of the usual prompt advice when Use my words for pictures is on.",
          brain_agent.PROMPT_OWN_WORDS),
        S("Chat", "Looking at what it made", "Used by an app that can bring a finished picture back to it.",
          "\n\n".join([brain_agent.COME_BACK, "A model that can't see pictures is told instead: " + brain_agent.COME_BACK_BLIND
                       + brain_agent.COME_BACK_SLOW, brain_agent.CARRY_GO_ON, brain_agent.CARRY_CHANGES,
                       brain_agent.CARRY_OWN_WORDS, brain_agent.CARRY_LAST])),
        S("Chat", "Working on its own code", "Added while it reads or changes itself.", "\n\n".join(x.strip() for x in (
            fixer_self.READING + fixer_self.LOST, fixer_self.NEXT_PART.format(part="2"),
            fixer_self.UNFINISHED.format(left="(what is left)", job="(the job)"), fixer_self.CHANGED.format(files="(files)"),
            fixer_self.INSTALL_SET, fixer_self.COVERED, fixer_self.YOUR_NOTES, fixer_self.WRAP,
            fixer_self.PUSH.format(left="(what is left)"),
            fixer_self.CLOSING.format(read="(files and lines)") + fixer_self.CLOSING_END + " and say plainly where you stopped.)"))),
        S("Chat", "Finding and handing over", "Sent with every message.", brain_files.HOW),
        S("Chat", "Your memory", "Sent when memory is on, followed by your notes. Notes live only on your iPhone.",
          brain_memory.HOW + brain_memory.AUTO + brain_memory.NEVER + "\n\nWith \"Save by itself\" off, instead:" + brain_memory.ASKED_ONLY),
        S("Chat", "Casebook", "Sent with its index when the phone's key is there.",
          brain_memory.HOW_CASEBOOK + brain_memory.AUTO_CASEBOOK + "\n\nWith \"Save by itself\" off, instead:" + brain_memory.ASKED_CASEBOOK
          + "\n\n" + "\n\n".join((brain_memory.BOOK_ADDED.format(rows="(the entries)"), brain_memory.BOOK_ASKS, brain_memory.BOOK_LEFT))),
        S("Chat", "Filing in the casebook", "Used while a chat is quiet, when \"Save Automatically\" is on.", brain_memory.FILING_SYSTEM),
        S("Chat", "Your skills", "Sent when a skill is switched on, followed by their names.", brain_skills.HOW),
        S("Chat", "What Fixer is made of", "Given when it looks itself up.", _about(_slots()["active"])),
        S("Chat", "Added by itself", "Not instructions, but the model sees them.",
          "Today's date. What the computer is working on right now. Files and pictures this chat already holds. A note when an "
          "earlier photo is still open, or when several photos came with a message. Each starts with \"Added automatically\" or "
          "\"Live status\". What it read of its own code in this chat, and its notes about it.\n\n" + "\n\n".join((
              brain_memory.ADDED_NOTES.format(notes="(the notes)"), brain_memory.NEW_DAY.format(day="(the day)"),
              "In a long chat: " + brain_memory.LEFT_NOTE.format(count="(number)"), "In place of an earlier result: "
              + brain_memory.STUB.format(r="(number)") + " or " + brain_memory.STUB_CODE,
              "When it changes a photo it has not looked at: " + brain_agent.SEE_FIRST,
              "A tool that can't work right now answers: " + " ".join((brain_agent.CANT_ORIGINAL, brain_agent.CANT_SEE, brain_agent.CANT_PHOTO, brain_agent.CANT_LINE,
              brain_agent.CANT_NO_SCAN, brain_agent.CANT_SCANNING, brain_agent.CANT_PICTURES, brain_agent.CANT_FOUND,
              brain_agent.CANT_FILE))))),
        S("Chat", "Summarizing a long chat", "Used while a chat is quiet. The lines then stand in place of its oldest messages.",
          "\n\n".join((brain_memory.LINES_SYSTEM, "In front of the lines: " + brain_memory.EARLIER.format(last="(number)"),
                       brain_memory.RULES_HEAD, brain_memory.MORE_RULES.format(count="(number)"),
                       brain_memory.MORE_LINES.format(count="(number)")))),
        S("Chat", f"Its tools ({len(every)})", "What it may use, and what it is told about each. Some only work when they apply.",
          _tool_words(list(every.values()))),
        S("Chat", "Work that goes on by itself", "Given at the start of every stretch, with what you asked, its plan and its notes.",
          "\n\n".join(fixer_work.WORK_TEXTS) + "\n\n" + _tool_words([t for t in fixer_work.work_tools(False) if t["function"]["name"] not in every])),
        S("Pictures", "Judging pictures it finds", "Used by the deep search on every picture.",
          brain_files.JUDGE + brain_files.JUDGE_SAFE.join(["\n\nWith 18+ off:", ""]) + "\n\nWith your likes and dislikes:"
          + brain_files.JUDGE_SAMPLES + "\n\n" + brain_files.JUDGE_FORM.strip()),
        S("Pictures", "Improving a description", "Used when Enhance my prompt is on.",
          "\n\n—\n\n".join([ENHANCE_FILL, ENHANCE_FILL_EDIT, ENHANCE_SENTENCES, ENHANCE_TIGHTEN])),
        S("Pictures", "Merging a change into a picture", "Used when you change a picture that was made here.", REFINE_SYSTEM),
        S("Pictures", "Changing a painted spot", "Used when you paint part of a picture and say what to change.",
          PAINT_SYSTEM),
        S("Pictures", "Describing a photo", "", DESCRIBE_SYSTEM),
        S("Pictures", "Checking a picture against your words", "Used when that switch is on.", LOOK_SYSTEM),
        S("Video scans", "Choosing what to search for", "", vs.QUERY_SYSTEM),
        S("Video scans", "Where to zoom in", "", vs.ZOOM_SYSTEM),
        S("Video scans", "Checking a find", "", vs.VERIFY_SYSTEM + "\n\n—\n\n" + vs.VERIFY_NAME_SYSTEM),
        S("Video scans", "Telling lookalikes apart", "", vs.LOOKALIKE_SYSTEM),
        S("Video scans", "Judging a moment", "", vs.EVENT_SYSTEM),
        S("Video scans", "Labelling frames", "", vs.LABEL_SYSTEM),
        S("Songs", "Writing a song", "An example: length, style and language change it a little.", _song_system(120, False, False, False)),
        S("Songs", "Planning an album", "An example, for five songs.", _album_system(5, False, False, "", "")),
        S("Make", "Reading your macros", "", _analyze_macro_system(False)),
        S("Make", "Suggesting macros", "", _recommend_macros_system(False)),
        S("Lists and switches", "Words that count as explicit", "Only used in Make, and in chat when the model didn't say. Otherwise chat "
          "judges for itself.", cfg.get("explicit_pattern") or EXPLICIT_PATTERN_DEFAULT),
        S("Older apps and the iPhone's own model", "Basic instructions", "Used when this iPhone answers by itself.", cfg.get("base_instructions") or ""),
        S("Older apps and the iPhone's own model", "Photo tools", "Used when this iPhone answers by itself.", cfg.get("photo_tools") or ""),
        S("Older apps and the iPhone's own model", "Looking things up", "Older versions of the app only.", cfg.get("lookup_tools") or LOOKUP_TOOLS_DEFAULT),
        S("Older apps and the iPhone's own model", "Managing the line", "Older versions of the app only.", cfg.get("queue_tools") or QUEUE_TOOLS_DEFAULT),
        S("Chat", "Who it is", "Sent with every message.", brain_agent.SELF),
    ]
    return [x for x in out if x["text"].strip()]


def job_instructions(p: dict, emit, cancel):
    emit({"t": "info", "instructions": instruction_sections()})


JOBS["instructions"] = job_instructions


def _start_hunt(p: dict, args: dict, emit) -> None:
    """From a chat reply's thread: starts the hunt beside it and tells the phone which job to follow."""
    want = str(args.get("looking_for") or "").strip()
    slot = str(p.get("slot") or "chat")
    job = Job("hunt", {"slot": slot + ":hunt", "chat": slot, "args": args, "safe": p.get("safe") is True, "ack": True,
                       "label": want, "mode": _mode_of(p)}, p["_phone"])
    p["_loop"].call_soon_threadsafe(QUEUE.start_side, job, p["_loop"])
    emit({"t": "started", "id": job.id, "kind": "hunt", "label": job.label})


def _in_worker(op: str):
    """The diffusers helper route for `op` (the closure the old per-request code defined inline)."""
    def run(payload_, emit_, cancel_):
        if op == "video":
            VIDEO_BUSY.set()                           # a chat meanwhile answers from RAM, not the full card
            _room_for_video(lambda s: emit_({"t": "status", "v": s}))
        if op in ("cutout", "upscale"):                # under 0.5 GB: the card only
            COMFY.unload_card()
            # drops cached models only when RAM is really short; an upscale holds up to 2 GB while it works
            _room_for_chat(extra_gb=2 if op == "upscale" else 0)
        else:
            COMFY.free()                               # ComfyUI's models leave the card first
        try:
            WORKER.run(op, payload_, emit_, cancel_)
        finally:
            if op == "video":
                VIDEO_BUSY.clear()
                if LLAMA.running() and not LLAMA.on_gpu:
                    LLAMA.stop()                       # next chat starts on the card again
    return run


def _chat_change(op: str, p):
    """12-17: the chat changing its whole picture ("refine": merge the change into the picture's description, then
    edit, turn the camera or draw again) or asking for "More like this" ("vary") is a Make change under the hood, so
    the chat gets exactly what Make gets; so is a painted spot that comes with its mask (12-24). Anything else, and
    anything this can't place, goes on as it came."""
    if op != "image" or not isinstance(p, dict) or not p.get("image"):
        return op, p
    spot = isinstance(p.get("mask"), str) and p["mask"] and str(p.get("prompt") or "").strip()
    if not (spot or p.get("refine") or p.get("vary")):
        return op, p
    try:
        if not COMFY.available():
            return op, p
        rid = _recipe_id(_picture_recipe({k: val for k, val in p.items() if k != "image"}) or {})
        if not rid:
            return op, p
        img = _image_in(p["image"])
        shape = _shape_name(f"{img.size[0]}x{img.size[1]}") or "square"
    except Exception:                                    # noqa: BLE001
        return op, p
    base = str(p.get("base_prompt") or "").strip()
    # 12-25: the editor goes by what is being changed: my own photo, also when I picked a maker myself, or (on Auto) the
    # maker the app says drew the picture. None: a drawn picture with a maker I picked, or an app that doesn't say.
    being, by = None, p.get("made_with")
    if p.get("model_choice") in (None, "", "auto"):
        known = isinstance(by, str) and by in CREATE_RECIPES and p.get("from_photo") is not True
        being = by if known else "photo" if p.get("from_photo") is not False else None
        if being == "qwen21" and not _qwen21_ready():
            being = "photo"
    elif p.get("from_photo") is True:
        being = "photo"
    editor = ("qwen21" if p.get("model_choice") == "qwen21" else
              "moss" if (being or rid) in ("moss", "kromoss") and _moss_edit_ready() else "auto")
    if editor == "auto" and p.get("explicit") is True and _qwen_edit_ready(True):
        editor = "qwen-explicit"                         # the chat model's own call (dropped again when 18+ is off)
    v = {"image": p["image"], "shape": shape, "count": 1, "editor": editor, **({"edit_of": being} if being else {})}
    if isinstance(p.get("explicit"), bool):
        v["brain_explicit"] = p["explicit"]              # 12-23: chat's own call, also when it is "no"
    more = [x for x in (p.get("images") or [])[:2] if isinstance(x, str) and x]
    if spot:                                             # the paint decides: the whole photo, the mask and the words
        v.update(mask=p["mask"], change=str(p["prompt"]), prompt=base, image_mode="paint")
    elif more and not p.get("vary"):
        # 12-23: several photos in one chat message: the editor gets them all and the words as they are ("the shirt from
        # photo 2"), like Make's own combining. Merging into one picture's description would lose which part is whose.
        v.update(prompt=str(p.get("prompt") or ""), image_mode="edit", images=more)
    elif p.get("vary"):
        try:
            strength = max(0.2, min(0.8, float(p["vary"])))
        except (TypeError, ValueError):
            strength = 0.35
        v.update(prompt=base or "the same photo, natural and detailed", image_mode="start", strength=strength,
                 how="more")
    else:
        v.update(prompt=str(p.get("prompt") or ""), base_prompt=base, image_mode="edit", refine="auto",
                 from_photo=p.get("from_photo") is not False)
    out = {"recipe": rid, "values": v}
    for k in ("slot", "safe", "label", "ack", "mode", "mode_level"):
        if k in p:
            out[k] = p[k]
    return "comfy_run", out


def _target(op: str, payload: dict):
    """Which function runs this request (the routing that lived inside run_streaming)."""
    target = _in_worker(op) if op in WORKER_OPS else JOBS[op]
    safe = isinstance(payload, dict) and payload.get("safe") is True
    if (op == "image" and not payload.get("image") and COMFY.available()
            and (safe or _chat_recipe(payload.get("model")) or _picture_recipe(payload))):
        target = job_comfy_image                       # ComfyUI recipes for new pictures (11-19: always when 18+ off)
    if op == "video" and COMFY_VIDEO and COMFY.available() and _wan14_ready():
        target = job_comfy_video                       # Wan 2.2 A14B in ComfyUI (the 5B helper is the fallback)
    if op == "image" and payload.get("image") and _comfy_edits_ready():
        target = job_comfy_edit                        # every photo edit / remove: Qwen-Image-Edit / 2.1 in ComfyUI
    if op == "warm" and payload.get("for") != "make":
        target = job_brain_warm                        # app opened: the chat model first (old phones send no "for")
    elif op == "warm" and _chat_recipe(payload.get("model")) and COMFY.available():
        target = job_comfy_warm
    elif op == "warm" and _worker_alive() and getattr(WORKER, "family", None) == "video":
        target = job_warm_skip
    if safe and op == "image" and target not in (job_comfy_image, job_comfy_edit):
        target = _safe_no_fallback                     # 11-19: the old helper would run the saved (18+) model
    return target


def _safe_no_fallback(p: dict, emit, cancel):
    raise UserFacing("Your computer's picture tools aren't ready yet, and with 18+ off the older fallback can't be "
                     "used. Try again in a moment.")


def _safe_payload(op: str, p):
    """11-19: the phone's Explicit switch is off (it starts off every time the app opens): this job uses no explicit
    model, editor or add-on, whatever the chat model's call, Make's menus or the words say. The words are never
    changed. Old phones send no "safe" and keep the old behaviour."""
    if not isinstance(p, dict) or p.get("safe") is not True:
        return p
    p = dict(p)
    if op == "video":
        p["explicit"] = "off"
    elif op == "image":
        p["explicit"] = False
    vals = p.get("values")
    if isinstance(vals, dict):
        vals = dict(vals)
        vals["explicit"] = "Off"
        vals.pop("brain_explicit", None)
        if vals.get("editor") == "qwen-explicit":
            vals["editor"] = "qwen"
        p["values"] = vals
    return p


def _record_timing(job, rec: dict, err) -> None:
    """Keeps one finished job's numbers (memory only, no words). Warm-ups, removals and stopped jobs are left out."""
    if job.hidden or job.op == "remove_model" or job.stop_reason or job.started is None:
        return
    rec["total_s"] = round(time.monotonic() - job.started, 2)
    rec["ok"] = err is None
    rec["at"] = time.monotonic()
    rec["enhance"], rec["enhance_s"] = job.enhance_state, job.enhance_s
    chat = _chat_of(getattr(job, "slot", None)).casefold()
    with ROOM_LOCK:                                      # a chat going up at this moment takes this along or finds it
        rec["room"] = (getattr(job, "phone", ""), getattr(job, "mode", brain_memory.DEFAULT))
        if chat.startswith("chat:"):
            rec["chat"] = chat
        TIMINGS.append(rec)


def _after_job(kind: str, next_kind: str | None) -> None:
    """11-17: after a video, give its ~38 GB back unless another video is next, then bring the chat model back.
    One disk: the chat model is read first, then (when nothing is waiting) the last picture model."""
    if kind == "video" and next_kind != "video":
        COMFY.free()                     # /free with free_memory also resets ComfyUI's node cache: the RAM goes
        if next_kind is None:
            threading.Thread(target=_after_video, args=(time.monotonic(),), daemon=True, name="after-video").start()
        else:                                             # the line waits for it: this runs inside the runner
            _ram_back()
            LLAMA.resume()                                # (nothing when it isn't paused)
            if LLAMA.stepped_aside and not _leaves_card(LLAMA.stepped_aside):
                LLAMA.take_back(lambda: not QUEUE.busy())
        return
    if LLAMA.paused_for and next_kind != "video":
        threading.Thread(target=LLAMA.resume, daemon=True, name="brain-resume").start()
    if next_kind is None:
        threading.Thread(target=_card_back, args=(time.monotonic(),), daemon=True, name="card-back").start()


def _ram_back() -> None:
    """ComfyUI gives a video's memory back a moment after it answers; the chat model sizes itself from what is free."""
    end = time.monotonic() + 15
    while COMFY.running() and not LLAMA.asleep and 0 < _ram()[0] < BASALT_RAM_GB + 2 and time.monotonic() < end:
        time.sleep(0.25)


def _after_video(ended: float) -> None:
    """After a video with nothing behind it: the chat model comes back first, then the last picture model is read."""
    global CARD_WANTED
    CARD_WANTED = ended
    idle = lambda: CARD_WANTED == ended and not QUEUE.busy() and not QUEUE.waiting()  # noqa: E731
    _ram_back()
    if LLAMA.paused_for:
        LLAMA.resume()
    try:
        LLAMA.take_back(idle)
    except UserFacing:
        log.warning("the chat model did not come back after a video")
    if idle():
        _warm_pictures(COMFY.last_picture)


CARD_WANTED = 0.0                     # when picture work last ended: only the newest wait gives the card back


def _card_back(ended: float) -> None:
    """12-23: when no more picture work follows within a moment, the chat model gets the whole card back."""
    global CARD_WANTED
    CARD_WANTED = ended
    back = LLAMA.stepped_aside
    if back and (LLAMA.asleep or (_from_memory(back) and time.monotonic() >= LLAMA.linux_off)):
        time.sleep(max(1.0, _tune("memory_back_s", 1)))      # 12-25: seconds to come back, so no reason to hold off
    else:
        end = time.monotonic() + max(1.0, _tune("basalt_back_s", 120))
        while CARD_WANTED == ended and time.monotonic() < end:   # a newer picture ends this wait
            time.sleep(min(1.0, max(0.05, end - time.monotonic())))
    if CARD_WANTED == ended:
        LLAMA.take_back(lambda: CARD_WANTED == ended and not QUEUE.busy() and not QUEUE.waiting())


WARM_RAM_GB = 20                                      # a picture model is 13-17 GB; below this nothing is read ahead


def _warm_pictures(rid: str | None) -> None:
    """Reads a picture model in ahead of the first picture, as a hidden job in the line that gives way to anything else.
    Never an 18+ one, and only beside a chat model that stays for pictures."""
    phone_id = next((k for k, x in COMFY_RECIPES.items() if x == rid), None)
    if (phone_id is None or rid in _adult_models() or not COMFY.available() or not _recipe_ready(CREATE_RECIPES[rid])
            or (COMFY.running() and (rid == COMFY.last_recipe or rid in COMFY.warmed)) or _leaves_card(LAST_BRAIN)
            or _tune("picture_ram_gb", 0) > 0 or 0 < _ram()[0] < WARM_RAM_GB or LEFT_AT is not None
            or QUEUE.loop is None):
        return
    job = Job("warm", {"for": "make", "model": phone_id, "safe": True}, "")
    job.kind = "ahead"                                # nobody is about to draw: it borrows no card (queue_runner)
    QUEUE.loop.call_soon_threadsafe(_line_up_ahead, job)


def _line_up_ahead(job) -> None:
    if not QUEUE.busy() and not QUEUE.waiting():
        QUEUE.submit(job, QUEUE.loop)


async def queue_runner(app):
    """11-17: one job on the card at a time, in line order, whether or not its phone is still connected."""
    QUEUE.wake = asyncio.Event()
    QUEUE.loop = asyncio.get_running_loop()

    async def loop_():
        global LAST_USE
        loop = asyncio.get_running_loop()
        while True:
            if not QUEUE.waiting():
                QUEUE.wake.clear()
                await QUEUE.wake.wait()
                continue
            try:
                async with GPU:                              # the same lock idle unload / tray unload / free use
                    job = next(iter(QUEUE.waiting()), None)  # pick after the lock: the order may have changed
                    if job is None:
                        continue
                    job.state, job.started, job._pos = "running", time.monotonic(), 0
                    QUEUE._announce()
                    job.publish({"t": "status", "v": "Starting…"})
                    LAST_USE = time.monotonic()
                    payload = _safe_payload(job.op, job.payload)
                    err = None
                    rec = _new_timing_record(job.kind)
                    base = _target(job.op, payload)

                    def timed(payload_, emit_, cancel_, _base=base, _job=job, _rec=rec):
                        _TL.rec = _rec
                        _TL.safe = isinstance(payload_, dict) and payload_.get("safe") is True
                        try:
                            if getattr(_job, "enhance", False):
                                _words_first(_job, emit_)
                            if _job.kind == "ahead":
                                # 12-25: read in beside the chat model, which keeps the card. Borrowing it would mean
                                # giving it back, a resize for nothing.
                                LLAMA.after_load()
                            elif _job.kind == "voice":
                                LLAMA.lend(int(_tune("basalt_lend_video_mib", 9216)), ram=False)
                            else:
                                LLAMA.lend(int(_tune("basalt_lend_video_mib", 9216)) if _job.kind == "video" else None)
                            _job.on_card = True
                            if _job.op == "cutout":
                                _timing(model=CUT_GENERAL)
                            elif _job.op == "upscale":
                                _timing(model=UPSCALER[0])
                            if (getattr(_job, "enhance", False) and not _job.enhance_done.is_set()
                                    and _base in (job_comfy_image, job_comfy_run, job_comfy_edit)):
                                _prepare_pictures(_base, payload_, emit_, cancel_)   # 11-19: alongside the words
                            payload_ = _apply_enhance(_job, payload_, emit_)
                            return _base(payload_, _say_how(_job, emit_), cancel_)
                        finally:
                            _TL.rec = None
                            _TL.safe = False
                    try:
                        await loop.run_in_executor(None, timed, payload, job.emit, job.cancel)
                    except Exception as e:                   # noqa: BLE001
                        log.warning("%s job failed: %s", job.op, e.__class__.__name__)   # never the content
                        err = e
                    finally:
                        job.payload = payload = None         # the photo and prompt go now
                        LAST_USE = time.monotonic()
                        _record_timing(job, rec, err)
                    await asyncio.sleep(0)                   # emits queued just before the end arrive first
                    QUEUE._finished(job, err)
                    try:
                        await loop.run_in_executor(None, _after_job, job.kind, QUEUE.next_kind())
                    except Exception:                        # noqa: BLE001
                        log.warning("after-job step failed")
            except asyncio.CancelledError:
                raise
            except Exception as e:                           # noqa: BLE001 - the line must keep moving
                log.warning("the line's runner hit %s", e.__class__.__name__)
                await asyncio.sleep(1)

    task = asyncio.create_task(loop_())
    try:
        _work_again()
    except Exception as e:                                   # noqa: BLE001 - the server starts whatever is wrong with them
        log.warning("work that was going on was not taken up: %s", e.__class__.__name__)
    try:
        _fetch_again()
    except Exception as e:                                   # noqa: BLE001
        log.warning("downloads that were going on were not taken up: %s", e.__class__.__name__)
    yield
    task.cancel()


async def _watch(job: Job, send, phone: str, reattach: bool = False, after: int = 0):
    """Streams one job to one phone connection. The job never depends on this connection (11-17)."""
    q: asyncio.Queue = asyncio.Queue()
    job.subs.add(q)
    if after and job.op in ("hunt", *KEPT_OPS) and job.phone == phone:      # it has these: a long hunt needn't hold or send them again
        job.results = [r for r in job.results if r["n"] > after]
        if job.op == "work":
            fixer_work.collected(job.id, after)
    try:
        if not job.hidden:
            own = job.phone == phone
            first = {"t": "queued", "id": job.id, "position": QUEUE.position(job), "kind": job.kind,
                     "slot": job.slot if own else None, "label": job.label if own else ""}
            if own:
                first["mode"] = job.mode
            if reattach and job.phone == phone:
                first.update(words=job.words, state=job.state)
            await send(first)
        if job.enhanced:                           # a watcher that came after the improved prompt was announced
            await send({"t": "enhanced", "v": job.enhanced})
        if job.op in KEPT_OPS and job.phone == phone and (card := KEPT_OPS[job.op].card_of(job.id)):
            await send({"t": "work", "v": card})
        for r in list(job.results):                # results published before this watcher (re-attach)
            if r["n"] > after:
                await send(r)
        if job.state == "running":
            if job.status:
                await send({"t": "status", "v": job.status})
            if job.progress is not None:
                await send({"t": "progress", "v": job.progress})
        elif job.state == "waiting" and not job.hidden:
            await send({"t": "status", "v": f"In line: {_ordinal(QUEUE.position(job) or 1)}"})
        if job.state in ("waiting", "running") and not job.stop_reason:
            while True:
                try:
                    obj = await asyncio.wait_for(q.get(), timeout=20)
                except asyncio.TimeoutError:
                    await send({"t": "ping"})
                    continue
                if obj is _END:
                    break
                await send(obj)                    # live frames, results included (they carry "n")
        if job.stop_reason:
            await send({"t": "info", "stopped": job.stop_reason})
            await send({"t": "error", "v": STOP_TEXT.get(job.stop_reason, "Stopped.")})
        elif job.state == "failed":
            await send({"t": "error", "v": job.error})
        else:
            await send({"t": "done"})
    except asyncio.CancelledError:
        raise                                      # (finally still detaches)
    except (ConnectionResetError, asyncio.TimeoutError, OSError):
        pass                                       # phone gone or suspended: the job carries on / stays held
    finally:
        job.subs.discard(q)


def _brain_maker() -> str:
    return _model_settings()["maker"]


def _brain_name(repo: str | None = None) -> str:
    """The name of this chat model (none named: the one answering), from its file's name."""
    pack = _pack(repo)
    return _pack_name(pack) if pack else "no chat model"


def _about(slot: str = "") -> str:
    """What the chat is told it is made of: the model answering, its maker and the slot it answers for."""
    return brain_agent.ABOUT.format(model=_brain_name(), maker=_brain_maker(), engine=_engine_kind(),
                                    slot=f', answering for my "{slot}" slot' if slot else "")


async def _op_queue(payload: dict, send, phone: str) -> bool:
    """Answers one `queue` request. True = it already sent its own last frame (done or error)."""
    loop = asyncio.get_running_loop()
    action = payload.get("action")
    if action == "list":
        figs = await loop.run_in_executor(None, _figures)
        brain = {"state": LLAMA.state(), "why": LLAMA.paused_for, "model": _brain_name(LLAMA.repo or LAST_BRAIN),
                 "card_gb": 0.0 if LLAMA.asleep else round(LLAMA.card_gb, 1)}
        said = _room_named(payload["mode"]) if _says_mode(payload) else None
        rows = QUEUE.snapshot(phone, said)
        if "work" not in (payload.get("caps") or []):      # an app from before 12-25 follows it as a hunt
            rows = [{**r, "kind": "hunt"} if r["kind"] == "work" else r for r in rows]
        await send({"t": "info", "queue": {"jobs": rows, **figs, "brain": brain,
                                           "keep_minutes": int(_tune("keep_minutes", 30)),
                                           "recent": _timing_recent(20, (phone, said)),
                                           "averages": _timing_summary((phone, said))}})
    elif action == "watch":
        wanted = str(payload.get("id") or "")
        job = QUEUE.find(wanted)
        if job is None or job.phone != phone:              # another phone's job is as good as gone
            reason = QUEUE.gone.get(wanted, ("That job is no longer on your computer.",))[0]
            await send({"t": "info", "gone": reason})
            await send({"t": "error", "v": reason})
            return True
        try:
            after = max(0, int(payload.get("after") or 0))
        except (TypeError, ValueError):
            after = 0
        await _watch(job, send, phone, reattach=True, after=after)
        return True                                # _watch ends with its own done/error
    elif action == "cancel":
        ids = payload.get("ids") or ([payload["id"]] if payload.get("id") else [])
        n = 0
        for i in ids:
            j = QUEUE.find(str(i))
            if j is not None:
                QUEUE.cancel(j)
                n += 1
        if payload.get("slot"):
            n += QUEUE.cancel_slot(phone, str(payload["slot"]))
        await send({"t": "info", "cancelled": n})
    elif action == "work":                         # pause and go on (12-25); stop is the ordinary cancel
        j = QUEUE.find(str(payload.get("id") or ""))
        state = KEPT_OPS[j.op].steer(j.id, str(payload.get("do") or "")) if j is not None and j.phone == phone and j.op in KEPT_OPS else None
        await send({"t": "info", "work_state": state} if state else {"t": "error", "v": "That work isn't going on any more."})
        return state is None
    elif action == "finish":
        # 12-20: "stop and show me": a video scan stops looking and sends what it found so far (cancel throws it away)
        ids = payload.get("ids") or ([payload["id"]] if payload.get("id") else [])
        n = 0
        for i in ids:
            j = QUEUE.find(str(i))
            if j is not None and j.phone == phone and j.op == "video_scan" and j.state in ("waiting", "running"):
                j.finish.set()
                n += 1
        await send({"t": "info", "finishing": n})
    elif action == "update":
        # 12-20: change a running video scan from the chat ("also look for keys", "skip this one", "only 3 videos")
        ids = payload.get("ids") or ([payload["id"]] if payload.get("id") else [])
        if not ids and payload.get("slot"):
            ids = [j.id for j in QUEUE.jobs if j.phone == phone and j.slot == str(payload["slot"])
                   and j.op == "video_scan" and j.state in ("waiting", "running")]     # by place: this phone's own
        change = payload.get("change") if isinstance(payload.get("change"), dict) else {}
        allowed = {k: change[k] for k in ("find", "add_find", "remove_find", "event", "videos", "skip", "survey_s",
                                          "verdict")     # 12-21: my yes / no on a suspect the scan showed me
                   if k in change}
        n = 0
        for i in ids:
            j = QUEUE.find(str(i))
            if j is not None and j.phone == phone and j.op == "video_scan" and j.state in ("waiting", "running") and allowed:
                if j.state == "waiting":                    # not started yet: the change goes into its request
                    for k, v in allowed.items():
                        if k in ("find", "event", "videos", "survey_s"):
                            j.payload[k] = v
                        elif k == "add_find":
                            j.payload["find"] = list(j.payload.get("find") or []) + list(v or [])
                else:
                    j.changes.put(allowed)
                n += 1
        await send({"t": "info", "updated": n})
    elif action == "move":
        j = QUEUE.find(str(payload.get("id") or ""))
        if j is None or j.state != "waiting":
            await send({"t": "error", "v": "That job isn't waiting any more."})
            return True
        k = QUEUE.move(j, int(payload.get("to") or 1))
        await send({"t": "info", "moved": True, "position": k})
    elif action == "ack":
        j = QUEUE.find(str(payload.get("id") or ""))
        if j is not None and j.phone == phone:
            QUEUE.ack(j)
        await send({"t": "info", "acked": True})
    else:
        await send({"t": "error", "v": "Your computer doesn't know that request."})
        return True
    return False


async def _op_stop_all(payload: dict, send, phone: str) -> bool:
    n = QUEUE.stop_all("stop_all", drop_held=True)
    await asyncio.get_running_loop().run_in_executor(None, _comfy_stop_now)
    await send({"t": "info", "stopped": n})
    return False


def _unload_everything():
    LLAMA.resume_wanted = False
    LLAMA.paused_for = None
    LLAMA.stop()
    MEMORY.empty("stopped")
    ENGINE.unload()                                    # also ends the helper process
    COMFY.free()                                       # ComfyUI keeps running, empty: no cold start next time
    SPEAKER.stop()


async def _op_free_memory(payload: dict, send, phone: str) -> bool:
    loop = asyncio.get_running_loop()
    n = QUEUE.stop_all("stop_all", True)
    await loop.run_in_executor(None, _comfy_stop_now)
    # 11-17: wait for the stopped job's thread to return, but keep the line to the phone alive: a thread inside a model
    # load cannot be interrupted and can take over 100 s, and the tunnel cuts a silent connection at 100 s.
    while True:
        try:
            await asyncio.wait_for(GPU.acquire(), 20)
            break
        except asyncio.TimeoutError:
            await send({"t": "ping"})
    try:
        await loop.run_in_executor(None, _unload_everything)
    finally:
        GPU.release()
    figs = await loop.run_in_executor(None, _figures)
    await send({"t": "info", "freed": True, "stopped": n, **figs})
    return False


async def _op_leave(payload: dict, send, phone: str) -> bool:
    """11-18: the phone app went to the background. Loads nothing and never waits for the line: it only starts the
    leave grace (see _leave_free_due). Any later request other than "leave" cancels it (handle)."""
    global LEFT_AT
    LEFT_AT = time.monotonic()
    await send({"t": "info", "leaving": True})
    return False


def _leave_free_due(now: float, left_at: float | None, grace: float, busy: bool, waiting: int, chats: int,
                    gpu_locked: bool) -> bool:
    """11-18: free the PC now? Only when a phone left, nobody came back since, the feature is on (grace > 0), the
    grace has passed, nothing runs or waits in the line, no chat is streaming and nothing holds the card. Held results
    do not count (they are bytes in RAM and stay held). A job running at leave time finishes first."""
    if left_at is None or grace <= 0:
        return False
    if busy or waiting or chats or gpu_locked:
        return False
    return now - left_at >= grace


def _leave_free(keep_chat: bool = False):
    """The owner LEFT: Fixer has been off screen on his phone (backgrounded, switched away or locked) for his
    free-up-after-leaving time (default 5 min), nobody came back, and nothing runs or waits. 11-19: this now clears the
    graphics card and the chat model's RAM, but keeps the picture engine running, so the next picture pays no cold
    engine start. 12-25: the picture models' RAM goes too, as this is his time for freeing the computer
    ("pictures_keep_after_leave" 1 keeps them in RAM). ComfyUI itself stops only after IDLE_UNLOAD (20 min)
    with no use at all (idle_unloader). The chat model reloads in seconds on return; the iPhone answers meanwhile.
    A paused chat model stays off. `keep_chat`: the chat model stays for now ("leave_chat_minutes")."""
    ENGINE.unload()                                    # also ends the helper process
    if not SPEAKING:
        SPEAKER.stop()
    if not keep_chat:
        LLAMA.stop_for_good()
    if _tune("pictures_keep_after_leave", 0) >= 1:     # the engine keeps running either way
        COMFY.unload_card()
    else:
        COMFY.free()


FREE_AFTER_MIN: float | None = None   # 11-18: the owner's free-after-leaving choice from the phone; None = unset
FREE_AFTER_SAVED: float | None = None  # 11-18: what free_after.json really holds (None = nothing saved / not read)


def _parse_free_after(v) -> float | None:
    """11-18: the phone's "free_after_min": a real number 0..1440, else None (ignored: bool, text, NaN, negative)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    if v != v or v < 0 or v > 1440:
        return None
    return v


def _free_after_file() -> Path:
    return ROOT / "free_after.json"


def _load_free_after() -> float | None:
    """11-18: the saved free-after-leaving choice (main() reads it at start, never the import, so the checks
    are not touched by a leftover file). Missing, unreadable or invalid = None (unset)."""
    try:
        data = json.loads(_free_after_file().read_text(encoding="utf-8"))
    except Exception:                                  # noqa: BLE001
        return None
    return _parse_free_after(data.get("free_after_min")) if isinstance(data, dict) else None


def _save_free_after(choice: float) -> bool:
    """11-18: keeps the choice across restarts: only that number, written to a temp file then swapped in. On success
    FREE_AFTER_SAVED records what the file now holds; on failure it is left alone, so the next send tries again."""
    global FREE_AFTER_SAVED
    path = _free_after_file()
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps({"free_after_min": choice}), encoding="utf-8")
        os.replace(tmp, path)
        FREE_AFTER_SAVED = choice
        return True
    except Exception:                                  # noqa: BLE001
        log.warning("could not save the free-after choice")
        try:
            tmp.unlink()
        except Exception:                              # noqa: BLE001
            pass
        return False


def _leave_grace_s(choice: float | None, default_min: float) -> float:
    """11-18: seconds after a leave before the PC frees itself: his choice, else leave_free_minutes. 0 = never."""
    return (default_min if choice is None else choice) * 60


def _idle_limit_s(choice: float | None, idle_unload: float) -> float:
    """11-18: the idle rule's limit in seconds (also the backstop when no "leave" arrives). Unset: IDLE_UNLOAD.
    0 ("never"): never. Otherwise the longer of IDLE_UNLOAD and his choice, so "1 hour" really is an hour."""
    if choice is None:
        return idle_unload
    if choice <= 0:
        return float("inf")
    return max(idle_unload, choice * 60)


LEFT_KEPT: float | None = None   # the leave for which everything but the chat model has gone


async def _leave_check(now: float | None = None) -> bool:
    """One pass of the leave rule (from the idle loop, every 30 s). True = it freed something. With
    "leave_chat_minutes" longer than the grace, the chat model goes in a second step."""
    global LEFT_AT, LEFT_KEPT
    if LLAMA.starting:                                 # 11-18: a chat model start holds its lock for minutes; next pass
        return False
    grace = _leave_grace_s(FREE_AFTER_MIN, _tune("leave_free_minutes", 5))   # read live; 0 turns it off
    now = time.monotonic() if now is None else now
    keep = _tune("leave_chat_minutes", 0) * 60
    first = keep > grace and LEFT_KEPT != LEFT_AT
    wait = grace if first or keep <= grace or grace <= 0 else keep
    if not _leave_free_due(now, LEFT_AT, wait, QUEUE.busy(), len(QUEUE.waiting()), CHATS_ACTIVE + fixer_work.active(), GPU.locked()):
        return False
    if FILING is not None and not first:                # a chat's lines are being written: that long, and no longer
        if now - LEFT_AT < wait + _tune("file_hold_s", 120):
            return False
        _filing_stop()
    async with GPU:
        if LEFT_AT is None or QUEUE.busy() or QUEUE.waiting():     # someone came back while we waited for the lock
            return False
        if first:
            LEFT_KEPT = LEFT_AT                        # LEFT_AT stays: the chat model's own time still runs
        else:
            LEFT_AT = None                             # once per leave
        await asyncio.get_running_loop().run_in_executor(None, *((_leave_free, True) if first else (_leave_free,)))
    return True


async def _op_forget_chat(payload: dict, send, phone: str) -> bool:
    """The phone deleted chats: whatever they left here goes, and the answer says which are gone for certain."""
    said = payload.get("chats") if isinstance(payload.get("chats"), list) else []
    ids = list(dict.fromkeys(x for x in said if isinstance(x, str) and re.fullmatch(r"[0-9A-Fa-f-]{36}", x)))[:200]
    chats = {"chat:" + i.casefold(): i for i in ids}
    mine = [j for j in QUEUE.all() if j.phone == phone and _chat_of(j.slot).casefold() in chats]
    for j in mine:
        QUEUE.cancel(j, "cancelled", _announce=False)
    QUEUE._announce()
    answers = _stop_answers(set(chats), phone)           # and the answer being written over an open connection
    end = time.monotonic() + 20                          # their threads end first: one still running would write again
    while time.monotonic() < end and (any(j in QUEUE.all() for j in mine) or any(not e["done"].is_set() for _, e in answers)):
        await asyncio.sleep(0.2)
    busy = {chats[_chat_of(j.slot).casefold()] for j in mine if j in QUEUE.all()}
    keys, went = _take_keys(payload), []
    left = await asyncio.get_running_loop().run_in_executor(None, _forget_chats, chats, keys, went)
    for i in sorted(busy):
        left.setdefault(i, []).append("work that is still stopping")
    for i in sorted({chats[c] for c, e in answers if not e["done"].is_set()}):
        left.setdefault(i, []).append("an answer that is still stopping")
    await send({"t": "info", "forgot_chats": [i for i in ids if i not in left], "left": left,
                **({"casebook": {"removed": sum(went)}} if sum(went) else {})})
    return False


def _forget_chats(chats: dict[str, str], keys: dict | None = None, went: list | None = None) -> dict[str, list[str]]:
    """`chats`: {"chat:<id in lower case>": the id as sent}. Returns {id: what is still there}. `keys`: the phone's, for what they
    left in a sealed mode's casebook (without them it goes before that book is read again); `went` takes how many lines that was."""
    def gone(slot) -> bool:
        return _chat_of(slot).casefold() in chats

    left: dict[str, list[str]] = {}
    for k in chats:
        brain_memory.RECORDS.kill(k)                     # first: nothing can be written into it from here on
    SHELF.drop(gone)
    with CARRY_LOCK:
        for s in [s for s in CARRY if gone(s)]:
            del CARRY[s]
    for kept in (MADE, SPEED):
        for e in [e for e in list(kept) if gone(e["slot"])]:
            kept.remove(e)
    for k in [k for k in list(THOUGHTS) if gone(k)]:     # "chat:<id>:<print of the answer>"
        THOUGHTS.pop(k, None)
    with ROOM_LOCK:
        for k in chats:
            ROOMS.pop(k, None)
            EFFORT_READ.pop(k, None)
        for r in list(TIMINGS):
            if r.get("chat") in chats:
                r.pop("chat")
    for k in chats:
        TAKES.pop(k, None)                               # takes of a voice nobody picked
        VOICE_ASKED.pop(k, None)
    SPEAKER.stop()                                       # the speaker keeps no text, but its program has seen it
    if not fixer_self.forget_chats(set(chats)):
        for i in chats.values():
            left.setdefault(i, []).append("the record of the code it read")
    fixer_code.forget(set(chats))
    terminal_gone = fixer_term.forget(set(chats))        # before the projects: a program in one holds its folder
    if not (fixer_work.forget_chats(set(chats)) & terminal_gone):
        for i in chats.values():
            left.setdefault(i, []).append("its code project")
    fixer_links.forget(set(chats))                       # results it still holds
    if not (fixer_fetch.forget(set(chats)) & fixer_place.forget(set(chats)) & fixer_yes.forget(set(chats))):
        for i in chats.values():
            left.setdefault(i, []).append("files it fetched")
    if not KEPT.forget_chats(set(chats)):
        for i in chats.values():
            left.setdefault(i, []).append("skills it saved")
    for k in brain_memory.RECORDS.disk.forget(set(chats)):
        left.setdefault(chats[k], []).append("the computer's record of it")
    lines, well = brain_memory.RECORDS.settle(keys or {})
    if went is not None:
        went.append(lines)
    if not well:
        for i in chats.values():
            left.setdefault(i, []).append("the notes it left in the casebook")
    shown, brain_memory.RECORDS.unshown = brain_memory.RECORDS.unshown, set()     # other chats of that mode had read them
    for k in [k for k in list(THOUGHTS) if _chat_of(k).casefold() in shown]:
        THOUGHTS.pop(k, None)
    engine = getattr(LLAMA, "key", None)
    seen = bool(engine) and any(SERVED.get(c) == engine for c in shown)
    in_use = CHATS_ACTIVE > 0 or QUEUE.busy() or getattr(LLAMA, "starting", False)
    drew = [c for c in chats if c in DREW]
    if drew:                                             # its last pictures and prompts, in the picture engine's memory
        if QUEUE.busy() or COMFY.free() is False:
            for c in drew:
                left.setdefault(chats[c], []).append("the picture engine's memory")
        else:
            if _worker_alive():
                ENGINE.unload()
            DREW.difference_update(drew)
    read = [c for c in chats if seen or (SERVED.get(c) and SERVED[c] == engine)]
    if read:                                             # only stopping the engine lets go of a chat it has read
        repo = LLAMA.repo
        if not in_use:
            LLAMA.stop()
        if in_use or LLAMA.alive():
            for c in read:
                left.setdefault(chats[c], []).append("the chat model's memory")
        elif repo and LEFT_AT is None:                   # he is still here: the model comes back by itself
            threading.Thread(target=lambda: _quietly(lambda: LLAMA.ensure(repo, gguf_choice(repo), lambda s: None)),
                             daemon=True).start()
    for c in chats:
        if chats[c] not in left:
            SERVED.pop(c, None)
    return left


def _sweep() -> None:
    """Every half minute: what chats left behind in memory goes after a day, whether or not anyone chats."""
    old = time.time() - KEEP_S
    try:
        for e in [e for e in list(MADE) if e.get("at", old + 1) < old]:
            MADE.remove(e)
        for k in [k for k, v in list(THOUGHTS.items()) if v[0] < old]:
            THOUGHTS.pop(k, None)
        with ROOM_LOCK:
            for k in [k for k, r in ROOMS.items() if r.get("at", 0) < old]:
                del ROOMS[k]
        for held in (TAKES, VOICE_ASKED):
            for k in [k for k, v in list(held.items()) if v["at"] < old]:
                held.pop(k, None)
        SHELF.prune()
        brain_memory.RECORDS.prune(KEEP_S)
        with ANSWERS_LOCK:                               # 12-25: sealed chats and their keys leave with the chat engine
            if not ANSWERS and not LLAMA.alive() and not LLAMA.starting:
                brain_memory.RECORDS.close({_chat_of(s).casefold() for s in list(CARRY)})
        brain_memory.RECORDS.disk.age(_tune("record_days", 30))
        fixer_self.tidy()
    except Exception as e:                               # noqa: BLE001
        log.warning("sweep: %s", e.__class__.__name__)


ASYNC_HANDLERS = {"queue": _op_queue, "stop_all": _op_stop_all, "free_memory": _op_free_memory, "leave": _op_leave,
                  "forget_chat": _op_forget_chat, "speak": _op_speak}


def _drop_expired_pairings():
    """A temporary pairing past its expiry is deleted from keys.json, not just refused."""
    dropped = []

    def drop(data: dict):
        now = time.time()
        phones = data.get("phones", {})
        gone = [k for k, v in phones.items() if (v.get("expires") and float(v["expires"]) < now)
                or (v.get("pair_by") and float(v["pair_by"]) < now)]      # 11-19: a code nobody used in time
        if not gone:
            return False                               # nothing expired on the fresh copy: no write
        for k in gone:
            phones.pop(k)
        dropped.extend(gone)

    try:
        # 8: under the keys.json lock, from a fresh read (a confirmation that just landed is not undone); a file that
        # can't be read is left alone (and Keys.get has already logged it). Sealed at rest: never a plaintext copy.
        if sec.update_json(KEYS, drop, indent=1):
            log.warning("removed %d expired pairing(s)", len(dropped))
    except Exception:                                  # noqa: BLE001  (busy / unreadable: try again in 30 s)
        return


async def idle_unloader(app):
    """Unloads the image and video models (and any transformers fallback chat model) once nothing has used
    them for IDLE_UNLOAD seconds, and stops the chat engine's model after the same idle time (it holds the last
    conversation in memory; restarting it costs a few seconds on the next chat).
    In use = any request in the last IDLE_UNLOAD (chat, job, the app-open warm-up, the Queue screen), or anything
    in the line or held for collection. The PC can't see the phone: a backgrounded phone is idle after 20 min."""
    async def loop():
        global LAST_USE
        while True:
            await asyncio.sleep(30)
            QUEUE.expire()
            _carry_prune()                         # a parked answer is let go after its half hour
            await asyncio.get_running_loop().run_in_executor(None, _sweep)
            # 11-19: was never called; unused 60 s pairing codes go too. In the executor: it can wait on keys.json.lock
            await asyncio.get_running_loop().run_in_executor(None, _drop_expired_pairings)
            if QUEUE.has_work():                   # queued/running jobs and held results count as use: never unload under them
                LAST_USE = time.monotonic()
            # Idle means no pictures AND no chat: a long chat between pictures no longer unloads the picture model
            # (the next picture then waited 25-110 s to load it again).
            idle = time.monotonic() - max(LAST_USE, LAST_CHAT, LAST_SEEN)
            limit = _idle_limit_s(FREE_AFTER_MIN, IDLE_UNLOAD)       # 11-18: the owner's choice stretches it or ends it
            if ENGINE.kind and not GPU.locked() and idle > limit:
                async with GPU:
                    await asyncio.get_running_loop().run_in_executor(None, ENGINE.unload)
            # The chat model too: its prompt cache holds the last conversation, so it never outlives the idle time.
            if LLAMA.alive() and not GPU.locked() and CHATS_ACTIVE == 0 and idle > limit and not fixer_work.active():
                await asyncio.get_running_loop().run_in_executor(None, LLAMA.stop)
            # A model file kept in memory (after a picture, or after "leave") goes by the same rule.
            if (MEMORY.proc is not None and not LLAMA.running() and not LLAMA.starting and not GPU.locked()
                    and CHATS_ACTIVE == 0 and idle > limit):
                await asyncio.get_running_loop().run_in_executor(None, MEMORY.empty, "idle")
            if SPEAKER.running() and not SPEAKING and idle > limit:
                await asyncio.get_running_loop().run_in_executor(None, SPEAKER.stop)
            if COMFY.ram_gb > 0 and not GPU.locked():          # 12-25: kept picture models give way to other programs
                await asyncio.get_running_loop().run_in_executor(None, _pictures_give_way)
            # ComfyUI holds the last photos, prompts and results in memory and its private folder: same idle rule.
            if COMFY.running() and not GPU.locked() and idle > limit:
                async with GPU:
                    await asyncio.get_running_loop().run_in_executor(None, COMFY.stop)
            _quietly(_filing_tick)                 # 12-25: a quiet chat's lines, before its memory can be freed just below
            # A pause can never outlive its video, even if the runner's after-job step was skipped by an error.
            try:
                await _leave_check()                   # 11-18: the phone left: free the PC after a short grace
            except Exception:                          # noqa: BLE001
                log.warning("leave free failed")
            if LLAMA.paused_for and not QUEUE.busy() and not QUEUE.waiting():   # (a leave-free above cleared it)
                threading.Thread(target=LLAMA.resume, daemon=True, name="brain-resume").start()
            await asyncio.get_running_loop().run_in_executor(None, _drop_expired_pairings)
    task = asyncio.create_task(loop())
    yield
    task.cancel()


def lower_priority():
    """Below-normal priority: games and everything else on the PC win."""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
        else:
            os.nice(10)
    except Exception:
        pass


CLOSED = False                                         # this start closed itself (local.json "process_lock"); on /local/state


def close_process() -> bool:
    """12-25: other programs of the owner's Windows account can no longer open this process to read or write its memory or to copy
    its handles. They can still end it and ask how it is: taskkill, the tray and fixerctl need that.
    Only the process is closed, NOT its threads: another program of the account can still open each of them with every right and,
    by taking one over, run code in here and read the memory. Nor does it stop an administrator, a driver, a program that had the
    process open before, or one that copies the handle of the launcher that started it.
    True = opening the process for reading was tried and refused."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    V = ctypes.c_void_p
    adv, k = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(V), V]
    adv.SetKernelObjectSecurity.argtypes = [V, wintypes.DWORD, V]
    k.GetCurrentProcess.restype = k.OpenProcess.restype = V
    k.CloseHandle.argtypes = k.LocalFree.argtypes = [V]
    # Windows itself: everything. The owner (OW; naming it also takes away an owner's right to change this list): TERMINATE,
    # SYNCHRONIZE, QUERY_INFORMATION and its LIMITED form. Without QUERY_INFORMATION taskkill is refused.
    sd = V()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:P(A;;0x1FFFFF;;;SY)(A;;0x101401;;;OW)", 1, ctypes.byref(sd), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not adv.SetKernelObjectSecurity(k.GetCurrentProcess(), 0x80000004, sd):   # the list, and nothing inherited into it
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        k.LocalFree(sd)
    h = k.OpenProcess(0x0010, False, os.getpid())          # PROCESS_VM_READ
    if h:
        k.CloseHandle(h)
        return False
    return ctypes.get_last_error() == 5


def _deny() -> web.Response:
    return web.Response(status=401, text="no")


async def handle(request: web.Request) -> web.StreamResponse:
    global LAST_CHAT, CHATS_ACTIVE, LAST_SEEN, LEFT_AT, FREE_AFTER_MIN, FREE_AFTER_SAVED
    op = request.match_info["op"]
    if op not in JOBS:
        return web.Response(status=404)
    phone = request.headers.get("X-Fixer-Phone", "")
    stamp = request.headers.get("X-Fixer-Time", "")
    key = KEYSTORE.get(phone)
    if not key or not stamp.isdigit() or abs(time.time() - int(stamp)) > CLOCK_SKEW:
        return _deny()
    body = await request.read()
    aad = f"{PROTOCOL}|{op}|{phone}|{stamp}"
    try:
        payload = json.loads(unseal(key, body, aad.encode()))
    except Exception:
        return _deny()
    if not REPLAY.fresh(body[:12]):
        return _deny()
    del body
    if KEYSTORE.pending(phone):
        # 11-19: first use of a fresh code: it is now a real pairing. In the executor: it can wait on keys.json.lock
        await asyncio.get_running_loop().run_in_executor(None, confirm_pairing, phone)
    if op in ("leave", "warm") and isinstance(payload, dict):    # 11-18: the owner's free-after-leaving choice
        choice = _parse_free_after(payload.get("free_after_min"))
        if choice is not None:
            FREE_AFTER_MIN = choice
            # 11-18: survives a restart. Compared with what is really in the file, not with memory, so a save that
            # failed is tried again the next time the phone sends the value.
            if choice != FREE_AFTER_SAVED:
                _save_free_after(choice)

    resp = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
    await resp.prepare(request)
    if op != "leave":
        LAST_SEEN = time.monotonic()                   # every authenticated request is "in use" (idle stop)
        LEFT_AT = None                                 # 11-18: someone is back: no leave-free
    seq = 0

    async def send(obj: dict):
        nonlocal seq
        frame = seal(key, json.dumps(obj).encode(), f"{aad}|{seq}".encode())
        # 11-17: a phone suspended in the background stops reading; an unbounded write would hang on a full buffer
        # forever. At least ~200 KB/s, so a 10 MB video over a slow away connection isn't cut off.
        await asyncio.wait_for(resp.write(struct.pack(">I", len(frame)) + frame), timeout=30 + len(frame) / 200_000)
        seq += 1

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    cancel = threading.Event()

    def emit(obj: dict):
        loop.call_soon_threadsafe(queue.put_nowait, obj)

    async def run_streaming():
        """Chat, status, search, forget, config: never wait for the line; stream the job's frames as they come."""
        target = job_brain_warm if op == "warm" else JOBS[op]       # app-open warm-up: the chat model
        fut = loop.run_in_executor(None, target, payload, emit, cancel)
        getter = asyncio.ensure_future(queue.get())
        sent = 0                                       # characters of the reply so far
        while True:
            # Every 20 s of silence a "ping" frame (the phone ignores it): Cloudflare cuts a connection that says
            # nothing for 100 s, and a video's first model load can take that long.
            done, _ = await asyncio.wait({getter, fut}, timeout=20, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                await send({"t": "ping"})
                continue
            if getter in done:
                # 12-23 (typing and the whole app turned sluggish while a reply streamed): the model writes ~300 pieces a
                # second and the phone redraws the whole reply for each. Pieces that come within a moment go as one; the
                # moment grows with the reply, since a longer one takes longer to draw.
                frames = [getter.result()]
                if frames[0].get("t") in ("text", "thought"):
                    if sent:
                        await asyncio.sleep(min(0.35, 0.08 + sent / 40_000))
                    while not queue.empty():
                        f = queue.get_nowait()
                        if f.get("t") == frames[-1].get("t") and f.get("t") in ("text", "thought"):
                            frames[-1] = {**frames[-1], "v": (frames[-1].get("v") or "") + (f.get("v") or "")}
                        else:
                            frames.append(f)
                for f in frames:
                    sent += len(f.get("v") or "") if f.get("t") in ("text", "thought") else 0
                    await send(f)
                getter = asyncio.ensure_future(queue.get())
                continue
            getter.cancel()
            await asyncio.sleep(0)                 # let emits queued just before the end arrive
            while not queue.empty():
                await send(queue.get_nowait())
            fut.result()                           # raises the job's error, if any
            return

    try:
        if op == "warm" and isinstance(payload, dict) and payload.get("for") == "settings":
            await send({"t": "info", "warm": False})     # 11-18: only records free_after_min (above); loads nothing
            await send({"t": "done"})
        elif op in ASYNC_OPS:
            if not await ASYNC_HANDLERS[op](payload, send, phone):
                await send({"t": "done"})
        elif op in QUEUED_OPS and not (op == "warm" and payload.get("for") != "make"):
            # 11-17: pictures, edits and videos line up (see JobQueue) and run whether or not this phone stays
            # connected: a backgrounded phone is suspended by iOS ~30 s later, and the job must not die with it.
            # A new request from the same place replaces that place's unfinished one (the old newest-wins).
            if op == "warm" and (QUEUE.busy() or QUEUE.waiting()):
                await send({"t": "info", "warm": False})
                await send({"t": "done"})
                return resp
            op, payload = _chat_change(op, payload)   # 12-17: a chat change / "More like this" runs as Make's does
            job = Job(op, payload, phone)
            payload = None                             # the Job owns it until it runs
            try:
                replaced = QUEUE.submit(job, loop)
            except UserFacing as e:
                await send({"t": "error", "v": _plain(e)})
                return resp
            if any(j.state == "running" for j in replaced):
                await send({"t": "status", "v": "Stopping the previous request…"})
            if job.enhance:                            # the brain improves the words while the job waits in line
                _start_words(job, loop)
            await _watch(job, send, phone)
        else:
            if op == "chat" and isinstance(payload, dict) and payload.get("background") is True:
                payload = {k: v for k, v in payload.items() if not k.startswith("_")}      # private keys: never from the phone
                payload.update(_queue=[j for j in QUEUE.snapshot() if j["kind"] != "chat"], _eta_s=QUEUE.eta_running(),
                               _phone=phone, _loop=loop, ack=True)
                job = Job(op, payload, phone)
                payload = None
                QUEUE.start_side(job, loop)
                await _watch(job, send, phone)
                return resp
            if op == "forget":
                QUEUE.clear()                          # the line, held results and gone ids, before the rest
            if op == "chat":
                payload.pop("_queue", None)            # private keys: never taken from the phone
                payload.pop("_slot", None)
                payload.pop("_loop", None)
            if op == "code" and isinstance(payload, dict):
                payload = {**{k: v for k, v in payload.items() if not k.startswith("_")}, "_phone": phone}
            if op == "warm" and isinstance(payload, dict):
                payload["_phone"] = phone              # 11-19: whose held results to count (never from the phone)
            if op in ("chat", "warm") and isinstance(payload, dict):
                payload.pop("_eta_s", None)
                payload["_queue"] = [j for j in QUEUE.snapshot() if j["kind"] != "chat"]
                payload["_eta_s"] = QUEUE.eta_running()
            # Chat runs in the chat engine (its own process, already resident), so it never waits behind an image
            # job. The rare transformers fallback takes its own lock inside job_chat.
            LAST_CHAT = time.monotonic()
            CHATS_ACTIVE += 1
            try:
                await run_streaming()
            finally:
                CHATS_ACTIVE -= 1
                LAST_CHAT = time.monotonic()
            await send({"t": "done"})
    except ConnectionResetError:
        cancel.set()                               # phone went away: stop what is generating for it (not a queued job)
        return resp                                # 12-25: quietly. Raised on, each one wrote 25 lines of error into the log
    except asyncio.CancelledError:
        cancel.set()
        raise
    except Exception as e:
        cancel.set()
        log.warning("%s job failed: %s", op, e.__class__.__name__)
        try:
            await send({"t": "error", "v": _plain(e)})
        except Exception:
            pass
    finally:
        payload = None
    return resp


def _plain(e: Exception) -> str:
    """One plain sentence for the phone."""
    name = e.__class__.__name__
    text = str(e).strip()
    if isinstance(e, UserFacing):
        return text
    if name == "OutOfMemoryError" or "out of memory" in text.lower():
        return "Not enough graphics memory. Try a smaller size or another model."
    if name == "GatedRepoError":
        return "This model needs a Hugging Face sign-in on your computer."
    if name in ("RepositoryNotFoundError", "RevisionNotFoundError", "EntryNotFoundError"):
        return "That model wasn't found on Hugging Face."
    if name in ("LocalEntryNotFoundError", "OfflineModeIsEnabled", "HfHubHTTPError", "ConnectionError",
                "ConnectTimeout", "ReadTimeout", "URLError", "ChunkedEncodingError"):
        return "Couldn't download the model. Check your computer's internet connection."
    return "Something went wrong on your computer. Try again."


LOCAL_HOSTNAMES = ("127.0.0.1", "localhost", "[::1]")


def _local_host_ok(host: str | None, port: int) -> bool:
    """11-18: True only for a Host header naming this PC by loopback: 127.0.0.1, localhost or [::1], with no port or
    exactly `port` (case-insensitive, one trailing dot allowed on the name). This is what defeats DNS rebinding: a
    hostile page that re-points its own name at 127.0.0.1 still sends that name here. Missing/empty/odd = False."""
    if not host or not isinstance(host, str) or host != host.strip() or any(c.isspace() for c in host):
        return False
    host = host.lower()
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return False
        name, rest = host[:end + 1], host[end + 1:]
    elif host.count(":") <= 1:
        name = host.partition(":")[0]
        rest = host[len(name):]
    else:
        return False
    if rest and rest != f":{int(port)}":
        return False
    if name.endswith("."):
        name = name[:-1]
    return name in LOCAL_HOSTNAMES


def _from_this_pc(request: web.Request) -> bool:
    # A tunnel (cloudflared) on this PC also connects from 127.0.0.1, but adds forwarding headers.
    # 11-18: a web page open in a browser on this PC can also reach 127.0.0.1; browsers add Origin to those requests.
    # 11-18: and a page using DNS rebinding sends no Origin on a GET but its own hostname as Host: Host must be loopback.
    forwarded = any(h in request.headers for h in ("Cf-Connecting-Ip", "X-Forwarded-For", "Forwarded", "Cf-Ray",
                                                   "Origin"))
    hosts = request.headers.getall("Host", [])
    if len(hosts) != 1 or not _local_host_ok(hosts[0], _own_port(request)):
        return False
    if not _url_host_local(request):                   # 11-18: an absolute request line naming another host
        return False
    return request.remote in ("127.0.0.1", "::1") and not forwarded


def _local_ok(request: web.Request) -> bool:
    """12-24: this PC's own pages (state, timings, unload, quit, health) also need the key only Fixer's own programs can open
    (sec.local_key). Until the frozen recovery code sends it too, they answer as before: it must still prove an update."""
    global _LOCAL_KEYED
    if not _from_this_pc(request):
        return False
    if not _LOCAL_KEYED:
        _LOCAL_KEYED = sec.recovery_knows(ROOT)
        if not _LOCAL_KEYED:
            return True
    given = request.headers.getall("X-Fixer-Key", [])
    try:
        return len(given) == 1 and hmac.compare_digest(given[0].encode("utf-8", "replace"), sec.local_key(ROOT).encode())
    except Exception:                                  # noqa: BLE001  (the key can't be read: closed)
        return False


_LOCAL_KEYED = False


def _url_host_local(request: web.Request) -> bool:
    """11-18: request.url's host (taken from an absolute-form request line when there is one, else from Host) must be
    a loopback name too: 127.0.0.1, localhost or ::1 (yarl drops the brackets), one trailing dot allowed."""
    try:
        h = (request.url.host or "").lower()
    except Exception:                                  # noqa: BLE001  (an unparseable target is refused)
        return False
    if h.endswith("."):
        h = h[:-1]
    return h in ("127.0.0.1", "localhost", "::1")


def _own_port(request: web.Request) -> int:
    """The port this connection came in on (PORT for the real server; the checks' test server uses a spare one)."""
    try:
        return int(request.transport.get_extra_info("sockname")[1])
    except Exception:                                  # noqa: BLE001
        return PORT


async def local_state(request: web.Request) -> web.Response:
    """For the tray icon on this PC only: what's loaded and whether a job is running. No request content."""
    if not _local_ok(request):
        return web.Response(status=404)
    return web.json_response({"loaded": ENGINE.repo, "busy": QUEUE.busy(), "waiting": len(QUEUE.waiting()),
                              "idle_s": int(time.monotonic() - LAST_USE),
                              "pid": os.getpid(), "comfy": COMFY.running(), "llama": LLAMA.running(),   # 11-18
                              "llama_asleep": LLAMA.asleep,
                              "pictures_ram_gb": round(COMFY.ram_gb, 1),
                              # 12-23: for the updater (fixer_update.py); held = finished, not collected by the phone yet
                              "gen": _code_gen(), "chatting": CHATS_ACTIVE, "held": sum(j.op not in KEPT_OPS for j in QUEUE.held()),   # (work's reports are on disk)
                              "free_after_min": FREE_AFTER_MIN,
                              # 11-18: true = proven at start, false = started without (knob 0), null = not running
                              "comfy_guarded": COMFY.guard_state(), "llama_keyed": LLAMA.key_state(), "closed": CLOSED})


# 11-18: the only fields /local/timings hands out. Names of models and recipes and numbers; never the prompt or photo.
TIMING_FIELDS = ("kind", "model", "recipe", "editor", "explicit", "mp", "steps", "count", "load_s", "draw_s",
                 "engine_start_s", "loaded", "runs", "enhance", "enhance_s", "total_s", "ok")


def _timings_report(now: float | None = None) -> dict:
    """11-18: the recent finished jobs (oldest first, newest last), each with its age in seconds instead of its
    monotonic stamp, plus when a phone left, the owner's free-after choice and the idle time. Only TIMING_FIELDS."""
    now = time.monotonic() if now is None else now
    jobs = []
    for r in list(TIMINGS):
        d = {k: r[k] for k in TIMING_FIELDS if k in r}
        for k in ("load_s", "draw_s", "total_s", "engine_start_s", "enhance_s", "mp"):
            if isinstance(d.get(k), float):
                d[k] = round(d[k], 2)
        d["age_s"] = int(now - r.get("at", now))
        jobs.append(d)
    return {"jobs": jobs, "left_s": None if LEFT_AT is None else int(now - LEFT_AT), "free_after_min": FREE_AFTER_MIN,
            "idle_s": int(now - max(LAST_USE, LAST_CHAT, LAST_SEEN))}


async def local_timings(request: web.Request) -> web.Response:
    """11-18: "why was that picture slow", from this PC only: GET /local/timings (see _timings_report)."""
    if not _local_ok(request):
        return web.Response(status=404)
    return web.json_response(_timings_report())


_EXIT = os._exit                                       # 11-18: the checks swap this out
QUIT_GRACE = 20.0                                      # seconds: the process ends by then, cleaned up or not
_QUITTING = threading.Event()


def _shutdown_cleanup():
    """What main()'s finally and /local/quit both run: the chat model, the helper and ComfyUI (which also empties its
    private folder). 11-18: their processes are killed first without waiting for their locks (a start in progress
    holds one for minutes), then each normal stop runs; one failing never skips the next."""
    for proc in (getattr(LLAMA, "proc", None), getattr(COMFY, "proc", None)):
        try:
            if proc is not None and proc.poll() is None:
                proc.kill()
        except Exception:                              # noqa: BLE001
            pass
    for step in (LLAMA.stop_for_good, MEMORY.empty, WORKER.stop, COMFY.stop, SPEAKER.stop):
        try:
            step()
        except Exception:                              # noqa: BLE001
            log.warning("shutdown step failed")


async def _quit_now():
    """11-18: stops every job, then cleans up, then ends the process. A watchdog ends it after QUIT_GRACE seconds
    whatever happens (a thread stuck in a model load can neither be interrupted nor joined: a plain exit would wait for
    it forever). Children not stopped by then die with the server's job object (_JOB.own)."""
    loop = asyncio.get_running_loop()
    watchdog = threading.Timer(QUIT_GRACE, lambda: _EXIT(1))
    watchdog.daemon = True
    watchdog.start()
    await asyncio.sleep(0.2)                           # let the reply go out first
    QUEUE.stop_all("stop_all", drop_held=True)
    done = threading.Event()

    def work():
        try:
            _comfy_stop_now()
            _shutdown_cleanup()
        finally:
            done.set()
    threading.Thread(target=work, daemon=True, name="fixer-quit").start()   # not the executor: it may be full
    while not done.is_set() and watchdog.is_alive():
        await asyncio.sleep(0.1)
    watchdog.cancel()
    try:
        sys.stderr.flush()
        sys.stdout.flush()
    except Exception:                                  # noqa: BLE001
        pass
    _EXIT(0)


async def local_quit(request: web.Request) -> web.Response:
    """11-18: the tray's Turn off / Quit (this PC only, with the header X-Fixer-Local: 1, which a web page cannot send
    without the browser asking first): {"quitting": true}, then the server ends itself (_quit_now)."""
    if not _local_ok(request) or request.headers.get("X-Fixer-Local") != "1":
        return web.Response(status=404)
    if not _QUITTING.is_set():
        _QUITTING.set()
        _QUIT_TASK.append(asyncio.get_running_loop().create_task(_quit_now()))   # held: a bare task can be collected
    return web.json_response({"quitting": True})


_QUIT_TASK: list = []


def _own_code() -> dict:
    """The prints of the scripts this process started on (the suites in checks/ are not run by it, and are saved after a
    deploy's restart)."""
    try:
        return {rel: fixer_update._sha(fixer_update.ROOT / rel) for rel in fixer_update.managed() if "/" not in rel}
    except Exception:                                    # noqa: BLE001
        return {}


GEN, STARTED_CODE = fixer_update.current(), _own_code()  # 12-23: the generation this process started on


def _code_gen() -> str | None:
    """The generation of its own code this process runs. A deploy saves it only after the restart, so one saved later
    counts when it is exactly the code this process started on; a server left over from before an update never takes the
    new one's name."""
    global GEN
    try:
        now = fixer_update.current()
        if now and now != GEN and STARTED_CODE:
            files = (fixer_update.manifest(now) or {}).get("files", {})
            if {k: v for k, v in files.items() if "/" not in k} == STARTED_CODE:
                GEN = now
    except Exception:                                    # noqa: BLE001 - the state answers whatever happens here
        pass
    return GEN


async def local_health(request: web.Request) -> web.Response:
    """12-23: for the updater after it swapped the code (this PC only, with the header X-Fixer-Local: 1): the chat
    still has its own-code tools and they work ({"ok", "why"}). The real proof, a sealed chat the way the phone sends
    it, is made from outside by fixer_probe.py."""
    if not _local_ok(request) or request.headers.get("X-Fixer-Local") != "1":
        return web.Response(status=404)
    return web.json_response(await asyncio.get_running_loop().run_in_executor(None, fixer_self.health))


async def local_unload(request: web.Request) -> web.Response:
    """Tray "Free GPU memory now" (this PC only)."""
    if not _local_ok(request):
        return web.Response(status=404)
    if not GPU.locked():
        async with GPU:
            await asyncio.get_running_loop().run_in_executor(None, ENGINE.unload)
            await asyncio.get_running_loop().run_in_executor(None, LLAMA.stop)   # restarts in seconds on the next chat
            await asyncio.get_running_loop().run_in_executor(None, MEMORY.empty, "stopped")
            # 11-19: the picture models too (it used to leave ComfyUI's ~15 GB in place), the same as the app's Free;
            # ComfyUI itself keeps running, empty, so the next picture has no cold engine start.
            await asyncio.get_running_loop().run_in_executor(None, COMFY.free)
    return web.json_response({"loaded": ENGINE.repo})


@web.middleware
async def _say_why(request: web.Request, handler):
    """12-25: a 401 names its kind, for the app's wording only. Anyone on the network can send a 401, so the app never takes one
    as done."""
    resp = await handler(request)
    if resp.status == 401 and request.path.startswith("/v1/"):
        stamp = request.headers.get("X-Fixer-Time", "")
        fresh = stamp.isdecimal() and abs(time.time() - int(stamp)) <= CLOCK_SKEW
        known = KEYSTORE.get(request.headers.get("X-Fixer-Phone", "")) is not None
        resp.headers["X-Why"] = "unknown" if not known else "sealed" if fresh else "clock"
    return resp


def app() -> web.Application:
    a = web.Application(client_max_size=MAX_BODY, middlewares=[_say_why])
    a.cleanup_ctx.append(idle_unloader)
    a.cleanup_ctx.append(queue_runner)
    if COMFY.available():
        threading.Thread(target=lambda: _quietly(COMFY.ensure), daemon=True, name="comfy-start").start()
    a.router.add_post("/v1/{op}", handle)
    a.router.add_get("/local/state", local_state)
    a.router.add_get("/local/timings", local_timings)
    a.router.add_post("/local/unload", local_unload)
    a.router.add_post("/local/quit", local_quit)
    a.router.add_post("/local/health", local_health)
    # 12-23: the programs of its own that the owner approved to run beside it (fixer_self.Services); they end with it
    threading.Thread(target=lambda: _quietly(fixer_self.SERVICES.start), daemon=True, name="services").start()
    return a


def _seal_configs_at_rest() -> None:
    """11-22: upgrade the persistent config files (pairing keys, macros, LoRA catalog) to DPAPI-sealed at rest, in
    place. Best-effort and idempotent: a file is sealed only after a verified round-trip, and one that can't be sealed
    is left EXACTLY as it was and logged — never crashing startup. A legacy plaintext file is still read fine until it
    migrates, so this can't break pairing. (keys.json carries the AES keys, so it must not sit in plaintext on disk.)"""
    for path in (KEYS, MACROS_FILE, COMFY_LORAS / "library.json", CIVITAI_TOKEN, ROOT / "hf_token"):
        try:
            if sec.migrate(path, json_only=path.suffix == ".json", lock=(path == KEYS)) == "sealed":   # 8: keys.json under its lock
                log.warning("sealed %s at rest", path.name)
        except Exception as e:                         # noqa: BLE001
            log.warning("could not seal %s (left as-is): %s", path.name, e.__class__.__name__)
    for name in sec.shut_proof(ROOT):                  # 12-26: and nothing behind the wall reads what stands for the owner
        log.warning("%s can still be read by programs behind the wall", name)
    if sec.recovery_knows(ROOT):                       # 12-24: and the settings, once going back can open them again
        for name in sec.seal_settings(ROOT):
            log.warning("could not seal %s (left as-is)", name)
    for name in brain_agent.WORDING_NOTES:
        log.warning("wording.json: %s can't be used, the default stands", name)


def main():
    global FREE_AFTER_MIN, FREE_AFTER_SAVED, CLOSED
    if "--selfcheck" in sys.argv:                      # 12-23: a gate of the updater: everything imports, the tools are well formed
        sys.exit(fixer_self.selfcheck())
    if sys.platform == "win32":                        # 12-24: a crash leaves no copy of our memory in AppData; children inherit it
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    if _tune("process_lock", 0):                       # 12-25: before a key or a chat is in memory
        try:
            CLOSED = close_process()
        except Exception as e:                         # noqa: BLE001
            log.warning("closing the process failed: %s", e)
        if not CLOSED:
            log.warning("process_lock is on, but other programs can still open this process")
    _JOB.own()                                         # 11-18: first, before any child: every child dies with us
    if not fixer_wall.guard_me():                      # 12-25: a program of a project can't end or open this process (without it none is run)
        log.warning("this process could not be closed to the programs of projects; none will run")
    hidden = sec.open_run(ROOT)                        # 12-24: photos, videos, the browser's files: wiped, and not listable
    sec.temp_inside(ROOT, empty=True)                  # what versions before this one left in ROOT/tmp
    sec.temp_inside(ROOT, folder=sec.run_folder(ROOT) / "tmp")   # before anything can write: temp files inside, and
    sec.confine(ROOT)                                  # nothing this server's code writes lands outside its folder
    fixer_self.begin()
    try:
        brain_skills.make_first(SKILLS_DIR)              # the first time only, with the two examples
    except Exception as e:                               # noqa: BLE001
        log.warning("the skills folder could not be made: %s", e.__class__.__name__)
    if not hidden or SHOWN:
        log.warning("some folders could not be hidden (run: %s, lasting ones: %d); tried again at the next start", hidden, len(SHOWN))
    lower_priority()
    FREE_AFTER_MIN = FREE_AFTER_SAVED = _load_free_after()   # 11-18: the owner's last free-after-leaving choice
    import shutil
    for old in ("comfy-private", "hand-tmp", "scan-tmp", "basalt-private"):   # where versions before 12-24 kept a job's files
        shutil.rmtree(ROOT / old, ignore_errors=True)
    fe.write_all(BASALT_DIR / "engine")                # 12-26: how each engine is started, in its own folder
    _seal_configs_at_rest()                            # 11-22: seal keys.json / macros.json / library.json at rest
    if _addons_covered():                              # 12-24: before ComfyUI starts and opens them
        try:
            if n := sec.cover_addons(COMFY_LORAS):
                log.warning("%d add-ons could not get a random file name; tried again at the next start", n)
        except Exception as e:                         # noqa: BLE001
            log.warning("the add-ons' file names could not be hidden: %s", e.__class__.__name__)
    global LAST_BRAIN                                  # here, not at import: the first run writes the slots
    LAST_BRAIN = _chat_model() or MOE_BRAIN
    if not KEYS.exists():
        print(f"No phones paired yet. Run:  python pair.py \"My iPhone\"   (keys go in {KEYS})", file=sys.stderr)
    print(f"Fixer Desktop on {HOST}:{PORT}", file=sys.stderr)
    code = 1
    try:
        web.run_app(app(), host=HOST, port=PORT, access_log=None, print=None)
        code = 0
    except BaseException:                              # noqa: BLE001 - shown here: the hard exit below skips it
        import traceback
        traceback.print_exc()
    finally:
        # 11-20: bounded like _quit_now: a cleanup stuck on a lock left a server alive but no longer listening, and
        # the tray (which only checks the process) never started a new one.
        watchdog = threading.Timer(QUIT_GRACE, lambda: _EXIT(code))
        watchdog.daemon = True
        watchdog.start()
        _shutdown_cleanup()                            # chat model, helper, ComfyUI (also empties its private folder)
        try:
            sys.stderr.flush()
            sys.stdout.flush()
        except Exception:                              # noqa: BLE001
            pass
        # 11-18: a plain return would join the executor's threads at exit, and one stuck in a model load never ends
        _EXIT(code)


if __name__ == "__main__":
    main()
