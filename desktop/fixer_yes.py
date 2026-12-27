"""The yes book (12-25): the questions the computer asked the owner, what his own words grant, and the switches that stop the asking.

One sealed file, self/yes.json. What fixer_self (its own code), skill_store and the project tools ask stands here too; only work
that goes on by itself keeps its own list (fixer_work), since its steps wait on the answers. Three rules hold everywhere:
  - Only a message he typed counts, read before any model runs (owner_said, grants). No tool writes here for the model, and
    nothing a page says gets here.
  - One yes settles one question: the one he was shown last, wherever it was asked (fixer_work, fixer_self, a voice, the
    hands). A plain yes given late counts when one question is open; with several, the newest is shown again first.
    A question counts for a yes only once its words have reached the phone, and a message that was on its way then never
    lands on it; one that an answer put in the book and did not show goes when that answer ends (turn). The ones before it are
    shown again then before a yes counts for them: his next yes may have been meant for the one that is gone.
  - A yes counts in the chat it was asked in.
  - One question about a skill is open in a chat: the last one shown. One about a skill with dangerous signs ("straight") is answered only by
    a yes that comes straight after the answer that showed it; a later one shows it again first (_settle). It stays the last one he was shown:
    until then no yes or no lands on an older question, nor once it lapsed, before the older one was shown again.
  - A phone that says "skill_card" shows a harmless skill's question as a card. Its tap names that question by an id that can't be guessed
    (card_id), and counts for no other (_tapped). A yes he types has no id: it is for the question shown last.
  - "details" prints what stands behind the question and the question again, and carries nothing out (fixer_ask.py).
  - His yes to a change of Fixer's own code covers the next tries at that same change, when one did not stay (fixer_self.py says how far).

What a rule of Fixer's own stopped is kept here too, for a day (stops): once the rule is changed, the computer asks him whether to try it again.

A job is one project or one goal: it ends when he starts another project, or after 24 hours. What he said yes to for a job is
not asked again in it.

Standard library only."""
from __future__ import annotations

import contextlib
import contextvars
import hmac
import os
import re
import secrets
import time

import fixer_ask
import fixer_secure as sec
import fixer_self as fs
import fixer_update as fu

LOOSE_S = 1800                   # after this long a yes is a late one
STOPS_MOST, STOP_S = 5, 24 * 3600        # calls that a rule of its own stopped: how many a chat, and how long they are kept
JOB_S = ASK_S = 24 * 3600        # how long a job lasts, and a question waits
ALWAYS = {"always", "yes always", "always yes", "always allow", "yes always allow"}
AFTER_WEB = "Ask After Web"
# what an "always" can be for, besides Ask After Web: a site, new files in a folder, programs that change a folder, a copy of a
# folder into a project, a kind of question by its name. "writes" (12-27): "who|folder", what one project or chat runs writing in one folder
KINDS = ("site", "folder", "run_folder", "copy_folder", "kind", "link", "writes")
WRITERS = ("project:", "chat:")          # who that is (fixer_term.who_writes). One kept for a program's name does not count: any program can have it


def _file():
    return fu.SELF / "yes.json"


def _book() -> dict:
    """The book as it is. One that can't be read holds nothing, so everything is asked."""
    try:
        d = sec.load_json_object(_file())
    except Exception as e:                               # noqa: BLE001
        fu._log("the yes book can't be opened: " + type(e).__name__)
        d = {}
    return d if isinstance(d, dict) else {}


def _change(how) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    sec.update_json(_file(), how, indent=None)


# ---------------------------------------------------------------- the switches

def after_web() -> bool:
    """Ask After Web: on unless he turned it off."""
    return (_book().get("switches") or {}).get("after_web") is not False


def always(kind: str, what: str) -> bool:
    """Did he say "always" to exactly this? `kind`: one of KINDS."""
    kept = (_book().get("switches") or {}).get(kind)
    return isinstance(kept, list) and what.casefold() in kept and _counts(kind, what.casefold())


def _counts(kind: str, what: str) -> bool:
    return kind != "writes" or what.startswith(WRITERS)


def switches() -> dict:
    """What is switched, for showing: {"after_web": bool, "site": {name: the mode it was said in, "" = not known}, ... the same
    for each of KINDS; "link" is for connections (fixer_links.py), whose names end in "@" and what only the computer needs}."""
    s = _book().get("switches") or {}
    return {"after_web": s.get("after_web") is not False,
            **{k: {x: (s.get("from") or {}).get(f"{k}:{x}", "") for x in s.get(k) or [] if _counts(k, x)} for k in KINDS}}


def switch(kind: str, what="", mode: str = "") -> None:
    """after_web True or False; one of KINDS with its name: always from here on. `mode`: where he said it."""
    def put(d):
        s = d.setdefault("switches", {})
        if kind == "after_web":
            s[kind] = bool(what)
        else:
            s[kind] = [*[x for x in s.get(kind) or [] if x != what.casefold() and _counts(kind, x)], what.casefold()][-200:]
            said = s.setdefault("from", {})
            said[f"{kind}:{what.casefold()}"] = mode
            s["from"] = {k: v for k, v in said.items() if k.split(":", 1)[1] in (s.get(k.split(":", 1)[0]) or [])}
    _change(put)


def drop(kind: str, start: str) -> None:
    """Takes an "always" back for all whose name starts so: what it was said to is gone, or is another one now."""
    if any(x.startswith(start.casefold()) for x in (_book().get("switches") or {}).get(kind) or []):
        def put(d):
            s = d["switches"]
            gone = [x for x in s[kind] if x.startswith(start.casefold())]
            s[kind] = [x for x in s[kind] if x not in gone]
            s["from"] = {k: v for k, v in (s.get("from") or {}).items() if k not in {f"{kind}:{x}" for x in gone}}
        _change(put)


def take_back(start: str) -> None:
    """Every job forgets the yeses whose name starts so: what they were given to is another thing now."""
    start = start.casefold()
    if any(x.startswith(start) for j in (_book().get("jobs") or {}).values() for x in j.get("ok") or []):
        def put(d):
            for j in (d.get("jobs") or {}).values():
                j["ok"] = [x for x in j.get("ok") or [] if not x.startswith(start)]
        _change(put)


def _asks_again(said: str) -> str:
    """"Ask again for <site, folder, connection or kind>": takes an "always" back. Returns what it was for, "" = the message says something else."""
    m = re.fullmatch(r"(?:please )?(?:ask(?: me)? again|start asking(?: me)?) (?:for|about|before) (.{1,300}?)(?: please)?", said)
    name = m[1].strip("\"'`\u201c\u201d").rstrip("\\/") if m else ""
    kept = [(k, x) for k in KINDS for x in switches()[k]
            if name and (x.partition("@")[0] if k == "link" else x.partition("|")[2].rstrip("\\/") if k == "writes" else x.rstrip("\\/")) == name]
    if kept:
        def put(d):
            for k, x in kept:
                d["switches"][k] = [y for y in d["switches"].get(k) or [] if y != x]
                (d["switches"].get("from") or {}).pop(f"{k}:{x}", None)
        _change(put)
    return name if kept else ""


_WEB = r"(?:after|when you(?:'ve| have)? (?:been on|read)|for) (?:the )?web(?: reading)?"


def _switch_words(said: str) -> bool | None:
    """His words that turn Ask After Web off (False) or on (True); None: not about it. The whole message, never a part of one."""
    if re.fullmatch(rf"(?:please )?(?:stop asking(?: me)?|(?:don't|dont|do not|never) ask(?: me)?) {_WEB}(?: please)?"
                    r"|turn (?:off ask after web|ask after web off)|ask after web off", said):
        return False
    if re.fullmatch(rf"(?:please )?(?:start asking(?: me)?|ask(?: me)?(?: again)?) {_WEB}(?: again)?(?: please)?"
                    r"|turn (?:on ask after web|ask after web on)|ask after web on", said):
        return True
    return None


# ---------------------------------------------------------------- what his newest message grants

_NOT = re.compile(r"\b(?:don't|dont|do not|does not|doesn't|never|not|no need|without|instead of|rather than|stop|cancel)\b", re.I)
_VERB = re.compile(r"\b(?:put|save|copy|place|move|download|get|grab|fetch|make|build|create|need|want|give|drop|leave|install|write|"
                   r"export|store|send|add|throw|stick)\b", re.I)
_PLACES = {"desktop": r"(?:my |the )?(?:pc |computer |windows )?desktop(?! app| version| pc| computer| program| site| background)",
           "documents": r"(?:my |the )(?:documents|docs)(?: folder)?",
           "downloads": r"(?:my |the )downloads(?: folder)?"}
# 12-27: a folder of his is granted by clear wording only: a word for putting something there, and his folder called his ("my
# desktop", "the Documents folder") or a whole path. Anything less is asked. (_PLACES above still reads what he says to leave alone.)
_PUT = re.compile(r"\b(?:put|save|copy|place|move|download|export|store|extract|unpack|drop)\b", re.I)
_HIS_PLACES = {"desktop": r"my (?:pc |computer |windows )?desktop\b(?! app| version| pc| computer| program| site| background)",
               "documents": r"(?:(?:my|the) documents folder|my documents)\b",
               "downloads": r"(?:(?:my|the) downloads folder|my downloads)\b"}
_PATH = re.compile(r"""\b(?:in|into|to|onto|on|under|at)\s+(?:the folder |folder )?(?:["“]([A-Za-z]:[\\/][^"”<>|?*\n]*)["”]|([A-Za-z]:[\\/][^\s"“”'<>|?*,;]*))""")
_LINK = re.compile(r"https?://[^\s<>\"“”]+", re.I)
_USE = re.compile(r"\b(?:use|using|switch(?:ing)? (?:me )?(?:over )?to|(?:try|run) (?:it|that|this|them))\b", re.I)


def own_words(text: str) -> str:
    """A message without what the phone adds in brackets, without quotes, code and pasted lines."""
    text = "" if (text or "").startswith("(") else (text or "").split("\n(")[0]
    text = re.sub(r"```.*?(?:```|\Z)|`[^`\n]*`", " ", text.replace("\u2019", "'"), flags=re.S)
    return "\n".join(x for x in text.split("\n") if not x.lstrip().startswith(">"))


def links_in(text: str) -> list[str]:
    return list(dict.fromkeys(u.rstrip(".,;:!?)]}>\"'*") for u in _LINK.findall(text or "")))


def grants(text: str) -> dict:
    """What this message says yes to by itself: {"links": those he asks for, "places": where new files may go, "use": the model
    is to be used}. Only clear wording counts, and nothing in a sentence that says don't."""
    out: dict = {"links": [], "places": [], "use": False, "no": []}
    words = own_words(text)
    kept = links_in(words)
    for i, u in enumerate(kept):                         # (a link has dots: it must not end a sentence)
        words = words.replace(u, f" \x00{i}\x00 ")
    paths = {}

    def hold(m):                                         # nor may the dots of a path
        paths[f"\x01{len(paths)}\x01"] = (m[1] or m[2]).rstrip(".\\/ ") or (m[1] or m[2])
        return m[0].replace(m[1] or m[2], list(paths)[-1])
    words = _PATH.sub(hold, words)
    for part in re.split(r"[.!?;\n]+(?=\s|$)|,?\s+but\s+|,\s*(?=(?:and\s+)?(?:don't|dont|do not|never|not)\b)", words):
        if len(part) > 600:
            continue
        places = [p for p, pat in _PLACES.items() if re.search(rf"\b(?:on|onto|to|in|into)\s+{pat}\b", part, re.I)]
        places += [p for k, p in paths.items() if k in part]
        if _NOT.search(part):
            out["no"] += places
            continue
        if _VERB.search(part) or _USE.search(part) or not re.sub(r"\x00\d+\x00|\W", "", part):       # asked for, or the bare link
            out["links"] += [kept[int(i)] for i in re.findall(r"\x00(\d+)\x00", part)]
        if _PUT.search(part):
            out["places"] += [p for p in places if p not in _HIS_PLACES or re.search(rf"\b(?:on|onto|to|in|into)\s+{_HIS_PLACES[p]}", part, re.I)]
        out["use"] = out["use"] or bool(_USE.search(part))
    out["places"] = [p for p in dict.fromkeys(out["places"]) if p not in out["no"]]
    return out


# ---------------------------------------------------------------- one job

def _job(d: dict, slot: str, pid: str) -> dict:
    j = (d.get("jobs") or {}).get(slot)
    if not isinstance(j, dict) or time.time() - float(j.get("at") or 0) > JOB_S or (pid and j.get("pid") and j["pid"] != pid):
        return {"at": time.time(), "pid": pid, "ok": []}
    return j


def agreed(slot, what: str, pid: str = "") -> bool:
    """Did he say yes to this ("web", "folder:<path>") in the job this chat is at?"""
    return what.casefold() in _job(_book(), str(slot or "chat"), pid)["ok"]


def agree(slot, what: list[str], pid: str = "") -> None:
    slot = str(slot or "chat")

    def put(d):
        j = _job(d, slot, pid)
        j["pid"] = pid or j.get("pid") or ""
        j["ok"] = list(dict.fromkeys([*j["ok"], *(x.casefold() for x in what)]))[-100:]
        jobs = d.setdefault("jobs", {})
        jobs[slot] = j
        for k in sorted(jobs, key=lambda k: jobs[k].get("at") or 0)[:-200]:
            del jobs[k]
    _change(put)


# ---------------------------------------------------------------- the tries at a change of its own code (fixer_self.py)

def mends() -> dict:
    """{chat: the change that was tried there, and what his yes to it covers}, as fixer_self._yes makes it."""
    got = _book().get("mends")
    return {k: v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def mend(slot, rec: dict | None) -> None:
    """Keeps that; None: it is over."""
    if rec is None and str(slot) not in mends():
        return

    def put(d):
        kept = d["mends"] if isinstance(d.get("mends"), dict) else {}
        kept.pop(str(slot), None)
        d["mends"] = dict([*list(kept.items())[-20:], *([(str(slot), rec)] if rec else [])])
    _change(put)


def copy_writes() -> dict:
    """{who (fixer_self.Turn._writer: a chat, "+" and a chat, "" for a deleted one): {file of the working copy of its code: when they last wrote,
    dropped or put it back}}."""
    got = _book().get("copy")
    return {k: v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def copy_written(who: str, rels: list[str], keep: float) -> None:
    """Notes that, apart from the tries. What is older than every record of those, and than `keep` seconds, goes."""
    def put(d):
        now = time.time()
        since = min([now - keep, *(float(r.get("at") or now) for r in (d.get("mends") or {}).values())])
        kept = {w: got for w, files in (d.get("copy") or {}).items() if (got := {r: t for r, t in files.items() if t >= since})}
        kept.setdefault(str(who), {}).update(dict.fromkeys(rels, now))
        d["copy"] = kept
    _change(put)


# ---------------------------------------------------------------- what a rule of its own stopped (fixer_self.py writes and reads it)

def _fresh_stops(d: dict) -> dict:
    got = d.get("stops") if isinstance(d.get("stops"), dict) else {}
    kept = {s: [x for x in rows if isinstance(x, dict) and time.time() - float(x.get("at") or 0) < STOP_S] for s, rows in got.items() if isinstance(rows, list)}
    return {s: rows for s, rows in kept.items() if rows}


def every_stop() -> dict[str, list[dict]]:
    """{chat: the calls that a rule of Fixer's own stopped there, the newest last}, as fixer_self.stopped makes them."""
    return _fresh_stops(_book())


def stops(slot) -> list[dict]:
    return every_stop().get(str(slot or "chat"), [])


def _held(d: dict, slot: str) -> set:
    """The stopped calls of a chat that a question, or a change on its way, is bound to."""
    asked = [p for a in d.get("asks") or [] if a.get("slot") == slot and time.time() - a["at"] < ASK_S for p in a.get("parts") or []]
    bound = [(d.get("mends") or {}).get(slot), *asked]
    return {t.get("id") for x in bound if isinstance(x, dict) for t in x.get("then") or []} | {p.get("item") for p in asked if p.get("do") == "again"}


def keep_stop(slot, stop: dict) -> None:
    """Keeps one, in the place of the one with its id. The oldest of a chat go, but none that a question or a change is bound to, and every one that
    is a day old."""
    def put(d):
        d["stops"] = _fresh_stops(d)
        rows = d["stops"].setdefault(str(slot or "chat"), [])
        at = next((i for i, x in enumerate(rows) if x["id"] == stop["id"]), None)
        rows[len(rows) if at is None else at:len(rows) if at is None else at + 1] = [stop]
        held = _held(d, str(slot or "chat"))
        for old in [x for x in rows if x is not stop and x["id"] not in held and x.get("next") not in ("run", "ask", "now", "go", "say")]:
            if len(rows) <= STOPS_MOST:
                break
            rows.remove(old)
    _change(put)


def tidy_stops() -> None:
    """Those that are a day old go, if there are any."""
    if (_book().get("stops") or {}) != every_stop():
        _change(lambda d: d.update(stops=_fresh_stops(d)))


# ---------------------------------------------------------------- an answer, and the questions it puts

class _Turn:
    def __init__(self, cards: bool = False):
        self.booked, self.shown, self.over, self.no, self.cards = [], set(), False, set(), cards


_TURN: contextvars.ContextVar = contextvars.ContextVar("fixer_turn", default=None)      # (a tool's own thread is handed it: brain_agent.Slow)
# (delivered(ident), withdrawn(ident) -> (its chat, when it was asked) or None, unsaid(chat, when)) of the questions that are kept outside this book (a voice)
ELSEWHERE: list[tuple] = []


@contextlib.contextmanager
def turn(cancel, slot=None, cards: bool = False):
    """One answer of his chat (`slot`), whatever it asks. `cards`: his phone shows a skill's question as a card. Gives True, or False in a part of an
    answer. Stopped or ended in an error: every question it put is taken out. Ended as it should: those of them
    that it did not show."""
    if _TURN.get() is not None:                          # a part of the answer that runs already
        yield False
        return
    t, whole = _Turn(cards), False
    token = _TURN.set(t)
    try:
        yield True
        whole = not cancel.is_set()
    finally:
        _TURN.reset(token)
        t.over = True
        for ident in t.booked:
            if not (whole and ident in t.shown):
                withdraw(ident)
        if slot is not None:
            _settle(str(slot), t)


def _settle(slot: str, t: _Turn) -> None:
    """After an answer: of the questions about skills the last one it showed is left, and one that is answered only straight away and was not shown
    in this answer is shown again before a yes counts for it. An old one of those goes, and those before it are shown again first (withdraw).
    Never raises: accept checks what is added again."""
    def put(d):
        was = [a for a in d.get("asks") or [] if a["slot"] == slot]
        skills = [a["id"] for a in was if all(p.get("do") == "skill" for p in a["parts"])]
        last = next((i for i in reversed(t.booked) if i in skills), None)      # (those it did not show are gone)
        late = [a for a in was if a.get("straight") and a["id"] not in t.shown]
        gone = {i for i in skills if last and i != last}
        if not (gone or any(a["sent"] or not a.get("again") for a in late)):
            return False
        for a in late:
            a.update(sent=0, again=True)
        return d.update(asks=[a for a in d["asks"] if a["id"] not in gone])
    try:
        mine = [a for a in _book().get("asks") or [] if a["slot"] == slot]
        if any(a["parts"][0].get("do") == "skill" for a in mine):
            _change(put)
            for a in mine:
                if a.get("straight") and a["id"] not in t.shown and time.time() - a["at"] > LOOSE_S:
                    withdraw(a["id"], a["sent"])         # (it was the last he was shown when it reached the phone)
    except Exception as e:                               # noqa: BLE001
        fu._log("the questions about skills were not settled: " + type(e).__name__)


def shown_here(ident: str) -> bool:
    """Did this answer show that question?"""
    return (t := _TURN.get()) is not None and ident in t.shown


def refused(item: str) -> None:
    """He just said no to that: it is not asked again in this answer."""
    if t := _TURN.get():
        t.no.add(item)


def refused_here(item: str) -> bool:
    return (t := _TURN.get()) is not None and item in t.no


def booked(ident: str) -> None:
    """A question was put. By an answer that is over already (what Stop left running): it goes at once."""
    if (t := _TURN.get()) is None:
        return
    if t.over:
        withdraw(ident)
    else:
        t.booked.append(ident)


def booked_here() -> list[str]:
    return list(t.booked) if (t := _TURN.get()) is not None else []


def show(emit, ident: str) -> None:
    """The words of that question were just emitted: what sends them to the phone notes there that they got to it (delivered)."""
    if (t := _TURN.get()) is not None:
        t.shown.add(ident)
    emit({"t": "_asked", "v": ident})


def withdraw(ident: str, shown: float = 0) -> None:
    """Takes out a question of an answer that was stopped or did not show it, and no yes counts for those before it until they were shown again.
    Never raises: one that stays and never reached the phone is still answered by no yes."""
    try:
        for gone in [(a["slot"], max(a["at"], shown)) for a in _book().get("asks") or [] if a["id"] == ident] + [x for _, out, _ in ELSEWHERE if (x := out(ident))]:
            for *_, unsaid in ELSEWHERE:
                unsaid(*gone)
            _change(lambda d: (_unsay(d, *gone), d.update(asks=[a for a in d.get("asks") or [] if a["id"] != ident])) and None)
    except Exception as e:                               # noqa: BLE001
        fu._log("a question that was not shown was not taken out: " + type(e).__name__)


def _unsay(d: dict, chat: str, at: float) -> None:
    for a in d.get("asks") or []:
        if a["slot"].casefold() == chat.casefold():
            unsay(a, at)


def unsay(a: dict, at: float) -> None:
    """A question that was put at that time is gone. This one of the same chat, where it was shown before that, is to be shown again before a yes
    counts for it (owner_said does so at once)."""
    if a["at"] <= at and a.get("sent") != 0:
        a.update(sent=0, again=True)


# ---------------------------------------------------------------- the questions of the hands

def ask(slot, parts: list[dict], text: str, what: str, saves: list, ok: list[str], pid: str = "", at: float = 0, details: str = "", more=(),
        straight: bool = False) -> dict:
    """Writes a question down as he is shown it. `parts`: what his yes carries out. `saves`: what "always" turns on. `ok`: what
    this job is not asked again. `at`: when he was asked, if he was already (else no yes counts before the words have reached the
    phone: delivered). A newer question of the same chat about the same things takes the place of the older one. `details`: what
    "details" prints. `more`: the next parts of a question that did not fit in one. `straight`: only a yes straight after it counts (_settle)."""
    a = {"id": os.urandom(3).hex(), "slot": str(slot or "chat"), "at": at or time.time(), "parts": parts, "text": text, "what": what,
         "saves": saves, "ok": ok, "pid": pid, "sent": at, **({"details": details} if details else {}), **({"more": list(more)} if more else {}),
         **({"straight": True} if straight else {})}
    about = {(p.get("do"), p.get("item") or p.get("path")) for p in parts}

    def put(d):
        d["asks"] = [x for x in d.get("asks") or [] if time.time() - x["at"] < ASK_S and not (
            x["slot"] == a["slot"] and {(p.get("do"), p.get("item") or p.get("path")) for p in x["parts"]} <= about)][-40:] + [a]
    _change(put)
    fu._log("asked the owner: " + ", ".join(sorted({str(p.get("do")) + (" " + p["kind"] if p.get("do") in ("self", "project") else "") for p in parts})))
    if not at:
        booked(a["id"])
    return a


def open_asks(slot=None) -> list[dict]:
    """The questions that wait for him, newest first."""
    got = [a for a in _book().get("asks") or [] if time.time() - a["at"] < ASK_S and (slot is None or a["slot"] == str(slot or "chat"))]
    return sorted(reversed(got), key=lambda a: -a["at"])      # (of two put at one tick of the clock, the later one)


def close(ident: str) -> None:
    _change(lambda d: d.update(asks=[a for a in d.get("asks") or [] if a["id"] != ident]))


def card_id() -> str:
    """The id a skill's question gets for its card; "": the phone of this answer has no cards, so it is asked in words."""
    return secrets.token_urlsafe(16) if (t := _TURN.get()) is not None and t.cards else ""


def card_of(a: dict) -> str:
    """The id of the card that a question is shown as; "": it has none."""
    return next((str((p.get("request") or {}).get("card") or "") for p in a.get("parts") or [] if p.get("do") == "skill"), "")


def card_here(slot) -> bool:
    """Did this answer put a skill's question that is shown as a card?"""
    here = booked_here()
    return any(a["id"] in here and card_of(a) for a in open_asks(slot))


def next_part(ident: str) -> str:
    """The yes to a part that was not the last: the question goes on with its next part ("" = there is none)."""
    got = [""]

    def put(d):
        for a in d.get("asks") or []:
            if a["id"] == ident and a.get("more"):
                got[0] = a["text"] = a["more"].pop(0)
                a.update(at=time.time(), sent=0, again=True)     # (a yes counts once this part has reached the phone)
        return None if got[0] else False
    _change(put)
    return got[0]


def retitle(ident: str, text: str, what: str) -> None:
    """The words of an open question, as it is shown again and named. (One that is answered only straight away keeps all of its own.)"""
    _change(lambda d: [a.update(text=text, what=what) for a in d.get("asks") or [] if a["id"] == ident and not a.get("straight")] and None)


def delivered(ident: str) -> None:
    """The words of that question have gone out to the phone. Never raises: where it can't be noted, the question is shown again later."""
    try:
        _change(lambda d: [a.update(sent=time.time()) for a in d.get("asks") or [] if a["id"] == ident and a.get("sent") == 0] and None)
        for got, *_ in ELSEWHERE:
            got(ident)
    except Exception as e:                               # noqa: BLE001
        fu._log("that a question reached the phone was not noted: " + type(e).__name__)


def heard(a: dict, came: float | None) -> bool:
    """Can a message that came in then be his answer to this? Not to a question that had not reached the phone: it was sent about something
    else. None: no message from a phone. (One without the mark was asked before there was one.)"""
    return came is None or "sent" not in a or 0 < a["sent"] <= came


def shown_again(ident: str) -> None:
    _change(lambda d: [a.update(at=time.time()) for a in d.get("asks") or [] if a["id"] == ident] and None)


def forget(slots: set[str] | None) -> bool:
    """Deleted chats (lower case; None: every chat): their questions, their jobs, their tries and what was stopped there. The switches stay. What such a chat
    wrote into the working copy stays noted under no name: the copy still holds it."""
    def put(d):
        d.update(asks=[a for a in d.get("asks") or [] if slots is not None and a["slot"].casefold() not in slots],
                 **{what: {k: v for k, v in (d.get(what) or {}).items() if slots is not None and k.casefold() not in slots}
                    for what in ("jobs", "mends", "stops")})
        was, kept = d.pop("copy", None) or {}, {}
        for who, files in (was if slots is not None else {}).items():
            into = kept.setdefault("" if who.removeprefix("+").casefold() in slots else who, {})
            into.update({r: max(t, into.get(r, 0)) for r, t in files.items()})
        if kept:
            d["copy"] = kept
    try:
        if _file().exists():
            _change(put)
        return True
    except Exception as e:                               # noqa: BLE001
        fu._log("the yes book was not cleared: " + type(e).__name__)
        return False


# ---------------------------------------------------------------- his answer

class Source:
    """One place that asks him things. `open()`: [{"at", "text", "id"}], what waits in this chat, newest first. `answer(text,
    ask, always)`: acts on his yes or no to that one, and says what fixer_self.owner_said says: True (dealt with), False (an
    ordinary message), a str (the answer carries on, told this). `again(ask)`: notes that it was shown again."""

    def __init__(self, open_, answer, again=None):
        self.open, self.answer, self.again = open_, answer, again or (lambda ask: None)


def answers(text: str) -> str:
    """"always", "yes", "no", or "" when the message is anything else."""
    said = fs._plain(text)
    return "always" if said in ALWAYS else "yes" if said in fs.YES_WORDS | fs.SKILL_YES else "no" if said in fs.NO_WORDS else ""


def wants_details(text: str) -> int:
    """Which part of the details his message asks for; 0: it says something else."""
    m = re.fullmatch(r"(?:show (?:me )?(?:the )?|the |more )?details(?: (\d{1,3}))?", fs._plain(text))
    return max(1, int(m[1] or 1)) if m else 0


NOT_OPEN = "Nothing changed: that question is no longer open."


def _tapped(text: str, card: str, known: list, every: list):
    """The question a tap on a card answers, with its source: only the one with that id, while it is the last one he was shown. None: no longer."""
    if known and known[0] == every[0] and (ident := card_of(known[0][0])) and answers(text) in ("yes", "no") and hmac.compare_digest(ident.encode(), card.encode()):
        return known[0]
    return None


def owner_said(text: str, emit, sources: list[Source], undo, came: float | None = None, card=None):
    """The one door his answers come through, before any model runs. `undo(text)`: the brake on an update, which always goes
    first. `came`: when the message came in from the phone. `card`: the id his tap on a card sent along; what he types has none.
    Returns what fixer_self.owner_said returns."""
    if card is not None:                                 # (nothing else is looked at: a tap means its own question or nothing)
        every, known = _waiting(sources, came)[::2]
        if not (one := _tapped(text, str(card), known, every)):
            emit({"t": "text", "v": NOT_OPEN})
            return True
        return _settled(text, emit, sources, *one)
    if fs.undo_words(text):
        return undo(text)
    said = fs._plain(text)
    turned = _switch_words(said)
    if turned is not None:
        switch("after_web", turned)
        emit({"t": "text", "v": f"{AFTER_WEB}: {'On' if turned else 'Off'}."})
        return True
    if again := _asks_again(said):
        emit({"t": "text", "v": f"Asks again for {again}."})
        return True
    word, wanted = answers(text), wants_details(text)
    _, waits, known = _waiting(sources, came)
    if wanted and known:                                 # nothing is carried out, and the question stays open
        a, source = known[0]
        parts = fixer_ask.details(a.get("details") or "")
        n, of = min(wanted, len(parts)), len(parts)
        more = f"\n\nPart {n} of {of}." + (f" Reply **details {n + 1}** for the next." if n < of else "") if of > 1 else ""
        _show(emit, a, source, parts[n - 1] + more + "\n\n" if parts else "")
        return True
    if not word or not known:
        return False
    if known[0] not in waits:                            # another answer came after it, or what was asked after it is gone: that yes may be for that
        if word != "no" or waits:
            _show(emit, *known[0], f"Nothing is {'dropped' if word == 'no' else 'approved'} yet. Still open:\n\n")
            return True
        if not known[0][0].get("straight"):
            return False
        waits = known[:1]                                # (his no closes that one)
    a, source = waits[0]
    if len(waits) > 1 and time.time() - a["at"] > LOOSE_S:
        if word == "no":                                 # so long after, it is about something else
            return False
        _show(emit, a, source, "Several questions are open. The newest:\n\n")
        return True
    return _settled(text, emit, sources, a, source)


def _waiting(sources: list[Source], came: float | None) -> tuple[list, list, list]:
    """Every open question with its source, the newest first; those his message can answer; and those he was shown."""
    every = sorted(((a, s) for s in sources for a in s.open()), key=lambda x: -x[0]["at"])
    waits = [x for x in every if heard(x[0], came)]
    return every, waits, [x for x in every if x in waits or x[0].get("again") and x[0]["sent"] == 0]


def _settled(text: str, emit, sources: list[Source], a: dict, source: Source):
    """His yes or no is for that one."""
    got = source.answer(text, a, answers(text) == "always")
    left = sorted(((a, s) for s in sources for a in s.open()), key=lambda x: -x[0]["at"])
    if got is True and left and (left[0][0]["id"], left[0][1]) != (a["id"], source):       # the next one is shown before a yes can count for it
        _show(emit, *left[0], "\n\nStill open:\n\n")
    return got or False


def _show(emit, a: dict, source: Source, head: str) -> None:
    source.again(a)
    emit({"t": "text", "v": head + a["text"]})
    if "sent" in a:
        show(emit, a.get("q") or a["id"])
