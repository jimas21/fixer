"""Checks that the app's page of instructions shows every one (12-23), and that chat's own call on "explicit" stands.

    python desktop/run_tests.py instructions
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("FIXER_HOME", tempfile.mkdtemp(prefix="fixer-instr-test-"))
os.environ.setdefault("FIXER_COMFY", "0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_agent as ba  # noqa: E402
import brain_files as bf  # noqa: E402
import brain_memory as bm  # noqa: E402
import brain_skills as bs  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import video_scan as vs  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


sections = fd.instruction_sections()
shown = "\n".join(s["text"] for s in sections)
check(len(sections) > 20 and all(s["group"] and s["title"] for s in sections), "sections with names")
# Anything named like an instruction, in every file the model's words come from. A new one must be added to the page.
for mod in (fd, vs, ba, bf, bm, bs):
    for name, value in vars(mod).items():
        if isinstance(value, str) and re.search(r"(_SYSTEM|^GUIDE|^HOW|^MY_WORD|^JUDGE|^PROMPT_CRAFT|^AUTO|^ASKED_ONLY|^NEVER|^ENHANCE_(FILL|SENT|TIGHT)\w*|^PERSONALITY|^SELF)$", name):
            parts = [x for x in re.split(r"\{[^{}]*\}", value) if x.strip()] if name == "ENHANCE_FILL" else [value]
            parts = [x.replace(ba.MY_WORD, "") if name == "GUIDE" else x for x in parts]
            check(all(x.strip() in shown for x in parts), f"{mod.__name__}.{name} is on the page")
tools = {t["function"]["name"]: t["function"]["description"] for k in (0, 1) for t in ba.toolbox(True, bool(k), True, True)}
tools.update({t["function"]["name"]: t["function"]["description"] for t in bf.TOOLS + bm.TOOLS + bs.TOOLS})
check(all(n in shown and d in shown for n, d in tools.items()), "every tool with what the model is told about it")
check("{model}" not in shown, "nothing half filled in")
check(ba.PROMPT_OWN_WORDS in shown, "what replaces the prompt advice with my own words is on the page")

# ---- the owner's own wording: neutral defaults in the code (the app carries the same personality, so its letters are pinned)...
check(hashlib.sha256(ba.NEUTRAL_PERSONALITY.encode("utf-8")).hexdigest()
      == "8d42558f41253d01e6da8f759f3658afa7854a764a5a4adc6a75e052a3d04eb0", "the neutral personality changed: change the app's too")
check(ba.PERSONALITY == ba.NEUTRAL_PERSONALITY and ba.FORMER == () and not ba.WORDING_NOTES, "no wording.json: the defaults")
check(fd._phone_config_for_send()["default_personality"] == ba.PERSONALITY, "the served key is the text used")
check("make_explicit_groups" not in fd._phone_config_for_send(), "no groups of his own: none named")
shipped = json.loads((HERE / "phone_config.json").read_text(encoding="utf-8")) if (HERE / "phone_config.json").is_file() else {}
check(not {"covering_words", "explicit_pattern", "default_personality"} & set(shipped), "none in the shipped phone_config.json")


def with_wording(text: str) -> dict:
    """What a fresh server makes of a wording.json."""
    home = Path(tempfile.mkdtemp(prefix="fixer-wording-"))
    (home / "wording.json").write_text(text, encoding="utf-8")
    code = ("import json, brain_agent as b, fixer_desktop as f; print('@' + json.dumps({'p': b.PERSONALITY, 'f': b.FORMER, 'w': b.MY_WORD, "
            "'g': b.GUIDE, 'c': b.PROMPT_CRAFT, 'k': f.ENHANCE_KEEP, 'o': f.REFINE_SYSTEM.format(form=''), 'l': f.LYRIC_RULES, "
            "'x': f.EXPLICIT_PATTERN_DEFAULT, 'a': f.ADULT_TOGGLES_DEFAULT, 'n': b.WORDING_NOTES, 's': f._phone_config_for_send(), "
            "'i': f.instruction_sections()}))")
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env={**os.environ, "FIXER_HOME": str(home), "FIXER_COMFY": "0"},
                       capture_output=True, text=True, encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL)
    shutil.rmtree(home, ignore_errors=True)
    return json.loads(next((x[1:] for x in r.stdout.splitlines() if x.startswith("@")), "{}"))


got = with_wording(json.dumps({"personality": "PPP", "former": ["FFF"], "my_word": "WWW", "picture_rule": "CCC", "writer_rule": "KKK",
                               "change_rule": "OOO", "lyrics_rule": " LLL", "explicit_pattern": "xxx", "adult_toggles": ["t1"],
                               "pick_priority": ["subject", "own_a", "hair", "own_b"]}))
check(got.get("p") == "PPP" and got["f"] == ["FFF", ba.NEUTRAL_PERSONALITY] and got["w"] == "WWW" and got["g"].startswith("WWW")
      and got["c"].endswith("masterpiece. CCC") and got["k"].startswith("KKK\n- Plain") and got["o"].endswith("OOO")
      and got["l"]["explicit"] == " LLL" and got["x"] == "xxx" and got["a"] == ["t1"] and not got["n"], f"...and his in their place: {got.keys()}")
check(got.get("s", {}).get("default_personality") == "PPP" and got["s"]["make_explicit_groups"] == ["own_a", "own_b"], "the phone is sent his")
check(all(any(x in s["text"] for s in got.get("i", [])) for x in ("PPP", "WWW", "CCC", "KKK", "OOO", "xxx")), "and the page shows what is used")
got = with_wording(json.dumps({"personality": 5, "former": "one", "my_word": " ", "writer_rule": "a {b}", "explicit_pattern": "(", "other": 1}))
check(got.get("p") == ba.NEUTRAL_PERSONALITY and got["f"] == [] and got["w"] == ba.MY_WORD and got["k"] == fd.ENHANCE_KEEP
      and got["x"] == fd._EXPLICIT_WORDS and sorted(got["n"]) == ["explicit_pattern", "former", "my_word", "personality", "writer_rule"],
      f"a wrong one: the default, and it is named: {got.get('n')}")
got = with_wording("{half")
check(got.get("p") == ba.NEUTRAL_PERSONALITY and len(got["n"]) == 1, "a damaged file: the defaults, and it is said")
check(any(s["title"] == "Personality" and s["text"] == ba.PERSONALITY for s in sections), "and it is on the page")

# ---- chat's own call on explicit
seen = []
real = fd._first_ready, fd._auto_models, fd._qwen_edit_ready
fd._first_ready, fd._auto_models = (lambda ids: ids), (lambda: {"picture_explicit": ["E"], "picture": ["P"], "picture_safe": ["S"]})
try:
    pick = lambda **p: fd._picture_recipe({"prompt": "a nude statue in a museum", **p})  # noqa: E731
    check(pick(explicit=False) == ["P"], "chat said no: an explicit word doesn't overrule it")
    check(pick(explicit=True, prompt="you know what I like") if False else fd._picture_recipe({"prompt": "you know what I like", "explicit": True}) == ["E"],
          "chat said yes: no word needed")
    check(pick() == ["E"], "chat didn't say: the words decide, as before")
    check(pick(explicit=True, safe=True) != ["E"], "18+ off still wins over everything")
finally:
    fd._first_ready, fd._auto_models, fd._qwen_edit_ready = real
req = {t["function"]["name"]: t["function"]["parameters"]["required"] for t in ba.toolbox(True, False, False)}
check(all("explicit" in req[n] for n in ("make_image", "make_video", "edit_photo")), "chat is asked for its call every time")

acts: list = []
ba.run([{"role": "system", "content": "x"}, {"role": "user", "content": "two pictures"}], ba.toolbox(False, False, False),
       lambda m, t, c: ("", [{"id": "a", "name": "make_image", "arguments": '{"prompt": "a lake", "explicit": false}'},
                              {"id": "b", "name": "make_image", "arguments": '{"prompt": "a nude", "explicit": true}'}]),
       None, None, None, acts.append, __import__("threading").Event())
check([a["explicit"] for a in acts[-1]["v"]["actions"]] == [True, True], "one explicit picture makes the whole message explicit")

print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)
