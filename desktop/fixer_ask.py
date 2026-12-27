"""What a question to the owner says (12-27): one short shape, in the computer's words. A change to this file always asks the owner.

    **<what will happen>?**
    **What:** ...
    **Where:** ...
    **From:** ...
    **Why:** ...

    Reply **yes**, **always**, **no** or **details**. Always: <what for>.

Each hand sums its parts up as a Sum (its `summed`), and fixer_hands puts the question together here. What decides the answer is
in the question and is never cut: a folder of his, that something is deleted or replaced (Warned), that nothing holds a program, words
sent to a site. What does not fit is asked in parts, one after the other, and nothing is done before the last yes. Everything
else is also in the details, which he reads by asking for them (fixer_yes.owner_said).

Standard library only."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace

HEAD, LINE, WHOLE, WHY = 80, 120, 520, 90                # characters: the first line, any line, the whole question, the model's words
DETAILS_PART = 12_000                                    # of the details in one reply
LABELS = ("What", "Where", "From", "Size", "Why")
AFTER_WEB_ALWAYS = "Always turns Ask After Web off."


class Exact(str):
    """A line that is never cut: it names a folder of his."""


class Warned(str):
    """A line that ends with what is never cut (`end`): where it is too long, the words before that are."""
    end = ""


@dataclass
class Sum:
    """One question, or one line of one. `what`, `where`: lines. `after`: said behind the last line of Where. `must`: it holds what is
    never left out, so it is not put on one line with others. `more`: something was counted, cut or left out, so "details" is offered.
    `line`: (label, words) when it stands with others. `plain`: lines without labels, instead of all of that."""
    head: str
    what: list = field(default_factory=list)
    where: list = field(default_factory=list)
    source: str = ""
    size: str = ""
    why: str = ""
    after: str = ""
    must: bool = False
    more: bool = False
    line: tuple = ()
    plain: list = field(default_factory=list)


# ---------------------------------------------------------------- words that came from somewhere else

def _printable(text, keep: str = "") -> str:
    """Without the characters that don't show: controls, those that turn the reading direction, and line breaks (a space)."""
    out = []
    for c in str(text or ""):
        kind = unicodedata.category(c)
        if c in keep:
            out.append(c)
        elif c in "\n\r\t\v\f\x1c\x1d\x1e\x85" or kind in ("Zl", "Zp"):
            out.append(" ")
        elif kind[0] != "C":
            out.append(c)
    return "".join(out)


def cut(text: str, most: int) -> str:
    if len(text) <= most:
        return text
    out = text[:most - 1].rstrip() + "…"
    return text[:most - 2] + "…`" if out.count("`") % 2 else out


def warned(line: str, says: list[str]) -> str:
    """The line with a sentence of warnings behind it, in lower case ("deletes files"). It can be given more of them later."""
    if not says:
        return line
    words = ", ".join(says)
    end = f". {words[0].upper()}{words[1:]}"
    out = Warned(line + end)
    out.end = getattr(line, "end", "") + end
    return out


def fit(label: str, row: str) -> str:
    """One line of a question: cut to LINE, but never a folder of his nor a warning."""
    line, end = label + row, getattr(row, "end", "")
    if isinstance(row, Exact) or len(line) <= LINE:
        return line
    return cut(line[:len(line) - len(end)], max(len(label) + 20, LINE - len(end))) + end


def middle(text: str, most: int) -> str:
    """Both ends of it."""
    if len(text) <= most:
        return text
    end = max(1, (most - 1) // 3)
    return text[:most - 1 - end] + "…" + text[-end:]


def clean(text, most: int = 0) -> str:
    """A name from a file, a site or the model, as it stands in a line: one line, without the marks that shape a reply."""
    said = " ".join(_printable(text).split()).replace("`", "'")
    said = re.sub(r"\*+|~~|[\[\]<>]", "", said).replace("__", "_")
    return middle(said, most) if most else said


def code(text, most: int = 0) -> str:
    said = " ".join(_printable(text).split()).replace("`", "'")
    return f"`{middle(said, most) if most else said}`"


def path(p) -> Exact:
    """A folder or file of his, in full."""
    return Exact("`" + _printable(p).replace("`", "'") + "`")


def block(text) -> str:
    """A command or a script as it is, with its line breaks, for the details. What does not show is written out."""
    said = "".join(c if c in "\n\t" or unicodedata.category(c)[0] != "C" and unicodedata.category(c) not in ("Zl", "Zp")
                   else f"<U+{ord(c):04X}>" for c in str(text or "").replace("\r\n", "\n"))
    said = re.sub(r"(?m)^(\s*)```", "\\1\u2060```", said)        # a line of it can't end the block
    return f"```\n{said.rstrip()}\n```"


def said(why) -> str:
    """The model's few words about what something is for: no links, no marks, and none of the words that answer a question."""
    text = " ".join(_printable(unicodedata.normalize("NFKC", str(why or ""))).split())
    text = re.sub(r"(?i)\b(?:https?://|ftp://|www\.)\S*|\b[\w-]+(?:\.[\w-]+)+/\S*"
                  r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|co|ai|app|dev|xyz|ru|cn|info|me|site|top|gg|link|example)\b", " ", text)
    text = re.sub(r"[*`_\[\]()<>#|~\\\"“”{}]", "", text)
    text = re.sub(r"(?i)\b(?:yes|always|no|reply)\b", " ", text)
    return cut(" ".join(text.split()).strip(" .,:;-"), WHY)


def _listed(names: list[str], room: int) -> str:
    """The names that fit, and how many more there are."""
    shown = len(names)
    text = ", ".join(names)
    while len(text) > room and shown > 1:
        shown -= 1
        text = ", ".join(names[:shown]) + f" and {len(names) - shown} more"
    return cut(text, max(20, room))


def sources(names, ends: str = "") -> str:
    """The From line. `ends`: said after the sites ("No checksum")."""
    got = list(dict.fromkeys(clean(n, 50) for n in names if n))
    return ". ".join(x for x in (_listed(got, 100 - len(ends)) if got else "", ends) if x)


def why(read: list | None, deciding: str = "", words: str = "", soft: str = "", tail: str = "") -> str:
    """The Why line. `read`: None while the chat has read nothing from outside, else what it read; then the model's `words` are never
    shown. `deciding`: the computer's reason that matters most; `soft`: its reason when nothing else is to be said."""
    if read is None:
        return deciding or (f'"{words}"' if words else soft)
    start = "; ".join(x for x in (deciding, "this chat read ") if x)
    room = LINE - len("**Why:** ") - len(start) - (len(tail) + 2 if tail else 0)
    text = start + (_listed([clean(x, 50) for x in read], room) if read else "things from the web")
    return f"{text}. {tail}" if tail else text


# ---------------------------------------------------------------- numbers and names

def size(n) -> str:
    if not n:
        return "size not known"
    for top, unit in ((1e9, "GB"), (1e6, "MB"), (1e3, "KB")):
        if n >= top or unit == "KB":
            v = max(1.0, n / top) if unit == "KB" else n / top
            return (f"{v:,.0f}" if v >= 100 else f"{v:.1f}".removesuffix(".0")) + f" {unit}"


def count(n: int, total: int = 0, noun: str = "file") -> str:
    """"12 files, 37 MB"."""
    return f"{n:,} {noun}{'' if n == 1 else 's'}" + (f", {size(total)}" if total else "")


def folder(p) -> str:
    """A folder of his by a short name, for a first line: its own name, with the folder above when that is a well known one."""
    parts = [x for x in re.split(r"[\\/]+", _printable(p)) if x]
    if not parts:
        return "your folder"
    known = ("documents", "desktop", "downloads", "pictures", "videos", "music")
    short = "\\".join(parts[-2:]) if len(parts) > 1 and parts[-2].casefold() in known else parts[-1] + ("\\" if parts[-1].endswith(":") else "")
    return clean(short)


def head_of(text: str, most: int = HEAD) -> str:
    return text if len(text) <= most else text[:most - 2].rstrip() + "…?"


# ---------------------------------------------------------------- the question

def reply(saves: str = "", details: bool = False, next_part: bool = False) -> str:
    """The last line. `saves`: what "always" is for, as a sentence ("" = it is not offered)."""
    if next_part:
        return "Reply **yes** for the next part, **no** to drop all of it" + (", or **details**." if details else ".")
    words = ["**yes**", *(["**always**"] if saves else []), "**no**", *(["**details**"] if details else [])]
    return "Reply " + ", ".join(words[:-1]) + " or " + words[-1] + "." + (" " + saves if saves else "")


def _render(head: str, rows: list, tail: str) -> str:
    return f"**{head}**\n" + "".join(r + "\n" for r in rows) + "\n" + tail


def _rows(s: Sum) -> tuple[list, bool]:
    """(its lines under the first, was one of them cut)."""
    if s.plain:
        rows = [("", r) for r in s.plain]
    else:
        what, where, amount = [r for r in s.what if r], [r for r in s.where if r], s.size
        if s.after and where:
            joined = f"{where[-1]}. {s.after}"
            if len("**Where:** ") + len(joined) <= LINE:
                where[-1] = Exact(joined) if isinstance(where[-1], Exact) else joined
            else:
                where.append(s.after)
        if amount and what and where and s.source and s.why:     # four lines at most: the size goes with What
            what[-1] = f"{what[-1]}, {amount}"
            amount = ""
        rows = [(f"**{label}:** " if not i else "", r) for label, group in zip(LABELS, (what, where, [s.source], [amount], [s.why]))
                for i, r in enumerate(x for x in group if x)]
    out, trimmed = [], False
    for label, row in rows:
        out.append(fit(label, row))
        trimmed = trimmed or out[-1] != label + row
    return out, trimmed


def bodies(s: Sum, saves: str = "") -> list[tuple]:
    """[(first line, lines, is "details" offered)]: one, or one for each part when what is never left out does not fit."""
    s = replace(s, head=head_of(s.head))
    rows, trimmed = _rows(s)

    def long(lines: list, more: str = "") -> bool:
        tail = max(reply(saves, True), reply(next_part=bool(more), details=True), key=len)
        return len(_render(s.head + more, lines, tail)) > WHOLE

    name = "where" if len(s.where) > len(s.what) else "what"
    items = getattr(s, name)
    if s.plain or len(items) < 2 or not long(rows):
        return [(s.head, rows, s.more or trimmed)]
    chunks, now = [], []
    for item in items:
        if now and long(_rows(replace(s, **{name: [*now, item]}))[0], " (99 of 99)"):
            chunks.append(now)
            now = []
        now.append(item)
    chunks.append(now)
    return [(s.head, _rows(replace(s, **{name: c}))[0], True) for c in chunks]


def together(sums: list[Sum], reason: str = "", saves: str = "") -> list[tuple] | None:
    """Several kinds as one question, a line for each; None: there are too many, or one holds what is never left out."""
    if not 2 <= len(sums) <= 4 or any(s.must or not s.line for s in sums):
        return None
    head = f"Do these {len(sums)} things?"
    rows = [fit(f"**{label}:** ", words) for label, words in (s.line for s in sums)]
    rows += [cut(f"**Why:** {reason}", LINE)] if reason and len(rows) < 4 else []                  # (four lines at most)
    return None if len(_render(head, rows, reply(saves, True))) > WHOLE else [(head, rows, any(s.more for s in sums))]


def pages(made: list[tuple], saves: str = "") -> list[str]:
    """The texts of a question, in the order he is asked. "always" stands on the last alone: only that yes carries anything out."""
    out = []
    for i, (head, rows, more) in enumerate(made, 1):
        last = i == len(made)
        if len(made) > 1:
            end = f" ({i} of {len(made)})"
            head = head_of(head, HEAD - len(end)) + end
        out.append(_render(head, rows, reply(saves if last else "", more or len(made) > 1, not last)))
    return out


def short(head: str, lines: list) -> Sum:
    """For a hand that sums nothing up: the first of its lines, cut to the shape. All of them are in the details."""
    every = [" ".join(_printable(x).split()) for x in "\n".join(map(str, lines)).split("\n")]
    every = [x for x in every if x and not x.startswith("```")]
    head = head_of(clean(head))
    rows: list = []
    for x in every[:4]:
        x = cut(x, LINE)
        if len(_render(head, [*rows, x], reply("Always: " + "x" * 40, True))) > WHOLE:
            break
        rows.append(x)
    return Sum(head=head, plain=rows, must=True, more=rows != every)


def details(text: str, most: int = DETAILS_PART) -> list[str]:
    """The details in parts of `most` characters at most; a block of code is closed at the end of a part and opened again."""
    if not text:
        return []
    room, out, now, held, inside = most - 100, [], [], 0, ""
    for line in text.split("\n"):
        for x in (line[i:i + room] for i in range(0, max(1, len(line)), room)):
            if now and held + len(x) > room:
                out.append("\n".join([*now, *(["```"] if inside else [])]))
                now, held = ([inside], len(inside) + 1) if inside else ([], 0)
            now.append(x)
            held += len(x) + 1
            if x.lstrip().startswith("```"):
                inside = "" if inside else x.strip()     # (opened again as it was: strangers' words stay marked as theirs)
    out.append("\n".join(now))
    return out
