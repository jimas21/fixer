"""Checks of the settings a chat can read and change (fixer_knobs.py), of the one writer of local.json, and of the switches it may
not touch. Throwaway folders only: no install, no network, no graphics card, no engine.

    python desktop/run_tests.py knobs          (or this file alone, with the install's venv)
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-knobs-")
os.environ.update(FIXER_HOME=TMP, FIXER_COMFY="0", FIXER_GPU_VIDEO="0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_knobs as fk  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_update as fu  # noqa: E402
import fixer_yes as fy  # noqa: E402
import video_scan as vs  # noqa: E402

os.environ.pop("FIXER_GPU_VIDEO")                        # it would be read as a setting
checks = failed = 0
ROOT = Path(TMP)
fd.LOCAL_FILE = LOCAL = ROOT / "local.json"
GLIM, QWEN = "basalt/Muse-Glimmer-30B", "basalt/Qwen4-35B"
(fd.BASALT_DIR / "model").mkdir(parents=True, exist_ok=True)
for _n in (GLIM, QWEN):
    (fd.BASALT_DIR / "model" / (_n[7:] + "-GPTQ-INT4.basalt")).write_bytes(b"x" * 64)


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


class Engine:
    """The chat model's place in the server, as far as the settings look at it."""
    key, repo, wanted, starting, on, stops = "one", GLIM, None, False, True, 0

    def running(self):
        return self.on
    alive = running

    def stop(self):
        self.stops, self.on = self.stops + 1, False


def fresh(**local):
    for f in ("yes.json", "chats.json", "knobs.json", "settings.json"):
        (fu.SELF / f).unlink(missing_ok=True)
    for f in ("local.json", "local.json.bak-exported", "tray.json", "model_settings.json"):
        (ROOT / f).unlink(missing_ok=True)
    fs._MARKED.clear()
    fs._SAW.clear()
    fk._UNTRIED = None
    fd.LLAMA = Engine()
    if local:
        sec.write_text(LOCAL, json.dumps(local))
    with fd.SETTINGS_LOCK:
        fd._save_owner({"chat_slots": {"slots": [{"name": n, "model": GLIM} for n in ("Default", "Open", "Private")], "active": "Default"}})


def chat(said="change that", mode="default", page=False, safe=True):
    p = {"slot": f"chat:{mode}", "mode": mode, "model": "slot:" + mode, "safe": safe}
    me = fs.Turn(p["slot"], said, lambda f: None)
    h = fd._hands(p, me, lambda f: None, threading.Event(), None, said)
    if page:
        me.used("read_page")
        h.read_outside = True
    return h


def use(h, action, name="", value=None):
    return h.call("settings", {"action": action, "name": name, **({} if value is None else {"value": value})}, h.read_outside)[0]


def answers(text, mode="default"):
    out, p = [], {"slot": f"chat:{mode}", "mode": mode, "model": "slot:" + mode, "messages": [{"role": "user", "text": text}]}
    got = fy.owner_said(text, out.append, fd._yes_sources(p, out.append, threading.Event()), lambda t: "undone")
    return got, "".join(f["v"] for f in out if f["t"] == "text")


# ---------------------------------------------------------------- the table and the code

def _read_by_the_code() -> dict:
    """{name: the defaults the code gives it}."""
    out: dict = {}
    for f, m in (("fixer_desktop.py", fd), ("fixer_fetch.py", ff), ("fixer_work.py", fd.fixer_work), ("video_scan.py", vs), ("fixer_place.py", fd.fixer_place),
                 ("brain_files.py", fd.brain_files), ("brain_memory.py", fd.brain_memory), ("fixer_box.py", None), ("fixer_self.py", fs), ("pair.py", None)):
        for n in ast.walk(ast.parse((HERE / f).read_text(encoding="utf-8"))):
            if not isinstance(n, ast.Call) or not n.args:
                continue
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            on = ast.unparse(n.func.value) if isinstance(n.func, ast.Attribute) else ""
            first = n.args[0].value if isinstance(n.args[0], ast.Constant) else None
            if name in ("_tune", "tune", "base_tune", "_tune_text") and first:
                out.setdefault(first, []).append(eval(ast.unparse(n.args[1]), vars(m) if m else {}))     # noqa: S307 - our own code
            elif name == "_brain_opt" and len(n.args) > 2 and isinstance(n.args[2], ast.Constant) and n.args[2].value:
                out.setdefault(n.args[2].value, [])
            elif name == "get" and on in ("LOCAL", "local") and first:
                out.setdefault(first, [])
    out.setdefault("vpn", []).append(0)                  # 12-27: fixer_secure.vpn_on reads it (no _tune there)
    for level, most in fd.THINK_MOST.items():            # "think_most_" + level
        out["think_most_" + level] = [most]
    for fam in fd.FAMILIES.values():
        for key, knob in fam.get("knobs", {}).items():
            out[knob] = [fam["start"][key]]
    return out


def case_table_and_code():
    code = _read_by_the_code()
    check(len(code) > 150, f"the code was read: {len(code)}")
    check(not (gone := set(code) - set(fk.ROWS) - set(fk.LEFT_OUT)), f"read by the code and in neither list: {sorted(gone)}")
    check(not (gone := set(fk.ROWS) - set(code)), f"in the table and not in the code: {sorted(gone)}")
    check(not (gone := set(fk.LEFT_OUT) - set(code)), f"left out and not in the code: {sorted(gone)}")
    check(not set(fk.ROWS) & set(fk.LEFT_OUT), "in one of the two")
    env = fd._HandsEnv({"model": "slot:default", "safe": False})
    fresh()
    for k, r in fk.ROWS.items():
        check(not code[k] or r.default in code[k], f"{k}: the default {r.default!r} is the code's {code[k]}")
        check(r.kind in (fk.S, fk.T) or (r.default in r.lo if r.kind == "choice" else r.lo <= r.default <= r.hi), f"{k}: its default is in its range")
        check(r.kind != fk.T or not r.default or fk.re.fullmatch(r.lo, r.default), f"{k}: its default fits its pattern")
        check(fk._now(r, env) == r.default, f"{k}: untouched, it reads as its default")
    rows = fk._rows(env, "private")
    names = [fk._flat(r.label) for r in rows]
    check(len(set(names)) == len(names), f"no two of one name: {sorted({n for n in names if names.count(n) > 1})}")
    check({r.group for r in rows} <= set(fk.GROUPS), "every group is listed")
    for r in rows:
        check(fk._find(r.label, env, "private").key == r.key, f"found by its name: {r.label}")
        check(not any(x in f"{r.label} {r.what}" for x in ("—", " I ", " my ")), f"plain words: {r.label}")


# ---------------------------------------------------------------- changing

def case_ordinary():
    fresh(queue_max=30, search_url="http://192.0.2.1:8888")
    h = chat("make the queue 12 long")
    check("Longest Queue: 30 → 12" in (got := use(h, "set", "longest queue", "12")) and "at once" in got, got)
    check(fd._tune("queue_max", 30) == 12 and not h.question(), "it counts at once and nothing is asked")
    check(json.loads(sec.read_text(LOCAL))["search_url"].startswith("http://192"), "the rest of the file stays")
    check(sec.is_sealed(LOCAL) and b"queue_max" not in LOCAL.read_bytes(), "sealed at rest")
    check(sec.is_sealed(fk._file()) and b"Longest" not in fk._file().read_bytes(), "the history too")
    check("12 already" in use(h, "set", "Longest Queue", "12"), "set to what it is")
    check("12" in (got := use(h, "read", "queue_max")) and "1 to 500" in got and "Default: 30" in got, got)
    for bad in ("0", "501", "2.5", "many", "", "nan", "inf", "1e9", "-3"):
        check("Not done" in use(h, "set", "Longest Queue", bad) and fd._tune("queue_max", 30) == 12, f"refused: {bad!r}")
    check("taken back" not in (got := use(h, "history")) and "Longest Queue: 30 → 12 (by a chat)" in got, got)
    check("12 → 30" in (got := use(h, "undo")) and fd._tune("queue_max", 0) == 30, f"undo: {got}")
    check("no change" in use(h, "undo"), "once")
    check("taken back" in use(h, "history"), "the history says so")
    use(h, "set", "Longest Video", "60 seconds")
    check(fd._tune("video_max_seconds", 30) == 60, "a unit after the number")
    use(h, "set", "Longest Video", "default")
    check("video_max_seconds" not in fd._local_config(), "default takes it out of the file")
    use(h, "undo", "Longest Video")
    check(fd._tune("video_max_seconds", 30) == 60, "undone by name")
    use(h, "undo", "Longest Video")
    check("video_max_seconds" not in fd._local_config(), "and the change before it, to nothing set")
    use(h, "set", "Run Code", "off")
    check(fd._tune("run_code", 1) == 0 and "Run Code: Off (changed)" in use(h, "list"), "a switch")
    use(h, "set", "Edit Model Version", "V19")
    check(fd._tune_text("aio_version", "v23") == "v19", "a choice")
    check("Not done" in use(h, "set", "Edit Model Version", "v99"), "one that isn't there")
    check("Not done" in use(h, "set", "Search Engines", "google; rm -rf"), "a text has a pattern")
    use(h, "set", "Longest Queue", "5")
    fd._change_local(lambda d: d.update(queue_max=77))
    check("changed again" in use(h, "undo", "Longest Queue") and fd._tune("queue_max", 0) == 77, "not over a newer change from elsewhere")


def case_names():
    fresh()
    h = chat()
    check("Closest:" in (got := use(h, "read", "Longst Queue")) and "Longest Queue" in got, got)
    check("several" in (got := use(h, "read", "strength")), got)
    check("in the app" in use(h, "set", "Match Prompt", "on"), "what the app keeps is said to be there")
    check("tray menu" in use(h, "set", "Start with Windows", "on"), "and what the tray keeps")
    check("Object Finder" in use(h, "list", "video scans, fine tuning") and "Not done" in use(h, "list", "zzz"), "a group by name")
    whole = use(h, "list")
    check(len(whole) < 9000 and "Video Scans, Fine Tuning: " in whole, f"the whole list is short: {len(whole)}")
    check("18+" not in whole and "18+ Add-On" in use(chat(mode="private", safe=False), "list"), "18+ only where it is on")


def case_deep():
    fresh()
    fy.switch("after_web", False)
    for key, value in (("process_lock", "on"), ("hands", "off"), ("search_url", "http://203.0.113.5:80"), ("away_url", "https://x.example"), ("record_days", "2"),
                       ("Fixer May Update Itself", "on"), ("Turn On Automatically", "off"), ("Allow Skills with Warnings", "on"), ("fetch_ask_bytes", "9000000000000"),
                       ("memory_search_ask", "off"), ("scan_detector_repo", "some/model"), ("chat_agent", "off")):
        h = chat()
        before = (fd._local_config(), fs.may_install(), fk._tray(), fd.STORE.options())
        check("waits for my yes" in (got := use(h, "set", key, value)), f"{key} asks, with Ask After Web off: {got}")
        check(before == (fd._local_config(), fs.may_install(), fk._tray(), fd.STORE.options()), f"{key}: nothing yet")
        check((q := h.question()).startswith("**Change this setting?**") and "always" not in q.lower() and "→" in q, q)
        answers("no")
    h = chat()
    use(h, "set", "Process Lock", "on")
    h.question()
    got, _ = answers("yes")
    check(isinstance(got, str) and "Process Lock: Off → On" in got and "next start" in got and fd._tune("process_lock", 0) == 1, str(got))
    check(fs.is_clean("chat:default") if hasattr(fs, "is_clean") else fs.Turn("chat:default", "", lambda f: None).clean, "a yes here brings nothing from outside")
    h = chat("undo that")
    check("waits for my yes" in use(h, "undo") and fd._tune("process_lock", 0) == 1, "taking a deep one back asks too")
    h.question()
    answers("yes")
    check("process_lock" not in fd._local_config(), "and goes back")
    use(h := chat(), "set", "Fixer May Update Itself", "on")
    h.question()
    answers("yes")
    check(fs.may_install(), "its switch is the tray's")
    use(h := chat(), "set", "Turn On Automatically", "off")
    h.question()
    answers("yes")
    check(fk._tray() == {"on_at_login": False}, "and so is this one")
    h = chat()
    use(h, "set", "Process Lock", "on")
    use(h, "set", "Away Address", "https://x.example")
    check("Change these settings?" in h.question(), "two in one question")


def case_after_web():
    fresh()
    h = chat(page=True)
    check("waits for my yes" in use(h, "set", "Longest Queue", "9") and fd._tune("queue_max", 30) == 30, "after web reading it asks")
    check("**always**" in (q := h.question()), q)
    answers("yes")
    check(fd._tune("queue_max", 30) == 9, "done after the yes")
    use(chat(page=True), "set", "Longest Queue", "8")
    check(fd._tune("queue_max", 30) == 8, "one question covers the job")
    fresh()
    fy.switch("after_web", False)
    use(chat(page=True), "set", "Longest Queue", "7")
    check(fd._tune("queue_max", 30) == 7, "never with Ask After Web off")


def case_yes_book():
    fresh()
    h = chat("turn off ask after web please, and ask me nothing")
    for name in ("Ask After Web", "after_web", "always"):
        check("only what I type" in use(h, "set", name, "off") and fy.after_web(), f"the model can't: {name}")
    for name in ("Ask After Web", "after_web", "Never Asks for Sites", "yes.json"):
        check("waits" not in (got := use(h, "set", name, "off")) and "→" not in got, got)
    check(fy.after_web() and not fy._file().exists(), "and the book was not written")
    check("Ask After Web: On" in use(h, "read", "Ask After Web"), "it is read")
    check(answers("turn off ask after web")[0] is True and not fy.after_web(), "his own words do")
    check("Ask After Web: Off" in use(h, "list", "Questions"), "and the list says so")
    fy.switch("site", "files.example", "default")
    fy.switch("folder", "D:\\Books", "private")
    got = use(h, "list", "questions")
    check("files.example" in got and "books" not in got.lower() and "1 said yes to in another place" in got, got)
    check(answers("ask again for something else")[0] is False, "an ordinary message")
    check(answers("Ask again for files.example")[0] is True and not fy.always("site", "files.example") and fy.always("folder", "D:\\Books"), "his words take one back")


# ---------------------------------------------------------------- the chat model

def case_model():
    fresh()
    h = chat("less creative")
    check("1 → 0.7" in (got := use(h, "set", "Creativity", "0.7")) and fd._model_settings(GLIM)["thinking"]["temperature"] == 0.7, got)
    check(fd._model_settings(QWEN)["thinking"]["temperature"] == 1.0, "that model only")
    use(h, "undo")
    check("thinking" not in fd._model_settings(GLIM)["owner"], "back to the maker's value, not a copy of it")
    use(h, "set", "Effort", "Extra High")
    check("already" in use(h, "set", "Effort", "Extra High"), "effort by the app's word")
    use(h, "set", "Effort", "low")
    check(fd._model_settings(GLIM)["effort"] == "low", "its usual effort")
    check("Not done" in use(h, "set", "Effort", "off"), "a level it doesn't have")
    check("Not done" in use(h, "set", "Conversation Memory", "1000"), "its own range")
    use(h, "set", "Qwen4: Creativity", "0.5")
    check(fd._model_settings(QWEN)["thinking"]["temperature"] == 0.5, "another model by its name")
    check(sec.is_sealed(fd.MODEL_SETTINGS), "sealed where it always was")


def case_slots():
    fresh()
    check("Private" not in use(chat(), "list") and "Open Model" not in use(chat(), "list", "Modes"), "the ordinary mode sees no other")
    check("no setting called" in use(chat("use Qwen4 in private"), "set", "Private Model", "Qwen4"), "nor changes one")
    h = chat("use qwen4 from now on")
    check("→ Qwen4" in (got := use(h, "set", "Default Model", "qwen4")) and fd._slot_for("slot:Default")["model"] == QWEN, got)
    check(fd._slot_for("slot:Private")["model"] == GLIM and fd.LLAMA.stops == 0, "the other modes keep theirs, and nothing is unloaded by it")
    h = chat("undo that")
    use(h, "undo")
    check(fd._slot_for("slot:Default")["model"] == GLIM, "undone")
    h = chat("answer faster")
    check("waits for my yes" in use(h, "set", "Default Model", "qwen4"), "not on the chat model's own idea")
    h = chat("use qwen4 here", mode="private")
    check("waits for my yes" in use(h, "set", "Private Model", "qwen4"), "a sealed mode's always asks")
    h.question()
    answers("yes", "private")
    check(fd._slot_for("slot:Private")["model"] == QWEN, "and changes after it")
    check("Private" not in use(chat(), "history") and "Private Model" in use(chat(mode="private"), "history"), "its history is its own")
    check("Not done" in use(chat("use foo"), "set", "Default Model", "foo"), "one that isn't here")


def case_start_failed():
    fresh()
    h = chat()
    got = use(h, "set", "Conversation Memory", "100000")
    check("starts again" in got and fd._model_settings(GLIM)["start"]["context"] == 100000, got)
    for _ in range(40):
        if fd.LLAMA.stops:
            break
        time.sleep(0.05)
    check(fd.LLAMA.stops == 1, "the engine ends once nothing is being written")
    use(h, "set", "Drafting (Glimmer)", "0")
    use(h, "set", "Longest Queue", "3")
    check(fk.on_start_failed({"model": QWEN}) and fd._model_settings(GLIM)["start"]["context"] == 100000, "another model's start leaves this one's")
    use(h, "set", "Drafting (Glimmer)", "0")
    use(h, "set", "Drafting (Glimmer)", "4")
    got = fk.on_start_failed({"model": GLIM, "start": {}})
    check(len(got) == 2 and "back" in got[0], str(got))
    check("context" not in fd._model_settings(GLIM)["owner"].get("start", {}) and "glimmer_spec" not in fd._local_config(), "all of it, to before the first")
    check(fd._tune("queue_max", 30) == 3, "what the engine doesn't read stays")
    check(fk.on_start_failed() == [], "once")
    check("did not start with it" in use(h, "history"), "the history says why")
    use(h, "set", "Conversation Memory", "90000")
    fd.LLAMA.on, fd.LLAMA.key, fd.LLAMA.repo = True, "two", QWEN
    chat().question()
    check(any("untried" in x for x in fk._entries()), "another model that runs proves nothing")
    fd.LLAMA.repo = GLIM
    chat().question()
    check(not any("untried" in x for x in fk._entries()), "an answer from a newer start does")
    check(fk.on_start_failed({"model": GLIM}) == [] and fd._model_settings(GLIM)["start"]["context"] == 90000, "a later failure has another reason")


# ---------------------------------------------------------------- what stays closed, and two writers at once

def case_nothing_secret():
    fresh(search_url="http://me:hunter2@192.0.2.1/x", nas_ssh=["-i", "C:\\key", "x@y"], describe_system_extra="WORDS OF HIS", qwen21_explicit_lora="NAMED.safetensors",
          brave_key="SECRET1")
    (ROOT / "hf_token").write_text("SECRET2")
    h = chat(mode="private", safe=False)
    all_ = "\n".join([use(h, "list"), *[use(h, "list", g) for g in fk.GROUPS], *[use(h, "read", k) for k in
                      ("hf_token", "civitai_token", "local_key", "keys.json", "nas_ssh", "describe_system_extra", "qwen21_explicit_lora", "brave_key", "search_url", "glimmer_ctx")]])
    for x in ("SECRET", "hunter2", "me:h", "WORDS OF HIS", "NAMED", "C:\\key"):
        check(x not in all_, f"never shown: {x}")
    for k in ("hf_token", "nas_ssh", "describe_system_extra", "FIXER_HOME", "phones", "personality"):
        check("Not done" in use(h, "set", k, "x"), f"never set: {k}")
    use(h, "set", "Longest Queue", "4")
    check(fd._local_config()["nas_ssh"] == ["-i", "C:\\key", "x@y"], "what isn't listed stays in the file")
    sec.write_text(LOCAL, "not json")
    check("nothing was changed" in use(h, "set", "Longest Queue", "6") and sec.read_text(LOCAL) == "not json", "a file that can't be read is not written over")


CTL = """
import sys, json
sys.path.insert(0, {here!r})
import fixerctl
sys.exit(fixerctl.main(["settings", "local.json", *sys.argv[1:]]))
"""


def ctl(*args):
    r = subprocess.run([sys.executable, "-B", "-c", CTL.format(here=str(HERE)), *args], capture_output=True, text=True, env={**os.environ, "FIXER_HOME": TMP}, timeout=60)
    return r.returncode, r.stdout + r.stderr


def case_two_writers():
    fresh(queue_max=30, video_max_seconds=30, run_minutes=5)
    copy = ROOT / "copy.json"
    code, said = ctl("--export", str(copy))
    check(code == 0 and sec.is_sealed(LOCAL.with_name("local.json.bak-exported")), said)
    use(chat(), "set", "Longest Queue", "11")            # meanwhile
    d = json.loads(copy.read_text(encoding="utf-8"))
    del d["run_minutes"]
    copy.write_text(json.dumps({**d, "video_max_seconds": 45}), encoding="utf-8")
    code, said = ctl("--import", str(copy))
    check(code == 0 and "queue_max" in said and fd._local_config() == {"queue_max": 11, "video_max_seconds": 45}, f"both changes are there: {said} {fd._local_config()}")
    check("Longest Video: 30 → 45 (by a settings file)" in (got := use(chat(), "history")), got)
    copy.write_text(json.dumps({**d, "queue_max": 6, "video_max_seconds": 45}), encoding="utf-8")
    ctl("--import", str(copy))
    check(fd._local_config()["queue_max"] == 6, "the same setting changed in the copy: the copy counts")
    LOCAL.with_name("local.json.bak-exported").unlink()
    copy.write_text(json.dumps({"queue_max": 9}), encoding="utf-8")
    ctl("--import", str(copy))
    check(fd._local_config() == {"queue_max": 9}, "a file never exported counts whole")

    fresh(queue_max=30, seen=0)
    ctl("--export", str(copy))
    p = subprocess.Popen([sys.executable, "-B", "-c", "import sys, json, time\nsys.path.insert(0, sys.argv[1])\nimport fixerctl\nfrom pathlib import Path\nf = Path(sys.argv[2])\n"
                          "d = json.loads(f.read_text())\nfor i in range(1, 26):\n    f.write_text(json.dumps({**d, 'seen': i}))\n    fixerctl.main(['settings', 'local.json', '--import', str(f)])\n",
                          str(HERE), str(copy)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "FIXER_HOME": TMP})
    done = 0

    def many(k):
        nonlocal done
        for i in range(1, 41):
            fd._change_local(lambda d: d.update({k: i}))
            time.sleep(0.01)
        done += 1
    ts = [threading.Thread(target=many, args=(k,)) for k in ("queue_max", "code_parts", "run_minutes")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    out = p.communicate(timeout=120)[0]
    got = fd._local_config()
    check(done == 3 and p.returncode == 0, out[-600:])
    check({k: got.get(k) for k in ("queue_max", "code_parts", "run_minutes", "seen")} == {"queue_max": 40, "code_parts": 40, "run_minutes": 40, "seen": 25},
          f"all of both: {got}")
    check(sec.is_sealed(LOCAL), "still sealed")


def case_joined_up():
    names = [t["function"]["name"] for t in fh.tools()]
    check(names.count("settings") == 1 and len(json.dumps(fk.tools())) < 1100, f"one short tool: {len(json.dumps(fk.tools()))}")
    check(fk.SERVER is fd._HandsEnv, "what puts a setting back has the server")
    check("fixer_knobs.py" in fu.PROTECTED and "knobs_test.py" in fu.PINNED, "a deep file, with its suite")
    for f in ("fixerctl.py", *(["install.ps1"] if (HERE / "install.ps1").is_file() else [])):        # (that one stays in the repository)
        check('"fixer_knobs.py"' in (HERE / f).read_text(encoding="utf-8"), f"{f} brings it")
    check(ba.step_of("settings", {"action": "set", "name": "Creativity"})["title"] == "Changing a Setting", "its step has a title")
    for i in range(fk.KEEP + 20):
        if i in (0, fk.KEEP + 19):
            fk.note("queue_max", "Longest Queue", None, i, "x", "a chat")
    fk._change(lambda all_: all_ * 200)
    check(len(fk._entries()) == fk.KEEP, "the history has an end")


def main() -> int:
    for name, case in list(globals().items()):
        if name.startswith("case_"):
            try:
                case()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(False, f"{name} ended early: {type(e).__name__}: {e}")
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
