"""The hands of the chat (12-25): the one place the tools that act on this computer are joined to an answer.

Each hand is a module of its own: `NAMES`, `tools()` (as capabilities.py), `call(name, args, ctx) -> (text, outside)` (outside: words
from outside came back), `describe(part)` (its lines in a question) and `approved(part, ctx) -> str` (carries out what he said
yes to). A module that is not there is skipped. brain_agent.run and fixer_desktop have one connection each, to `Hands`.

The question before anything that needs his yes is put together here from what the computer knows, one for a whole answer, and
shown under it. The model never writes it, and it is told so."""
from __future__ import annotations

import importlib

import brain_agent
import fixer_self as fs
import fixer_yes

MODULES = ("fixer_fetch", "fixer_place", "fixer_term", "fixer_knobs", "fixer_links", "fixer_learn")


def _load() -> list:
    out = []
    for name in MODULES:
        try:
            out.append(importlib.import_module(name))
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
    return out


HANDS = _load()
NAMES = frozenset(n for m in HANDS for n in m.NAMES)
OF = {n: m for m in HANDS for n in m.NAMES}


def tools(said: str | None = None, slot="chat") -> list[dict]:
    """All of them; with his newest message, those this chat gets from the start (a hand with `offered` can stay out of it)."""
    return [t for m in HANDS for t in m.tools() if said is None or not hasattr(m, "offered") or m.offered(said, str(slot or "chat"))]


def _hand(do: str):
    return next(m for m in HANDS if do in getattr(m, "DOES", ()))


class Note(str):
    """What the answer is told after his yes to something here. That yes never installs code into Fixer (as skill_store.Note)."""
    approved = False


class Hands:
    """One answer's use of the hands, and what they need to know about it. `said`: his newest message as he typed it. `me`: the
    answer's fixer_self.Turn. `env`: the server's half (fixer_desktop._HandsEnv). `work`: this chat's code project, if any."""
    names = NAMES

    def __init__(self, slot, mode: str, phone: str, said: str, me, emit, cancel, env, work=None):
        self.slot, self.mode, self.phone, self.me, self.emit, self.cancel = str(slot or "chat"), mode, phone, me, emit, cancel
        self.env, self.work = env, work
        self.words, self.grant = fixer_yes.own_words(said), fixer_yes.grants(said)
        self.links, self.read_outside = brain_agent.Links(), False
        if work:
            work.hands = self                            # its runs ask him the same way
        me.carried.append(lambda: [x for m in HANDS if hasattr(m, "carry") for x in m.carry(self)])
        self.lines: list[str] = []                       # what the computer says under this answer about what was done
        self.needs: list[dict] = []                      # what waits for his yes in this answer: {"part", "why", "text", "saves"}

    # ---- what the hands ask about this answer

    @property
    def pid(self) -> str:
        return self.work.turn.pid if self.work else ""

    def source(self, link: str) -> str:
        """him, search, page, "asked" (a link the model made, that he said yes to in this job), or "" = not known."""
        return self.links.source(link) or ("asked" if fixer_yes.agreed(self.slot, "link:" + brain_agent.Links._key(link), self.pid) else "")

    def asked_for(self, link: str) -> bool:
        return link in brain_agent.Links(self.grant["links"])

    def said(self, link: str) -> bool:
        """Does it stand in his newest message?"""
        return link in brain_agent.Links(fixer_yes.links_in(self.words))

    def grant_kept(self) -> dict:
        """What this message grants for what is begun in it, kept with that: it holds when a long download ends."""
        return {"places": self.grant["places"], "use": self.grant["use"]}

    def web(self) -> bool:
        """Must the job be asked about because this chat read outside things (Ask After Web)?"""
        return (self.read_outside or not self.me.clean) and fixer_yes.after_web() and not fixer_yes.agreed(self.slot, "web", self.pid)

    def need(self, part: dict, why: str, text: str = "", saves=(), ok=()) -> None:
        self.needs.append({"part": part, "why": why, "text": text, "saves": [list(x) for x in saves], "ok": list(ok)})

    # ---- the tools

    def call(self, name: str, args: dict, read_outside: bool = False, links=None) -> tuple[str, bool]:
        self.read_outside = read_outside
        self.links = links if links is not None else self.links
        hand = OF[name]
        try:
            if self.cancel.is_set():
                return "Stopped.", False
            got, outside = hand.call(name, args, self)
        except Exception as e:                           # noqa: BLE001 - his chat goes on whatever a site or a file does
            got, outside = self._trouble(e)
        if outside:
            self.me.used(name)
            self.me.saw(str(args.get("link") or ""))
        return got[:brain_agent.RESULT_CHARS], outside

    @staticmethod
    def _trouble(e: Exception) -> tuple[str, bool]:
        kind = type(e).__name__
        if kind == "Several":
            return OF["fetch"].listing(e.title, e.rows), True
        if kind == "Stopped":
            return "Stopped.", False
        return (f"Not done: {str(e).rstrip('.')}." if kind in ("Trouble", "UserFacing") else f"That didn't work ({kind})."), False

    def late(self, done: list[tuple]) -> tuple[list[dict], str]:
        """After a round's tools: [(name, args, result)]. Tools that count from here on, and what the model is told of them."""
        got = [m.watch(done, self) for m in HANDS if hasattr(m, "watch")]
        return [t for new, _ in got for t in new], "\n".join(words for _, words in got if words)

    def told(self) -> list[str]:
        """The lines under the answer, each once."""
        out, self.lines = self.lines, []
        return out

    # ---- his yes

    def question(self) -> str:
        """The one question of this answer, written down as it is shown ("" = none). Called when the answer ends."""
        for m in HANDS:
            if hasattr(m, "answered"):
                try:
                    m.answered(self)
                except Exception as e:                   # noqa: BLE001 - never costs the answer
                    fs.fu._log("after an answer: " + type(e).__name__)
        if not self.needs or self.cancel.is_set():
            return ""
        needs, self.needs = self.needs, []
        parts, ok = [], []
        for n in needs:
            parts += [n["part"]] if n["part"] not in parts else []
            ok += [x for x in n["ok"] if x not in ok]
        lines = []
        for item in dict.fromkeys(p.get("item") or p.get("path") for p in parts):
            mine = [p for p in parts if (p.get("item") or p.get("path")) == item]
            lines += [x for p in mine for x in _hand(p["do"]).describe(p, self)]
        lines += [n["text"] for n in needs if n["text"]]
        whys = {n["why"] for n in needs}
        if "web" in whys or any(p["do"] != "terminal" for p in parts):       # (a folder for a program says nothing of the web)
            ok.insert(0, "web")
        if "web" in whys and (saw := fs._SAW.get(self.slot)):
            lines.append("Read in this chat: " + ", ".join(saw) + ".")
        does, runs = {p["do"] for p in parts}, sum(p["do"] == "terminal" for p in parts)
        one = len({p.get("item") or p.get("path") for p in parts}) == 1
        what = "this" if one else "these"
        head = (f"Get and use {what}?" if any(p.get("use") for p in parts) else f"Get {what} and put {'it' if one else 'them'} in place?") if len(does) > 1 else \
            f"Get {what}?" if "get" in does else f"Use {what}?" if all(p.get("use") for p in parts) else f"Put {what} in place?"
        own = [_hand(p["do"]) for p in parts]            # (a hand may have a heading of its own)
        if hasattr(own[0], "head"):
            head = own[0].head(parts) if all(m is own[0] for m in own) else "Do these?"
        elif any(hasattr(m, "head") for m in own):
            head = "Do these?"
        if runs:
            head = "Go ahead with these?" if len(does) > 1 else "Run this?" if runs == 1 else "Run these?"
        saves: list = []                                 # (no "always" where an old file goes, a stranger's program comes in, or a setting is deep)
        for x in (x for n in needs for x in n["saves"]) if not whys & {"replace", "program", "deep"} else ():
            saves += [x] if x not in saves else []
        tail = "\n\nReply **yes** or **no**."
        if saves:
            off = ["turns Ask After Web off" if k == "after_web" else f"stops these questions for {w}" for k, w in saves]
            tail = f"\n\nReply **yes**, **always** or **no**. Always {' and '.join(off)}."
        text = f"**{head}**\n" + "\n".join(dict.fromkeys(lines)) + tail
        fixer_yes.ask(self.slot, parts, text, head, saves, ok, self.pid)
        return text

    def answer(self, text: str, ask: dict, always: bool):
        """His yes or no to a question of the hands, before any model runs (fixer_yes.Source)."""
        fixer_yes.close(ask["id"])                       # used once, whatever comes of it
        if fs._plain(text) in fs.NO_WORDS:
            for p in ask["parts"]:
                if p["do"] == "get":
                    OF["fetch"].remove(p["item"])
            self.emit({"t": "text", "v": "Dropped.\n\n"})
            return False
        if always:
            for kind, what in ask["saves"]:
                fixer_yes.switch(kind, False if kind == "after_web" else what, self.mode)
        fixer_yes.agree(self.slot, ask["ok"], ask.get("pid") or self.pid)
        said, got = [], {p["item"] for p in ask["parts"] if p["do"] == "get"}
        for p in ask["parts"]:
            if p["do"] != "get" and p.get("item") in got:
                continue                                 # goes with its download
            also = next((x for x in ask["parts"] if x["do"] != "get" and x.get("item") == p.get("item")), None) if p["do"] == "get" else None
            try:
                said.append(_hand(p["do"]).approved(p, self, also) if also else _hand(p["do"]).approved(p, self))
            except Exception as e:                       # noqa: BLE001
                said.append(self._trouble(e)[0])
        if any(p["do"] != "terminal" and getattr(_hand(p["do"]), "OUTSIDE", True) for p in ask["parts"]):        # (the terminal marks the chat itself, when something came in)
            fs.mark_outside(self.slot)
        self.needs = []
        return Note("(Added automatically: I said yes, and the computer did this: " + "\n".join(said) + "\nGo on with what I asked for, if "
                    "anything is left. Don't do these again.)")
