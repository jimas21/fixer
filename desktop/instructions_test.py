"""Checks that the app's page of instructions shows every one (12-23), and that chat's own call on "explicit" stands.

    python desktop/run_tests.py instructions
"""
from __future__ import annotations

import hashlib
import os
import re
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

# ---- the personality: one constant. Its wording is pinned so a change can't leave phones holding the old one behind:
# put the old text in brain_agent.FORMER, then update this hash.
check(hashlib.sha256(ba.PERSONALITY.encode("utf-8")).hexdigest()
      == "a9c23e91f476735e8fdc42237bf54301e0dadf713483eae56866c411bda0d232",
      "PERSONALITY changed: put the old text in FORMER, then update the hash here")
check(ba.PERSONALITY not in ba.FORMER and all(ba.FORMER), "FORMER holds only earlier texts")
check(fd._phone_config_for_send()["default_personality"] == ba.PERSONALITY, "the served key is the constant")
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
