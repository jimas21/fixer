"""What the chat learned from work that took several tries, kept as a skill (12-26): a hand (fixer_hands.py) with one tool,
`keep_skill`. So the next time it opens that skill first instead of working it out again.

A skill is text: nothing in one is ever run, so it goes in without a question, and the computer says so in one line under the
answer. Where it goes, its older texts and the walls between the modes: brain_skills.Kept. Written in a chat that read outside
things it is marked, and opening it marks the chat that opens it.

The tool is not in every chat, because every tool is paid for in each one. It comes in
  - when his newest message asks for it in his own words (`asked`), or
  - after work in this answer of at least TRIES calls in which something failed and the same kind of thing then worked (`watch`).
From then on it stays in that chat until Fixer starts again: the tools stand in front of the conversation, so taking one out makes
the engine read the whole chat anew, and "yes, keep that" often comes one message later."""
from __future__ import annotations

import re
import unicodedata

import brain_agent
import brain_skills
import fixer_yes
import skill_store

NAMES, DOES = ("keep_skill",), ()
TRIES = 4                                                # calls that did something, in one answer
KIND = {"terminal": "run", "terminal_jobs": "run", "run_code": "run", "fetch": "get", "place": "get", "change_file": "edit"}
WHEN_MOST = 200                                          # characters of the line every chat is told
HINT = ("(Added automatically: this took several tries. Once it works, if the way there would help next time, keep it with keep_skill. "
        "If a skill you opened was wrong or missed something, improve that one.)")
_CHATS: dict[str, None] = {}                             # those that have the tool

_DO = (r"\b(?:save|keep|store|make|write|create|turn|add|update|change|improve|replace|fix|correct|forget|delete|remove|drop|restore|"
       r"bring back|undo)\b")
_ASKED = re.compile(
    _DO + r"[^.!?\n]{0,60}?\b(?:an?|the|that|this|it|as|my|your|new|last|old)\s+(?:[\w-]+\s+){0,3}skill\b"
    r"|\b(?:remember|keep|save|note|write down|don't forget) (?:how|what worked|the steps|the way)\b"
    r"|\b(?:remember|keep|save|write down)\b[^.!?\n]{0,40}\bfor (?:the )?next time\b", re.I)
_DONT = re.compile(r"\b(?:don't|dont|do not|never|no need to)\b(?! forget how)", re.I)
_WORD = r"\b(?:pass(?:word|wd|phrase|code)|pwd|secret|(?:api|access|private)[ _-]?key|(?:api |access )?token|pin code)\b[\"']?\s*"
_SECRET = re.compile(rf"((?:{_WORD}(?:=|:)\s*|{_WORD}is\s+(?=\S*\d)|\bbearer\s+|--(?:password|token|api-key|secret)[= ])[\"']?)"
                     r"(?![<$%{(])[^\s\"']{4,}", re.I)


def asked(said: str) -> bool | None:
    """Does his message ask for a skill to be kept, changed or forgotten? False: he says not to. None: not about it."""
    for part in re.split(r"[.!?;\n]+(?=\s|$)|\bbut\b", fixer_yes.own_words(said)):
        if m := _ASKED.search(part):
            return not _DONT.search(part[:m.end()])
    return None


def tools() -> list[dict]:
    _s = brain_agent._s
    return [brain_agent._fn("keep_skill", "Keep what worked as a skill, so next time you open it first. For work that took several tries, once it works, or "
                            "when I ask. No question is needed.", {
                                "name": _s("a few plain words"), "when": _s("one line: the kind of job it fits"),
                                "steps": _s("what to do next time, short, in order: commands that worked, what to avoid. No keys or one-off details. "
                                            "Empty forgets the skill, undo brings its older text back"),
                                "replaces": _s("the kept skill this improves")}, ["name"])]


def _open_to(slot: str) -> None:
    _CHATS.pop(slot, None)
    _CHATS[slot] = None
    while len(_CHATS) > 300:
        del _CHATS[next(iter(_CHATS))]


def offered(said: str, slot: str) -> bool:
    """Is the tool there from the start of this answer?"""
    want = asked(said)
    if want:
        _open_to(slot)
    return slot in _CHATS and want is not False


def outcome(name: str, args: dict, got: str) -> bool | None:
    """Did this call work? None: it doesn't count (it waits, was stopped, or only looked)."""
    first = got.split("\n")[0]
    if name not in KIND or first.startswith(("Waits for my yes", "Stopped.", "Stopped by the owner", "Missing", "That call wasn't", "There is no tool")):
        return None
    if KIND[name] == "run":
        if m := re.search(r"\bExit code (\S+)", first):
            return m[1] == "0" and not re.search(r"\b[1-9]\d* of \d+ tests? failed|did not finish", first)
        return False if re.search(r"\bStopped after|^That didn't work", first) else None
    if KIND[name] == "get":
        if name == "fetch" and args.get("action") not in (None, "", "get"):
            return None
        return False if first.startswith(("Not done", "That didn't work")) else None if first.startswith("Not ") else True
    return brain_agent._worked(name, args, got)


def watch(done: list[tuple], ctx) -> tuple[list[dict], str]:
    """After each round of tools: does this one count from here on? (tools, what the model is told)."""
    ctx.tried = [*getattr(ctx, "tried", ()), *((KIND[n], ok) for n, args, got in done if (ok := outcome(n, args, got)) is not None)]
    worked = any(ok and kind != "edit" and (kind, False) in ctx.tried[:i] for i, (kind, ok) in enumerate(ctx.tried))
    if len(ctx.tried) < TRIES or not worked or asked(ctx.words) is False:
        return [], ""
    _open_to(ctx.slot)
    return tools(), HINT


# ---------------------------------------------------------------- what goes in

def _safe(text: str) -> str:
    """Without anything that looks like a key or a password, and without characters nobody sees."""
    text = "".join(c for c in text.replace("\r\n", "\n") if c in "\n\t" or unicodedata.category(c)[0] != "C")
    text = re.sub(r"https?://[^\s<>\"'`)]+", lambda m: brain_agent._link(m[0]) or "(a link)", text)
    return _SECRET.sub(r"\1(left out)", brain_agent._KEYLIKE.sub("(left out)", text))


def _name(said) -> str:
    return skill_store._slug(_safe(str(said or "")).strip())


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    steps, kept = args.get("steps"), ctx.env.kept()
    if steps is None:
        return "Not saved: steps is missing. Empty forgets the skill.", False
    act = ("\n".join(map(str, steps)) if isinstance(steps, list) else str(steps)).strip()
    other = act.casefold() in ("", "undo")
    try:
        this = _name(args["name"])
        if other:
            did, this = ("Restored", kept.back(ctx.mode, this)) if act else ("Forgot", kept.forget(ctx.mode, this))
        else:
            did, this = kept.save(ctx.mode, this, skill_store._clean(_safe(str(args.get("when") or "")), WHEN_MOST), _safe(act),
                                  _name(args["replaces"]) if str(args.get("replaces") or "").strip() else "",
                                  ctx.read_outside or not ctx.me.clean, ctx.env.chat_of(ctx.slot))
    except brain_skills.Refused as e:
        return f"Not {'done' if other else 'saved'}. {e}", False
    if not did:
        return f"Not needed: the skill {this} says that already.", False
    ctx.lines.append(f"{did} Skill: {this}")
    off = ""
    try:
        if ctx.mode == brain_skills.DEFAULT and ctx.env.skill_off(this, did in ("Saved", "Forgot")):
            off = " I have it switched off in Skills, so tell me that it isn't used."
    except Exception as e:                               # noqa: BLE001 - it is saved, whatever the switches say
        fixer_yes.fu._log("which skills are switched off can't be read: " + type(e).__name__)
    return f"{did}: {this}.{off} The computer says so under your answer, don't repeat it.", False
