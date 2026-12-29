"""Checks of the LoRA trainer driver (fixer_train.py): the job config it writes for each maker, run status and
progress, and where it finds the finished LoRA. No GPU and no ai-toolkit run — the driver is exercised on its own.

    python desktop/run_tests.py train"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-train-test-")
os.environ["FIXER_HOME"] = TMP                          # the driver's dirs hang off this, so nothing touches the real install
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_train as ft  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


# ---- which makers can be trained, and into which add-on family
check(all(ft.supported(m) for m in ("moss", "kromoss", "krea2", "qwen21")), "every photo maker is trainable")
check(not ft.supported("wan22") and not ft.supported("nope"), "video and unknown makers are not")
check(ft.family_of("moss") == "moss" and ft.family_of("kromoss") == "moss", "moss and kromoss share the moss add-on family")
check(ft.family_of("krea2") == "krea2" and ft.family_of("qwen21") == "qwen21", "krea2 and qwen each get their own family")
check(ft.family_of("nope") is None, "an untrainable maker has no family")
check(ft.is_slow("qwen21") and not ft.is_slow("moss"), "qwen is flagged the slow case, moss is not")

# ---- trigger_for: stable, sanitised, one token, unique per id
tg = ft.trigger_for("AB-12 cd!")
check(tg == ft.trigger_for("AB-12 cd!"), "a trigger is stable for an id")
check(tg.startswith("p3rs0n") and tg.isalnum(), "a trigger is one alphanumeric token")
check(ft.trigger_for("a") != ft.trigger_for("b"), "different ids give different triggers")

# ---- build_config per maker
for maker, arch, path in [("moss", "moss_image", "OpenMOSS-Team/MOSS-Image-SFT"),
                          ("kromoss", "moss_image:base", "OpenMOSS-Team/MOSS-Image-Base"),
                          ("krea2", "krea2", "krea/Krea-2-Turbo"),
                          ("qwen21", "qwen_image", "Qwen/Qwen-Image")]:
    cfg = ft.build_config(name="p_x", maker=maker, dataset_dir="/data/x", trigger="p3rs0nx", steps=1200, rank=16)
    proc = cfg["config"]["process"][0]
    m = proc["model"]
    check(m["arch"] == arch and m["name_or_path"] == path, f"{maker}: arch and base model")
    check(m["quantize"] and m["quantize_te"] and m["low_vram"], f"{maker}: quantised, low-VRAM")
    check(proc["network"]["linear"] == 16 and proc["network"]["linear_alpha"] == 16, f"{maker}: rank 16")
    check(proc["trigger_word"] == "p3rs0nx", f"{maker}: trigger carried")
    check(proc["datasets"][0]["folder_path"] == "/data/x", f"{maker}: dataset folder")
    check(proc["train"]["steps"] == 1200, f"{maker}: steps")
    check(proc["train"].get("disable_sampling") is True and "sample" not in proc, f"{maker}: sampling off by default")
    check(cfg["job"] == "extension" and cfg["config"]["name"] == "p_x", f"{maker}: job shape")

# qwen trains with the 3-bit recovery adapter; moss at convrot8 (matching inference); krea2 has no transformer override
check("uint3" in ft.build_config(name="p", maker="qwen21", dataset_dir="/d", trigger="t")["config"]["process"][0]["model"]["qtype"],
      "qwen trains with the uint3 recovery adapter")
check(ft.build_config(name="p", maker="moss", dataset_dir="/d", trigger="t")["config"]["process"][0]["model"]["qtype"] == "convrot8",
      "moss trains at convrot8, matching inference")
check("qtype" not in ft.build_config(name="p", maker="krea2", dataset_dir="/d", trigger="t")["config"]["process"][0]["model"],
      "krea2 has no transformer qtype override")

# sampling on, when asked: a preview that uses the trigger, no disable flag
sc = ft.build_config(name="p", maker="moss", dataset_dir="/d", trigger="tgr", sample=True)["config"]["process"][0]
check("sample" in sc and "disable_sampling" not in sc["train"] and "tgr" in sc["sample"]["prompts"][0],
      "sample=True adds a preview with the trigger")

# an untrainable maker is refused
try:
    ft.build_config(name="p", maker="wan22", dataset_dir="/d", trigger="t")
    refused = False
except ValueError:
    refused = True
check(refused, "an untrainable maker raises")

# ---- write_config writes parseable JSON (ai-toolkit reads .json directly)
p = ft.write_config("p_write", ft.build_config(name="p_write", maker="moss", dataset_dir="/d", trigger="t"))
check(p.suffix == ".json" and p.is_file(), "config is written as .json")
check(json.loads(p.read_text(encoding="utf-8"))["config"]["name"] == "p_write", "config reloads as JSON")

# ---- status round-trip, field merge, and progress from the log
ft.write_status("run1", state="running", step=0, total=1800)
check(ft.read_status("run1")["state"] == "running", "status round-trips")
ft.write_status("run1", step=10)
st = ft.read_status("run1")
check(st["total"] == 1800 and st["step"] == 10, "status merges fields")
check(ft.read_status("none-such")["state"] == "none", "a missing run reads as none")
(ft.RUNS / "run1.log").write_text("Epoch ... 240/1800 [00:10]\nmore 512/1800 loss 0.1", encoding="utf-8")
pr = ft.read_progress("run1")
check(pr["step"] == 512 and pr["total"] == 1800, "progress reads the last N/M from the log")
check(pr["lora"] is None and pr["state"] == "running", "no LoRA on disk yet")

# ---- lora_path: prefers the final name, falls back to the newest step save
od = Path(TMP) / "out"
(od / "run2").mkdir(parents=True)
check(ft.lora_path("run2", od) is None, "no LoRA before any save")
step_file = od / "run2" / "run2_000000250.safetensors"
step_file.write_bytes(b"x")
check(ft.lora_path("run2", od) == step_file, "falls back to a step save")
final = od / "run2" / "run2.safetensors"
final.write_bytes(b"x")
check(ft.lora_path("run2", od) == final, "prefers the final name")

# ---- ready reflects the trainer python's presence
check(ft.ready() == ft.TRAINER_PY.is_file(), "ready reflects whether the trainer python is there")

print(f"{checks - failed} of {checks} checks passed")
sys.exit(1 if failed else 0)
