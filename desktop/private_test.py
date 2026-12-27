"""Nothing of Fixer's is readable by an ordinary command (12-24): the hidden folders, the sealed settings and log, the way back
for versions that know neither, and the browser service's key. Plain script, exit 0 = passed; Windows only, throwaway folders."""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

import fixer_secure as sec

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="fxprivate-"))
checks = fails = 0
WORD = "marmalade-needle"


def check(ok, what):
    global checks, fails
    checks += 1
    if not ok:
        fails += 1
        print("FAIL", what)


def home(name: str) -> Path:
    h = TMP / name
    (h / "models" / "hub" / "models--a--b" / "blobs").mkdir(parents=True)
    (h / "models" / "hub" / "models--a--b" / "blobs" / "x").write_text(WORD, encoding="utf-8")
    (h / ".fixer-private").mkdir()
    (h / ".fixer-private" / "one.safetensors").write_text(WORD + "1", encoding="utf-8")
    return h


def seen(folder: Path) -> str:
    """Everything three ordinary ways of looking show."""
    out = subprocess.run(["cmd", "/d", "/c", "dir", "/s", "/b", "/a", str(folder)], capture_output=True, text=True).stdout
    out += subprocess.run(["findstr", "/s", "/m", WORD, str(folder) + r"\*"], capture_output=True, text=True).stdout
    return out + subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                 f"Get-ChildItem -Recurse -Force -LiteralPath '{folder}' -ErrorAction SilentlyContinue | % FullName"],
                                capture_output=True, text=True).stdout


def tree(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


# ---- folders that last
h = home("a")
before = {n: tree(h / n) for n in ("models", ".fixer-private")}
check(sec.tuck(h) == [], "both folders are hidden")
check(not seen(h / "models").strip() and not seen(h / ".fixer-private").strip(), "no name and no content shows in either")
check(sec.is_sealed(h / "hidden.json") and all(v not in (h / "hidden.json").read_bytes().decode("latin-1") for v in sec._index(h).values()),
      "the inner names are sealed")
m, p = sec.at(h, "models"), sec.at(h, ".fixer-private")
check(tree(m) == before["models"] and tree(p) == before[".fixer-private"], "Fixer finds every file as it was")
check(sec.at(h, ".fixer-private/library.json") == p / "library.json" and sec.at(h, "keys.json") == h / "keys.json"
      and sec.at(h, "models-extra/x") == h / "models-extra" / "x", "at(): the file in a hidden folder; other paths as they are")
(m / "new").mkdir()
(m / "new" / "n.bin").write_bytes(b"n")
check(sec.tuck(h) == [] and sec.at(h, "models") == m and (m / "new" / "n.bin").is_file(), "the next start finds it in place")
(h / "models" / "hub").mkdir()                                  # an older program wrote to the old place
(h / "models" / "hub" / "late").write_text("late", encoding="utf-8")
(h / ".fixer-private" / "one.safetensors").write_text("other", encoding="utf-8")
check(sec.tuck(h) == [], "what arrived in the old place is taken in")
check((m / "hub" / "late").read_text() == "late" and (m / "hub" / "models--a--b" / "blobs" / "x").read_text() == WORD, "folders are merged")
check((p / "one.safetensors").read_text() == WORD + "1" and [x.read_text() for x in p.glob("one.safetensors.outside-*")] == ["other"],
      "a file is never written over")
for what, spoil in (("lost", lambda f: f.unlink()), ("unreadable", lambda f: f.write_bytes(sec.MAGIC + b"junk"))):
    spoil(h / "hidden.json")
    check(sec.tuck(h) == [] and sec.at(h, "models") == m and sec.at(h, ".fixer-private") == p, f"the index is {what}: found again from the disk")
sec.open_up(h)
check(not (h / "hidden.json").exists() and (h / "models" / "hub" / "late").is_file() and not list((h / "models").glob("fx-*"))
      and (h / ".fixer-private" / "one.safetensors").read_text() == WORD + "1", "open_up: everything back in its old place")
sec.open_up(h)
check(sec.at(h, "models") == h / "models", "twice does no harm")

h = home("b")                                                    # something in the folder is in use
before = tree(h / "models")
with open(h / "models" / "hub" / "models--a--b" / "blobs" / "x", "rb"):
    left = sec.tuck(h)
    check("models" in left and ".fixer-private" not in left, f"a folder in use is not hidden, the other is {left}")
    check(tree(h / "models") == before and sec.at(h, "models") == h / "models", "and is exactly as it was")
check(sec.tuck(h) == [] and tree(sec.at(h, "models")) == before, "the next start hides it")
sec.open_up(h)

h = home("c")                                                    # cut off (power, kill) after the index, half the files moved
(h / "models" / "second").mkdir()
name = "fx-" + "0" * 16
(h / "models" / name).mkdir()
sec.write_text(h / "hidden.json", json.dumps({"models": name}))
os.rename(h / "models" / "hub", h / "models" / name / "hub")
check(sec.tuck(h) == [] and sorted(os.listdir(sec.at(h, "models"))) == ["hub", "second"], "a move cut off half way is finished")
check(sec.at(h, "models").name == name, "in the same inner folder")
sec.open_up(h)
(h / "models" / name).mkdir()                                    # two inner folders
(h / "models" / "fx-1111111111111111" / "hub").mkdir(parents=True)
(h / "models" / "fx-1111111111111111" / "hub" / "w").write_text("w")
check(sec.tuck(h) == [] and (sec.at(h, "models") / "hub" / "w").is_file()
      and (sec.at(h, "models") / "hub" / "models--a--b" / "blobs" / "x").is_file(), "two inner folders are brought together")
sec.open_up(h)

h = home("damaged")                                              # one damaged settings file, one folder in use: each on its own
for n in ("local.json", "recipes.json"):
    (h / n).write_text('{"a": 1}', encoding="utf-8")
sec.tuck(h)
sec.seal_settings(h)
(h / "local.json").write_bytes(sec.MAGIC + b"damaged")
try:
    sec.open_up(h)
    check(False, "a damaged settings file is reported")
except RuntimeError as e:
    check("local.json" in str(e) and "recipes" not in str(e), "a damaged settings file is reported")
check((h / "models" / "hub" / "models--a--b" / "blobs" / "x").is_file() and (h / ".fixer-private" / "one.safetensors").is_file(),
      "and keeps neither the models nor the add-ons away")
check((h / "recipes.json").read_text() == '{"a": 1}' and (h / "local.json").read_bytes() == sec.MAGIC + b"damaged", "nor the other settings; it is left as it is")
(h / "local.json").unlink()
sec.tuck(h)
with open(sec.at(h, "models") / "hub" / "models--a--b" / "blobs" / "x", "rb"):
    try:
        sec.open_up(h)
        check(False, "a folder in use is reported")
    except RuntimeError as e:
        check("models" in str(e) and (h / ".fixer-private" / "one.safetensors").is_file(), "a folder in use does not keep the other one hidden")
    check((sec.at(h, "models") / "hub" / "models--a--b" / "blobs" / "x").is_file(), "and is still found where it is")
sec.open_up(h)
check((h / "models" / "hub" / "models--a--b" / "blobs" / "x").is_file(), "called again, it comes out")

h = home("twice")                                                # two programs start at the same moment
code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import fixer_secure as s; sys.exit(len(s.tuck({str(h)!r})))"
both = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(4)]
check([x.wait(60) for x in both] == [0] * 4, "four starts at once all find it hidden")
check((sec.at(h, "models") / "hub" / "models--a--b" / "blobs" / "x").is_file(), "and nothing ended up a level too deep")
sec.open_up(h)

# ---- nothing is closed that the recovery code can't open
h = home("d")
(h / "recipes.json").write_text(json.dumps({"a": WORD}), encoding="utf-8")
ks = h / "self" / "kernels"
for d, text in (("new", "STYLE = 2\n"), ("old", "# before\n")):
    (ks / d).mkdir(parents=True)
    (ks / d / "fixer_secure.py").write_text(text, encoding="utf-8")
for now, bef, want in (("old", None, False), ("new", "old", False), ("old", "new", False), ("new", None, True), ("new", "new", True), ("gone", None, False)):
    (h / "self" / "kernel.json").write_text(json.dumps({"now": now, "before": bef}), encoding="utf-8")
    check(sec.recovery_knows(h) is want, f"recovery code now={now} before={bef}: {want}")
(h / "self" / "kernel.json").write_text(json.dumps({"now": "new", "before": "old"}), encoding="utf-8")
check(sec.tuck(h) == ["models", ".fixer-private"] and (h / "models" / "hub").is_dir() and not (h / "hidden.json").exists(), "an old one: nothing is hidden")
sec.save_settings(h / "recipes.json", '{"b": 1}', h)
check(sec.is_sealed(h / "recipes.json") and sec.load_settings(h / "recipes.json") == {"b": 1}, "settings are never saved plain all the same")
(h / "self" / "kernel.json").write_text("{broken", encoding="utf-8")
check(sec.recovery_knows(h) is False, "an unreadable kernel.json: nothing is closed")
sec.save_settings(h / "recipes.json", '{"b": 2}', h)
check(sec.is_sealed(h / "recipes.json"), "but what is saved meanwhile is sealed")
with mock.patch.object(sec, "_protect", side_effect=OSError):
    try:
        sec.save_settings(h / "recipes.json", '{"b": 3}', h)
        check(False, "what can't be sealed is not written")
    except OSError:
        check(sec.load_settings(h / "recipes.json") == {"b": 2} and not list(h.glob("recipes.json.*")), "what can't be sealed is not written")

# ---- downloads that wait, and the small records: once every way back knows them, that of the kept deploys too
h = home("waiting")
one = h / "fetched" / "0123456789ab"
one.mkdir(parents=True)
(one / "file").write_text(WORD, encoding="utf-8")
(h / "self" / "undo").mkdir(parents=True)
(h / "fixer_secure.py").write_text("STYLE = 5\n", encoding="utf-8")
for d in ("kernels/k", "anchor/a1/kernel", "anchor/a2/kernel"):
    (h / "self" / d).mkdir(parents=True)
    (h / "self" / d / "fixer_secure.py").write_text("STYLE = 5\n", encoding="utf-8")
(h / "self" / "kernel.json").write_text(json.dumps({"now": "k", "before": None}), encoding="utf-8")
(h / "self" / "anchor" / "now.txt").write_text("a1\na2\n", encoding="ascii")
(h / "self" / "anchor" / "a2" / "kernel" / "fixer_secure.py").write_text("STYLE = 4\n", encoding="utf-8")
sec.save_record(h / "self" / "settings.json", '{"install": true}', h)
(h / "self" / "outcome.json").write_text(json.dumps({"why": WORD}), encoding="utf-8")
(h / "self" / "update.log").write_text(WORD + "\n", encoding="utf-8")
check(sec.recovery_knows(h, 4) and not sec.recovery_knows(h, 5) and sec.tuck(h) == [] and (one / "file").is_file() and sec.at(h, "fetched") == h / "fetched",
      "a kept deploy from before: downloads stay where its version finds them")
check(sec.seal_records(h) == [] and not sec.is_sealed(h / "self" / "settings.json") and not sec.is_sealed(h / "self" / "outcome.json"), "and the records as it reads them")
check(WORD not in (h / "self" / "update.log").read_text() and sec.read_log(h / "self" / "update.log") == WORD + "\n", "the log is sealed at once: nothing but a person reads it")
(h / "self" / "anchor" / "a2" / "kernel" / "fixer_secure.py").write_text("STYLE = 5\n", encoding="utf-8")
check(sec.tuck(h) == [] and not seen(h / "fetched").strip() and (sec.at(h, "fetched") / "0123456789ab" / "file").read_text() == WORD, "all of them know it: hidden, whole")
check(sec.seal_records(h) == [] and all(sec.is_sealed(h / "self" / n) for n in ("settings.json", "outcome.json")) and json.loads(sec.read_text(h / "self" / "outcome.json")) == {"why": WORD},
      "and the records are sealed")
(h / "self" / "seal.json").write_text('{"now": "20261226-own"}', encoding="utf-8")
check(not sec.seals_records(h), "not while a way of sealing of its own is in use")
(h / "self" / "seal.json").unlink()
check(sec.no_list(h / "self" / "undo") and sec.no_list(h / "self" / "undo"), "the folder of replaced files refuses to be listed")
(h / "self" / "undo" / "k1").write_text(WORD, encoding="utf-8")
check(WORD not in seen(h / "self" / "undo") and "k1" not in seen(h / "self" / "undo") and (h / "self" / "undo" / "k1").read_text() == WORD, "who knows the name works in it")
sec.open_up(h)
check((one / "file").read_text() == WORD and json.loads((h / "self" / "settings.json").read_text()) == {"install": True} and os.listdir(h / "self" / "undo") == ["k1"],
      "going back: all of it as the version before knows it")
h2 = home("no-downloads")
check(sec.tuck(h2) == [] and (h2 / "fetched").is_dir() and not seen(h2 / "fetched").strip(), "the place is there and hidden before the first download")

# ---- Windows' own encryption: the mark on the folders, looked up
h = home("mark")
for n in ("self", "run", "basalt"):
    (h / n).mkdir()
(h / "self" / "old").write_text(WORD, encoding="utf-8")
sec.tuck(h)
t = time.monotonic()
left = sec.encrypt_folders(h)
took = time.monotonic() - t
if left == [] and sec.is_encrypted(h):                          # (a Windows Home, or a disk without it, has none)
    (h / "self" / "new").write_text(WORD, encoding="utf-8")
    check(sec.is_encrypted(h / "self" / "new") and not sec.is_encrypted(h / "self" / "old"), "a new file is encrypted, one that was there is not touched")
    inner = sec.at(h, "fetched")
    check(sec.is_encrypted(h / "fetched") and sec.is_encrypted(inner) and not seen(h / "fetched").strip(), "a hidden folder too, inside and out, and it stays hidden")
    check(not sec.is_encrypted(h / "models"), "the models are left alone")
    for n in ("tools", "tools/old", "tools/old/1.0", "helpers"):             # as an install has them that is older than the marks
        (h / n).mkdir(exist_ok=True)
        subprocess.run(["cipher", "/d", str(h / n)], capture_output=True, creationflags=0x08000000)
    check(sec.encrypt_folders(h) == [] and sec.is_encrypted(h / "tools") and sec.is_encrypted(h / "helpers") and not sec.is_encrypted(h / "tools" / "old"), "one inside an older folder is not reached that way")
    sec.encrypt(h / "tools" / "old")
    sec.encrypt(h / "tools" / "not there")
    (h / "tools" / "old" / "2.0").mkdir()
    check(sec.is_encrypted(h / "tools" / "old" / "2.0") and not sec.is_encrypted(h / "tools" / "old" / "1.0"), "it is marked when something comes into it")
    t = time.monotonic()
    check(sec.encrypt_folders(h) == [] and time.monotonic() - t < 0.5, "the next start only looks")
else:
    check(set(left) >= {"the install folder", "self"}, f"without it, those are named: {left}")
with mock.patch.object(sec, "is_encrypted", return_value=False):
    check({"the install folder", "self", "fetched", "basalt"} <= set(sec.encrypt_folders(h)), "a mark that did not take is not believed")

# ---- a folder of a test goes, whatever is in it
h = home("goes")
sec.tuck(h)
(h / "ro").write_text("x")
os.chmod(h / "ro", 0o400)
check(sec.remove_tree(h) and not h.exists(), "hidden folders and read-only files too")

# ---- my skills: a hidden folder of their own
def skill(folder: Path, name: str, text: str) -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(text, encoding="utf-8")


h = home("skills")
skill(h / ".fixer-private" / "skills", "mine", WORD)             # as the version before kept them
old = h / "self" / "kernels" / "k2"
old.mkdir(parents=True)
(old / "fixer_secure.py").write_text("STYLE = 2\n", encoding="utf-8")
(h / "self" / "kernel.json").write_text(json.dumps({"now": "k2", "before": None}), encoding="utf-8")
(h / "skills").mkdir()                                           # the server makes it before hiding
check(sec.recovery_knows(h) and not sec.recovery_knows(h, 3), "recovery code that knows hidden folders, but not this one")
check(sec.tuck(h) == [] and (sec.at(h, ".fixer-private") / "skills" / "mine" / "SKILL.md").is_file()
      and sec.skills_folder(h) == sec.at(h, ".fixer-private") / "skills", "with it, the skills stay where it finds them, and are found there")
(old / "fixer_secure.py").write_text("STYLE = 3\n", encoding="utf-8")
with open(sec.skills_folder(h) / "mine" / "SKILL.md", "rb"):
    check(sec.tuck(h) == ["skills"] and (sec.skills_folder(h) / "mine" / "SKILL.md").read_text() == WORD, "one is open: they stay, whole, and are found")
check(sec.tuck(h) == [], "the next start moves them")
sk = sec.skills_folder(h)
check(sk == sec.at(h, "skills") / "My skills" and (sk / "mine" / "SKILL.md").read_text() == WORD, "to their own folder")
check(not (sec.at(h, ".fixer-private") / "skills").exists() and (sec.at(h, ".fixer-private") / "one.safetensors").is_file(), "the add-ons stay behind")
check(sec.at(h, ".fixer-private").name not in str(sk) and not any("safetensors" in x for x in os.listdir(sk.parent)),
      "the path the tray opens says nothing about the add-ons, and nothing of theirs is beside it")
check(not seen(h / "skills").strip(), "no skill shows from outside")
skill(sec.at(h, ".fixer-private") / "skills", "late", "late")    # an older program made some again
skill(sec.at(h, ".fixer-private") / "skills", "mine", "other")
check(sec.tuck(h) == [] and (sk / "late" / "SKILL.md").read_text() == "late" and (sk / "mine" / "SKILL.md").read_text() == WORD
      and [x.read_text() for x in (sk / "mine").glob("SKILL.md.outside-*")] == ["other"], "both places had some: together, none written over")
sec.open_up(h)
check((h / ".fixer-private" / "skills" / "mine" / "SKILL.md").read_text() == WORD and not (h / "skills").exists()
      and sec.skills_folder(h) == h / ".fixer-private" / "skills", "going back: where the version before looks for them")
check(sec.tuck(h) == [] and not seen(h / "skills").strip() and (h / "skills").is_dir(), "forward again: hidden at once, also when the folder was not there")
check((sec.skills_folder(h) / "mine" / "SKILL.md").read_text() == WORD and sec.skills_folder(h) == sec.at(h, "skills") / "My skills", "with all of them")
sec.open_up(h)

# ---- settings
h = home("e")
text = json.dumps({"words": WORD, "u": "é"}, ensure_ascii=False)
for n in ("recipes.json", "recipes.json.bak-20261118-age", "local.json", "phone_config.json.bak-1"):
    (h / n).write_text(text, encoding="utf-8")
(h / "prompt_toggles.json").write_text("{not json", encoding="utf-8")
check(sec.seal_settings(h) == ["prompt_toggles.json"] and (h / "prompt_toggles.json").read_text() == "{not json", "one that is no JSON is left as it was")
(h / "prompt_toggles.json").unlink()
check(all(sec.is_sealed(h / n) for n in ("recipes.json", "recipes.json.bak-20261118-age", "local.json", "phone_config.json.bak-1")), "settings and their old copies are sealed")
check(WORD not in subprocess.run(["findstr", "/m", WORD, str(h) + r"\*"], capture_output=True, text=True).stdout
      and not subprocess.run(["findstr", "/m", WORD, str(h) + r"\*"], capture_output=True, text=True).stdout.strip(), "a search finds nothing")
check(sec.load_settings(h / "recipes.json") == json.loads(text), "Fixer reads them")
first = sec.load_settings(h / "recipes.json")
first["words"] = "changed in memory"
check(sec.load_settings(h / "recipes.json")["words"] == WORD, "a caller's change never reaches the next one")
(h / "recipes.json").write_text('{"hand": 1}', encoding="utf-8")
check(sec.load_settings(h / "recipes.json") == {"hand": 1}, "a plain file put in by hand is read at once")
for n in (1, 2):                                         # two saves in one tick of the clock, the same length
    sec.save_settings(h / "recipes.json.new", '{"n": %d}' % n, h)
    os.utime(h / "recipes.json.new", ns=(10 ** 18, 10 ** 18))
    os.replace(h / "recipes.json.new", h / "recipes.json")
    check(sec.load_settings(h / "recipes.json") == {"n": n}, f"save {n} is read back, whatever the clock says")
(h / "recipes.json").write_text('{"hand": 1}', encoding="utf-8")       # as the checks below expect it
for bad, err in ((h / "nope.json", FileNotFoundError), (h / "junk.json", ValueError)):
    (h / "junk.json").write_text("{", encoding="utf-8")
    try:
        sec.load_settings(bad)
        check(False, f"{bad.name} raises")
    except err:
        check(True, bad.name)
sec.seal_settings(h)
sec.open_settings(h)
check(json.loads((h / "local.json").read_text(encoding="utf-8")) == json.loads(text) and (h / "recipes.json").read_text() == '{"hand": 1}', "open_settings: plain again, word for word")

# ---- the log
log = h / "server.log"
log.write_text(f"2026 old line {WORD}\nsecond\n", encoding="utf-8")
old = log.read_text()
sec.seal_log(log)
sec.append_log(log, f"new {WORD}\ntwo lines\n".encode())
check(WORD.encode() not in log.read_bytes() and sec.read_log(log) == old + f"new {WORD}\ntwo lines\n", "the log is sealed and reads back whole")
with open(log, "a", encoding="utf-8") as f:
    f.write("from an older version\n")
check(sec.read_log(log).endswith("two lines\nfrom an older version\n"), "a plain line among sealed ones is still read")
sec.seal_log(log)
check(b"older version" not in log.read_bytes() and sec.read_log(log).count("older version") == 1, "and sealed at the next start")
check("new" in sec.read_log(log, 200_000) and sec.read_log(h / "none.log") == "", "the end only; a missing one is empty")
check(sec.open_str(sec.seal_str(WORD)) == WORD and WORD not in sec.seal_str(WORD) and sec.open_str("plain") == "plain"
      and sec.open_str(sec.LOG_MARK.decode() + "AAAA") == "", "short texts too")

# ---- the job folder and the temp folder
a, b = sec.run_folder(h), sec.run_folder(h, "other")
check(a == sec.run_folder(h) and a != b and a.parent == h / "run" == b.parent, "one random name per purpose and process")
(h / "run" / "left").mkdir(parents=True)
(h / "run" / "left" / "photo.png").write_text(WORD, encoding="utf-8")
check(sec.open_run(h), "the job folder is hidden")
sec.show_names(h / "run")
check(os.listdir(h / "run") == [], "what an earlier run left is gone")
sec.open_run(h)
(a / "pictures").mkdir(parents=True)
(a / "pictures" / "p.png").write_text(WORD, encoding="utf-8")
check(not seen(h / "run").strip() and (a / "pictures" / "p.png").read_text() == WORD, "a job's photo is there for Fixer and for nobody's listing")
check((a / "pictures").resolve() == a / "pictures" and len(list(a.rglob("*"))) == 2, "paths resolve and the inside lists as usual")
shutil.rmtree(a)
check(not a.exists(), "and is deleted as usual")
sec.show_names(h / "run")

# ---- 12-27: what jobs had goes when nothing runs any more; the two folders stay, and nothing outside them is touched
import _winapi  # noqa: E402

h = home("wipe")
far = Path(TMP) / "far"
far.mkdir()
(far / "his.txt").write_text(WORD, encoding="utf-8")
(h / "run").mkdir()
(h / "tmp").mkdir()
sec.open_run(h)
(h / "run" / "a1" / "pictures").mkdir(parents=True)
(h / "run" / "a1" / "pictures" / "p.png").write_text(WORD, encoding="utf-8")
(h / "run" / "a1" / "read-only").write_text("x")
os.chmod(h / "run" / "a1" / "read-only", 0o400)
sec.hide_names(h / "run" / "a1" / "pictures")
(h / "tmp" / "job-1.ps1").write_text(WORD, encoding="utf-8")
_winapi.CreateJunction(str(far), str(h / "run" / "a1" / "away"))
_winapi.CreateJunction(str(far), str(h / "tmp" / "away"))
(h / "keep.json").write_text("x")
check(sec.wipe_work(h) is True, "wiped")
check((h / "run").is_dir() and (h / "tmp").is_dir() and os.listdir(h / "tmp") == [] and not seen(h / "run").strip(), "both stay, run/ still hidden")
sec.show_names(h / "run")
check(os.listdir(h / "run") == [], "and both are empty")
check((far / "his.txt").read_text(encoding="utf-8") == WORD and (h / "keep.json").is_file(), "no link is followed, nothing beside them goes")
(h / "tmp").rmdir()
_winapi.CreateJunction(str(far), str(h / "tmp"))
check(sec.wipe_work(h) is True and not os.path.lexists(h / "tmp") and (far / "his.txt").is_file(), "run/ or tmp/ that is a link: the link goes, not what it leads to")
none = home("wipe-none")
check(sec.wipe_work(none) is True and not (none / "run").exists() and not (none / "tmp").exists(), "nothing there: nothing is made")

# ---- one key for this PC's own pages, whoever asks first
keys: list = []
ts = [threading.Thread(target=lambda: keys.append(sec.local_key(h))) for _ in range(6)]
[t.start() for t in ts]
[t.join() for t in ts]
check(len(set(keys)) == 1 and len(keys[0]) == 64 and sec.is_sealed(h / "local_key"), "the same sealed key for everyone")

# ---- the browser service (its real process; no browser is started: Playwright is kept from loading)
import fixer_desktop as fd  # noqa: E402

fake = TMP / "nobrowser" / "playwright"
fake.mkdir(parents=True)
(fake / "__init__.py").write_text("raise ImportError('not in this test')", encoding="utf-8")


def service(line: str):
    port = fd._free_port()
    pr = subprocess.Popen([sys.executable, str(HERE / "browser_service.py")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env={**os.environ, "FIXER_BROWSER_PORT": str(port), "PYTHONPATH": str(fake.parent)})
    fd._hand_over(pr, f"{line} 0 none")      # the key, then the VPN's door (none here)
    return pr, port


def ask(port, method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read()
    except OSError:
        return 0, b""
    finally:
        c.close()


KEY = "b" * 64
pr, port = service("short")
check(pr.wait(30) == 2, "no usable key: the service does not run")
pr, port = service(KEY)
try:
    end = time.monotonic() + 30
    while time.monotonic() < end and not ask(port, "GET", "/health")[0]:
        time.sleep(0.1)
    for what, hd in (("no key", {}), ("a wrong key", {"X-Fixer-Key": "c" * 64}), ("a web page", {"X-Fixer-Key": KEY, "Origin": "http://x.example"}),
                     ("another Host", {"X-Fixer-Key": KEY, "Host": "x.example"}), ("an empty Host", {"X-Fixer-Key": KEY, "Host": ""})):
        for method, path in (("GET", "/health"), ("POST", "/render"), ("POST", "/screenshot"), ("POST", "/dom")):
            st, body = ask(port, method, path, hd, b'{"url": "https://1.1.1.1/"}' if method == "POST" else None)
            check(st == 403 and b"port" not in body, f"{what} on {path}: refused ({st})")
    # 12-26: what such a caller sends after the refusal is thrown away, or Windows cuts the connection and the refusal with it
    for what, hd in (("no key", {"Host": "127.0.0.1"}), ("another Host", {"X-Fixer-Key": KEY, "Host": "x.example"})):
        for path in ("/render", "/screenshot", "/dom", "/page"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                c.putrequest("POST", path, skip_host=True)
                for k, v in {**hd, "Content-Length": "30"}.items():
                    c.putheader(k, v)
                c.endheaders()
                time.sleep(0.05)                         # (the refusal is on its way by now)
                c.send(b"x" * 30)
                st = c.getresponse().status
            except OSError:
                st = 0
            finally:
                c.close()
            check(st == 403, f"{what} on {path}, its words sent late: refused, and told so ({st})")
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.putrequest("POST", "/render")
    c.putheader("Content-Length", "30")
    c.endheaders()
    began = time.monotonic()
    c.sock.settimeout(8)
    with contextlib.suppress(OSError):
        while c.sock.recv(4096):
            pass
        c.send(b"x")
        while time.monotonic() - began < 8:              # (its end is closed for good: sending fails)
            time.sleep(0.2)
            c.send(b"x")
    check(time.monotonic() - began < 6, "and one that never sends them is not waited for")
    c.close()
    st, body = ask(port, "GET", "/health", {"X-Fixer-Nonce": "n"})
    check(st == 200 and fd._proves(json.loads(body)["proof"], KEY, "n") and KEY.encode() not in body and set(json.loads(body)) == {"proof"},
          "it proves it has the key without showing it")
    st, body = ask(port, "GET", "/health", {"X-Fixer-Key": KEY})
    check(st == 200 and json.loads(body)["ok"] is True, "with the key it answers")
    st, body = ask(port, "POST", "/render", {"X-Fixer-Key": KEY}, b'{"url": "http://10.1.2.3/"}')
    check(st == 200 and json.loads(body)["ok"] is False, "and still refuses a link into this network")
    two = subprocess.Popen([sys.executable, str(HERE / "browser_service.py")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, env={**os.environ, "FIXER_BROWSER_PORT": str(port), "PYTHONPATH": str(fake.parent)})
    fd._hand_over(two, f"{KEY} 0 none")
    try:
        check(two.wait(20) != 0, "a second program can't share its port")
    except subprocess.TimeoutExpired:
        two.kill()
        check(False, "a second program can't share its port")
finally:
    pr.kill()
    pr.wait(10)

# ---- the server's side of it: an impostor on the port gets no key and no address
import http.server  # noqa: E402

got: list = []


class Impostor(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        got.append(dict(self.headers))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok": true, "proof": "' + b"0" * 64 + b'"}')
    do_POST = do_GET

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Impostor)
threading.Thread(target=srv.serve_forever, daemon=True).start()
br = fd.Browser()
br._ok = True


class Child:
    stdin, killed = mock.MagicMock(), False

    def poll(self):
        return 0 if self.killed else None

    def kill(self):
        self.killed = True


child = Child()
with mock.patch.object(fd.subprocess, "Popen", lambda *a, **k: child), mock.patch.object(fd, "_JOB", mock.MagicMock()), \
        mock.patch.object(fd, "_free_port", lambda: srv.server_address[1]), mock.patch.object(fd, "BROWSER_PORT", 0):
    try:
        br.post("/render", {"url": "https://secret.example/"})
        check(False, "an impostor is refused")
    except fd.UserFacing:
        check(child.killed and br.proc is None, "an impostor on the port: not used")
check(len(got) == 1 and not any(br.key in str(x) or "secret" in str(x) for x in got), "and it saw neither the key nor the address")
srv.shutdown()

# ---- an add-on's name is nowhere to be read (12-24)
def addon(path: Path, notes: dict | None, body: bytes = b"\1" * 8) -> bytes:
    head = json.dumps({**({"__metadata__": notes} if notes is not None else {}), "t": {"dtype": "U8", "shape": [8], "data_offsets": [0, 8]}}).encode()
    path.write_bytes(struct.pack("<Q", len(head)) + head + body)
    return path.read_bytes()


def shows(folder: Path) -> bool:
    return any(WORD in p.name or WORD.encode() in p.read_bytes() for p in folder.rglob("*"))


st = TMP / "addons"
st.mkdir()
A, B = f"{WORD}-a1b2c3d4.safetensors", f"{WORD}-b1b2c3d4.safetensors"
raw_a = addon(st / A, {"ss_output_name": WORD, "ss_tag_frequency": WORD * 50, "ss_base_model_version": "qwen 2.1"})
raw_b = addon(st / B, None, b"\2" * 8)
check(sec.addons(st) == [A, B] and sec.addon_file(st, A) == st / A, "before: found under their own names")
check(shows(st) and sec.cover_addons(st) == 0 and not shows(st), "after: no file name and no content says the name")
fa = sec.addon_file(st, A)
check(re.fullmatch(r"[0-9a-f]{32}[.]safetensors", fa.name) and sec.addons(st) == [A, B], "Fixer still calls them by name")
new = fa.read_bytes()
n = struct.unpack("<Q", new[:8])[0]
check(len(new) == len(raw_a) and new[8 + n:] == raw_a[8 + n:] and json.loads(new[8:8 + n])["t"] == json.loads(raw_a[8:8 + n])["t"],
      "the weights are untouched, at the same place")
check(json.loads(new[8:8 + n])["__metadata__"] == {"ss_base_model_version": "qwen 2.1"}, "which model it is for can still be told")
was = tree(st)
check(sec.cover_addons(st) == 0 and tree(st) == was, "a second start changes nothing")
addon(st / A, None, b"\3" * 8)                          # another one of the same name, put in by hand
check(sec.cover_addons(st) == 0 and len(sec.addons(st)) == 3 and sec.addon_file(st, A) == fa and fa.read_bytes() == new,
      "the same name twice: both are kept, neither is written over")
third = next(x for x in sec.addons(st) if x not in (A, B))
sec.addon_file(st, third).unlink()
sec.addon_gone(st, third)
check(sec.addons(st) == [A, B], "one that was removed is forgotten")
fa.write_bytes(new[:8] + b"{ cut off".ljust(n) + new[8 + n:])   # the power went while the notes were being blanked
check(sec.cover_addons(st) == 0 and fa.read_bytes() == new, "a half-written one is mended from the kept copy")
sealed = (st / "names.json").read_bytes()
(st / "names.json").write_bytes(b"damaged")
was = tree(st)
try:
    sec.cover_addons(st)
    check(False, "a list that can't be read must stop it")
except Exception:                                        # noqa: BLE001
    check(tree(st) == was, "a list that can't be read: nothing is touched")
(st / "names.json").write_bytes(sealed)
sec._PLAIN.clear()
sec.uncover_addons(st)
check({p.name: p.read_bytes() for p in st.glob("*.*") if p.suffix != ".lock"} == {A: raw_a, B: raw_b}, "going back: names and files byte for byte as before")
sec.cover_addons(st)
with mock.patch.object(sec, "at", lambda r, rel: st if rel == ".fixer-private" else Path(r) / rel):
    (TMP / "addons-home").mkdir()
    sec.open_up(TMP / "addons-home")
check(sec.addon_file(st, A) == st / A and (st / A).read_bytes() == raw_a, "open_up does it for an older version")

# ---- `fixerctl.py private` looks at every program Fixer started, the chat model's own server too
import fixerctl as fx  # noqa: E402

rows = [{"pid": 1, "ppid": 0, "name": "explorer.exe", "exe": r"C:\Windows\explorer.exe", "cmd": ""},
        {"pid": 10, "ppid": 1, "name": "python.exe", "exe": r"D:\FixerDesktop\venv\Scripts\python.exe", "cmd": r"python -u D:\FixerDesktop\fixer_desktop.py"},
        {"pid": 11, "ppid": 10, "name": "basalt.exe", "exe": r"D:\FixerDesktop\basalt\engine\r\bin\basalt.exe", "cmd": "basalt serve"},
        {"pid": 12, "ppid": 11, "name": "python.exe", "exe": r"C:\Python312\python.exe", "cmd": r"D:\FixerDesktop\basalt\engine\r\.venv\Scripts\python.exe -m serve.server"},
        {"pid": 13, "ppid": 12, "name": "other.exe", "exe": r"C:\x\other.exe", "cmd": ""},
        {"pid": 20, "ppid": 1, "name": "python.exe", "exe": r"C:\Python312\python.exe", "cmd": "python -m http.server"}]
check(fx._family(rows, r"D:\FixerDesktop") == {10, 11, 12, 13}, f"the whole family, and nobody else: {fx._family(rows, 'D:/FixerDesktop')}")
with http.server.HTTPServer(("127.0.0.1", 0), Impostor) as s2:
    check(fx._listening({os.getpid()}) and s2.server_address[1] in fx._listening({os.getpid()}) and not fx._listening({1 << 30}), "its open ports are found")

# ---- the owner's own wording leaves the code once, at a deploy, and is never touched again
h = home("wording")
fx_root, fx.ROOT = fx.ROOT, h
try:
    OLD = {"brain_agent.py": 'PERSONALITY = ("one " "two")\nFORMER = ("a", "b")\nMY_WORD = "mine"\nPROMPT_CRAFT = "x masterpiece. rule."\n',
           "fixer_desktop.py": 'ENHANCE_KEEP = ("- first\\n" "- Plain rest")\nOWN_WORDS = "own"\nLYRIC_RULES = {"clean": "c", "explicit": " e"}\n'
                               'EXPLICIT_PATTERN_DEFAULT = r"\\b(w)\\b"\nADULT_TOGGLES_DEFAULT = ("t",)\nPICK_PRIORITY = ("p", "q")\n'}
    check(fx._keep_wording() == "" and not (h / "wording.json").exists(), "no code there: nothing to keep")
    for n, text in OLD.items():
        (h / n).write_text(text, encoding="utf-8")
    want = {"personality": "one two", "former": ["a", "b"], "my_word": "mine", "picture_rule": "rule.", "writer_rule": "- first", "change_rule": "own",
            "lyrics_rule": " e", "explicit_pattern": r"\b(w)\b", "adult_toggles": ["t"], "pick_priority": ["p", "q"]}
    check(fx._keep_wording() == "" and sec.load_settings(h / "wording.json") == want and sec.is_sealed(h / "wording.json"), "every text, exactly, sealed")
    before = (h / "wording.json").read_bytes()
    (h / "brain_agent.py").write_text(OLD["brain_agent.py"].replace("mine", "other"), encoding="utf-8")
    check(fx._keep_wording() == "" and (h / "wording.json").read_bytes() == before, "a second deploy leaves it alone")
    (h / "wording.json").unlink()
    (h / "brain_agent.py").write_text('MY_WORD = owner_text("my_word", "neutral")\n', encoding="utf-8")
    check("only a part" in fx._keep_wording() and not (h / "wording.json").exists(), "half moved: refused, nothing written")
    (h / "fixer_desktop.py").write_text('OWN_WORDS = brain_agent.owner_text("change_rule", "neutral")\n', encoding="utf-8")
    check(fx._keep_wording() == "" and not (h / "wording.json").exists(), "the neutral code: nothing is taken for his")
    (h / "brain_agent.py").write_text('PROMPT_CRAFT = "no such place"\n', encoding="utf-8")
    check("PROMPT_CRAFT" in fx._keep_wording(), "a text that isn't as expected stops the deploy")
finally:
    fx.ROOT = fx_root
now = {n: (HERE / n).read_text(encoding="utf-8") for n in ("brain_agent.py", "fixer_desktop.py")}
check("wording.json" in sec.SETTINGS and all(f'"{key}"' in now[file] for file, _, key, _ in fx.WORDING), "sealed with the settings, and every text has its reader")

# ---- which file his word is read from, and by what, is deep too: a change of it, on whatever line, always asks
import brain_agent as ba  # noqa: E402
import fixer_update as fu  # noqa: E402

agent = (HERE / "brain_agent.py").read_text(encoding="utf-8")
held = fu._top(agent.encode("utf-8"))


def refused(old_text: str, new_text: str) -> bool:
    """Whether the gate would see this change to brain_agent.py in a deep part."""
    assert agent.count(old_text) == 1, old_text
    new_ = fu._top(agent.replace(old_text, new_text).encode("utf-8"))
    return any(name in held and held[name] != new_.get(name) for name in fu.STATIC["brain_agent.py"])


check(refused('/ "wording.json"', '/ "other.json"'), "another file for his word: seen")
check(refused("    import fixer_secure\n", "    import brain_skills as fixer_secure\n"), "another reader: seen")
check(refused("said = _read_wording().get(key)", "said = OTHER.get(key)"), "another source: seen")
h = home("wording-read")
(h / "wording.json").write_text('{"my_word": "his"}', encoding="utf-8")
with mock.patch.dict(os.environ, {"FIXER_HOME": str(h)}), mock.patch.multiple(ba, create=True, os=None, Path=None, sec=None, WORDING=None, _WORDING={}):
    check(ba.owner_text("my_word", "neutral") == "his", "names set elsewhere in the file change nothing about what is read")

# ---- the program text itself: no way around it is left in
src = (HERE / "fixer_desktop.py").read_text(encoding="utf-8")
check('"main.py"' not in src[src.index("class Comfy:"):src.index("COMFY = Comfy()")].replace('COMFY_DIR / "main.py"', ""), "ComfyUI is only ever started through its guard")
check(not re.search(r"(PHONE_CONFIG|PROMPT_TOGGLES|RECIPE_FILE|MODEL_SETTINGS|SCAN_MEMORY)[.]read_text", src), "no settings file is read around the seal")


# ---- what earlier runs of the suites left in Temp
if (HERE / "run_tests.py").is_file():                          # (it is not in an install)
    import run_tests
    temp = TMP / "temp"
    old = time.time() - 7 * 3600
    for n, at in (("fixer-tests-old", old), ("fixer-tests-new", None), ("fixer_tray_test_old", old), ("his-folder", old), ("fixer-update-0a", old)):
        sec.no_list(temp / n / "work")
        (temp / n / "work" / "x").write_text("x")
        if at:
            os.utime(temp / n, (at, at))
    keep = (temp / "fixer-tests-old" / "work" / "x").open("rb")
    check(run_tests.sweep(temp) == (1, 1) and not (temp / "fixer_tray_test_old").exists(), "removed and not removed are counted")
    keep.close()
    os.utime(temp / "fixer-tests-old", (old, old))
    check(run_tests.sweep(temp) == (1, 0) and sorted(os.listdir(temp)) == ["fixer-tests-new", "fixer-update-0a", "his-folder"], "only old ones, and only by their names")
check(sec.remove_tree(TMP), "nothing of this suite is left")
print(f"{checks} checks, {fails} failed")
sys.exit(1 if fails else 0)
