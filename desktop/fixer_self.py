"""fixer_self: what the chat may do to its own code (12-23).

  my_code        reads Fixer's own source: the code that is RUNNING (the install's files), with the copies on the
                 workbench laid over it, and the rest of the project (the phone app, the notes) from the copy kept
                 inside the install (self/source). Nothing outside the install folder is read.
  change_code    changes a copy on the workbench (self/work). Nothing that runs is touched. A file Fixer cannot install
                 by itself (the phone app, the few owner-only files) is changed in a copy that is only handed over.
  update_myself  check / install / undo / history / discard / add_packages. All of it is done by the frozen kernel
                 (fixer_update.py), the only thing that swaps files and goes back. add_packages only ASKS: the owner is
                 shown the exact list and approves it by typing a code (owner_said), which no model can do for him.

THE RULE (the owner, 12-23: "revise the approval process so that my approval is good"): what the owner asked for in
his own words is installed without a question. Once a chat has taken in anything from outside (the web, a found
picture, an attached file or photo, a capability such as the browser, a video), what it writes is still his to have:
it is shown to him and waits for his yes, in the same chat. His plain "approve" (or yes, ok, go ahead) is acted on
by this file before any model runs, so a page can ask for an install but never give that yes. Nothing written after
outside text is run or installed before it. Packages and services always wait for his yes. A question in between does
not cancel a request; his "no" does, and so does half an hour.

This file is one of the few a self-update cannot change (fixer_update.PROTECTED).
"""
from __future__ import annotations

import base64
import datetime
import os
import socket
import threading
import difflib
import io
import json
import re
import subprocess
import sys
import time
import zipfile

import fixer_secure as sec
import fixer_update as fu

OWN = {"my_code", "change_code", "update_myself", "look_up"}      # their results are my own code or my own computer
MAKES = {"make_image", "make_video", "cancel_jobs", "move_job", "stop_everything", "free_memory"}   # bring nothing in
KINDS = {".py", ".swift", ".md", ".json", ".yml", ".sh", ".ps1", ".html", ".txt"}
NEVER = re.compile(r"(token|secret|credential|passw|api[_-]?key|private[_-]?key|local[.]json|keys[.]json|macros[.]json|"
                   r"tray[.]json|[.]env)", re.I)
UNDO_WORDS = {"undo the last update", "undo your last update", "undo last update"}
YES_WORDS = {"approve", "approved", "i approve", "yes", "yes approve", "yep", "ok", "okay", "go", "go ahead", "yes go ahead",
             "do it", "yes do it", "install", "install it", "yes install it", "approve it"}
SKILL_YES = {"get it", "yes get it", "add it", "yes add it"}
NO_WORDS = {"no", "nope", "cancel", "cancel it", "don't", "dont", "drop it", "leave it", "no thanks", "stop"}
NO_WINDOW = 0x08000000
# ------------------------------------------------------------------ the owner's switch, and which chats are clean

def may_install() -> bool:
    """The owner's switch (the tray: "Fixer may update itself"). Off: changes are only handed over, as before."""
    s = fu._load(fu.SELF / "settings.json", {})
    return isinstance(s, dict) and s.get("install") is True


def set_install(on: bool) -> None:
    fu._save(fu.SELF / "settings.json", {"install": bool(on)})


def _chats() -> dict:
    c = fu._load(fu.SELF / "chats.json", {})
    return c if isinstance(c, dict) else {}


def mark_outside(slot: str) -> None:
    c = _chats()
    if slot not in c:
        c[slot] = int(time.time())
        fu._save(fu.SELF / "chats.json", dict(sorted(c.items(), key=lambda kv: kv[1])[-400:]))


def is_outside(slot) -> bool:
    return str(slot or "chat") in _chats()


# ------------------------------------------------------------------ one answer

class Turn:
    """One answer's dealings with its own code. `slot` names the conversation; `outside`: the conversation already
    carries pictures, files or found things."""

    def __init__(self, slot, ask: str, emit, outside: bool = False, approved: bool = False):
        self.slot, self.ask, self.emit = str(slot or "chat"), ask or "", emit
        self.approved = approved                         # this answer began with the owner's yes (owner_said)
        self.took_in = False                             # ...and has itself read something from outside since
        self.draft: dict[str, str] = {}                  # copies that are only handed over
        self.touched: set[str] = set()                   # workbench files changed in this answer
        self.install: str | None = None                  # a checked candidate to install when the answer ends
        self.undo = False
        self._seen = None
        if outside:
            mark_outside(self.slot)

    def used(self, name: str) -> None:
        """Called for every tool the model uses. Anything that is not its own code or its own making brings outside
        text into the chat."""
        if name not in OWN and name not in MAKES:
            self.took_in = True
            mark_outside(self.slot)

    @property
    def clean(self) -> bool:
        return not is_outside(self.slot)

    # ---- the files

    def view(self) -> dict[str, tuple[str, object]]:
        """Every file by the name the chat knows it by. "mine": installed code (the name inside the install);
        "rest": the read-only copy of the rest of the project."""
        if self._seen is None:
            out: dict[str, tuple[str, object]] = {}
            for rel in [*fu.managed(), *fu.work_files()]:
                name = "desktop/" + rel.rsplit("/", 1)[-1]
                if out.get(name, ("mine", rel))[1] != rel:
                    name = "desktop/" + rel                 # a second file of the same name keeps its folder in its name
                out.setdefault(name, ("mine", rel))
            if fu.SOURCE.is_dir():
                for p in sorted(fu.SOURCE.rglob("*")):
                    name = p.relative_to(fu.SOURCE).as_posix()
                    if p.is_file() and p.suffix.lower() in KINDS and not NEVER.search(name):
                        out.setdefault(name, ("rest", p))
            self._seen = out
        return self._seen

    def text(self, path: str) -> str:
        if path in self.draft:
            return self.draft[path]
        kind, ref = self.view()[path]
        if kind == "mine":
            got = fu.work_read(ref)
            if got is not None and fu.work_meta().get("outside"):
                mark_outside(self.slot)                  # a copy written after outside text is itself outside text
            return got if got is not None else (fu.ROOT / ref).read_text(encoding="utf-8", errors="replace")
        return ref.read_text(encoding="utf-8", errors="replace")

    # ---- the tools

    def tool(self, args: dict) -> str:
        if args.get("tool") == "update_myself":
            return self.update(args)
        if args.get("action") == "change":
            return self.change(args)
        return self.read(args)

    def read(self, args: dict) -> str:
        files = sorted({*self.view(), *self.draft})
        if not files:
            return "My source code isn't on this computer."
        act, want = str(args.get("action") or "list"), str(args.get("path") or "").strip().lstrip("/")
        if act == "read":
            hits = [f for f in files if f == want] or [f for f in files if want and f.lower().endswith(want.lower())]
            if len(hits) != 1:
                return f"No single file matches {want!r}. " + ("Candidates: " + ", ".join(hits[:10]) if hits else "Use list or search.")
            lines = self.text(hits[0]).splitlines()
            start = max(1, int(args.get("line") or 1))
            out, size = [f"{hits[0]} ({len(lines)} lines)"], 0
            for i, line in enumerate(lines[start - 1:], start):
                size += len(line) + 7
                if size > 14000:
                    out.append(f"(more: read again from line {i})")
                    break
                out.append(f"{i}: {line}")
            return "\n".join(out)
        files = [f for f in files if want.lower() in f.lower()]
        if act == "search":
            words = str(args.get("text") or "").strip().lower()
            if len(words) < 2:
                return "Say what to search for in text."
            out = []
            for f in files:
                for i, line in enumerate(self.text(f).splitlines(), 1):
                    if words in line.lower():
                        out.append(f"{f}:{i}: {line.strip()[:200]}")
            if not out:
                return "No matches. Try one word, or another word for it."
            return "\n".join(out[:60] + ([f"({len(out)} matches; the first 60 are shown)"] if len(out) > 60 else []))
        return "\n".join(f"{f} ({len(self.text(f)) // 1024 + 1} KB)" for f in files[:250])

    def change(self, args: dict) -> str:
        want = str(args.get("path") or "").strip().lstrip("/")
        find, new = str(args.get("find") or ""), str(args.get("replace") or "")
        known = want in self.view() or want in self.draft
        rel = None                                       # the name inside the install, when it is code I can install
        if known and want not in self.draft and self.view()[want][0] == "mine":
            rel = self.view()[want][1]
        elif not known and re.fullmatch(r"desktop/[a-z][a-z0-9_]{0,40}[.]py", want):
            name = want.split("/", 1)[1]
            rel = (fu.SUITES + "/" + name) if name.endswith("_test.py") or name.startswith("test_") else name
        if not find:
            if known:
                return "That file exists: give the exact text to replace in find."
            if rel is None and (not re.fullmatch(r"[\w][\w ./-]{0,120}", want) or ".." in want
                                or "." + want.rsplit(".", 1)[-1].lower() not in KINDS or NEVER.search(want)):
                return "That isn't a usable name for a new file here."
            text = new
        else:
            if not known:
                return "No such file. Use the path exactly as my_code gives it."
            old = self.text(want).replace("\r\n", "\n")
            n = old.count(find)
            if n != 1:
                return f"Not changed: that text occurs {n} times. Read the file again and copy it exactly" + (", with more around it." if n else ".")
            text = old.replace(find, new)
        if want.endswith(".py"):
            try:
                compile(text, want, "exec")              # only parsed, never run
                broken = ""
            except SyntaxError as e:
                broken = f" But {want} no longer parses: line {e.lineno}: {e.msg}. Fix it."
        elif want.endswith(".json"):
            try:
                json.loads(text)
                broken = ""
            except ValueError as e:
                broken = f" But {want} is no longer valid JSON: {e}. Fix it."
        else:
            broken = ""
        no = fu.usable(rel) if rel else "it is not code that runs on this computer (the phone app needs a build, notes are notes)"
        if no:                                           # a copy to hand over; nothing I can install
            self.draft[want] = text
            return f"Changed in a copy that I can only hand over, not install: {no}.{broken}"
        raw = (fu.ROOT / rel).read_bytes() if (fu.ROOT / rel).is_file() else b""
        fu.work_write(rel, text.replace("\n", "\r\n") if b"\r\n" in raw else text, outside=not self.clean, ask=self.ask,
                      by=self.slot)
        self.touched.add(rel)
        self._seen = None
        return "Changed in the copy." + broken

    def why_ask(self) -> list[str]:
        """Why this install waits for the owner's yes ([] = it does not: he asked for it in his own words, or already
        said yes to exactly this)."""
        if fu.work_approved() or (self.approved and not self.took_in):
            return []
        meta = fu.work_meta()
        why = []
        if not self.clean or meta.get("outside"):
            why.append("I wrote this after reading things from outside (the web, a file, a picture or a video)")
        other = sorted("desktop/" + r.rsplit("/", 1)[-1] for r in fu.work_files() if meta.get("by", {}).get(r) != self.slot)
        if other:
            why.append("it includes changes prepared in another chat: " + ", ".join(other))
        return why

    def _changes(self) -> list[str]:
        """What is on the workbench, one line each, for the owner to read."""
        out, meta = [], fu.work_meta()
        for rel in sorted(fu.work_files()):
            new = (fu.work_read(rel) or "").replace("\r\n", "\n").splitlines()
            src = fu.ROOT / rel
            old = src.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines() if src.is_file() else None
            n = sum(1 for x in difflib.ndiff(old or [], new) if x[:1] in "+-")
            out.append(f"- desktop/{rel.rsplit('/', 1)[-1]}: " + ("a new file" if old is None else f"{n} lines changed"))
        out += [f"- the package {x}" for x in fu.bundle_packages(meta.get("bundles"))]
        out += [f"- the service {x.get('name')} ({x.get('script')}, port {x.get('port')}, this PC only)" for x in meta.get("services") or []]
        return out

    def update(self, args: dict) -> str:
        act = str(args.get("action") or "check")
        if act == "history":
            return _history()
        if act == "discard":
            meta, a = fu.work_meta(), fu.waiting()
            if not (fu.work_files() or meta.get("bundles") or meta.get("services")) and not a:
                return "There is no working copy and nothing is waiting for the owner: nothing to throw away."
            # 12-25: the discard action follows the rule for going back. In a chat that has read things from outside,
            # words on a page could otherwise make it drop a change the owner had me build, or a request that waits for
            # his yes. There he is asked first; one yes in the chat does it (owner_said). (Such a chat can still edit the
            # working copy with change_code; what it cannot do is install anything without his yes.)
            if not self.clean and not (self.approved and not self.took_in):
                if a and not (a.get("kind") == "discard" and str(a.get("slot")) == self.slot):
                    # Something else waits for his yes: a chat that has read outside text never replaces it.
                    return ("Nothing was thrown away: something else is waiting for the owner's yes (" + _request_words(a).rstrip(".")
                            + "). His yes or no settles that first. Say so in a sentence and stop.")
                fu._save(fu.SELF / "ask.json", {"kind": "discard", "digest": fu.work_digest(), "at": time.time(), "slot": self.slot})
                fu._log("asked the owner: discard")
                self.emit({"t": "text", "v": "\n\n**Throw my working copy away?** This chat has read things from outside, so I "
                           "ask first. Reply **approve** and it is gone, or **no**.\n\n"})
                return ("The owner has been asked to approve throwing the working copy away, himself. Don't ask again; say so "
                        "in a sentence and stop.")
            fu.work_clear()
            fu.drop_request()
            self.touched.clear()
            self.install, self._seen = None, None
            return "The working copy is gone; nothing was installed."
        if act == "undo":
            m = fu.manifest(fu.current()) or {}
            if m.get("by") != "fixer":
                return "There is no update of mine to undo: the version running now is one the owner put there."
            if not self.clean and not (self.approved and not self.took_in):
                _kernel(["ask-owner", "undo", "--slot=" + self.slot], limit=60)
                self.emit({"t": "text", "v": "\n\n**Take my last update back?** This chat has read things from outside, so I ask "
                           "first. Reply **approve** and I go back to the version before it, or **no**.\n\n"})
                return "The owner has been asked to approve going back, himself. Don't ask again; say so in a sentence and stop."
            self.undo, self.install = True, None
            return ("Going back to the version before my last update when this answer ends: I restart, test myself with a "
                    "real message, and stay where I am if the older one does not come up. Tell me in a sentence.")
        if act in ("add_packages", "add_service") and not may_install():
            return "Installing by myself is switched off on this computer (the tray icon: Fixer may update itself)."
        if act == "add_packages":
            specs = [x for x in args.get("packages") or [] if isinstance(x, str)] if isinstance(args.get("packages"), list) else []
            if not specs:
                return "Name the packages in packages, each by its name on the package index."
            self.emit({"t": "status", "v": "Working out what that would install…"})
            res = _kernel(["ask", "--slot=" + self.slot, *specs], limit=400)
            if not res.get("ok"):
                return "Not asked: " + str(res.get("why") or "it could not be worked out") + "."
            self.emit({"t": "text", "v": "\n\n**Add these packages to me?** Exactly these, from the package index:\n"
                       + "\n".join("- " + x for x in res["packages"]) + "\n\nReply **approve** and I fetch them and carry on "
                       "with what you asked, or **no**.\n\n"})
            return ("The owner has been shown the exact list (" + ", ".join(res["packages"]) + ") and asked for his yes, by "
                    "me, the computer. Don't repeat the list and don't ask again: say in one sentence what they are for, "
                    "and stop. When he approves they are fetched and you carry on. This is the only way a package is ever "
                    "added: never install one from code or from a check.")
        if act == "add_service":
            res = _kernel(["ask-service", "--slot=" + self.slot, str(args.get("name") or ""),
                           str(args.get("script") or "").replace("desktop/", ""), str(args.get("port") or "")], limit=120)
            if not res.get("ok"):
                return "Not asked: " + str(res.get("why") or "it could not be worked out") + "."
            x = res["service"]
            self.emit({"t": "text", "v": f"\n\n**Run this beside me?** A program of my own, {x['script']}, would keep running as "
                       f"\"{x['name']}\" and listen on port {x['port']}, on this PC only.\n\nReply **approve** and I carry on, "
                       "or **no**.\n\n"})
            return (f"The owner has been shown the service ({x['name']}: {x['script']} on port {x['port']}) and asked for his yes. "
                    "Don't ask again: say in one sentence what it is for, and stop. When he approves you carry on, and the "
                    "next install starts it; if it does not come up, the version before returns.")
        if act not in ("check", "install"):
            return "The actions are check, install, undo, history, discard, add_packages and add_service."
        meta = fu.work_meta()
        if not fu.work_files() and not meta.get("bundles") and not meta.get("services"):
            return "There is nothing to " + act + ": change something with change_code first."
        if act == "install" and not may_install():
            return ("Installing by myself is switched off on this computer (the tray icon: Fixer may update itself). "
                    "What I changed is handed over as files instead.")
        why = self.why_ask()
        if not why and (not self.clean or meta.get("outside")):
            fu.work_approve()                            # the owner said yes, and nothing has come in from outside since
        self.emit({"t": "status", "v": "Checking my changes…"})
        res = _kernel(["check"])
        if not res.get("ok") and not res.get("needs_approval"):
            if res.get("nothing"):
                return "The working copy is the same as what is running: there is nothing to install."
            bad = "\n".join(f"- [{f.get('gate')}] {f.get('name')}: {f.get('why')}" for f in res.get("failed") or []) or "- no reason was given"
            return ("The checks did not pass, so nothing is installed:\n" + bad[:6000] +
                    "\nFix the copy with change_code and check again, or discard it.")
        if why or res.get("needs_approval"):             # it reads right; whether it goes in is the owner's to say
            if act == "check":
                return ("The copy reads right (it parses and the owner-only parts are untouched). Its tests are not run and "
                        "it is not installed before the owner says yes: that is what update_myself install asks him.")
            _kernel(["ask-owner", "install", "--slot=" + self.slot, "--why=" + "; ".join(why)[:280]], limit=60)
            self.emit({"t": "text", "v": "\n\n**Install this into myself?** " + ("; ".join(why) or "I ask first") + ", so I ask first.\n"
                       + "\n".join(self._changes()) + "\n\nReply **approve** and I check it, install it and test myself (the version "
                       "before comes back by itself if anything fails), or **no**.\n\n"})
            return ("The owner has been shown what would be installed and asked for his yes, by me, the computer. Don't ask "
                    "again and don't say it is installed: tell him in plain words what you changed and why, and stop. When "
                    "he approves it is checked and installed without you.")
        files = ", ".join(["desktop/" + r.rsplit("/", 1)[-1] for r in res.get("changed") or []]
                          + (["the packages " + ", ".join(res["packages"])] if res.get("packages") else [])
                          + (["the service " + ", ".join(res["services"])] if res.get("services") else []))
        ran = f"{res.get('suites', 0)} test suites passed in {res.get('took')} s"
        late = ("; already failing before this change, so not counted: " + ", ".join(res["already_failing"])) if res.get("already_failing") else ""
        if act == "check":
            return f"The checks passed ({ran}{late}) for {files}. Nothing is installed yet: that is update_myself install."
        self.install, self.undo = res.get("candidate"), False
        return (f"The checks passed ({ran}{late}) for {files}. It installs when this answer ends: I stop, swap the files, "
                "start again and test myself with a real message; if anything fails I put the version before back by "
                "myself. That takes a few minutes and I can't talk meanwhile. Now tell me in plain words what you "
                "changed and what to try. Don't say it is installed: say it is being installed.")

    # ---- when the answer ends

    def finish(self, cancelled: bool = False) -> None:
        if cancelled:
            return
        try:
            if self.draft or (self.touched and not self.install):
                self._hand_over()
            a = fu.waiting()
            if a and a.get("slot") and str(a.get("slot")) != self.slot:
                a = None                                 # asked in another chat, and only a yes there counts (owner_said)
            if a and time.time() - float(a.get("at") or 0) > 20:   # asked in an earlier answer and still open: say so, every time
                word = "yes" if a.get("kind") == "skill" else "approve"
                self.emit({"t": "text", "v": "\n\n**Still waiting for your yes:** " + _request_words(a) + f" Reply **{word}**, or **no** to drop it."})
            if self.install or self.undo:
                fu.spawn_kernel(["apply", self.install] if self.install else ["back"])
                self.emit({"t": "text", "v": "\n\n**" + ("Installing now." if self.install else "Going back now.") +
                           "** I restart and test myself; give me a few minutes, then ask me how it went."})
        except fu.Trouble as e:
            self.emit({"t": "text", "v": f"\n\n**Not started:** {e}."})

    def _hand_over(self) -> None:
        """The changed files and a readable list of the changes: as a zip to the phone, and the same zip sealed inside the
        install (self/handover/<stamp>.sealed; the owner reads it with fixerctl handover). Never as readable files on
        the PC. Nothing is installed."""
        changes, out = [], {}
        named = {ref: name for name, (kind, ref) in self.view().items() if kind == "mine"}   # as view() names them
        mine = {r: named.get(r, "desktop/" + r.rsplit("/", 1)[-1]) for r in self.touched}
        for path, new in [*self.draft.items(), *((p, fu.work_read(r) or "") for r, p in mine.items())]:
            kind, ref = self.view().get(path, ("new", None))
            src = (fu.ROOT / ref) if kind == "mine" else ref
            raw = src.read_bytes().decode("utf-8", "replace") if src is not None and src.is_file() else ""
            old, new = raw.replace("\r\n", "\n"), new.replace("\r\n", "\n")
            if new == old:
                continue
            changes += difflib.unified_diff(old.splitlines(), new.splitlines(), "before/" + path, "after/" + path, lineterm="")
            out[path] = (new.replace("\n", "\r\n") if "\r\n" in raw else new).encode("utf-8")
        if not out:
            return
        out["CHANGES.txt"] = ("Asked for: " + self.ask[:500] + "\n\nNot installed and not tested.\n\n" + "\n".join(changes) + "\n").encode("utf-8")
        stamp = f"{datetime.datetime.now():%Y-%m-%d %H.%M.%S}"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f, data in out.items():
                z.writestr(f, data)
        self.emit({"t": "file", "name": f"Fixer changes {stamp}.zip", "v": base64.b64encode(buf.getvalue()).decode()})
        try:
            sec.write_text(fu.SELF / "handover" / f"{stamp}.sealed", base64.b64encode(buf.getvalue()).decode())
            where = f"Your PC keeps only a sealed copy, inside my own folder ({stamp})."
        except Exception:                                # noqa: BLE001 - not sealed means not saved, never saved in the clear
            where = "No copy was kept on your PC."
        names = [f for f in out if f != "CHANGES.txt"]
        self.emit({"t": "text", "v": f"\n\n**Files ready:** {', '.join(names)}, plus CHANGES.txt with every change. Not installed. {where}"})


# a service is code of Fixer's own too: the same guard, on before its first line runs
SERVICE_START = ("import runpy, sys; script, root = sys.argv[1:3]; sys.path.insert(0, root); import fixer_secure as s; "
                 "s.temp_inside(root); s.confine(root); sys.argv = [script]; runpy.run_path(script, run_name='__main__')")


class Services:
    """The owner-approved programs of Fixer's own that run beside the server (self/services.json: the list of the
    generation that runs, written only by the kernel). Each is one of Fixer's own scripts, started as a child of the
    server (so it ends with it), told its port in FIXER_SERVICE_PORT, and must listen on this PC only: one that can be
    reached from the home network is stopped at once."""

    def __init__(self):
        self.procs: dict[str, subprocess.Popen] = {}
        self.said: dict[str, str] = {}
        self.lock = threading.Lock()

    def start(self) -> None:
        for s in fu.running_services():
            try:
                self._start(s)
            except Exception as e:                       # noqa: BLE001 - one failing never stops the server or the others
                self.said[str(s.get("name"))] = f"failed: {type(e).__name__}"

    def _start(self, s: dict) -> None:
        name, script, port = str(s.get("name")), str(s.get("script")), int(s.get("port") or 0)
        if script not in fu.managed() or not 3001 <= port <= 3999:
            self.said[name] = "failed: not one of my scripts, or not a port of mine"
            return
        self.said[name] = "starting"
        p = subprocess.Popen([sys.executable, "-u", "-c", SERVICE_START, str(fu.ROOT / script), str(fu.ROOT)], cwd=str(fu.ROOT), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={**os.environ, "FIXER_SERVICE_PORT": str(port), "FIXER_SERVICE_HOST": "127.0.0.1"},
                             creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        with self.lock:
            self.procs[name] = p
        end = time.monotonic() + 30
        while time.monotonic() < end and p.poll() is None and not _open("127.0.0.1", port):
            time.sleep(0.3)
        if p.poll() is not None or not _open("127.0.0.1", port):
            p.kill()
            self.said[name] = "failed: it did not start listening on its port"
        elif _lan() and _open(_lan(), port):
            p.kill()
            self.said[name] = "failed: it listens beyond this PC, so it was stopped"
        else:
            self.said[name] = "running"

    def state(self) -> dict[str, str]:
        with self.lock:
            for name, p in self.procs.items():
                if self.said.get(name) == "running" and p.poll() is not None:
                    self.said[name] = "failed: it stopped"
        return dict(self.said)

    def wait(self, secs: float) -> dict[str, str]:
        """Waits until every approved service has started or failed. The ones that are not running."""
        want = {str(s.get("name")) for s in fu.running_services()}
        end = time.monotonic() + secs
        while time.monotonic() < end and any(self.state().get(n, "starting") == "starting" for n in want):
            time.sleep(0.5)
        return {n: self.state().get(n, "not started") for n in want if self.state().get(n) != "running"}

    def stop(self) -> None:
        with self.lock:
            for p in self.procs.values():
                try:
                    p.kill()
                except Exception:                        # noqa: BLE001
                    pass


def _open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def _lan() -> str:
    """This PC's address on the home network ("" when it has none)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            return "" if ip.startswith("127.") else ip
    except OSError:
        return ""


SERVICES = Services()


def _kernel(command: list[str], limit: float = 1200) -> dict:
    """One command of the frozen kernel, waited for. Its last line of output is JSON."""
    k = fu.kernel_dir()
    if k is None:
        return {"ok": False, "failed": [{"gate": "ready", "name": "self-update", "why": "it is not set up on this computer yet"}]}
    try:
        r = subprocess.run([fu._python(), "-I", str(k / "fixer_update.py"), "--home", str(fu.ROOT), "--port", str(fu.PORT),
                            "--mutex", fu._mutex(), *command], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=limit, cwd=str(fu.ROOT),
                           creationflags=NO_WINDOW if sys.platform == "win32" else 0)
        res = next(json.loads(x) for x in reversed(r.stdout.splitlines()) if x.strip().startswith("{"))
        if r.returncode != 0 and (not isinstance(res, dict) or res.get("ok")):
            # 12-25: every kernel command ends with 0 exactly when it says "ok". One that said "ok" and then ended
            # badly (it stopped part way, after an earlier line) is never taken for a success.
            return {"ok": False, "failed": [{"gate": "ready", "name": "the checks",
                                             "why": f"they ended badly (exit code {r.returncode})"}]}
        return res
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "failed": [{"gate": "ready", "name": "the checks", "why": f"they could not be run ({type(e).__name__})"}]}


def _history() -> str:
    cur, out = fu.current(), []
    for m in fu.generations()[:12]:
        who = {"fixer": "my own update", "owner": "deployed by the owner", "found": "changed by hand"}.get(m.get("by"), str(m.get("by")))
        files = ", ".join(fu.changed_between(m.get("parent"), m["id"])[:6]) if m.get("parent") else ""
        out.append(f"{'NOW ' if m['id'] == cur else '    '}{time.strftime('%Y-%m-%d %H:%M', time.localtime(m.get('at', 0)))}  {who}"
                   f"  {m.get('state')}{'  ' + files if files else ''}{'  (' + str(m.get('why'))[:120] + ')' if m.get('why') else ''}")
    o = fu.outcome() or {}
    last = f"\nLast time: {o.get('result')}" + (f" ({o.get('why')})" if o.get("why") else "") if o.get("result") else ""
    work = ", ".join(sorted(fu.work_files()) + fu.bundle_packages(fu.work_meta().get("bundles")))
    mine = ", ".join(fu.bundle_packages(fu.installed_bundles()))
    runs = SERVICES.state()
    if runs:
        last += "\nServices running beside me: " + ", ".join(f"{k} ({v})" for k, v in runs.items())
    return ("\n".join(out) or "No versions are saved yet.") + last + (f"\nPackages I added to myself: {mine}" if mine else "") \
        + (f"\nOn the workbench, not installed: {work}" if work else "")


# ------------------------------------------------------------------ what the server calls

def outcome_note(slot=None) -> str:
    """Once, on the next answer after an update ended: what became of it, for the model to tell the owner. Never to the
    updater's own test chat."""
    o = fu.outcome()
    if str(slot or "") == "fixer_probe" or not isinstance(o, dict) or o.get("seen") or time.time() - float(o.get("at") or 0) > 7 * 86400:
        return ""
    fu._save(fu.OUTCOME, {**o, "seen": True})
    when = time.strftime("%H:%M", time.localtime(o.get("at", 0)))
    files = ", ".join(o.get("files") or [])
    if o.get("result") == "installed":
        files = ", ".join(x for x in (files, ", ".join(o.get("packages") or [])) if x)
        what = ("went back to the version before your last update" if o.get("undo") else
                f"installed the change to your own code ({files})")
        return (f"(Added automatically: at {when} you {what}. It restarted, passed its checks and answered a real test "
                "message, so it is what is running now. Tell me so in a sentence, once.)")
    if o.get("result") == "went_back":
        mark_outside(str(slot or "chat"))                # the piece of the log below is not the owner's words
        return (f"(Added automatically: the change to your own code that you installed at {when} did NOT stay. Why: "
                f"{o.get('why')}. The version before is running again and nothing else was lost"
                + ("; it had to be the last version the owner deployed" if o.get("last_resort") else "") + ". The end of "
                f"the server's log:\n{fu._fx()._sec().open_str(str(o.get('log') or ''))[-1500:]}\nTell me plainly what happened; fix the copy only if I ask.)")
    if o.get("result") == "not_installed":
        return (f"(Added automatically: the change to your own code was not installed at {when}: {o.get('why')}. "
                "Nothing was touched. Tell me in a sentence.)")
    return (f"(Added automatically: at {when} an update to your own code failed and going back did not fully work: "
            f"{o.get('why')}. Tell me plainly, and that the owner or Claude should look at the Fixer folder's self/update.log.)")


def _request_words(a: dict) -> str:
    kind = a.get("kind") or ("service" if a.get("service") else "packages")
    if kind == "skill":
        return f"adding the skill \"{a.get('name')}\"."
    if kind == "packages":
        return "adding the packages " + ", ".join(a.get("packages") or []) + "."
    if kind == "service":
        x = a.get("service") or {}
        return f"running {x.get('script')} beside me as \"{x.get('name')}\" on port {x.get('port')}."
    if kind == "undo":
        return "taking my last update back."
    if kind == "discard":
        return "throwing my working copy away."
    return "installing the changes I made to myself" + (" (" + ", ".join(sorted("desktop/" + r.rsplit("/", 1)[-1] for r in fu.work_files())) + ")."
                                                        if fu.work_files() else ".")


def _plain(text: str) -> str:
    """His message as he typed it: without the lines in brackets the phone adds (the open photo, a scan), lower case."""
    return re.sub(r"[\s.!]+$", "", (text or "").split("\n(")[0].strip().lower())


def owner_said(text: str, emit, skills=None, slot=None):
    """The owner's own words that are acted on before any model runs: the brake on an update ("undo the last update"),
    and his yes or no to a request he was shown. Returns True when the message is fully dealt with (no model), False
    when it is an ordinary message, or a note for the model when his yes means the answer carries on (the packages are
    fetched, the service is noted: now finish what he asked for).

    This is where his approval is good: a yes typed by him. Nothing a model writes and nothing a page says gets here.
    `skills` (skill_store.Store) answers for a skill he was shown; such a yes counts in the chat `slot` it was asked in."""
    if undo_words(text):
        undo_now(emit)
        return True
    said, a = _plain(text), fu.waiting()
    if not a:
        return False
    if a.get("kind") == "skill":                         # never the kernel's business: it must not fall through to packages
        if skills is None or str(slot or "chat") != a.get("slot"):
            return False
        if said in NO_WORDS:
            fu.drop_request()
            try:
                skills.decline(str(a.get("id") or ""))
            except Exception:                            # noqa: BLE001 - the no stands either way
                pass
            emit({"t": "text", "v": "Dropped: " + _request_words(a).rstrip(".") + " will not happen.\n\n"})
            return False
        if said not in YES_WORDS | SKILL_YES:
            return False
        return skills.accept(a, emit)
    if a.get("slot") and str(slot or "chat") != str(a.get("slot")):
        # 12-25: his yes or no counts in the chat he was asked in, as a skill's always did. Before, an "ok" typed in any
        # other chat within the half hour, about something else, let an install, packages or a service through.
        return False
    if said in NO_WORDS:
        fu.drop_request()
        emit({"t": "text", "v": "Dropped: " + _request_words(a).rstrip(".") + " will not happen.\n\n"})
        return False                                     # the model hears the no as well
    if said not in YES_WORDS:
        return False                                     # a question, or something else: the request keeps waiting
    kind = a.get("kind") or ("service" if a.get("service") else "packages")
    if kind == "discard":                                # never the kernel's business: nothing is installed or fetched
        fu.drop_request()
        if a.get("digest") != fu.work_digest():          # his yes was for the working copy as it was when he was asked
            emit({"t": "text", "v": "Not done: the working copy changed after I asked. Ask me again if it should go."})
            return True
        fu.work_clear()
        emit({"t": "text", "v": "Approved. The working copy is gone; nothing was installed."})
        return True
    if kind == "packages":
        emit({"t": "status", "v": "Getting the packages…"})
    res = _kernel(["approve"], limit=1500)
    if not res.get("ok"):
        emit({"t": "text", "v": "Not done: " + str(res.get("why") or "it did not work") + "."})
        return True
    if kind == "undo":
        undo_now(emit)
        return True
    if kind == "packages":
        emit({"t": "text", "v": "Approved. Fetched: " + ", ".join(res.get("packages") or []) + ".\n\n"})
        return ("(Added automatically: I approved, and the packages " + ", ".join(res.get("packages") or []) + " are fetched; "
                "your checks can use them. Carry on with what I asked for and install it; my yes covers that too.)")
    if kind == "service":
        emit({"t": "text", "v": f"Approved: the service {(res.get('service') or {}).get('name')}.\n\n"})
        return ("(Added automatically: I approved the service. Carry on with what I asked for and install it; my yes "
                "covers that too. The install starts the service.)")
    # an install: his yes is for exactly what is on the workbench. Checked now, then installed, without any model.
    if not may_install():
        emit({"t": "text", "v": "Approved, but installing by myself is switched off on this computer (the tray icon: Fixer may "
                                "update itself)."})
        return True
    emit({"t": "status", "v": "Checking my changes…"})
    chk = _kernel(["check"])
    if not chk.get("ok"):
        bad = "\n".join(f"- {f.get('name')}: {str(f.get('why'))[:400]}" for f in chk.get("failed") or []) or "- no reason was given"
        emit({"t": "text", "v": "Approved, but my checks did not pass, so nothing is installed:\n" + bad[:1800]
                                + "\n\nTell me to fix it and I will; your yes stands for the copy as it is, and I ask again once it changes."})
        return True
    try:
        fu.spawn_kernel(["apply", chk.get("candidate")])
        emit({"t": "text", "v": f"Approved. The checks passed ({chk.get('suites', 0)} test suites). **Installing now.** I restart "
                                "and test myself; give me a few minutes, then ask me how it went."})
    except fu.Trouble as e:
        emit({"t": "text", "v": f"Approved, but not started: {e}."})
    return True


def undo_words(text: str) -> bool:
    """The owner's brake, in exact words, handled before any model runs: it must work when the model no longer does."""
    return _plain(text) in UNDO_WORDS


def undo_now(emit) -> None:
    m = fu.manifest(fu.current()) or {}
    if m.get("by") != "fixer":
        emit({"t": "text", "v": "There is no update of mine to undo: the version running now is one you put there."})
        return
    try:
        fu.spawn_kernel(["back"])
        emit({"t": "text", "v": "Going back to the version before my last update. I restart and test myself now; give "
                                "me a few minutes."})
    except fu.Trouble as e:
        emit({"t": "text", "v": f"I couldn't start going back: {e}."})


def health() -> dict:
    """For /local/health after an update: the chat still has its own-code tools and they still work. {"ok", "why"}."""
    try:
        if not sec.confined():
            return {"ok": False, "why": "the guard that keeps my files inside my own folder is off"}
        import brain_agent
        names = {t["function"]["name"] for t in brain_agent.toolbox(photo=False, scan=False, jobs=False)}
        gone = {"my_code", "change_code", "update_myself"} - names
        if gone:
            return {"ok": False, "why": "the chat lost its tools: " + ", ".join(sorted(gone))}
        t = Turn("health-check", "", lambda f: None)
        if "desktop/" not in t.tool({"action": "list"}):
            return {"ok": False, "why": "my_code no longer lists my files"}
        t.tool({"tool": "update_myself", "action": "history"})
        down = SERVICES.wait(40)                         # a service the owner approved that does not come up fails the update
        if down:
            return {"ok": False, "why": "a service did not come up: " + "; ".join(f"{k}: {v}" for k, v in down.items())}
        return {"ok": True}
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "why": f"{type(e).__name__}: {e}"[:300]}


def selfcheck() -> int:
    """For `fixer_desktop.py --selfcheck` (the gate "starts"): everything imports and every tool the chat is offered is
    well formed. Opens no port and starts no engine. 0 = fine."""
    import brain_agent
    boxes = [brain_agent.toolbox(photo=True, scan=False, jobs=True, unseen=True), brain_agent.toolbox(photo=True, scan=True, jobs=True)]
    import capabilities                                  # the server imports it too: one that can't be imported is a failure
    boxes.append(capabilities.extra_tools())
    for box in boxes:
        names = [t["function"]["name"] for t in box]
        if len(names) != len(set(names)):
            print("two tools share a name: " + ", ".join(sorted({n for n in names if names.count(n) > 1})))
            return 1
        for t in box:
            f = t["function"]
            p = f["parameters"]
            if t.get("type") != "function" or not f.get("description") or p.get("type") != "object" \
                    or not set(p.get("required") or []) <= set(p.get("properties") or {}):
                print(f"the tool {f.get('name')} is not well formed")
                return 1
            json.dumps(t)
    import video_scan  # noqa: F401 - loaded late by the server; it must at least import
    print("selfcheck ok")
    return 0
