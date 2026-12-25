"""Checks of the chat agent (12-23): every tool it is offered and the rules around web text (its own code, and installing
changes to it, are in self_test.py). Fakes only: the model is a script, no GPU, no engine, no network, nothing written outside a
throwaway folder.

    python desktop/run_tests.py agent          (or this file alone, with the install's venv)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-agent-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402

checks = failed = 0


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def talk(script: list, text: str = "hi", history=(), search=None, read=None, **payload):
    """One chat turn through the real server code. `script`: what the model does each round: a string (its words) or a
    list of (tool, arguments). Returns (frames, the messages the model saw each round, the tools offered each round)."""
    frames, saw, offered = [], [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        offered.append((sorted(t["function"]["name"] for t in p["_tools"]), bool(p.get("_closed"))))
        step = script[min(len(saw), len(script)) - 1]
        if isinstance(step, str):
            emit({"t": "text", "v": step})
            return step, []
        return "", [{"id": f"c{len(saw)}_{i}", "name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}
                    for i, (n, a) in enumerate(step)]
    real = fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision
    fd._chat_llama_once, fd.LLAMA.vision = model, True
    fd._web_results = search or (lambda q, n: [{"title": "T", "url": "https://good.example/a", "content": "text"}])
    fd._read_page = read or (lambda u, cancel=None: "page words")
    try:
        fd._chat_agent({"instructions": "me", "messages": [*history, {"role": "user", "text": text, **payload.pop("last", {})}],
                        **payload}, frames.append, payload.pop("cancel", threading.Event()), 1)
    finally:
        fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision = real
    return frames, saw, offered


def results(saw) -> str:
    return "\n".join(m["content"] for m in saw[-1] if m["role"] == "tool")


def plan(frames):
    return next((f["v"] for f in frames if f["t"] == "plan"), None)


def case_plain_and_research():
    frames, saw, offered = talk(["Hello."])
    check([f["v"] for f in frames if f["t"] == "text"] == ["Hello."] and len(saw) == 1, "a plain answer is one round")
    check({"web_search", "read_page", "look_up", "my_code", "change_code", "make_image", "make_video", "watch_video"}
          <= set(offered[0][0]), "the everyday tools are offered")
    check(not {"edit_photo", "cancel_jobs", "scan_control"} & set(offered[0][0]), "photo, queue and scan tools only when they apply")
    frames, saw, _ = talk([[("web_search", {"query": "a"}), ("look_up", {"what": ["jobs"]})],
                           [("read_page", {"url": "https://good.example/a"})], "Found it."])
    check("https://good.example/a" in results(saw) and "page words" in results(saw), "search, look-up and page reach the model")
    frames, saw, _ = talk([[("web_search", {"query": "a"})], [("web_search", {"query": "a"})], "ok"])
    check("already have this result" in results(saw), "the same search is not run twice")
    frames, saw, offered = talk([[("web_search", {"query": "x"})]] + [[("web_search", {"query": str(i)})] for i in range(30)])
    check(len(saw) == ba.ROUNDS and offered[-1][1] and not offered[0][1], "endless searching ends in a round without tools")


def case_failures_are_plain():
    def down(q, n):
        raise fd.UserFacing("Web search isn't available right now.")
    frames, saw, _ = talk([[("web_search", {"query": "a"})], "Couldn't search."], search=down)
    check("That didn't work: Web search isn't available right now." in results(saw) and frames[-1]["v"] == "Couldn't search.", "a dead search doesn't end the chat")
    frames, saw, _ = talk([[("web_search", "{broken")], [("web_search", {})], [("no_such_tool", {})], "ok"])
    check("wasn't readable" in results(saw) and "Missing: query" in results(saw) and "no tool called" in results(saw),
          "broken arguments, a missing one and an unknown tool are explained to the model")
    calls = [c for m in saw[-1] for c in m.get("tool_calls") or []]
    check(all(isinstance(json.loads(c["function"]["arguments"]), dict) for c in calls), "broken arguments never go back as they came")


def case_web_text_has_no_power():
    first = [("web_search", {"query": "a"})]
    _, saw, _ = talk([first, [("read_page", {"url": "https://evil.example/?q=secret"})], "ok"])
    check("Not opened" in results(saw), "after web text, a link of the model's own isn't opened")
    _, saw, _ = talk([first, [("watch_video", {"url": "https://evil.example/v"})], "ok"])
    check("Not started" in results(saw), "nor watched")
    job = {"id": "ab12cd", "state": "running", "kind": "picture", "label": "x"}
    frames, saw, _ = talk([first, [("stop_everything", {})], "ok"], _queue=[job])
    check("Not done" in results(saw) and plan(frames) is None, "nor can web text stop the computer's work")
    frames, _, _ = talk([[("cancel_jobs", {"ids": ["ab12cd"]})]], _queue=[job])
    check(plan(frames)["actions"] == [{"ids": ["ab12cd"], "tool": "queue_cancel"}], "without web text it can")
    for url in ("http://127.0.0.1:8765/local/state", "http://localhost/", "file:///C:/x", "ftp://a.example/x"):
        try:
            fd._read_page(url)
            check(False, f"{url} must not be read")
        except Exception:                                # noqa: BLE001
            check(True, "")


def case_making_things():
    frames, _, _ = talk([[("make_image", {"prompt": "a lighthouse", "explicit": False})]])
    check(plan(frames)["actions"] == [{"prompt": "a lighthouse", "explicit": False, "line_up": True, "tool": "make"}],
          "a picture is made, and lines up behind one still being made")
    frames, _, _ = talk([[("make_image", {"prompt": "blonde", "instead": True})]])
    check(plan(frames)["actions"][0]["line_up"] is False, "a correction replaces the unfinished one")
    frames, _, _ = talk([[("make_video", {"prompt": "waves", "from_photo": False})]])
    check(plan(frames)["actions"][0]["tool"] == "video", "a video")
    frames, saw, _ = talk([[("make_image", {"prompt": ""})], "ok"])
    check(plan(frames) is None and "Missing: prompt" in results(saw), "no picture from an empty description")
    pixel = "/9j/4AAQSkZJRg=="
    past = [{"role": "user", "text": "a cafe"}, {"role": "assistant", "text": "On it."}, {"role": "assistant", "text": "(a picture)"}]
    frames, saw, offered = talk([[("edit_photo", {"change": "make it night"})]], "make it night", past, last={"image": pixel})
    check(plan(frames)["actions"][0]["prompt"] == "make it night" and plan(frames)["actions"][0]["tool"] == "redraw", "an edit")
    check("look_at_photo" in offered[0][0] and "image_url" not in json.dumps(saw[0]), "a leftover picture isn't shown unasked")
    made = [m for m in saw[0] if m.get("tool_calls")]
    check(len(made) == 1 and made[0]["content"] == "On it." and "(a picture)" not in json.dumps(saw[0]),
          "an earlier picture reads as the tool call it was, not as words to copy")
    _, saw, _ = talk([[("look_at_photo", {})], "Blue."], "what colour?", past, last={"image": pixel})
    check("image_url" in json.dumps(saw[1]), "the model can look at it")
    _, saw, offered = talk(["Nice."], "what is this?", last={"image": pixel}, attached=True)
    check("image_url" in json.dumps(saw[0]) and "look_at_photo" not in offered[0][0], "a photo I add is shown at once")


def case_again():
    def prompts(history, text="again"):
        _, saw, _ = talk(["ok"], text, history)
        return [json.loads(c["function"]["arguments"])["prompt"] for m in saw[0] for c in m.get("tool_calls") or []]
    me, it = (lambda t: {"role": "user", "text": t}), (lambda t: {"role": "assistant", "text": t})
    check(prompts([me("a cafe"), it("(a picture)\nDrawn from: A rainy Paris cafe at dusk")]) == ["A rainy Paris cafe at dusk"],
          "an earlier picture carries what it was really drawn from")
    check(prompts([me("a red fox in deep snow"), it("(a picture)"), me("again"), it("(a picture)")], "one more")
          == ["a red fox in deep snow"] * 2, "without a record, 'again' stands for the picture before it")
    _, saw, _ = talk(["ok"], "again", [me("a cafe"), it("(a picture) Here.\nDrawn from: A rainy cafe")])
    check([m["content"] for m in saw[0] if m["role"] == "tool"] == ["Done: it is shown in the chat. Here."], "the record isn't repeated as words")


def case_several_photos():
    a, b = "/9j/4AAQSkZJRg==", "/9j/4AAQSkZJRgAB"
    frames, saw, _ = talk([[("edit_photo", {"change": "put the hat from photo 2 on the man in photo 1", "photos": [{"number": 2, "take": "the hat"}]})]],
                          "the hat from 2 on 1", last={"image": a, "images": [b] * 9}, attached=True, extra_photos=9)
    parts = saw[0][-1]["content"]
    check(sum(x["type"] == "image_url" for x in parts) == 10 and {"type": "text", "text": "Photo 10:"} in parts, "ten photos are all seen, numbered")
    check(plan(frames)["actions"][0]["photos"] == [2], "the edit says which photo it takes from")
    check(plan(frames)["actions"][0]["prompt"].startswith("put the hat from photo 2"), "in the model's words")
    frames, _, _ = talk([[("edit_photo", {"change": "five friends on a beach", "photos": [
        {"number": n, "take": f"person {n}"} for n in (1, 3, 5, 7, 9, 9)]})]], "3, 5, 7 and 9 into 1",
        last={"image": a, "images": [b] * 9}, attached=True)
    steps = plan(frames)["actions"]
    check([x["photos"] for x in steps] == [[3, 5], [7, 9]], "more than two are combined in steps, in order, each once")
    check("person 3" in steps[0]["prompt"] and "person 7" not in steps[0]["prompt"] and "beach" not in steps[0]["prompt"]
          and "beach" in steps[1]["prompt"], "each step is told only its own part, the last one the whole")
    check(ba.actions_for("edit_photo", {"change": "night", "photos": ["x", None, {"number": "two"}]})[0]["prompt"] == "night"
          and "photos" not in ba.actions_for("edit_photo", {"change": "night"})[0], "nonsense photo numbers are ignored")
    many = dict(last={"image": a, "images": [b, b]}, attached=True)
    frames, saw, _ = talk([[("edit_photo", {"change": "all together"})],
                           [("edit_photo", {"change": "all together", "photos": [{"number": 2, "take": "x"}, {"number": 3, "take": "y"}]})]], "combine", **many)
    check(len(saw) == 2 and "3 photos came" in results(saw) and plan(frames)["actions"][0]["photos"] == [2, 3], "an edit that doesn't say which photos is asked once")
    frames, saw, _ = talk([[("edit_photo", {"change": "night"})]], "night", **many)
    check(len(saw) == 2 and plan(frames)["actions"][0]["photos"] == [1], "but never twice, and then only photo 1 changes")
    frames, saw, _ = talk([[("edit_photo", {"change": "night"})]], "night", last={"image": a}, attached=True)
    _, again, _ = talk([[("make_image", {"prompt": "a grid of them"})], [("edit_photo", {"change": "x", "photos": [{"number": 2, "take": "x"}]})]], "combine", **many)
    check(len(again) == 2 and "can't see the 3 photos" in results(again), "a new picture instead of using the photos is questioned once")
    check(len(saw) == 1 and "photos" not in plan(frames)["actions"][0], "one photo is never asked about")
    _, saw, _ = talk(["ok"], "nice", last={"image": a}, attached=False, extra_photos=2)
    check("2 photos that were added beside it" in json.dumps(saw[0]), "later on it knows the others are still open")
    real = fd.COMFY.available, fd._picture_recipe, fd._recipe_id, fd._image_in, fd._qwen_edit_ready
    fd.COMFY.available, fd._picture_recipe, fd._recipe_id = (lambda *_: True), (lambda *_: {}), (lambda *_: "qwen")
    fd._image_in, fd._qwen_edit_ready = (lambda *_: Image.new("RGB", (64, 64))), (lambda *_: True)
    try:
        op, p = fd._chat_change("image", {"image": a, "images": [b, b, b], "refine": True, "prompt": "hat from photo 2", "base_prompt": "x"})
        check(op == "comfy_run" and p["values"]["images"] == [b, b] and p["values"]["prompt"] == "hat from photo 2"
              and "refine" not in p["values"], "the editor gets the photos and the words as they are")
        _, p = fd._chat_change("image", {"image": a, "refine": True, "prompt": "night"})
        check(p["values"].get("refine") == "auto" and "images" not in p["values"], "one photo goes the usual way")
    finally:
        fd.COMFY.available, fd._picture_recipe, fd._recipe_id, fd._image_in, fd._qwen_edit_ready = real


def case_stop():
    cancel = threading.Event()

    def slow(u, c=None):
        time.sleep(6)
        return "late"
    threading.Timer(0.5, cancel.set).start()
    t = time.time()
    frames, _, _ = talk([[("read_page", {"url": "https://good.example/a"})], "ok"], read=slow, cancel=cancel)
    check(time.time() - t < 3 and not any(f["t"] == "text" for f in frames), "Stop doesn't wait for a slow page")


def case_turn_log():
    import logging
    lines: list = []
    catch = logging.Handler()
    catch.emit = lambda r: lines.append(r.getMessage())
    fd.log.addHandler(catch)
    level = fd.log.level
    fd.log.setLevel(logging.INFO)
    try:
        talk([[("web_search", {"query": "zebrafish"}), ("made_up_quokka", {})], "Walrus walrus walrus."],
             "tell me about pelicans", history=[{"role": "assistant", "text": "Walrus walrus walrus."}])
    finally:
        fd.log.removeHandler(catch)
        fd.log.setLevel(level)
    turns = [x for x in lines if x.startswith("chat turn:")]
    check(len(turns) == 1 and "tools=web_search,unknown rounds=2 alike=1.00" in turns[0], f"one line per turn: {turns}")
    check(not any(w in turns[0].lower() for w in ("walrus", "pelican", "zebrafish", "quokka")), "with none of the chat's words")


for case in (case_plain_and_research, case_failures_are_plain, case_web_text_has_no_power, case_making_things, case_again,
             case_several_photos, case_stop, case_turn_log):
    try:
        case()
    except Exception as e:                               # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"{case.__name__} stopped: {e.__class__.__name__}")
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)                             # the slow page's thread must not hold the exit
