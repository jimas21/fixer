"""The hands of the chat (12-25): the one place the tools that act on this computer are joined to an answer.

Each hand is a module of its own: `NAMES`, `tools()` (as capabilities.py), `call(name, args, ctx) -> (text, outside)` (outside: words
from outside came back), `describe(part)` (everything about it, for the details of a question), `summed(parts, ctx)` (the short
question for them, fixer_ask.Sum) and `approved(part, ctx) -> str` (carries out what he said yes to). A module that is not there is skipped. brain_agent.run and fixer_desktop have one connection each, to `Hands`.

The question before anything that needs his yes is put together here from what the computer knows, one for a whole answer, and
shown under it. The model never writes it, and it is told so. Changes to its own code (fixer_self.py), skills (skill_store.py) and
code projects (fixer_work.py) ask through the same question: ASKERS. They have the same functions, and no tool here.

A hand may also have `head(parts)` (the question's first line), `dropped(part, ctx)` (after his no), and `changed(part, parts)` (what
he was asked about is not what is there now: he is asked again) with `renewed(part, parts)` (the parts as they are now)."""
from __future__ import annotations

import importlib
import threading

import brain_agent
import fixer_ask
import fixer_self as fs
import fixer_yes

MODULES = ("fixer_fetch", "fixer_place", "fixer_term", "fixer_knobs", "fixer_links", "fixer_learn")
ASKERS = ("fixer_self", "fixer_work", "skill_store")
# these have no `summed` yet and keep the question they had, with every line in it: cutting it could drop what decides the answer
SAYS_ALL = ("fixer_knobs", "fixer_links", "fixer_self", "fixer_work", "skill_store", "capabilities")


def _load(names=MODULES) -> list:
    out = []
    for name in names:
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
    """The module a part of a question belongs to; None: there is none in this version."""
    return next((m for m in (*HANDS, *_load(ASKERS)) if do in getattr(m, "DOES", ())), None)


def _call_of(part: dict) -> tuple[str, dict]:
    """The tool call a part of a question came from, for its step."""
    do, kind, args = part["do"], part.get("kind"), part.get("args") if isinstance(part.get("args"), dict) else {}
    if do == "terminal":
        return ("run_code", args) if kind == "code" else ("projects", {**args, "action": "add_packages"}) if kind == "packages" else ("terminal", args)
    if do == "project":
        return "projects", {"action": {"delete": "delete", "packages": "add_packages"}.get(kind, "bring_in"), "name": part.get("name")}
    if do == "self":
        named = (part.get("request") or {}).get("packages")
        return "update_myself", {"action": kind if kind in ("install", "undo", "test") else "", **({"packages": named} if named else {})}
    return {"get": "fetch", "set": "settings", "skill": "suggest_skill"}.get(do, do), {
        "action": do, "name": part.get("label") or part.get("name"), "item": part.get("item")}


def waiting(slot, tools: bool = True) -> list[dict]:
    """The questions open in this chat, newest first. `tools` False: the hands are switched off, so only what ASKERS asked."""
    mine = _load(ASKERS)
    return [a for a in fixer_yes.open_asks(slot) if all((m := _hand(p["do"])) and (tools or m in mine or _switch(p)) for p in a["parts"])]


def _switch(part: dict) -> bool:
    """The switch "Fixer May Update Itself", which goes along with an install."""
    return part["do"] == "set" and part.get("path") == "install"


class Note(str):
    """What the answer is told after his yes to something here. `approved`: that yes was about Fixer's own code, so what the
    answer then installs is covered by it."""
    approved = False


class Done(str):
    """What a part of a question says when he was told already how it went, and no answer has to carry on."""


class Redo(str):
    """What a part of a question says when it did not work and the answer is to put it right: the words say how."""


FOUND = 12                       # of the files found where one was meant: how many are named to him


class Found(str):
    """What a call is told when it was not one file that was found: nothing was fetched. `shown`: their names, for him."""
    shown = ""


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
        me.hands = self                                  # and so do changes to its own code
        me.carried.append(lambda: [x for m in HANDS if hasattr(m, "carry") for x in m.carry(self)])
        self.shows = None                                # (tool, arguments) -> what is called with its result: a step of its own (fixer_code.py)
        self.lines: list[str] = []                       # what the computer says under this answer about what was done
        self.starting, self.begun = threading.Lock(), False  # an install starts under the lock: Stop comes before it or after it, never beside it
        self.needs: list[dict] = []                      # what waits for his yes in this answer: {"part", "why", "text", "saves"}
        self.put: list[str] = []                         # questions written down whose words are not emitted yet (put_out)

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
        return (self.read_outside or not self.me.clean) and self.web_asks()

    def read(self) -> list | None:
        """What this chat has read from outside, for the question; None: nothing yet, so the model's words may be shown."""
        return list(fs._SAW.get(self.slot) or []) if self.read_outside or not self.me.clean else None

    def web_asks(self) -> bool:
        """The switch is on, and he has not said yes to it in this job."""
        return fixer_yes.after_web() and not fixer_yes.agreed(self.slot, "web", self.pid)

    def need(self, part: dict, why: str, text: str = "", saves=(), ok=()) -> None:
        self.needs.append({"part": part, "why": why, "text": text, "saves": [list(x) for x in saves], "ok": list(ok)})

    # ---- the tools

    def call(self, name: str, args: dict, read_outside: bool = False, links=None) -> tuple[str, bool]:
        self.read_outside = read_outside
        self.links = links if links is not None else self.links
        hand, before = OF[name], read_outside or not self.me.clean       # (had something from outside been read when this was called?)
        try:
            if self.cancel.is_set():
                return "Stopped.", False
            named = fs.meant(name, args, self, False)[0] if fs.due(self.slot) else args      # (what its names mean now, not after it)
            got, outside = hand.call(name, args, self)
            fs.passed(self.slot, name, named)
        except Exception as e:                           # noqa: BLE001 - his chat goes on whatever a site or a file does
            got, outside = self._trouble(e)
            if rule := self._rule(e):                    # (it brings nothing in)
                return fs.stopped(self.slot, name, args, got, rule, str(e), source=self.source(str(args.get("link") or "")), me=self.me, outside=before, ctx=self, thing=getattr(e, "thing", None)), False
        if outside:
            self.me.used(name)
            self.me.saw(str(args.get("link") or ""))
        return got if len(got) <= brain_agent.RESULT_CHARS else got[:brain_agent.RESULT_CHARS], outside

    @staticmethod
    def _trouble(e: Exception) -> tuple[str, bool]:
        kind = type(e).__name__
        if kind == "Several":
            ff = OF["fetch"]
            name = ff.clean_name(e.title.replace("/", " "))
            got = Found(f"Not fetched: it can't be told which file is meant.\n{ff.listing(e.title, e.rows)}"[:brain_agent.RESULT_CHARS])
            more = [f"and {len(e.rows) - FOUND:,} more"] if len(e.rows) > FOUND else []
            got.shown = "\n".join([f"`{name}` has:", *(f"- `{ff.clean_name(r['name'])}`" for r in e.rows[:FOUND]), *more])
            return got, True
        if kind == "Stopped":
            return "Stopped.", False
        return (f"Not done: {str(e).rstrip('.')}." if kind in ("Trouble", "UserFacing") else f"That didn't work ({kind})."), False

    @staticmethod
    def _rule(e: Exception) -> tuple[str, str] | None:
        """The rule of Fixer's own that refused: (file, function). None: the place that refused did not mark it as one (fixer_fetch.ruled), or it is one
        that is never offered."""
        rule = fs.rule_of(e) if getattr(e, "own_rule", False) else None
        return rule if rule and fs.offered(rule, str(e)) else None

    def _refused(self, e: Exception) -> str:
        """What is said when something fails after his yes: a rule of Fixer's own by its name. Nothing is kept of it or offered."""
        return self._trouble(e)[0] + fs.rule_named(e)

    def own_rule(self) -> str:
        """After a round's tools: what the model is told, once an answer, when a rule of its own stopped one of them."""
        return getattr(self.me, "offer", str)()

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
        return "" if self.cancel.is_set() else self.written()

    def written(self, at: float = 0) -> str:
        """What waits for his yes as one question, put into the yes book ("" = nothing does). `at`: when he was asked, if not now."""
        if not self.needs:
            return ""
        needs, self.needs = self.needs, []
        parts, ok = [], []
        for n in needs:
            parts += [n["part"]] if n["part"] not in parts else []
            ok += [x for x in n["ok"] if x not in ok]
        whys = {n["why"] for n in needs}
        if "web" in whys or any(p["do"] in ("get", "place", "set", "link", "link_use") and not _switch(p) for p in parts):       # (a folder for a program says nothing of the web)
            ok.insert(0, "web")
        saves: list = []                                 # (no "always" where an old file goes, a stranger's program comes in, or it is deep)
        several = len({w.partition("|")[0] for n in needs for k, w in n["saves"] if k == "writes"}) > 1      # (two projects in one question)
        for x in (x for n in needs for x in n["saves"]) if not (several or whys & {"replace", "program", "deep"} or self._deep(parts)) else ():
            saves += [x] if x not in saves else []
        texts, head, details = self._question(parts, needs, saves, "web" in whys)
        self.put.append(fixer_yes.ask(self.slot, parts, texts[0], head, saves, ok, self.pid, at, details, texts[1:])["id"])
        return texts[0]

    def _question(self, parts: list[dict], needs: list[dict], saves: list, web: bool) -> tuple[list[str], str, str]:
        """(the question in its parts, its first line, what "details" prints)."""
        placed = {p.get("item") for p in parts if p["do"] == "place" and p.get("item")}
        own = next((_hand(p["do"]) for p in parts if p["do"] == "self"), None)

        def of(p):                                       # the switch goes with the install, a download with its place
            if _switch(p) and own:
                return own
            return _hand("place" if p["do"] == "get" and p.get("item") in placed else p["do"])
        lines: list = []
        groups: dict = {}                                # hand -> (its parts, their lines)
        for item in dict.fromkeys(p.get("item") or p.get("path") for p in parts):
            for p in (x for x in parts if (x.get("item") or x.get("path")) == item):
                said = _hand(p["do"]).describe(p, self)
                mine = groups.setdefault(of(p), ([], []))
                mine[0].append(p)
                mine[1].extend(said)
                lines += said
        for n in needs:
            if n["text"]:
                lines.append(n["text"])
                groups[of(n["part"])][1].append(n["text"])
        saw = fs._SAW.get(self.slot)
        read = ["Read in this chat: " + ", ".join(saw) + "."] if web and saw else []
        sums: list = []
        whole, says = [], []                             # the parts, and the lines, of those that say all of it
        for m, (mine, said) in groups.items():
            try:
                if m.__name__ not in SAYS_ALL:
                    got = m.summed(mine, self) if hasattr(m, "summed") else fixer_ask.short(self._head(mine), said)
                    sums += got if isinstance(got, list) else [got]
                    continue
            except Exception as e:                       # noqa: BLE001 - he is still asked, with every line
                fs.fu._log("a question was not summed up: " + type(e).__name__)
            whole += mine
            says += said
        head = self._head(whole) if whole else ""
        rows = list(dict.fromkeys([*says, *read])) if whole else []
        if not sums:                                     # as it was: every line, under the first
            tail = "\n\nReply **yes** or **no**."
            if any(k == "writes" for k, _ in saves):
                tail = "\n\nReply **yes**, **always** or **no**. " + self._always(saves, parts)
            elif saves:
                off = ["turns Ask After Web off" if k == "after_web" else f"stops these questions for {w.partition('@')[0] if k == 'link' else w}" for k, w in saves]
                tail = f"\n\nReply **yes**, **always** or **no**. Always {' and '.join(off)}."
            return [f"**{head}**\n" + "\n".join(rows) + tail], head, ""
        always = self._always(saves, parts)
        made = None if whole else fixer_ask.together(sums, fixer_ask.why(self.read()) if self.read() is not None else "", always)
        if made is None:
            made = [b for x in sums for b in fixer_ask.bodies(x, always)]
            made += [(head, rows, False)] if whole else []
        head = made[0][0]
        return fixer_ask.pages(made, always), head, "\n".join([f"**Details:** {head}", *lines, *read])

    @staticmethod
    def _always(saves: list, parts: list[dict]) -> str:
        """The sentence that says what "always" is for ("" = it is not offered)."""
        if not saves:
            return ""
        if [k for k, _ in saves] == ["after_web"]:
            return fixer_ask.AFTER_WEB_ALWAYS
        writes = [w.partition("|")[::2] for k, w in saves if k == "writes"]                # (who, folder)
        named, folders = [], sum(k in ("folder", "run_folder", "copy_folder") for k, _ in saves)
        if writes:                                       # (a folder that is shown and was said yes to before is not in it)
            who, own = writes[0][0], list(dict.fromkeys(f for _, f in writes))
            all_of = not folders and set(own) == {f for p in parts for f in p.get("folders") or []}
            named.append(("this project" if who.startswith("project:") else "this chat") + " in "
                         + (("this folder" if len(own) == 1 else "these folders") if all_of else " and ".join(map(fixer_ask.folder, own))))
        for k, w in saves:
            if k in ("folder", "run_folder", "copy_folder"):
                named.append(fixer_ask.folder(w) if writes else "this folder" if folders == 1 else "these folders")
            elif k not in ("after_web", "writes"):
                named.append(fixer_ask.clean(w.partition("@")[0] if k == "link" else w, 60))
        return "Always: " + ", ".join(dict.fromkeys(named)) + "." + (" Also turns Ask After Web off." if any(k == "after_web" for k, _ in saves) else "")

    def put_out(self, emit) -> None:
        """What written() or question() gave has been emitted."""
        ids, self.put = self.put, []
        for ident in ids:
            fixer_yes.show(emit, ident)

    @staticmethod
    def _deep(parts: list[dict]) -> bool:
        """Does it change what guards Fixer, as things are now? Whatever it was first asked for, there is no "always" to it."""
        return any(getattr(_hand(p["do"]), "deep", lambda p: False)(p) for p in parts)

    @staticmethod
    def _head(parts: list[dict]) -> str:
        """The first line for hands that sum nothing up: their own, where they have one."""
        if (mine := [p for p in parts if not _switch(p)]) and len(mine) < len(parts):
            return "Updating itself is off. Turn it on and " + ("install?" if [p.get("kind") for p in mine] == ["install"] else "go on?")
        own = [_hand(p["do"]) for p in parts]            # (a hand may have a heading of its own)
        if any(hasattr(m, "head") for m in own):
            return own[0].head(parts) if all(m is own[0] for m in own) else "Do these?"
        return f"Go ahead with {len(parts)} steps?" if len(parts) > 1 else f"Go ahead with one step of {fixer_ask.clean(parts[0]['do'], 40)}?"

    def answer(self, text: str, ask: dict, always: bool):
        """His yes or no to a question of the hands, before any model runs (fixer_yes.Source). Of a question in parts, only the yes
        to the last carries anything out."""
        parts, no = ask["parts"], fs._plain(text) in fs.NO_WORDS
        moved = not no and any(m.changed(p, parts) for p in parts if hasattr(m := _hand(p["do"]), "changed"))
        if not no and not moved and ask.get("more") and (more := fixer_yes.next_part(ask["id"])):
            self.emit({"t": "text", "v": more})
            fixer_yes.show(self.emit, ask["id"])
            return True
        fixer_yes.close(ask["id"])                       # used once, whatever comes of it
        if no:
            for p in parts:
                if dropped := getattr(_hand(p["do"]), "dropped", None):
                    dropped(p, self)
            self.emit({"t": "text", "v": "Dropped.\n\n"})
            return False
        if moved:
            return self._renew(ask)
        if always and not self._deep(parts):
            for kind, what in ask["saves"]:
                fixer_yes.switch(kind, False if kind == "after_web" else what, self.mode)
        fixer_yes.agree(self.slot, ask["ok"], ask.get("pid") or self.pid)
        said, done, got = [], [], {p["item"] for p in parts if p["do"] == "get"}
        from_outside = lambda some: any(p["do"] != "terminal" and getattr(_hand(p["do"]), "OUTSIDE", True) for p in some)  # noqa: E731 - (the terminal marks the chat itself, when something came in)
        began: list[dict] = []
        slow = brain_agent.Slow(self.emit, self.cancel, self, self.work, getattr(self.work, "turn", None), self.me)
        for p in sorted(parts, key=lambda p: 0 if _switch(p) else 2 if p.get("kind") in ("install", "undo") else 1):       # (an install comes last)
            if p["do"] != "get" and p.get("item") in got:
                continue                                 # goes with its download
            also = next((x for x in parts if x["do"] != "get" and x.get("item") == p.get("item")), None) if p["do"] == "get" else None
            shown = self.shows(*_call_of(p)) if self.shows else lambda got: None
            began += [p, also] if also else [p]
            try:                                         # (like any tool that can take long: he sees it run, and Stop ends the wait)
                got_ = slow(lambda: _hand(p["do"]).approved(p, self, also) if also else _hand(p["do"]).approved(p, self),
                            brain_agent.step_of(*_call_of(p))["title"])
            except Exception as e:                       # noqa: BLE001
                got_ = self._refused(e)
            if self.cancel.is_set():                     # nothing after it begins, and no answer carries on
                if from_outside(began):                  # (what was let go of may still bring it in)
                    fs.mark_outside(self.slot)
                shown("Not done: stopped.")
                self._stopped(parts)
                return True
            said.append(got_)
            shown(str(said[-1]))
            done += [] if _switch(p) else [isinstance(said[-1], Done)]
        if from_outside(parts):
            fs.mark_outside(self.slot)
        self.needs = []
        if done and all(done):
            return True
        again = [x for x in said if isinstance(x, Redo)]
        note = Note("(Added automatically: I said yes, and the computer did this: " + "\n".join([*(x for x in said if x not in again), *again])
                    + (")" if again else "\nGo on with what I asked for, if anything is left. Don't do these again.)"))
        note.approved = all(p["do"] == "self" or _switch(p) for p in parts) and any(p["do"] == "self" and p["kind"] != "test" for p in parts)
        return note

    def _stopped(self, parts: list[dict]) -> None:
        """After Stop: whether the install in the question began. The last thing this answer says, so it goes out as its closing line."""
        if any(p["do"] == "self" and p["kind"] == "install" for p in parts):
            with self.starting:
                line = "**Installing now.** Fixer restarts and tests itself. It takes a few minutes." if self.begun else "Stopped. Nothing was installed."
            getattr(self.emit, "real", self.emit)({"t": "text", "v": line, "closing": True})

    def _renew(self, ask: dict) -> bool:
        """What he said yes to is not what is there now: the question again, as things are."""
        self.needs = []
        for p in ask["parts"]:
            m = _hand(p["do"])
            try:
                now = m.renewed(p, ask["parts"]) if hasattr(m, "renewed") else [p]
            except Exception as e:                       # noqa: BLE001
                now = []
                self.emit({"t": "text", "v": self._refused(e) + "\n\n"})
            for x in now:
                self.need(x, "deep" if _switch(x) else "web" if "web" in ask["ok"] else "again", saves=ask["saves"], ok=ask["ok"])
        text = self.written()
        self.emit({"t": "text", "v": "Changed since the question. As it is now:\n\n" + text if text else "There is nothing left to do."})
        self.put_out(self.emit)
        return True


def carry_over(slot, mode: str, parts: list[tuple[dict, str]], at: float) -> None:
    """A question that was open before it had a place in the yes book, as (part, why)."""
    ctx = Hands(slot, mode, "", "", fs.Turn(slot, "", lambda f: None), lambda f: None, threading.Event(), None)
    for part, why in parts:
        ctx.need(part, why, saves=[["after_web", ""]] if why == "web" else [])
    ctx.written(at)
