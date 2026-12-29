"""Trainer driver: turns a person's picture set into a LoRA that locks their whole figure, through the sandboxed
ai-toolkit under D:/FixerDesktop/trainer (installed 12-29, see [[fixer-doll-people-library]]).

This module only DRIVES the trainer: it writes the job config, starts ai-toolkit detached, reads its progress, and
finds the LoRA it produces. It does NOT touch the add-on store, the doll card, or the picture set — placing the LoRA
in `.fixer-private`, pointing the doll at it, and building the training images are the server's job (fixer_desktop),
which owns `sec`, the library and the draw pipeline. Keeping those out means this stays import-light (stdlib only) and
testable on its own, and never risks a circular import.

The LoRA ai-toolkit makes for an arch loads against that same arch in ComfyUI, and MOSS here uses the very convrot8
quantisation and skip-layer-22 Fixer draws with, so the result is a family-matched add-on the draw path already applies
(`_job_loras`) with the face swap layered on top.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))
TRAINER = ROOT / "trainer" / "ai-toolkit"
TRAINER_PY = TRAINER / ".venv" / "Scripts" / "python.exe"
OUTPUT = TRAINER / "output"                       # ai-toolkit writes <OUTPUT>/<name>/<name>.safetensors
DATA = ROOT / "trainer" / "data"                  # one folder of images + .txt captions per person
RUNS = ROOT / "trainer" / "runs"                  # a status file and log per run
CONFIGS = ROOT / "trainer" / "configs"            # the job config we hand to run.py

NO_WINDOW = 0x08000000                            # CREATE_NO_WINDOW: no console flash on Windows

# Each Fixer picture maker -> how ai-toolkit trains a LoRA for it, and the add-on `family` the result belongs to (so
# `_job_loras` keeps it for that maker's draws). Base weights are the maker's own trainable base on Hugging Face, NOT
# Fixer's sealed int8 inference file; a LoRA trained on the base applies to the quantised inference model of the same
# arch. Settings elsewhere are tuned for the 16 GB card (quantised base + low-VRAM + gradient checkpointing). MOSS
# trains on its SFT base (what Fixer draws with); Kromoss on the shared MOSS base; Krea 2 on its own; Qwen is the slow
# one (3-bit base + an accuracy-recovery adapter) and is flagged so.
MAKERS: dict[str, dict] = {
    "moss":    {"family": "moss",   "arch": "moss_image",      "name_or_path": "OpenMOSS-Team/MOSS-Image-SFT",
                "qtype": "convrot8", "qtype_te": "convrot8", "res": [768, 1024]},
    "kromoss": {"family": "moss",   "arch": "moss_image:base", "name_or_path": "OpenMOSS-Team/MOSS-Image-Base",
                "qtype": "convrot8", "qtype_te": "convrot8", "res": [768, 1024]},
    "krea2":   {"family": "krea2",  "arch": "krea2",           "name_or_path": "krea/Krea-2-Turbo",
                "qtype": None,       "qtype_te": "qfloat8",  "res": [768, 1024]},
    "qwen21":  {"family": "qwen21", "arch": "qwen_image",      "name_or_path": "Qwen/Qwen-Image",
                "qtype": "uint3|ostris/accuracy_recovery_adapters/qwen_image_torchao_uint3.safetensors",
                "qtype_te": "qfloat8", "res": [512, 768], "slow": True},
}

DEFAULT_STEPS = 1800
DEFAULT_RANK = 16


def supported(maker: str) -> bool:
    """Whether ai-toolkit can train a LoRA for this Fixer maker."""
    return maker in MAKERS


def family_of(maker: str) -> str | None:
    """The add-on family a maker's trained LoRA belongs to, or None if it can't be trained."""
    m = MAKERS.get(maker)
    return m["family"] if m else None


def is_slow(maker: str) -> bool:
    """A maker whose training is the long, heavy case (Qwen: 20B, hours), so the caller can warn first."""
    return bool(MAKERS.get(maker, {}).get("slow"))


def trigger_for(doll_id: str) -> str:
    """A short, unlikely token that cues the person in prompts, derived from their id so it is stable and unique to
    them. Captions for the training set include it, and the draw path adds it as the LoRA's trigger."""
    h = re.sub(r"[^a-z0-9]", "", str(doll_id).lower())[:8] or "person"
    return f"p3rs0n{h}"


def build_config(*, name: str, maker: str, dataset_dir: str | os.PathLike, trigger: str,
                 steps: int = DEFAULT_STEPS, rank: int = DEFAULT_RANK,
                 output_dir: str | os.PathLike = OUTPUT, sample: bool = False) -> dict:
    """The ai-toolkit job for one person's LoRA, tuned for a 16 GB card. Sampling is off by default (no preview
    pictures mid-run, so it finishes sooner). Raises ValueError for a maker ai-toolkit cannot train."""
    m = MAKERS.get(maker)
    if not m:
        raise ValueError(f"maker not trainable: {maker}")
    model: dict = {"name_or_path": m["name_or_path"], "arch": m["arch"],
                   "quantize": True, "quantize_te": True, "qtype_te": m["qtype_te"], "low_vram": True}
    if m.get("qtype"):
        model["qtype"] = m["qtype"]
    train = {"batch_size": 1, "cache_text_embeddings": True, "steps": int(steps),
             "gradient_accumulation": 1, "train_unet": True, "train_text_encoder": False,
             "gradient_checkpointing": True, "noise_scheduler": "flowmatch", "optimizer": "adamw8bit",
             "lr": 1e-4, "dtype": "bf16"}
    process: dict = {
        "type": "sd_trainer",
        "training_folder": str(output_dir),
        "device": "cuda:0",
        "trigger_word": trigger,
        "network": {"type": "lora", "linear": int(rank), "linear_alpha": int(rank)},
        "save": {"dtype": "float16", "save_every": 250, "max_step_saves_to_keep": 1},
        "datasets": [{"folder_path": str(dataset_dir), "caption_ext": "txt", "caption_dropout_rate": 0.05,
                      "shuffle_tokens": False, "cache_latents_to_disk": True, "resolution": list(m["res"])}],
        "train": train,
        "model": model,
    }
    if sample:
        process["sample"] = {"sampler": "flowmatch", "sample_every": 250, "width": 1024, "height": 1024,
                             "prompts": [f"{trigger}, full body, standing, plain background"],
                             "neg": "", "seed": 42, "sample_steps": 20}
    else:
        train["disable_sampling"] = True
    return {"job": "extension", "config": {"name": name, "process": [process]},
            "meta": {"name": name, "version": "1.0"}}


def write_config(name: str, cfg: dict) -> Path:
    """Write the job as JSON (ai-toolkit's loader reads .json directly, so no YAML dependency and no Windows
    backslash-escaping to get wrong). Returns the path to hand to run.py."""
    CONFIGS.mkdir(parents=True, exist_ok=True)
    path = CONFIGS / f"{name}.json"
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return path


def _status_path(name: str) -> Path:
    return RUNS / f"{name}.json"


def read_status(name: str) -> dict:
    """The run's recorded state, or {"state": "none"} when there is no run by that name."""
    try:
        return json.loads(_status_path(name).read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001  (missing / unreadable -> no run)
        return {"state": "none"}


def write_status(name: str, **fields) -> None:
    """Merge fields into the run's status file."""
    RUNS.mkdir(parents=True, exist_ok=True)
    cur = read_status(name)
    if cur.get("state") == "none":
        cur = {}
    cur.update(fields)
    _status_path(name).write_text(json.dumps(cur), encoding="utf-8")


def lora_path(name: str, output_dir: str | os.PathLike = OUTPUT) -> Path | None:
    """The finished LoRA for a run, or None if it isn't there yet. ai-toolkit saves
    <output>/<name>/<name>.safetensors (plus step copies); prefer the final name, else the newest step file."""
    d = Path(output_dir) / name
    final = d / f"{name}.safetensors"
    if final.is_file():
        return final
    steps = sorted(d.glob(f"{name}_*.safetensors"), key=lambda p: p.stat().st_mtime) if d.is_dir() else []
    return steps[-1] if steps else None


def read_progress(name: str, output_dir: str | os.PathLike = OUTPUT) -> dict:
    """Best-effort progress for a run: {state, step, total, lora, error}. step/total come from the status file,
    refined from the last `N/M` the trainer printed to its log; `lora` is the finished file once it is on disk."""
    st = read_status(name)
    step, total = int(st.get("step", 0) or 0), int(st.get("total", 0) or 0)
    try:
        tail = (RUNS / f"{name}.log").read_text(encoding="utf-8", errors="ignore")[-4000:]
        hits = re.findall(r"(\d+)/(\d+)", tail)
        if hits:
            step, total = int(hits[-1][0]), int(hits[-1][1])
    except Exception:                                 # noqa: BLE001  (no log yet)
        pass
    lp = lora_path(name, output_dir)
    return {"state": st.get("state", "none"), "step": step, "total": total,
            "lora": str(lp) if lp else None, "error": st.get("error")}


def ready() -> bool:
    """The trainer is installed and its Python is present."""
    return TRAINER_PY.is_file()


def start(*, name: str, maker: str, dataset_dir: str | os.PathLike, trigger: str,
          steps: int = DEFAULT_STEPS, rank: int = DEFAULT_RANK, sample: bool = False) -> subprocess.Popen:
    """Write the config and launch ai-toolkit. Returns the Popen so the caller can wait on it and poll progress.
    Raises if the trainer isn't installed or the maker can't be trained. The caller installs the LoRA when it lands."""
    if not ready():
        raise RuntimeError("trainer not installed")
    cfg = build_config(name=name, maker=maker, dataset_dir=dataset_dir, trigger=trigger,
                       steps=steps, rank=rank, sample=sample)
    cfg_path = write_config(name, cfg)
    RUNS.mkdir(parents=True, exist_ok=True)
    log = (RUNS / f"{name}.log").open("ab")
    try:
        p = subprocess.Popen([str(TRAINER_PY), "run.py", str(cfg_path)], cwd=str(TRAINER),
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=NO_WINDOW if sys.platform == "win32" else 0)
    finally:
        log.close()
    write_status(name, state="training", pid=p.pid, step=0, total=int(steps), maker=maker, trigger=trigger, error=None)
    return p
