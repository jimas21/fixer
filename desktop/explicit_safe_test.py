"""Checks for the phone's per-session Explicit switch (11-19): a job sent with "safe": true uses nothing explicit.
Fakes only: no network, no ComfyUI.

    set FIXER_COMFY=0 && python desktop/explicit_safe_test.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer_explicit_safe_test_")
os.environ["FIXER_HOME"] = TMP
os.environ["FIXER_COMFY"] = "0"
(Path(TMP) / "wording.json").write_text(
    '{"adult_toggles": ["w_listed"], "explicit_pattern": "\\\\b(nsfw|nude|naked|topless|sex\\\\w*|explicit)\\\\b"}', encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_desktop as fd  # noqa: E402

FAILS: list[str] = []
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


try:
    words = "a nude woman on a beach"

    # Old phones (no "safe") keep the old behaviour, untouched.
    old = {"prompt": words, "explicit": True}
    check(fd._safe_payload("image", old) is old, "no safe flag: payload untouched")
    check(fd._safe_payload("image", {"safe": False, "explicit": True})["explicit"] is True, "safe false: untouched")

    # Chat pictures and edits.
    p = {"prompt": words, "explicit": True, "safe": True}
    s = fd._safe_payload("image", p)
    check(s["explicit"] is False, "image: explicit forced false")
    check(p["explicit"] is True, "the original payload is not changed")

    # Videos.
    s = fd._safe_payload("video", {"prompt": words, "explicit": "on", "safe": True})
    check(s["explicit"] == "off", "video: explicit forced off")

    # Make runs: the add-on menu and the explicit editor.
    s = fd._safe_payload("comfy_run", {"recipe": "qwen21", "safe": True,
                                       "values": {"explicit": "On", "editor": "qwen-explicit", "brain_explicit": True}})
    check(s["values"]["explicit"] == "Off", "make: add-on menu forced Off")
    check(s["values"]["editor"] == "auto", "make: explicit editor swapped for Auto, the editor of every mode")
    check("brain_explicit" not in s["values"], "make: brain flag dropped")
    s = fd._safe_payload("comfy_run", {"recipe": "kromoss", "safe": True, "values": {"editor": "qwen21"}})
    check(s["values"]["editor"] == "qwen21", "make: other editors kept")

    # The words alone never turn explicit on inside a safe job.
    check(fd._is_explicit(words), "words are explicit normally")
    fd._TL.safe = True
    try:
        check(not fd._is_explicit(words), "safe job: words never count as explicit")
        check(fd._explicit_video(words, "auto") == 0.0, "safe job: no video add-on on auto")
        check(fd._qwen21_explicit("Off", True, None) is None, "safe job: no 2.1 add-on when Off")
    finally:
        fd._TL.safe = False
    check(fd._is_explicit(words), "after the job: words count again")

    # Add-ons (11-19): the 18+ mark, and safe jobs leave marked ones out (asked for or always on).
    check(fd._lora_is_explicit("x.safetensors", {"name": "Plain style", "explicit": True}), "own mark: 18+")
    check(not fd._lora_is_explicit("nsfw_pose.safetensors", {"name": "NSFW pose", "explicit": False}),
          "own mark beats the name")
    check(fd._lora_is_explicit("y.safetensors", {"name": "Film look", "nsfw": True}), "Civitai NSFW flag: 18+")
    check(fd._lora_is_explicit("nsfw_pose-ab12.safetensors", {"name": "pose"}), "explicit word in the file name")
    check(fd._lora_is_explicit("z.safetensors", {"name": "Film look", "source": "civitai"}),
          "Civitai add-on not looked up yet: counted as 18+")
    check(not fd._lora_is_explicit("z.safetensors", {"name": "Film look", "source": "civitai", "nsfw": False}),
          "Civitai says not NSFW: everyday")
    check(not fd._lora_is_explicit("film_grain.safetensors", {"name": "Film grain", "triggers": ["grainy"]}),
          "ordinary add-on: not 18+")
    # Without the owner's own words nothing unmarked is known to be fine; a list that can't be read counts as missing.
    plain = {"name": "Film grain", "triggers": ["grainy"]}
    own, fd.EXPLICIT_PATTERN_DEFAULT = fd.EXPLICIT_PATTERN_DEFAULT, fd._EXPLICIT_WORDS
    try:
        check(fd._lora_is_explicit("film_grain.safetensors", plain), "no word list: an unmarked add-on counts as 18+")
        check(not fd._lora_is_explicit("film_grain.safetensors", {**plain, "explicit": False}), "no word list: own mark wins")
        check(not fd._lora_is_explicit("z.safetensors", {**plain, "source": "civitai", "nsfw": False}),
              "no word list: Civitai's word counts")
        check(fd._macro_is_explicit({"name": "Film"}, {}, {}), "no word list: an unmarked macro counts as 18+")
    finally:
        fd.EXPLICIT_PATTERN_DEFAULT = own
    settings = fd.sec.load_settings
    fd.sec.load_settings = lambda *a, **k: {"explicit_pattern": "("}
    try:
        check(fd._words_explicit("nude"), "a word list that can't be read falls back to the built-in one")
    finally:
        fd.sec.load_settings = settings

    # What the phone is told about each macro.
    marks = {"hot.safetensors": {"name": "h", "explicit": True}, "ok.safetensors": {"name": "o", "explicit": False}}
    roles = {"realism": {"file": "hot.safetensors"}, "skin-detail": {"file": "ok.safetensors"}}
    for want, m in ((True, {"name": "Film", "explicit": True}), (True, {"name": "Nude study"}),
                    (True, {"name": "Film", "prompt_add": "naked"}), (True, {"name": "Film", "loras": [{"role": "realism"}]}),
                    (True, {"name": "Film", "loras": [{"file": "hot.safetensors"}]}),
                    (True, {"name": "Film", "loras": [{"role": "undress-helper"}]}),
                    (False, {"name": "Film", "negative_add": "nsfw", "loras": [{"role": "skin-detail"}, {"file": "ok.safetensors"}]})):
        check(fd._macro_is_explicit(m, marks, roles) is want, f"macro 18+ is {want}: {m}")
    check("qwen-explicit-addon" not in fd._macros()["roles"], "the retired role is not offered")
    fd._macros_write({"roles": {"qwen-explicit-addon": {"file": "q.safetensors", "strength": 0.5, "enabled": True}},
                      "macros": [{"id": "1", "name": "Film", "explicit": True}]})
    path, fd._lora_path = fd._lora_path, lambda fn: Path(__file__)
    try:
        check(fd._qwen21_lora() == ("q.safetensors", 0.5), "the retired role in a saved file still works")
        sent = []
        fd.job_macros_get({}, sent.append, None)
        check([m["adult"] for m in sent[0]["macros"]["macros"]] == [True], "the phone gets the mark")
    finally:
        fd._lora_path = path
        fd.MACROS_FILE.unlink()
    lib_rows = [{"file": "a.safetensors", "family": "sdxl", "explicit": True, "always_on": True, "strength": 1.0},
                {"file": "b.safetensors", "family": "sdxl", "explicit": False, "always_on": True, "strength": 1.0},
                {"file": "c.safetensors", "family": "sdxl", "explicit": True, "always_on": False, "strength": 1.0}]
    orig_entries = fd._lora_entries
    fd._lora_entries = lambda: lib_rows
    try:
        got, _ = fd._job_loras(["c.safetensors"], "sdxl")
        names = sorted(x[0] for x in got)
        check(names == ["a.safetensors", "b.safetensors", "c.safetensors"], f"not safe: all add-ons used ({names})")
        fd._TL.safe = True
        try:
            got, _ = fd._job_loras(["c.safetensors"], "sdxl")
            names = sorted(x[0] for x in got)
            check(names == ["b.safetensors"], f"safe: only the ordinary add-on ({names})")
        finally:
            fd._TL.safe = False
        # Everyday models are always safe, 18+ on or off: Qwen-Image 2.1 and the plain editor.
        rows21 = [{"file": "x.safetensors", "family": "qwen21", "explicit": True, "always_on": True, "strength": 1.0},
                  {"file": "y.safetensors", "family": "qwen21", "explicit": False, "always_on": True, "strength": 1.0}]
        fd._lora_entries = lambda: rows21
        got, _ = fd._job_loras(None, "qwen21")
        check([x[0] for x in got] == ["y.safetensors"], "Qwen-Image 2.1: never an 18+ add-on, even with 18+ on")
        rows_ed = [{"file": "e.safetensors", "family": "qwen-edit", "explicit": True, "always_on": True,
                    "strength": 1.0}]
        fd._lora_entries = lambda: rows_ed
        check(fd._job_loras(None, "qwen-edit", allow_explicit=False)[0] == [], "plain editor: never an 18+ add-on")
        check(len(fd._job_loras(None, "qwen-edit", allow_explicit=True)[0]) == 1, "explicit editor: 18+ add-ons ok")
    finally:
        fd._lora_entries = orig_entries
    # Style tips: 18+ ones are marked, and a safe job never applies them.
    check(fd._toggle_is_adult({"id": "w_nude", "label": "Nude", "chroma": {"p": "completely nude"}}), "tip: Nude is 18+")
    check(fd._toggle_is_adult({"id": "w_listed", "label": "Listed"}), "tip: one on the owner's list is 18+")
    check(not fd._toggle_is_adult({"id": "w_casual", "label": "Casual", "chroma": {"p": "a t-shirt and jeans"}}),
          "tip: Casual is everyday")
    check(not fd._toggle_is_adult({"id": "w_nude", "label": "Nude", "explicit": False}), "tip: own mark wins")
    lib_t = [{"name": "Clothing", "items": [{"id": "w_nude", "label": "Nude", "chroma": {"p": "completely nude"}},
                                            {"id": "w_casual", "label": "Casual", "chroma": {"p": "jeans"}}]}]
    orig_lib = fd._toggle_library
    fd._toggle_library = lambda: lib_t
    try:
        # 11-22 (finding 27): SDXL recipes use the "sdxl" tag wording, joined with commas; no "sdxl" entry -> Chroma's
        lib_s = [{"name": "Q", "items": [{"id": "q_a", "label": "A", "chroma": {"p": "A photograph", "n": "anime"},
                                          "sdxl": {"p": "photo", "n": "cartoon"}},
                                         {"id": "q_b", "label": "B", "chroma": {"p": "sharp focus"}}]}]
        fd._toggle_library = lambda: lib_s
        vs = fd._apply_toggles({"builder": "sdxl", "negative": True}, {"prompt": "a dog", "negative": "x", "toggles": ["q_a", "q_b"]})
        check(vs["prompt"] == "a dog, photo, sharp focus", f"sdxl: tag wording, comma joined ({vs['prompt']})")
        check(vs["negative"] == "x, cartoon", f"sdxl: its own negative ({vs['negative']})")
        vc = fd._apply_toggles({"builder": "chroma"}, {"prompt": "a dog", "toggles": ["q_a", "q_b"]})
        check(vc["prompt"] == "a dog. A photograph. sharp focus", f"chroma wording unchanged ({vc['prompt']})")
        check([i["id"] for i in fd._recipe_toggles({"builder": "sdxl"})[0]["items"]] == ["q_a", "q_b"], "sdxl: both toggles listed")
        fd._toggle_library = lambda: lib_t
        rc = {"builder": "chroma"}
        v = fd._apply_toggles(rc, {"prompt": "a woman", "toggles": ["w_nude", "w_casual"]})
        check("nude" in v["prompt"] and "jeans" in v["prompt"], "18+ on: both tips applied")
        fd._TL.safe = True
        try:
            v = fd._apply_toggles(rc, {"prompt": "a woman", "toggles": ["w_nude", "w_casual"]})
            check("nude" not in v["prompt"] and "jeans" in v["prompt"], f"safe: 18+ tip left out ({v['prompt']})")
        finally:
            fd._TL.safe = False
    finally:
        fd._toggle_library = orig_lib
    check(fd._qwen21_explicit("On", True, None) is None, "Qwen-Image 2.1: no explicit add-on even when asked")
    check(fd._adult_models() == set(), "no 18+-only models since 12-19: the new ones are listed in both modes")

    # The chat's Auto model list: safe never takes the explicit list.
    seen = []
    orig = fd._first_ready
    fd._first_ready = lambda ids: seen.append(list(ids)) or None
    try:
        a = fd._auto_models()
        fd._picture_recipe({"prompt": words, "explicit": True, "safe": True})
        check(seen[-1] == a["picture_safe"], f"safe chat picture: only the everyday models ({seen[-1]})")
        fd._picture_recipe({"prompt": "a cat", "safe": True, "model_choice": "chroma"})
        check(seen[-1] == a["picture_safe"], "safe: a removed model (Chroma) falls back to the everyday list")
        fd._picture_recipe({"prompt": words, "explicit": True})
        check(seen[-1] == a["picture_explicit"], "no safe flag: the explicit list as before")
    finally:
        fd._first_ready = orig
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"{CHECKS} checks, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
