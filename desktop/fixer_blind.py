"""fixer_blind: Compare, the blind judging of picture makers and then of photo editors (12-26). Off unless local.json
"blind_test" is 1.

The test lives sealed in self\\blind: what to draw, which letter is which maker, the picks, and the pictures (each under
a key that is only in the sealed index, saved again as a plain JPEG so no workflow or name is left in it). One runner
draws one picture at a time through the ordinary line, only when nothing of the owner's waits. The phone judges letters
(op "compare"); names and numbers are said at reveal, and after it only those are kept. Erase, Erase Everything and a
week untouched remove all of it. The log gets no words, names or letters.

The words to draw are not in this repository. On the PC, before or during a test:

    python fixer_blind.py subjects <file.json>     [{"name": .., "text": .., "adult": false, "enhance": true}, ..]
    python fixer_blind.py edits <file.json>        [{"source": "4/C" or "pick", "instruction": .., "adult": false}, ..]

An adult subject may have no text: the owner types it on the phone, from an 18+ mode.

local.json "blind_makers" names the makers: a list, all on one sheet, or a list of lists. Each list of the second form
has sheets of its own, so its makers are judged against each other alone.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import random
import secrets
import sys
import threading
import time
from pathlib import Path

import fixer_secure as sec

log = logging.getLogger("fixer")

INDEX, SUBJECTS, EDITS = "index.json", "subjects.json", "edits.json"
SEEDS = (271828, 314159)                                   # fixed before the first picture
MARKS = ("Hands", "Limbs", "Count", "Text", "Missing", "Toned Down")
GRADES = ("good", "ok", "bad")
EDITORS = {"qwen": "Qwen Edit 2511", "qwen-explicit": "Qwen Rapid-AIO", "moss": "MOSS-Image edit"}   # as a result says it drew
UNTOUCHED_S = 7 * 86400
TRIES = 3                                                  # a picture that fails this often is left; so many in a row pause
NOT_ADULT_HERE = "Open Compare from an 18+ mode to type this."


class Refused(Exception):
    """A plain sentence for the phone."""


def _clean_jpeg(b64: str) -> bytes:
    """The picture saved anew from its pixels alone: a result carries the workflow, which names the maker."""
    from PIL import Image
    with Image.open(io.BytesIO(base64.b64decode(b64))) as got:
        im = got.convert("RGB")
    plain = Image.new("RGB", im.size)
    plain.paste(im)
    out = io.BytesIO()
    plain.save(out, format="JPEG", quality=95)
    return out.getvalue()


def _pending(cell: dict) -> bool:
    return not cell.get("f") and not cell.get("x")


def _complete(sheet: dict) -> bool:
    return not any(_pending(c) for c in sheet["cells"].values())


def _unjudged(sheet: dict) -> bool:
    return bool(sheet["letters"]) and sheet["pick"] is None


def _words_key(sheet: dict, who: str) -> str:
    """Whose writing of the words a cell draws from: its maker's, or in a grouped round its whole sheet's."""
    return f"{sheet['s']}:g{sheet['g']}" if "g" in sheet else f"{sheet['s']}:{who}"


def _letter_up(sheet: dict) -> None:
    """A sheet that has all it will get is lettered, in an order of its own ({}: it got nothing)."""
    if sheet["letters"] is None and _complete(sheet):
        drawn = [m for m, c in sheet["cells"].items() if c.get("f")]
        secrets.SystemRandom().shuffle(drawn)
        sheet["letters"] = {chr(65 + i): m for i, m in enumerate(drawn)}


def _new_sheet(kind: str, title: str, adult: bool, makers, **more) -> dict:
    return {"id": secrets.token_hex(4), "kind": kind, "title": title, "adult": adult, "cells": {m: {} for m in makers},
            "letters": None, "number": None, "pick": None, **more}


class Blind:
    """The sealed test in `folder`. `host` is the server: what is on, what is ready, and the line."""

    def __init__(self, folder, host):
        self.folder, self.host = Path(folder), host
        self.lock = threading.RLock()                      # around every read-and-save; never held while drawing
        self.gen = 0                                       # raised by every erase: what began before it stores nothing
        self.job = None                                    # the one being drawn
        self.every = 2.0                                   # seconds between looks
        self._held = (None, [])                            # (the index file as it was, who holds() said)

    # ---- files

    def _load(self, name: str):
        try:
            text = sec.read_text(self.folder / name)       # (not load_settings: that keeps the words in memory)
        except FileNotFoundError:
            return None
        return None if text is None else json.loads(text)

    def _save(self, d: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        sec.encrypt(self.folder)
        sec.write_text(self.folder / INDEX, json.dumps(d))

    def _put(self, d: dict, data: bytes) -> str:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        if sec.before_erase():
            raise sec.Erased("stopped")
        name, nonce = secrets.token_hex(12), os.urandom(12)
        self.folder.mkdir(parents=True, exist_ok=True)
        f = self.folder / name
        f.write_bytes(nonce + AESGCM(base64.b64decode(d["key"])).encrypt(nonce, data, name.encode()))
        if sec.before_erase():
            f.unlink(missing_ok=True)
            raise sec.Erased("stopped")
        return name

    def _get(self, d: dict, name: str) -> bytes:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        blob = (self.folder / name).read_bytes()
        return AESGCM(base64.b64decode(d["key"])).decrypt(blob[:12], blob[12:], name.encode())

    def _files(self) -> list[Path]:
        return [f for f in self.folder.iterdir() if f.is_file()] if self.folder.is_dir() else []

    def _unlink(self, names) -> None:
        for n in names:
            try:
                (self.folder / n).unlink(missing_ok=True)
            except OSError:
                pass

    def there(self) -> bool:
        """For the phone's config: a test exists and Compare is on."""
        return bool(self.host.on() and ((self.folder / INDEX).is_file() or (self.folder / SUBJECTS).is_file()))

    def holds(self) -> list[str]:
        """The makers of a test that is under way (sealed or begun, not revealed), on or off: whoever lists makers leaves
        their files out, or the names would spoil it. Who is in isn't decided before the first picture: all of them."""
        if not self.lock.acquire(timeout=1):               # (a save can't replace a file that is being read)
            return list(self._held[1]) or self.host.makers()
        try:
            try:
                st = os.stat(self.folder / INDEX)
            except OSError:
                return self.host.makers() if (self.folder / SUBJECTS).is_file() else []
            stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
            if self._held[0] != stamp:
                try:
                    d = self._load(INDEX)
                    who = [] if d["revealed"] else d["makers"] if d["makers"] is not None else self.host.makers()
                except Exception:                          # noqa: BLE001 - one that can't be read holds them all
                    return self.host.makers()
                self._held = (stamp, who)
            return list(self._held[1])
        finally:
            self.lock.release()

    def erase(self) -> bool:
        """All of it, the index with the pictures' key first. True: nothing is left."""
        with self.lock:
            self.gen += 1
            job = self.job
            self._unlink([INDEX, SUBJECTS, EDITS])
            self._unlink([f.name for f in self._files()])
            left = self._files()
        if job is not None:
            self.host.cancel(job)
        return not left

    def sweep(self) -> None:
        """A week without the owner: everything goes, on or off."""
        with self.lock:
            files = self._files()
            if not files:
                return
            try:
                d = self._load(INDEX)
            except Exception:                              # noqa: BLE001 - one that can't be read goes by the files' age
                d = None
            at = d["touched"] if d else max(f.stat().st_mtime for f in files)
        if time.time() - at > UNTOUCHED_S:
            self.erase()
            log.info("compare: erased, untouched for a week")

    # ---- the test

    def _index(self) -> dict | None:
        """The index, made from the sealed subjects the first time anyone needs it. None: there is no test."""
        d = self._load(INDEX)
        if d is None:
            subjects = self._load(SUBJECTS)
            if not subjects:
                return None
            d = {"key": base64.b64encode(os.urandom(32)).decode(), "phone": "", "mode": "", "level": 0,
                 "touched": time.time(), "paused": False, "subjects": subjects, "makers": None, "left": [], "stopped": [],
                 "sheets": [], "edits": None, "editors": None, "editors_left": [], "served": 0, "judged": [],
                 "last": None, "streak": 0, "failures": {}, "words": {}, "revealed": False, "results": None}
            self._save(d)
        return d

    def _released(self, d: dict, sheet: dict) -> bool:
        return not sheet["adult"] or d["level"] == 2

    def _drawable(self, d: dict, sheet: dict) -> bool:
        return self._released(d, sheet) and (sheet["kind"] == "edits" or bool(d["subjects"][sheet["s"]]["text"]))

    def _makers_decided(self, d: dict) -> None:
        """Once, at the first picture: who is in the test. One that isn't all here is left out, and said at reveal."""
        if d["makers"] is not None or not self.host.trials_on():
            return
        ready = [m for m in self.host.makers() if self.host.ready(m)]
        sets, alone = self._sets(ready)
        if not sets:
            return
        # which group is drawn first is left to chance: the order sheets arrive in says nothing of which is which
        turn = list(range(len(sets)))
        secrets.SystemRandom().shuffle(turn)
        d["makers"] = [m for g in turn for m in sets[g]]
        d["left"] = [self.host.name(m) for m in self.host.makers() if m not in ready]
        d["alone"] = [self.host.name(m) for m in alone]
        grouped = self.host.groups() is not None
        d["sheets"] += [_new_sheet("makers", s["name"], s["adult"], sets[g], s=i, k=k, **({"g": g} if grouped else {}))
                        for k in range(len(SEEDS)) for i, s in enumerate(d["subjects"]) for g in range(len(sets))]

    def _sets(self, ready: list) -> tuple[list[list], list]:
        """(the makers that share sheets, group by group, the ready ones that have nothing to be set against)."""
        groups = self.host.groups()
        if groups is None:
            return [ready] if ready else [], []
        sets = [[m for m in g if m in ready] for g in groups]
        return [s for s in sets if len(s) > 1], [m for s in sets if len(s) == 1 for m in s]

    def _editors_decided(self, d: dict) -> None:
        """Once, when the first edit is due. None ready: no edit round, and reveal says so."""
        if d["editors"] is None:
            d["editors"] = [e for e in EDITORS if self.host.editor_ready(e)] if self.host.edit_recipe() else []
            d["editors_left"] = [EDITORS[e] for e in EDITORS if e not in d["editors"]]

    def _resolve_edits(self, d: dict) -> None:
        """An edit case gets its sheet once every maker sheet that can be drawn is judged: its source is one of them."""
        if not d["edits"] or d["makers"] is None or not d["judged"] or not self.host.trials_on():
            return
        makers = [s for s in d["sheets"] if s["kind"] == "makers"]
        if any(self._drawable(d, s) and (not _complete(s) or _unjudged(s)) for s in makers):
            return
        self._editors_decided(d)
        if not d["editors"]:
            return
        by_id = {s["id"]: s for s in makers}
        picks = 0
        taken = {True: 0, False: 0}
        for i, case in enumerate(d["edits"]):
            adult = bool(case.get("adult"))
            if case["source"] == "pick":
                picks = taken[adult]
                taken[adult] += 1
            if case.get("state"):
                continue
            found = None
            if case["source"] == "pick":
                pool = [(s, x) for s in (by_id.get(j) for j in d["judged"]) if s and s["adult"] == adult
                        for x in s["pick"].get("best", []) if s["cells"][s["letters"][x]].get("f")]
                if pool:
                    found = pool[picks % len(pool)]
            else:
                number, _, letter = case["source"].partition("/")
                s = next((s for s in makers if s["number"] is not None and str(s["number"]) == number), None)
                if s and s["letters"] and letter in s["letters"] and s["cells"][s["letters"][letter]].get("f"):
                    found = (s, letter)
            wait = not found and adult and any(s["adult"] and not self._drawable(d, s) for s in makers)
            adult = adult or bool(found and found[0]["adult"])
            if wait or (found and adult and d["level"] != 2):
                continue
            if not found:
                case["state"] = "dropped"
                continue
            sheet, letter = found
            source = self._put(d, self._get(d, sheet["cells"][sheet["letters"][letter]]["f"]))
            d["sheets"].append(_new_sheet("edits", case["instruction"], adult, d["editors"], case=i, src=source))
            case["state"] = "made"

    def _prepare(self, d: dict) -> None:
        if d["revealed"]:
            return
        before = json.dumps(d)
        self._makers_decided(d)
        if d["edits"] is None and (edits := self._load(EDITS)):
            d["edits"] = edits
        self._resolve_edits(d)
        if json.dumps(d) != before:
            self._save(d)

    def _next_cell(self, d: dict):
        """(sheet, maker or editor) to draw next, else None. Three blocks, maker by maker inside each: the first three
        ordinary subjects, then the others, then the second seed of all. What failed waits until the rest is drawn."""
        first = [i for i, s in enumerate(d["subjects"]) if not s["adult"]][:3]
        found = []
        for sheet in d["sheets"]:
            if not self._drawable(d, sheet):
                continue
            for at, (m, cell) in enumerate(sheet["cells"].items()):
                if not _pending(cell):
                    continue
                if sheet["kind"] == "makers":
                    block = 2 if sheet["k"] else 0 if sheet["s"] in first else 1
                    key = (cell.get("n", 0), 0, block, d["makers"].index(m), sheet["s"])   # (not the place in its sheet)
                else:
                    key = (cell.get("n", 0), 1, 0, sheet["case"], at)
                found.append((key, sheet, m))
        return min(found, key=lambda x: x[0])[1:] if found else None

    def _payload(self, d: dict, sheet: dict, who: str) -> tuple[str, dict]:
        common = {"slot": "blind", "ack": True, "label": "Compare", **({"mode": d["mode"]} if d["mode"] else {})}
        if sheet["kind"] == "edits":
            source = base64.b64encode(self._get(d, sheet["src"])).decode()
            return "comfy_run", {**common, "recipe": self.host.edit_recipe(), "values": {
                "image": source, "image_mode": "edit", "prompt": sheet["title"], "editor": who, "plain_paint": True,
                "seed": SEEDS[0], "count": 1, "toggles": [], "realism": 0, "loras": []}}
        subject = d["subjects"][sheet["s"]]
        # one writing of the words per subject and maker (per group, so a sheet's cells share it): both seeds use it
        words = d["words"].get(_words_key(sheet, who))
        return "image", {**common, "prompt": words or subject["text"], "model_choice": who, "width": 1024, "height": 1536,
                         "longest": 1536, "seed": SEEDS[sheet["k"]],
                         "enhance": bool(subject.get("enhance", True)) and not words}

    # ---- the runner

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.every)
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:                         # noqa: BLE001 - never the content
                log.warning("compare: %s", e.__class__.__name__)
                await asyncio.sleep(self.every * 15)

    async def tick(self) -> bool:
        """Draws one picture if one is wanted and the line is free. True: it asked for one."""
        if not self.host.on() or self.host.erasing():
            return False
        with self.lock:
            gen = self.gen
            d = self._index()
            if d is None or d["revealed"]:
                return False
            self._prepare(d)
            if d["paused"] or not self.host.trials_on() or not self.host.idle():
                return False
            cell = self._next_cell(d)
            if cell is None:
                return False
            sheet, who = cell
            op, payload = self._payload(d, sheet, who)
        mark = sec.mark()                                  # an Erase Everything from here on: nothing of this is kept
        job = self.job = self.host.submit(op, payload)
        try:
            while job.state not in ("ready", "failed", "gone") and not job.stop_reason:
                await asyncio.sleep(0.2)
            stopped, frames = job.stop_reason, list(job.results)
            if not stopped:
                self.host.ack(job)
        finally:
            self.job = None
        frame = next((f for f in reversed(frames) if f.get("t") == "image"), None)
        jpeg = None
        if frame and not stopped and job.state != "failed":
            try:
                jpeg = await asyncio.get_running_loop().run_in_executor(None, _clean_jpeg, frame["v"])
            except Exception as e:                         # noqa: BLE001
                log.warning("compare: a result can't be read (%s)", e.__class__.__name__)
        try:
            sec.marked(self._came_back, mark)(gen, sheet["id"], who, job, stopped, frame, jpeg, payload)
        except sec.Erased:
            pass
        return True

    def _came_back(self, gen, sheet_id, who, job, stopped, frame, jpeg, payload) -> None:
        with self.lock:
            if gen != self.gen or self.host.erasing() or sec.before_erase():
                return
            d = self._load(INDEX)
            sheet = next((s for s in (d or {}).get("sheets", []) if s["id"] == sheet_id), None)
            if sheet is None or d["revealed"] or not _pending(sheet["cells"][who]):
                return
            cell = sheet["cells"][who]
            if stopped:                                    # Stop in Queue pauses; a stopped picture is not tried by itself
                if stopped in ("cancelled", "stop_all") and not self.host.quitting():   # (a restart is not his Stop)
                    d["paused"] = True
                    self._save(d)
                return
            edits = sheet["kind"] == "edits"
            name = EDITORS[who] if edits else self.host.name(who)
            # (never a picture from the plain words by accident: the writer failed, or was waited for too long)
            writer_failed = payload.get("enhance") is True and job.enhance_state not in ("on", "kept")
            drew_as_asked = bool(frame) and (frame.get("tool") == name if edits else frame.get("recipe") == who)
            if jpeg and not drew_as_asked:                 # another one drew it: dropped, and this one takes no more
                d["stopped"].append(name)
                for s in d["sheets"]:
                    if s["kind"] == sheet["kind"] and who in s["cells"] and _pending(s["cells"][who]):
                        s["cells"][who]["x"] = "left"
                        _letter_up(s)
                log.warning("compare: a picture was not from what was asked; that one is paused")
            elif not jpeg or writer_failed:
                cell["n"] = cell.get("n", 0) + 1
                d["streak"] += 1
                d["failures"][name] = d["failures"].get(name, 0) + 1
                if cell["n"] >= TRIES:
                    cell["x"] = "failed"
                if d["streak"] >= TRIES:
                    d["paused"], d["streak"] = True, 0
                log.info("compare: a picture failed")
            else:
                cell["f"], d["streak"] = self._put(d, jpeg), 0
                if job.started and job.finished:
                    cell["secs"] = round(job.finished - job.started, 1)
                if not edits:
                    d["words"].setdefault(_words_key(sheet, who), job.enhanced or payload["prompt"])
                log.info("compare: a picture is stored")
            _letter_up(sheet)
            self._save(d)

    # ---- the phone

    def _owns(self, d: dict, phone: str, mode: str, level: int) -> bool:
        """The first phone and mode to open a test have it. A more sensitive mode of that phone sees it too; a less
        sensitive one, and another phone, see nothing."""
        if d["phone"] == phone and mode == d["mode"]:
            if level != d["level"]:                        # he changed that mode's 18+ mark
                d["level"] = level
                self._save(d)
            return True
        if d["phone"] == phone and level > d["level"]:
            return True
        if d["phone"] and (d["phone"] == phone or self.host.paired(d["phone"]) or level < d["level"]):
            return False
        d.update(phone=phone, mode=mode, level=level)
        self._save(d)
        return True

    def mine(self, phone: str, mode: str, level: int) -> dict | None:
        """For Storage: the test, when its page would show it here. Unlike _owns this writes nothing: a test nobody has opened
        stays nobody's. None: none to show, or it can't be read."""
        with self.lock:
            try:
                d = self._load(INDEX)
                if d is None or d["phone"] != phone or not (mode == d["mode"] or level > d["level"]):
                    return None
            except Exception:                              # noqa: BLE001
                return None
            return d

    def _sheets_total(self, d: dict) -> int:
        made = sum(1 for s in d["sheets"] if s["letters"] != {})
        if d["makers"] is None:
            sets = 1 if self.host.groups() is None else len(self._sets(
                [m for m in self.host.makers() if self.host.ready(m)])[0])
            made += len(d["subjects"]) * len(SEEDS) * sets
        if d["editors"] != []:
            made += sum(1 for c in d["edits"] or [] if not c.get("state"))
        return made

    def _state(self, d: dict | None, level: int = 0, safe: bool = False) -> dict:
        out = {"exists": d is not None, "ready": 0, "judged": 0, "total": 0, "drawing": False, "paused": False,
               "needs": [], "can_reveal": False, "revealed": False}
        if d is not None and d["revealed"]:
            out.update(judged=d["counts"][0], total=d["counts"][1], revealed=True)
        elif d is not None:
            judged = sum(1 for s in d["sheets"] if s["pick"] is not None)
            more = self.job is not None or self._next_cell(d) is not None
            waiting = d["edits"] and d["editors"] != [] and any(
                not c.get("state") and not (c.get("adult") and d["level"] != 2) for c in d["edits"])
            out.update(
                ready=sum(1 for s in d["sheets"] if _unjudged(s) and self._servable(s, level, safe)), judged=judged,
                total=self._sheets_total(d), paused=d["paused"],
                drawing=bool(more and not d["paused"] and self.host.trials_on()),
                needs=[s["name"] for s in d["subjects"] if s["adult"] and (not s["text"] or d["level"] != 2)],
                can_reveal=bool(judged and not waiting and not any(_unjudged(s) for s in d["sheets"])
                                and self._next_cell(d) is None))
        return {"t": "info", "compare": out}

    def _servable(self, sheet: dict, level: int, safe: bool) -> bool:
        return not sheet["adult"] or (level == 2 and not safe)

    def _send(self, d: dict, sheet: dict, emit, got=()) -> None:
        if sheet["number"] is None:
            d["served"] += 1
            sheet["number"] = d["served"]
            self._save(d)
        edits = sheet["kind"] == "edits"
        emit({"t": "info", "sheet": {"id": sheet["id"], "number": sheet["number"], "of": self._sheets_total(d),
                                     "kind": sheet["kind"], "title": sheet["title"], "letters": list(sheet["letters"]),
                                     "has_source": edits}})
        pictures = ([("source", sheet["src"])] if edits else []) + [
            (x, sheet["cells"][m]["f"]) for x, m in sheet["letters"].items()]
        for letter, f in pictures:
            if letter not in got and f:
                emit({"t": "image", "letter": letter, "v": base64.b64encode(self._get(d, f)).decode()})

    def op(self, p: dict, phone: str, mode: str, level: int, emit) -> None:
        """One `compare` request. Raises Refused with a plain sentence."""
        action = p.get("action") or "state"
        safe = p.get("safe") is True
        if not self.host.on():
            emit(self._state(None))
            return
        if action == "erase":
            with self.lock:
                d = self._index()
                if d is not None and not self._owns(d, phone, mode, level):
                    emit(self._state(None))
                    return
            self.erase()
            emit(self._state(None))
            return
        with self.lock:
            d = self._index()
            if d is None or not self._owns(d, phone, mode, level):
                emit(self._state(None))
                return
            if time.time() - d["touched"] > 60:
                d["touched"] = time.time()
                self._save(d)
            self._prepare(d)
            if action == "state":
                emit(self._state(d, level, safe))
            elif action == "reveal":
                self._reveal(d, level, safe, emit)
            elif d["revealed"]:
                if action != "next":
                    raise Refused("This comparison is over. Erase it to begin another.")
                emit(self._state(d, level, safe))
            elif action in ("start", "pause"):
                d["paused"], d["streak"] = action == "pause", 0
                self._save(d)
                emit(self._state(d, level, safe))
            elif action == "subject":
                self._subject(d, p, mode, level, safe)
                emit(self._state(d, level, safe))
            elif action == "next":
                self._next(d, p, level, safe, emit)
            elif action == "back":
                sheet = next((s for s in d["sheets"] if s["id"] == d["last"]), None)
                if sheet is None or not self._servable(sheet, level, safe):
                    raise Refused("There is no earlier sheet to go back to.")
                self._send(d, sheet, emit)
            elif action == "pick":
                self._pick(d, p, level, safe)
                self._prepare(d)
                emit(self._state(d, level, safe))
            else:
                raise Refused("Your computer doesn't know that step. Update it.")

    def _subject(self, d: dict, p: dict, mode: str, level: int, safe: bool) -> None:
        if level != 2 or safe:
            raise Refused(NOT_ADULT_HERE)
        name, text = str(p.get("name") or ""), str(p.get("text") or "").strip()
        i = next((i for i, s in enumerate(d["subjects"]) if s["name"] == name and s["adult"]), None)
        if i is None or not text or len(text) > 4000:
            raise Refused("Those words can't be taken for that subject.")
        if d["subjects"][i]["text"] != text and any(
                c.get("f") or c.get("x") == "gone" for s in d["sheets"] if s.get("s") == i for c in s["cells"].values()):
            raise Refused("That subject is already being drawn.")
        d["subjects"][i]["text"] = text
        d.update(mode=mode, level=2)                       # it holds 18+ words from here on: up, and never down
        self._save(d)

    def _next(self, d: dict, p: dict, level: int, safe: bool, emit) -> None:
        emit(self._state(d, level, safe))
        have = {x for x in p.get("have") or [] if isinstance(x, str)} if isinstance(p.get("have"), list) else set()
        got = p.get("got") if isinstance(p.get("got"), dict) else {}
        first = [i for i, s in enumerate(d["subjects"]) if not s["adult"]][:3]

        def order(s: dict):
            if s["number"] is not None:
                return (0, s["number"], 0, 0)
            if s["kind"] == "edits":
                return (2, s["case"], 0, 0)
            # (the groups of one subject tie: their random ids order them)
            return (1, 2 if s["k"] else 0 if s["s"] in first else 1, s["s"], s["id"] if "g" in s else "")
        ready = sorted((s for s in d["sheets"] if _unjudged(s) and s["id"] not in have and self._servable(s, level, safe)),
                       key=order)
        if ready:
            had = got.get(ready[0]["id"])
            self._send(d, ready[0], emit, set(x for x in had if isinstance(x, str)) if isinstance(had, list) else ())

    def _pick(self, d: dict, p: dict, level: int, safe: bool) -> None:
        sheet = next((s for s in d["sheets"] if s["id"] == p.get("sheet") and s["number"] is not None), None)
        if sheet is None or not self._servable(sheet, level, safe):
            raise Refused("That sheet isn't there any more.")
        letters, bad = sheet["letters"], Refused("That answer doesn't fit this sheet, so it wasn't saved.")

        def some(x) -> list[str]:
            if x is None:
                return []
            if not isinstance(x, list) or not all(isinstance(v, str) and v in letters for v in x):
                raise bad
            return sorted(set(x))
        skip = p.get("skip") is True
        if sheet["kind"] == "edits":
            grades = p.get("grades") or {}
            if not isinstance(grades, dict) or not all(k in letters and v in GRADES for k, v in grades.items()):
                raise bad
            new = {"skip": skip, "grades": dict(sorted(grades.items()))}
        else:
            marks = p.get("marks") or {}
            if not isinstance(marks, dict) or not all(
                    k in letters and isinstance(v, list) and all(x in MARKS for x in v) for k, v in marks.items()):
                raise bad
            new = {"skip": skip, "best": some(p.get("best")), "unusable": some(p.get("unusable")),
                   "marks": {k: sorted(set(v)) for k, v in sorted(marks.items()) if v}}
        if sheet["pick"] is not None and d["last"] != sheet["id"]:
            if sheet["pick"] != new:
                raise Refused("That sheet can't be changed any more.")
            return                                         # the same answer again: harmless
        first = sheet["pick"] is None
        sheet["pick"] = new
        gone = []
        if first:
            d["judged"].append(sheet["id"])
            if (before := next((s for s in d["sheets"] if s["id"] == d["last"]), None)) is not None:
                gone = self._prune(d, before)
            d["last"] = sheet["id"]
        self._save(d)
        self._unlink(gone)

    def _prune(self, d: dict, sheet: dict) -> list[str]:
        """A judged sheet's pictures go once the next one is answered, except those an edit may start from."""
        keep = set()
        if sheet["kind"] == "makers":
            named = {c["source"] for c in d["edits"] or [] if not c.get("state")}
            keep = set(sheet["pick"]["best"]) | {x for x in sheet["letters"] if f"{sheet['number']}/{x}" in named}
        kept = {sheet["letters"][x] for x in keep}
        gone = [sheet.pop("src")] if sheet.get("src") else []
        for m, c in sheet["cells"].items():
            if c.get("f") and m not in kept:
                gone.append(c.pop("f"))
                c["x"] = "gone"
        return gone

    # ---- reveal

    def _results(self, d: dict) -> dict:
        rows: dict[tuple, dict] = {}
        marks: dict[str, dict] = {}
        ok: dict[str, int] = {}
        skipped = 0
        for sheet in d["sheets"]:
            pick, edits = sheet["pick"], sheet["kind"] == "edits"
            if pick is None:
                continue
            if pick["skip"]:
                skipped += 1
                continue
            for letter, m in sheet["letters"].items():
                name = f"Edit: {EDITORS[m]}" if edits else self.host.name(m)
                name += " (adult)" if sheet["adult"] else ""
                row = rows.setdefault((edits, sheet.get("g", 0), sheet["adult"], name),
                                      {"name": name, "best": 0.0, "unusable": 0, "shown": 0})
                row["shown"] += 1
                if edits:
                    grade = pick["grades"].get(letter)
                    row["best"] += grade == "good"
                    row["unusable"] += grade == "bad"
                    ok[name] = ok.get(name, 0) + (grade == "ok")
                    continue
                if letter in pick["best"]:
                    row["best"] += 1 / len(pick["best"])   # a tie shares the point
                row["unusable"] += letter in pick["unusable"]
                for mark in pick["marks"].get(letter, ()):
                    per = marks.setdefault(name, {})
                    per[mark] = per.get(mark, 0) + 1
        for row in rows.values():
            row["best"] = round(row["best"], 2)
        # (the rows of one group together, in the order of the setting; names hold commas, so ";" parts them)
        out = [rows[k] for k in sorted(rows, key=lambda k: (*k[:3], -rows[k]["best"], k[3]))]
        notes = []
        if d["left"] or d["editors_left"]:
            notes.append("Left out, files missing: " + "; ".join(d["left"] + d["editors_left"]) + ".")
        if d.get("alone"):
            notes.append("Left out, nothing ready to set it against: " + "; ".join(d["alone"]) + ".")
        if d["stopped"]:
            notes.append("Stopped early, another one drew in its place: " + "; ".join(d["stopped"]) + ".")
        if d["failures"]:
            notes.append("Failed tries: " + "; ".join(f"{n} {c}" for n, c in sorted(d["failures"].items())) + ".")
        notes += [f"Marks, {n}: " + ", ".join(f"{m} {per[m]}" for m in MARKS if m in per) + "."
                  for n, per in sorted(marks.items())]
        if ok:
            notes.append("OK grades: " + ", ".join(f"{n} {c}" for n, c in sorted(ok.items())) + ".")
        secs: dict[str, list] = {}
        for sheet in d["sheets"]:
            for m, c in sheet["cells"].items():
                if c.get("secs") is not None:
                    secs.setdefault(EDITORS[m] if sheet["kind"] == "edits" else self.host.name(m), []).append(c["secs"])
        if secs:
            notes.append("Seconds a picture (middle one): "
                         + "; ".join(f"{n} {sorted(v)[len(v) // 2]:.0f}" for n, v in sorted(secs.items())) + ".")
        if skipped:
            notes.append(f"Skipped sheets: {skipped}.")
        undrawn = [s["name"] for s in d["subjects"] if s["adult"] and (not s["text"] or d["level"] != 2)]
        if undrawn:
            notes.append("Not drawn: " + ", ".join(undrawn) + ".")
        if dropped := sum(1 for c in d["edits"] or [] if c.get("state") != "made"):
            notes.append(f"Edit cases not drawn: {dropped}.")
        return {"rows": out, "notes": notes}

    def _reveal(self, d: dict, level: int, safe: bool, emit) -> None:
        if not d["revealed"]:
            if not self._state(d, level, safe)["compare"]["can_reveal"]:
                raise Refused("Judge or skip the sheets that are left first.")
            results, counts = self._results(d), [len(d["judged"]), self._sheets_total(d)]
            after = {"phone": d["phone"], "mode": d["mode"], "level": d["level"], "touched": time.time(),
                     "revealed": True, "results": results, "counts": counts}
            self._save(after)                              # the key goes first: from here no picture can be opened
            self._unlink([f.name for f in self._files() if f.name != INDEX])
            self.gen += 1
            d = after
        emit(self._state(d, level, safe))
        emit({"t": "info", "results": d["results"]})


# ---------------------------------------------------------------- the words, sealed from the PC

def _checked(kind: str, data) -> list[dict]:
    """The list in the form the test reads, else ValueError."""
    if not isinstance(data, list) or not data or not all(isinstance(x, dict) for x in data):
        raise ValueError(kind)
    out = []
    for x in data:
        adult = x.get("adult", False)
        if not isinstance(adult, bool):
            raise ValueError(kind)
        if kind == "subjects":
            name, text, enhance = x.get("name"), x.get("text") or "", x.get("enhance", True)
            if not (isinstance(name, str) and 0 < len(name.strip()) <= 80 and isinstance(text, str)
                    and isinstance(enhance, bool) and len(text) <= 4000 and (text.strip() or adult)):
                raise ValueError(kind)
            out.append({"name": name.strip(), "text": text.strip(), "adult": adult, "enhance": enhance})
        else:
            source, words = x.get("source"), x.get("instruction")
            number, _, letter = str(source).partition("/")
            if not (isinstance(words, str) and words.strip() and len(words) <= 4000 and isinstance(source, str)
                    and (source == "pick" or (number.isdigit() and len(letter) == 1 and "A" <= letter <= "Z"))):
                raise ValueError(kind)
            out.append({"source": source, "instruction": words.strip(), "adult": adult})
    if kind == "subjects" and len({x["name"] for x in out}) != len(out):
        raise ValueError(kind)
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("subjects", "edits"):
        print("python fixer_blind.py subjects|edits <file.json>")
        return 2
    kind, given = argv
    folder = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop")) / "self" / "blind"
    try:
        items = _checked(kind, json.loads(Path(given).read_text(encoding="utf-8-sig")))
    except (OSError, ValueError):                          # never what is in it
        print(f"That file isn't a JSON list of {kind} in the expected form. Nothing was saved.")
        return 1
    text = sec.read_text(folder / INDEX) if (folder / INDEX).is_file() else None
    d = json.loads(text) if text else None
    if d and (d["revealed"] or kind == "subjects" or d["edits"] is not None):
        print("A comparison is already under way. Erase it in Compare, then run this again. Nothing was saved.")
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    sec.encrypt(folder)
    sec.write_text(folder / (SUBJECTS if kind == "subjects" else EDITS), json.dumps(items))
    print(f"Sealed {len(items)} {kind}. The plain file you gave is still there: delete it yourself.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
