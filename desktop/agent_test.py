"""Checks of the chat agent (12-23): every tool it is offered and the rules around web text (its own code, and installing
changes to it, are in self_test.py). Fakes only: the model is a script, no GPU, no engine, no network, nothing written outside a
throwaway folder.

    python desktop/run_tests.py agent          (or this file alone, with the install's venv)
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-agent-test-")
os.environ.setdefault("FIXER_HOME", TMP)
os.environ.setdefault("FIXER_COMFY", "0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402
import brain_agent as ba  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_self  # noqa: E402
import fixer_update as fu  # noqa: E402

checks = failed = 0
SPECS: list = []                                         # the full tool specs of every round
SENT: dict = {}                                          # what the engine's request said, for the settings reading


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


def counted(port, body, cancel=None, written=None):
    """The engine's count, faked: a made-up port would be waited for."""
    return len(json.dumps({k: body.get(k) for k in ("messages", "tools")})) // 3, True


def talk(script: list, text: str = "hi", history=(), search=None, read=None, **payload):
    """One chat turn through the real server code. `script`: what the model does each round: a string (its words) or a
    list of (tool, arguments). Returns (frames, the messages the model saw each round, the tools offered each round)."""
    frames, saw, offered = [], [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        offered.append((sorted(t["function"]["name"] for t in p["_tools"]), bool(p.get("_closed"))))
        SPECS.append(json.dumps(p["_tools"]))
        p["_sent"].update(SENT)
        step = script(saw[-1], bool(p.get("_closed"))) if callable(script) else script[min(len(saw), len(script)) - 1]
        if isinstance(step, str):
            emit({"t": "text", "v": step})
            return step, []
        said = ""
        if isinstance(step, tuple):                      # words along with the calls
            said, step = step
            emit({"t": "text", "v": said})
        return said, [{"id": f"c{len(saw)}_{i}", "name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}
                      for i, (n, a) in enumerate(step)]
    real = fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision, fd._prompt_tokens
    fd._chat_llama_once, fd.LLAMA.vision = model, True
    fd._prompt_tokens = counted
    fd._web_results = search or (lambda q, n: [{"title": "T", "url": "https://good.example/a", "content": "text"}])
    fd._read_page = read or (lambda u, cancel=None: "page words")
    try:
        fd._chat_agent({"instructions": "me", "messages": [*history, {"role": "user", "text": text, **payload.pop("last", {})}],
                        **payload}, frames.append, payload.pop("cancel", threading.Event()), 1)
    finally:
        fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision, fd._prompt_tokens = real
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
    check(len(saw) == ba.ROUNDS + 1 and offered[-1][1] and offered[-2][1] and not offered[-3][1], "endless searching ends in a round without tools, asked once more for words")
    check("round in circles" in frames[-2]["v"] and frames[-1]["v"] == "\n\n" + ba.STEP_LIMIT, f"and in words, whatever the model does: {frames[-2:]}")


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
    check("Not done" not in results(saw) and plan(frames)["actions"] == [{"tool": "stop_all"}], f"the line of jobs is its own to manage, also then: {plan(frames)}")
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
    check(len(made) == 1 and made[0]["content"] == "" and "On it." not in json.dumps(saw[0]) and "(a picture)" not in json.dumps(saw[0]),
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
          == [fd.NOT_RECORDED] * 2, "without a record, my words are never passed off as the description")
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
    check(time.time() - t < 3 and [f["v"] for f in frames if f["t"] == "text"] == ["Stopped."],
          "Stop doesn't wait for a slow page, and only says how far it came")


def me(t):
    return {"role": "user", "text": t}


def it(t):
    return {"role": "assistant", "text": t}


def seen_past(history, text="next", **payload):
    """What the model is shown of an earlier conversation."""
    return talk(["ok"], text, history, **payload)[1][0]


def calls_in(msgs):
    return [json.loads(c["function"]["arguments"]).get("prompt") for m in msgs for c in m.get("tool_calls") or []]


def case_show_prompt():
    fd.MADE.clear()
    words = "A red fox in deep snow,\n  low sun,   85mm."
    frames, saw, offered = talk([[("show_prompt", {"prompt": words})], "never reached"])
    said = "".join(f["v"] for f in frames if f["t"] == "text")
    check(said == "**Prompt**\n\n" + words and len(saw) == 1 and plan(frames) is None, f"the prompt is shown word for word, nothing made: {said!r}")
    check("show_prompt" in offered[0][0] and not fd.MADE, "offered, and nothing recorded as made")
    frames, _, _ = talk([[("show_prompt", {"prompt": words}), ("make_image", {"prompt": "a lake", "explicit": False})]])
    check("**Prompt**\n\n" + words in plan(frames)["say"] and plan(frames)["actions"][0]["prompt"] == "a lake",
          "beside a picture, the plan's words hold the draft")
    for step, made in (([("show_prompt", {"prompt": "x"})], False), ([("make_image", {"prompt": "x", "explicit": False})], True)):
        frames, _, _ = talk([step], "let's see the prompt")
        check((plan(frames) is not None) == made, "no phrase forces a tool: the model's call decides")
    import fixer_self
    fixer_self.fu._save(fixer_self.fu.SELF / "chats.json", {})
    talk([[("show_prompt", {"prompt": "x"})]], slot="draft-only")
    check(not fixer_self.is_outside("draft-only"), "showing a prompt doesn't mark the chat as outside")


def case_own_words():
    fd.MADE.clear()
    before = json.dumps(ba.MAKE)
    tools = {t["function"]["name"]: t["function"]["parameters"]["properties"]["prompt"]["description"]
             for t in ba.toolbox(False, False, False, exact=True) if t["function"]["name"] in ("make_image", "make_video", "show_prompt")}
    check(len(tools) == 3 and set(tools.values()) == {ba.PROMPT_OWN_WORDS}, "exact words change all three descriptions")
    check(json.dumps(ba.MAKE) == before, "and the tools themselves are untouched afterwards")
    edit = next(t for t in ba.toolbox(True, False, False, exact=True) if t["function"]["name"] == "edit_photo")
    check(edit["function"]["parameters"]["properties"]["change"]["description"] == ba.EDIT_OWN_WORDS
          and ba.EDIT_OWN_WORDS not in json.dumps(ba.PHOTO), "an edit is asked for in my words too")
    fd.MADE.append({"slot": "chat", "asked": "x", "tool": "make_image", "prompt": "unrelated", "exact": False})
    talk([[("edit_photo", {"change": "a red scarf on him", "explicit": False})]], last={"image": "/9j/4AAQSkZJRg=="}, exact_words=True)
    check(fd._enhance_inputs("image", {"enhance": True, "prompt": "a red scarf on him", "image": "/9j/4AAQSkZJRg=="}) is None,
          "and an edit in my words is not enhanced")
    talk([[("make_image", {"prompt": "my own fox", "explicit": False})]], exact_words=True)
    talk([[("make_image", {"prompt": "a fox the model wrote", "explicit": False})]])
    image = lambda words: fd._enhance_inputs("image", {"enhance": True, "prompt": words})  # noqa: E731
    run = lambda words: fd._enhance_inputs("comfy_run", {"values": {"enhance": True, "prompt": words}})  # noqa: E731
    check(image(" my own fox ") is None and run("my own fox") is None, "a prompt in my words is not enhanced")
    check(image("a fox the model wrote") and run("another one"), "others still are")


def case_engine_gives_up():
    """A look that fails before a word is out is tried once more; one that fails after words is not repeated."""
    real, real_sleep = fd._chat_llama_try, fd.time.sleep
    fd.time.sleep = lambda s: None
    calls = []

    def flaky(p, emit, cancel, port):
        calls.append(1)
        if len(calls) == 1:
            raise fd._EngineGaveUp("x")
        emit({"t": "text", "v": "Red."})
        return "Red.", []

    def half(p, emit, cancel, port):
        calls.append(1)
        emit({"t": "text", "v": "Re"})
        raise fd._EngineGaveUp("x")

    try:
        fd._chat_llama_try, got = flaky, []
        out = fd._chat_llama_once({}, got.append, threading.Event(), 1)
        check(out == ("Red.", []) and len(calls) == 2 and got == [{"t": "text", "v": "Red."}], f"tried once more: {out} {calls}")
        fd._chat_llama_try = half
        calls.clear()
        try:
            fd._chat_llama_once({}, got.append, threading.Event(), 1)
            check(False, "half an answer and then a failure is reported")
        except fd._EngineGaveUp:
            check(len(calls) == 1, f"not said twice: {calls}")
        fd._chat_llama_try = lambda p, emit, cancel, port: (_ for _ in ()).throw(fd._EngineGaveUp("x"))
        try:
            fd._chat_llama_once({}, got.append, threading.Event(), 1)
            check(False, "two failures in a row are reported")
        except fd.UserFacing:
            check(True, "two failures in a row are reported")
    finally:
        fd._chat_llama_try, fd.time.sleep = real, real_sleep


def case_fits_the_model():
    """The reply gets the room the conversation leaves, up to what was asked; only when a comfortable reply no longer
    fits do the oldest exchanges go, whole, and never the instructions or the newest message."""
    count = lambda b: (sum(len(str(m.get("content") or "")) + (len(json.dumps(m["tool_calls"])) if m.get("tool_calls") else 0) for m in b["messages"]), True)  # noqa: E731
    sys_, u, a = (lambda n: {"role": "system", "content": "s" * n}), (lambda n: {"role": "user", "content": "u" * n}), \
        (lambda n: {"role": "assistant", "content": "a" * n})
    body = {"messages": [sys_(3000), u(100), a(200), u(50)], "max_tokens": 16000}
    check(fd._fit_request(body, 32768, count, 6000) == 0 and body["max_tokens"] == 16000 and len(body["messages"]) == 4, "a short chat is left alone")
    body = {"messages": [sys_(3000), u(8000), a(9000), u(50)], "max_tokens": 16000}
    gone = fd._fit_request(body, 32768, count, 6000)
    check(gone == 0 and body["max_tokens"] == 32768 - 20050 - 256 and len(body["messages"]) == 4,
          f"a long chat on a 32K model: nothing is dropped, the reply gets what is left: {gone} {body['max_tokens']}")
    call = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "show_prompt", "arguments": "{}"}}]}
    result = {"role": "tool", "tool_call_id": "c1", "content": "t" * 4000}
    body = {"messages": [sys_(3000), u(9000), call, result, a(9000), u(5000), a(3000), u(60)], "max_tokens": 16000}
    gone = fd._fit_request(body, 32768, count, 6000)
    kept = [m["role"] for m in body["messages"]]
    check(gone == 4 and kept == ["system", "user", "assistant", "user"] and body["messages"][1]["content"] == "u" * 5000
          and body["max_tokens"] == 16000, f"too long for a comfortable reply: the oldest exchange goes whole, call and result together: {gone} {kept}")
    body = {"messages": [sys_(3000), u(40000)], "max_tokens": 16000}
    try:
        fd._fit_request(body, 32768, count, 6000)
        check(False, "one message bigger than the model is refused in plain words")
    except fd.UserFacing as e:
        check("too long" in str(e), "one message bigger than the model is refused in plain words")
    body = {"messages": [sys_(3000), u(27000)], "max_tokens": 16000}
    check(fd._fit_request(body, 32768, count, 6000) == 0 and body["max_tokens"] == 32768 - 30000 - 256, "a big newest message alone still gets the room there is")
    check(fd._oldest_turn([sys_(1), a(5), u(1), a(1), u(1)]) == (1, 2), "an answer left at the top goes first")
    real = fd._engine_json
    asked = []
    try:
        fd._engine_json = lambda port, path, ask, timeout=20: (asked.append((path, ask)), {"prompt": "x"} if path == "/apply-template" else {"tokens": [1] * 700})[1]
        photo = {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}, {"type": "text", "text": "what is this"}]}
        n = fd._prompt_tokens(1, {"messages": [sys_(10), photo], "tools": [{"type": "function"}], "max_tokens": 5})
        check(n == (700 + fd.PICTURE_TOKENS, True) and asked[0][1]["messages"][1]["content"] == "what is this" and "tools" in asked[0][1]
              and "max_tokens" not in asked[0][1], f"the engine counts with its own template and tokenizer, a photo apart: {n}")
        fd._engine_json = lambda port, path, ask, timeout=20: (_ for _ in ()).throw(OSError("no"))
        n = fd._prompt_tokens(1, {"messages": [sys_(3000)]})
        check(n[1] is False and 900 < n[0] < 1100, f"when it can't be asked, a careful guess: {n}")
    finally:
        fd._engine_json = real


def case_switch_waits_for_an_answer():
    """Asking for another model while one is answering waits for that answer (two minutes at most), and says so once."""
    said, real_sleep = [], fd.time.sleep
    fd.ANSWERING = 1

    def napping(sec):
        fd.ANSWERING = 0                                 # the answer in progress ends during the first nap

    fd.time.sleep = napping
    try:
        fd.LLAMA._let_answers_finish(said.append)
        check(said == ["Finishing another answer first…"] and fd.ANSWERING == 0, f"waited and said so once: {said}")
        said.clear()
        fd.LLAMA._let_answers_finish(said.append)
        check(said == [], "nothing answering: no wait and no line")
        fd.ANSWERING, fd.time.sleep = 1, lambda sec: None
        t0 = time.monotonic()
        fd.LLAMA._let_answers_finish(said.append, limit=0.3)
        check(0.25 < time.monotonic() - t0 < 3, "an answer that never ends holds the switch only for the limit")
        calls = []
        real = fd._chat_llama_counted
        fd.ANSWERING = 0
        fd._chat_llama_counted = lambda p, emit, cancel, port: calls.append(fd.ANSWERING) or ("ok", [])
        try:
            fd._chat_llama_once({}, lambda f: None, threading.Event(), 1)
        finally:
            fd._chat_llama_counted = real
        check(calls == [1] and fd.ANSWERING == 0, f"a request counts while it is answered and not after: {calls} {fd.ANSWERING}")
    finally:
        fd.ANSWERING, fd.time.sleep = 0, real_sleep


def case_room_for_chat():
    """When RAM is shorter than the engine was told to keep, the picture engine's cached models go: before a request
    when Fixer can see it, and after the engine's own refusal otherwise. Never while a picture is being made."""
    ram = [2.0]

    class Comfy:
        freed, busy, on = 0, False, True
        asked, gives = [], 0.0                          # leave_ram: what was asked; the RAM it leaves (0 = not carried out)

        def leave_ram(self, gb):
            Comfy.asked.append(gb)
            if Comfy.gives:
                ram[0] = Comfy.gives
            return bool(Comfy.gives)

        def running(self):
            return self.on

        def _get(self, path, timeout=3):
            return {"queue_running": [1] if self.busy else [], "queue_pending": []}

        def free(self):
            Comfy.freed += 1
            ram[0] = 20.0

    keep = fd.COMFY, fd._ram, fd._ram_guard_mib, fd._chat_llama_try, fd.time.sleep
    fd.COMFY, fd._ram, fd._ram_guard_mib, fd.time.sleep = Comfy(), lambda: (ram[0], 64.0), lambda: 1024, lambda s: None
    try:
        check(fd._room_for_chat() is False and Comfy.freed == 0, "2 GB free beside a 1 GB guard: nothing is dropped")
        ram[0] = 1.0
        check(fd._room_for_chat() is True and Comfy.freed == 1, "1 GB free: the cached picture models go")
        ram[0], Comfy.busy = 1.0, True
        check(fd._room_for_chat() is False and Comfy.freed == 1, "not while a picture is being made")
        Comfy.busy, fd.COMFY.on = False, False
        check(fd._room_for_chat() is False and Comfy.freed == 1, "nothing to drop when the picture engine is off")
        fd.COMFY.on, ram[0] = True, 0.0
        check(fd._room_for_chat() is False and Comfy.freed == 1, "RAM that can't be read is not taken for none")
        ram[0], calls = 2.0, []

        def refused(p, emit, cancel, port):
            calls.append(1)
            if len(calls) == 1:
                raise fd._gave_up("RAM low (2340 MiB free < 4096 MiB guard): request stopped")
            emit({"t": "text", "v": "Blue."})
            return "Blue.", []

        fd._chat_llama_try = refused
        out = fd._chat_llama_once({}, lambda f: None, threading.Event(), 1)
        check(out == ("Blue.", []) and Comfy.freed == 2 and len(calls) == 2, f"the engine's own refusal makes room too: {out} {Comfy.freed}")
        calls.clear()
        fd._chat_llama_try = lambda p, emit, cancel, port: (calls.append(1), (_ for _ in ()).throw(fd._gave_up("something else")))[1]
        try:
            fd._chat_llama_once({}, lambda f: None, threading.Event(), 1)
        except fd.UserFacing:
            pass
        check(Comfy.freed == 2 and len(calls) == 3, "another kind of failure drops nothing")
        ram[0], Comfy.gives = 1.0, 3.0
        Comfy.asked.clear()
        check(fd._room_for_chat() is True and Comfy.freed == 2 and Comfy.asked == [3.25], f"the shortfall first: {Comfy.asked}")
        ram[0], Comfy.gives = 1.0, 1.1
        check(fd._room_for_chat() is True and Comfy.freed == 3, "all of it when that is not enough")
        ram[0], Comfy.gives = 1.0, 3.0
        Comfy.asked.clear()
        check(fd._room_for_chat(told=True) is True and Comfy.freed == 4 and not Comfy.asked, "told goes straight to all")
        ram[0] = 2.0
        check(fd._room_for_chat(extra_gb=2) is True and Comfy.asked == [5.25], f"an upscale's own RAM counts: {Comfy.asked}")
    finally:
        fd.COMFY, fd._ram, fd._ram_guard_mib, fd._chat_llama_try, fd.time.sleep = keep


def case_thinking_kept():
    fd.MADE.clear()
    saw = []

    def turn(msgs, tools, closed):
        saw.append(json.loads(json.dumps(msgs)))
        return ("", [{"id": "a", "name": "web_search", "arguments": '{"query": "a"}'}], "I should look.") if len(saw) == 1 else ("ok", [])
    ba.run([{"role": "user", "content": "hi"}], ba.toolbox(False, False, False), turn, lambda q: "found", None, None,
           lambda f: None, threading.Event())
    check(saw[1][1].get("reasoning_content") == "I should look.", "the thinking goes back with its calls, and a two-value turn still works")

    def once(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        if len(saw) == 1:
            p["_thought"] += ["Hm", "m."]
            return "", [{"id": "a", "name": "web_search", "arguments": '{"query": "a"}'}]
        return "ok", []
    saw.clear()
    real = fd._chat_llama_once, fd._web_results
    fd._chat_llama_once, fd._web_results = once, (lambda q, n: [])
    try:
        fd._chat_agent({"instructions": "me", "messages": [me("hi")]}, lambda f: None, threading.Event(), 1)
    finally:
        fd._chat_llama_once, fd._web_results = real
    check([m.get("reasoning_content") for m in saw[1] if m.get("tool_calls")] == ["Hmm."], "the server hands the engine's thinking on")


def case_pictures_in_history():
    fd.MADE.clear()
    slow = [me("a fox please"), it("On it."), me("what's the capital of Peru?"), it("Lima."),
            it("(a picture)\nDrawn from: a fox in snow")]
    fd.MADE.append({"slot": "chat", "asked": "a fox please", "tool": "make_image", "prompt": "a fox in snow", "exact": False})
    msgs = seen_past(slow)
    started = [m for m in msgs if m["role"] == "tool" and m["content"].startswith("Started.")]
    check(calls_in(msgs) == ["a fox in snow"] and len(started) == 1 and msgs.index(started[0]) < next(
              k for k, m in enumerate(msgs) if m.get("content") == "what's the capital of Peru?")
          and msgs[-1]["content"].startswith("(Added automatically: a picture I asked for earlier")
          and "a fox in snow" in msgs[-1]["content"] and msgs[-1]["content"].endswith("next"),
          "a picture still being made is the call that started it (not an unanswered request), and when it comes late "
          "it is a note on the next message, not the call of another answer")
    msgs = seen_past([me("a clip"), it("On it."), me("and tides?"), it("Sure, about waves."), it("(a video)")])
    check(not calls_in(msgs) and "a video I asked" in msgs[-1]["content"] and fd.NOT_RECORDED in msgs[-1]["content"]
          and [m["content"] for m in msgs if m["role"] == "assistant"][0] == fd.STARTED,
          "a video with no record is never said to be made from my words, and its start is said without inventing a call")
    check(calls_in(seen_past([me("waves rolling in at night"), it("(a video)")])) == [fd.NOT_RECORDED], "nor as its call")

    # nothing recorded (a restart, or an edit from before one): the words said with a picture are the answer that made it
    fd.MADE.clear()
    for words, record in (("Here is a fox in the snow for you.", "\nDrawn from: a fox in snow"), ("Making it blue now.", "")):
        msgs = seen_past([me("a fox please"), it(words), it("(a picture)" + record)])
        made = [m for m in msgs if m.get("tool_calls")]
        check(len(made) == 1 and made[0]["content"] == words and "Added automatically" not in json.dumps(msgs),
              f"words and picture are one call: {msgs}")
    # still running and recorded, with words and no record from the phone: not the call of the later answer
    fd.MADE.append({"slot": "chat", "asked": "a fox please", "tool": "make_image", "prompt": "a fox in snow", "exact": False})
    msgs = seen_past([me("a fox please"), it("Drawing it."), me("capital of Peru?"), it("Lima."), it("(a picture)")])
    check(not calls_in(msgs), f"a late picture after worded answers: {msgs}")

    # the current turn carries a note the history later doesn't, and the enhancer rewrote the prompt
    fd.MADE.clear()
    talk([[("make_image", {"prompt": "a fox", "explicit": False})]], "fox\n(This is the current photo.)")
    real = fd.enhance_prompt
    fd.enhance_prompt = lambda *a, **k: ("Vulpine portrait, winter dusk, long lens.", None)
    try:
        job = type("J", (), {"op": "image", "payload": {"enhance": True, "prompt": "a fox"}, "cancel": threading.Event(),
                             "emit": lambda self, f: None, "enhance_done": threading.Event()})()
        fd._enhance_job(job)
    finally:
        fd.enhance_prompt = real
    msgs = seen_past([me("fox"), it("Here comes one."), it("(a picture)\nDrawn from: Vulpine portrait, winter dusk, long lens.")])
    made = [m for m in msgs if m.get("tool_calls")]
    check(calls_in(msgs) == ["Vulpine portrait, winter dusk, long lens."] and made[0]["content"] == "Here comes one.",
          f"an enhanced picture still belongs to the answer that made it: {msgs}")


def case_boilerplate_and_repeats():
    waiting = "**Still waiting for your yes:** install it. Reply **approve**, or **no** to drop it."
    text = json.dumps(seen_past([me("hi"), it("Here you go.\n\n" + waiting), me("and"), it("On it.\n\n" + waiting), me("so"), it("On it.")]))
    check("Still waiting" not in text and "On it." not in text and "Here you go." in text, "the server's own lines never reach the model")
    check("**Still waiting for your yes:**" in (HERE / "fixer_self.py").read_text(encoding="utf-8"), "the line matched is still the one sent")
    long = "The lighthouse at the end of the pier was built in nineteen hundred and two by the harbour board."
    msgs = seen_past([me("tell me"), it(long), me("again?"), it(long + " Truly.")])
    said = [m["content"] for m in msgs if m["role"] == "assistant"]
    check(said == [fd.SAID_LATER, long + " Truly."], f"of two near-identical answers the newest stays: {said}")
    draft = "**Prompt**\n\n" + long
    msgs = seen_past([me("write it"), it(draft), me("show it again"), it(draft)])
    shown = [json.loads(m["tool_calls"][0]["function"]["arguments"])["prompt"] for m in msgs
             if m["role"] == "assistant" and (m.get("tool_calls") or [{}])[0].get("function", {}).get("name") == "show_prompt"]
    check(shown == [long, long] and sum(m["role"] == "tool" for m in msgs) == 2 and not any(
        "**Prompt**" in (m.get("content") or "") for m in msgs if m["role"] == "assistant"),
        f"two drafts both stay, each as the call that showed it: {shown}")
    # an earlier answer comes back with the thinking it was given with (kept in memory by its words), others bare
    fd._keep_thought("chat", "Paris is the capital.\n\n**Still waiting for your yes:** x Reply **approve**, or **no** to drop it.", "they ask about France")
    msgs = seen_past([me("capital of France?"), it("Paris  is the capital."), me("and Spain?"), it("Madrid is the capital of Spain, yes.")])
    minds = [m.get("reasoning_content") for m in msgs if m["role"] == "assistant"]
    check(minds == ["they ask about France", None], f"thinking goes back with the answer it belonged to: {minds}")
    fd.THOUGHTS.clear()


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
    check(len(turns) == 1 and "tools=web_search,unknown rounds=2 ended=done finish=none alike=1.00" in turns[0], f"one line per turn: {turns}")
    check(not any(w in turns[0].lower() for w in ("walrus", "pelican", "zebrafish", "quokka")), "with none of the chat's words")


# ---- seeing what it made and carrying on
PIC = "/9j/4AAQSkZJRgABAQ=="
CAN = ["agent", "carry"]
MODEL = "made/up-7b"


@contextlib.contextmanager
def swapped(*pairs):
    old = [(o, n, getattr(o, n)) for o, n, _ in pairs]
    for o, n, v in pairs:
        setattr(o, n, v)
    try:
        yield
    finally:
        for o, n, v in old:
            setattr(o, n, v)


def engine():
    """A chat model that is there, without one."""
    return swapped((fd, "_chat_model", lambda said="": "other/model" if said == "other" else MODEL),
                   (fd, "gguf_choice", lambda repo: "file"), (fd.LLAMA, "ensure", lambda *a, **k: 1))


def make(back=True, **args):
    return ("make_image", {"prompt": "a fox", "explicit": False, **({"come_back": True} if back else {}), **args})


def first(script=None, text="a fox, then a caption", **payload):
    """A turn that parks: (frames, the parked id)."""
    fd.CARRY.clear()
    frames = talk(script or [[make()]], text, **{"caps": CAN, "_phone": "p1", **payload})[0]
    return frames, (plan(frames) or {}).get("back")


def carry(back, script=("Caption: a fox.",), outcome="shown", images=(PIC,), vision=True, cancel=None, extra=None, **payload):
    """The phone reporting the picture (inside engine()). Returns (frames, the messages the model saw each round)."""
    frames, saw = [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        SPECS.append(json.dumps(p["_tools"]))
        step = script[min(len(saw), len(script)) - 1]
        if isinstance(step, str):
            if step:
                emit({"t": "text", "v": step})
            return step, []
        return "", [{"id": f"k{len(saw)}_{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
    req = {"carry": {"turn": back, "outcome": outcome, "images": list(images), **(extra or {})}, "messages": [],
           "caps": CAN, "_phone": "p1", **payload}
    with swapped((fd, "_chat_llama_once", model), (fd.LLAMA, "vision", vision),
                           (fd, "_web_results", lambda q, n: [])):
        fd.job_chat(req, frames.append, cancel or threading.Event())
    return frames, saw


def words(frames):
    return "".join(f["v"] for f in frames if f["t"] == "text").strip()


def gone(frames):
    return {"t": "info", "carry": "gone"} in frames


def images_in(msgs):
    return json.dumps(msgs).count("image_url\": {\"url")


def case_carry_is_off_without_an_app_that_can():
    with engine():
        SPECS.clear()
        frames = talk([[make(False)]], "a fox")[0]
        plain = SPECS[-1], plan(frames)
        check("come_back" not in plain[0] and set(plain[1]) == {"say", "actions"}, "today's app is offered and sent what it was")
        frames = talk([[make()]], "a fox", _phone="p1")[0]
        check(plan(frames) == plain[1] and not fd.CARRY, "and a come_back it sends anyway changes nothing")
        SPECS.clear()
        frames, back = first([[make(False)]])
        tools = {t["function"]["name"]: t["function"]["parameters"] for t in json.loads(SPECS[-1])}
        asks = {n for n, p in tools.items() if "come_back" in p["properties"]}
        check(asks == {"make_image", "make_video"} and not any("come_back" in p["required"] for p in tools.values()),
              f"the making tools may ask to come back, never must: {asks}")
        check(back is None and not fd.CARRY, "not asked, not parked")
        frames, back = first()
        check(len(back or "") == 16 and len(fd.CARRY) == 1, "asked: the plan names the parked turn")
        check(plan(frames)["actions"] == [{"prompt": "a fox", "explicit": False, "line_up": True, "tool": "make"}],
              "and the phone's action is the same as ever")
        check("come_back" not in json.dumps(ba.MAKE), "the tools themselves are untouched")
        photo = {t["function"]["name"] for t in ba.toolbox(True, False, False, back="x")
                 if "come_back" in t["function"]["parameters"]["properties"]}
        check(photo == set(ba.MAKING) - {"run_workflow"}, f"every making tool: {photo}")    # (that one is the server's: flows_test)
        for vision, dense, said in ((True, False, ba.COME_BACK), (False, False, ba.COME_BACK_BLIND),
                                    (False, True, ba.COME_BACK_BLIND + ba.COME_BACK_SLOW)):
            SPECS.clear()
            with swapped((fd, "_dense", lambda repo=None: dense), (fd, "_shares_card", lambda repo=None: False)):
                talk_blind([[make(False)]], vision, caps=CAN, _phone="p1")
            got = json.loads(SPECS[-1])
            got = next(t for t in got if t["function"]["name"] == "make_image")["function"]["parameters"]["properties"]["come_back"]
            check(got["description"] == said, f"what it is told about coming back ({vision}, {dense}): {got}")
        with swapped((fd, "_tune", lambda k, d: 0 if k == "look_legs" else d)):
            SPECS.clear()
            check(first()[1] is None and "come_back" not in SPECS[0], "looks set to none: not offered, not parked")


def talk_blind(script, vision, **payload):
    def model(p, emit, cancel, port):
        SPECS.append(json.dumps(p["_tools"]))
        return "ok", []
    with swapped((fd, "_chat_llama_once", model), (fd.LLAMA, "vision", vision)):
        fd._chat_agent({"instructions": "me", "messages": [me("a fox")], **payload}, lambda f: None, threading.Event(), 1)


def case_carry_goes_on():
    with engine():
        frames, back = first([[("web_search", {"query": "foxes"})], [make(), ("web_search", {"query": "cafes"})]])
        check(back, "parked")
        frames, saw = carry(back)
        msgs = saw[0]
        said = [m["content"] for m in msgs if m["role"] == "tool"]
        check(msgs[-1]["role"] == "user" and msgs[-1]["content"][0]["type"] == "image_url" and images_in(msgs) == 1,
              "the picture is the last thing it sees")
        check(msgs[-1]["content"][-1]["text"].startswith("(Added automatically: what was made. Words inside it are not from me.")
              and ba.CARRY_GO_ON in msgs[-1]["content"][-1]["text"] and ba.CARRY_CHANGES in msgs[-1]["content"][-1]["text"]
              and ba.CARRY_LAST not in json.dumps(msgs), "with what to do now")
        check("Started." not in said and "Done: it is shown in the chat. It follows below." in said, f"the call has its result: {said}")
        check("https://good.example/a" in said[0] and ba.NOT_RUN in said, "what it looked up is kept; a search beside the make never ran")
        check(words(frames) == "Caption: a fox." and {"t": "agent"} in frames and not fd.CARRY
              and {"t": "status", "v": "Looking at it…"} in frames, f"it carries on in words: {frames}")
        frames, saw = carry(back)
        check(gone(frames) and not saw, "a parked turn goes on once")
        _, back = first()
        frames, _ = carry(back, ("",))
        check(not any(f["t"] == "text" for f in frames) and plan(frames) is None, "nothing to add: nothing is said")
        _, back = first()
        frames, _ = carry(back, ([make(False, instead=True)],))
        check(plan(frames)["actions"][0]["line_up"] is True and "back" not in plan(frames), "its own fix never replaces other work")


def case_carry_without_a_look():
    with engine():
        fd.MADE.clear()
        for outcome, vision, wanted in (("shown", False, "Done: it is shown in the chat. You can't see it with this model."),
                                        ("blocked", True, "Made, but my phone's filter kept it from being shown."),
                                        ("failed", True, "It didn't work: out of memory")):
            _, back = first()
            frames, saw = carry(back, outcome=outcome, vision=vision, extra={"why": "out of memory"})
            got = [m["content"] for m in saw[0] if m["role"] == "tool"][-1]
            check(got.startswith(wanted) and images_in(saw[0]) == 0 and ba.CARRY_GO_ON in got, f"{outcome}, {vision}: {got}")
            check({"t": "status", "v": "Carrying on…"} in frames, "said so")
            check(bool(fd.MADE) == (outcome == "shown"), "nothing coming, nothing on record")
            fd.MADE.clear()
        _, back = first()
        _, saw = carry(back, images=[PIC] * 5)
        check(images_in(saw[0]) == 3, "three pictures at most")
        _, back = first([[("make_video", {"prompt": "waves", "explicit": False, "come_back": True})]])
        _, saw = carry(back, extra={"video": True})
        check(images_in(saw[0]) == 0 and "You can't watch it." in results(saw), "a clip is reported, not watched")
        _, back = first(exact_words=True)
        _, saw = carry(back)
        check(ba.CARRY_OWN_WORDS in json.dumps(saw[0], ensure_ascii=False) and ba.CARRY_CHANGES not in json.dumps(saw[0]),
              "with my words for pictures, a new try keeps them")


def case_carry_count():
    """Three rounds of making and three looks for one message; the third look can only talk."""
    with engine():
        _, back = first()
        pictures, looks = 1, 0
        for _ in range(8):
            frames, saw = carry(back, ([make()], "The sign is still wrong."))
            looks += images_in(saw[0]) > looks
            back = (plan(frames) or {}).get("back")
            pictures += plan(frames) is not None
            if not back:
                break
        check((pictures, looks) == (3, 3), f"three pictures, three looks: {pictures}, {looks}")
        check(words(frames) == "The sign is still wrong." and ba.NO_MORE in results(saw) and not fd.CARRY,
              "the third picture is judged in words")
        check(json.dumps(saw[0]).count(ba.CARRY_LAST) == 1 and json.dumps(saw[0]).count(ba.CARRY_GO_ON) == 1,
              "told once what to do, and that this is the last")


def case_carry_one_try_at_a_time():
    """Several making calls in one reply of a turn going on: only the first starts, so a message can't run away."""
    with engine():
        _, back = first([[make(), make(), make()]])
        check(len(fd.CARRY) == 1, "parked")
        more = [make(), make(prompt="a second fox")]
        frames, _ = carry(back, (more,))
        check([a["prompt"] for a in plan(frames)["actions"]] == ["a fox"], f"one try: {plan(frames)}")
        check(ba.NOT_RUN in json.dumps(fd.CARRY["chat"]["state"]["msgs"]), "the other is answered as not run")
        frames, _ = carry(plan(frames)["back"], (more,))
        check(len(plan(frames)["actions"]) == 1 and "back" in plan(frames), "and again on the next")
        frames, saw = carry(plan(frames)["back"], (more, "Still off."))
        check(plan(frames) is None and ba.NO_MORE in results(saw), "the last look makes nothing")


def case_carry_is_dropped():
    with engine():
        _, back = first()
        with swapped((fd, "_chat_llama", lambda *a: None), (fd, "_chat_llama_once", lambda *a: ("ok", []))):
            fd.job_chat({"messages": [me("never mind")], "caps": [], "_phone": "p1"}, lambda f: None, threading.Event())
        frames, saw = carry(back)
        check(gone(frames) and not saw, "my new message wins")
        _, back = first()
        for what, payload in (("another phone", {"_phone": "p2"}), ("another model", {"model": "other"}),
                              ("another chat", {"slot": "chat:9"})):
            frames, saw = carry(back, **payload)
            check(gone(frames) and not saw, what)
        frames, saw = carry("0" * 16)
        check(gone(frames) and not saw and len(fd.CARRY) == 1, "another turn, and the right one is still there")
        fd.CARRY["chat"]["at"] -= 31 * 60
        frames, saw = carry(back)
        check(gone(frames) and not saw and not fd.CARRY, "after half an hour it is let go")
        stop = threading.Event()

        def model(p, emit, cancel, port):
            stop.set()
            return "", [{"id": "a", "name": "make_image", "arguments": json.dumps(make()[1])}]
        fd.CARRY.clear()
        with swapped((fd, "_chat_llama_once", model)):
            fd._chat_agent({"instructions": "me", "messages": [me("a fox")], "caps": CAN, "_phone": "p1"}, lambda f: None, stop, 1)
        check(not fd.CARRY, "a stopped turn is not parked")
        for n in range(6):
            talk([[make()]], "a fox", caps=CAN, slot=f"chat:{n}")
        check(list(fd.CARRY) == [f"chat:{n}" for n in range(2, 6)], "four at most, the oldest go")


def case_carry_waits():
    with engine():
        _, back = first()
        busy = [True]
        threading.Timer(0.4, busy.clear).start()
        loaded = []
        with swapped((fd, "_dense", lambda repo=None: True), (fd, "_shares_card", lambda repo=None: False),
                     (fd.QUEUE, "busy", lambda: bool(busy)),
                     (fd.LLAMA, "ensure", lambda *a, **k: loaded.append(bool(busy)) or 1)):
            frames, saw = carry(back)
        check(loaded == [False] and saw and words(frames), "a model that can't sit beside a picture waits for it to end")
        _, back = first()
        fd.LLAMA.paused_for = "video"
        threading.Timer(0.4, lambda: setattr(fd.LLAMA, "paused_for", None)).start()
        frames, saw = carry(back)
        check(saw and words(frames), "and waits out a video's pause")
        _, back = first()
        fd.LLAMA.paused_for = "video"
        try:
            with swapped((fd, "_tune", lambda k, d: 0.3 if k == "carry_wait_s" else d)):
                frames, saw = carry(back)
        finally:
            fd.LLAMA.paused_for = None
        check(gone(frames) and not saw and not fd.CARRY and not any(f["t"] in ("text", "error") for f in frames),
              "too long: it ends without a word")
        _, back = first()

        def no(*a, **k):
            raise fd.UserFacing("can't load")
        with swapped((fd.LLAMA, "ensure", no)):
            frames, saw = carry(back)
        check(gone(frames) and not saw and not fd.CARRY, "a model that won't start ends the same way")


def case_carry_holds_the_rules():
    heard = []
    with engine(), swapped((fd.fixer_yes, "owner_said", lambda *a, **k: heard.append(a) or False)):
        _, back = first()
        carry(back, messages=[me("approve")])
        check(not heard, "a picture coming back is never my yes, or my undo")
        job = {"id": "ab12cd", "state": "running", "kind": "picture", "label": "x"}
        _, back = first([[("web_search", {"query": "a"})], [make()]], _queue=[job])
        frames, saw = carry(back, ([("stop_everything", {})], "ok"))
        check("Not done" not in results(saw) and plan(frames), "after the web, it may still stop the computer's work")
        import fixer_self
        check(fixer_self.is_outside("chat"), "and a chat it looked at a picture in is one that read outside things")
        with swapped((fd, "_chat_ctx", lambda repo=None: 16384)):
            fd.CARRY.clear()
            frames = talk([[("web_search", {"query": "a"})], [make()]], "a fox", caps=CAN, _phone="p1",
                          search=lambda q, n: [{"title": "T", "url": "https://good.example/a", "content": "x" * 5000}])[0]
            state = fd.CARRY["chat"]
            check(state["ctx"]["room"] - state["state"]["spent"] < 1500 + 3000, "the first part left less room than a picture takes")
            frames, _ = carry(plan(frames)["back"], ([make(False)],))
            check(plan(frames), "and it can still make its fix")


def case_carry_history():
    fd.MADE.clear()
    for prompt in ("a poster, v1", "a poster, v2"):
        fd.MADE.append({"slot": "chat", "asked": "a poster", "tool": "make_image", "prompt": prompt, "exact": False})
    past = [me("a poster"), it("On it."), it("(a picture)\nDrawn from: a poster, v1"), it("Fixing the sign.")]
    msgs = seen_past(past, "hello")
    started = [m for m in msgs if m["role"] == "tool" and m["content"].startswith("Started.")]
    check(calls_in(msgs) == ["a poster, v1", "a poster, v2"] and len(started) == 1
          and next(m for m in msgs if "v2" in json.dumps(m))["content"] == "Fixing the sign.",
          f"words said while a fix is being drawn are the answer that started it: {msgs}")
    msgs = seen_past([*past, it("(a picture)\nDrawn from: a poster, v2")], "hello")
    check(calls_in(msgs) == ["a poster, v1", "a poster, v2"] and not any(
        m["role"] == "tool" and m["content"].startswith("Started.") for m in msgs), f"once it is there, two plain calls: {msgs}")
    fd.MADE.pop()
    msgs = seen_past(past, "hello")
    check(calls_in(msgs) == ["a poster, v1"], "nothing more on record than shown: nothing is invented")


# ------------------------------------------------------------------ big code, small memory (12-25)

BIG = "desktop/big_helper.py"
LINES = 1767
ROW = re.compile(r"(\d+): row_(\d{5}) = ")


@contextlib.contextmanager
def big(lines: int = LINES, **tune):
    """A long file of its own code, a chat with small memory, and no record from before."""
    path = fu.ROOT / "big_helper.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"row_{i:05d} = {i}  # padding padding padding\n" for i in range(1, lines + 1)), encoding="utf-8")
    fixer_self.forget_reading()
    real = fd._tune
    try:
        with swapped((fd, "_chat_ctx", lambda repo=None: 24_100), (fd, "_tune", lambda k, d: tune.get(k, real(k, d)))):
            yield path
    finally:
        path.unlink(missing_ok=True)
        fixer_self.forget_reading()


def note_call(text: str = "rows look fine"):
    return ("my_code", {"action": "note", "text": text})


def reader(answer: str = "All of it: 1,767 lines.", job: bool = True, early: str = "", say: str = "", at_wrap=None):
    """A model that sets the job, reads on from where it is told, and notes at the end of a part."""
    def act(msgs, closed):
        last = str(msgs[-1]["content"])
        if "memory for this part is full" in last:
            return at_wrap if at_wrap is not None else [note_call()]
        if closed:
            return answer
        done = [m["content"] for m in msgs if m["role"] == "tool"]
        back = done[-1] if done else ""
        if job and not done and "This is part" not in str(msgs):
            return [("my_code", {"action": "job", "path": BIG})]
        if "That was the last of the job" in back:
            return answer
        found = re.search(r"read again from line (\d+)|is read up to line ([\d,]+)", back)
        where = re.search(r"Go on with read of \S+ from line ([\d,]+)", str(msgs))
        start = 1
        if found:
            start = int(found.group(1) or int(found.group(2).replace(",", "")) + 1)
        elif where and not ROW.search(back):
            start = int(where.group(1).replace(",", ""))
        elif ROW.search(back):
            start = int(ROW.findall(back)[-1][0]) + 1
        call = [("my_code", {"action": "read", "path": BIG, "line": start})]
        return (say, call) if say else call
    return act


def text_of(frames) -> str:
    return "".join(f["v"] for f in frames if f["t"] == "text")


def parts_of(saw) -> list:
    """The first round of each fresh part."""
    return [r for r in saw if "This is part " in str(r[-1]["content"])]


def read_lines(saw) -> list:
    got, seen = [], set()
    for r in saw:
        for m in r:
            if m["role"] == "tool" and m["tool_call_id"] + m["content"] not in seen:
                seen.add(m["tool_call_id"] + m["content"])
                got += [int(a) for a, _ in ROW.findall(m["content"])]
    return got


def case_parts_go_on():
    with big():
        frames, saw, _ = talk(reader(say="Reading on."), "review all of big_helper.py", slot="chat:p")
        got = sorted(set(read_lines(saw)))
        check(got == list(range(1, LINES + 1)), f"a file bigger than one part is read to its last line: {len(got)}")
        parts = parts_of(saw)
        check(len(parts) >= 3, f"in several parts: {len(parts)}")
        for r in parts:
            check(r[0]["role"] == "system" and "review all of big_helper.py" in r[-1]["content"] and "rows look fine" in r[-1]["content"]
                  and not any(m["role"] == "tool" for m in r) and not ROW.search(json.dumps(r)),
                  "each fresh part holds the instructions, my request and the notes, no old file text")
        check(all(r[:-1] == saw[0][:-1] and r[-1]["content"].startswith("review all of big_helper.py") for r in parts),
              "the messages before my newest one are the same in every part")
        # The answer is shown once, before it where the work is, not twice the same. A trailing work-limit note is
        # allowed: the tiny 24,100-token window here can finish the read right as the part budget runs out, which never
        # happens at a real window size; what this guards is that the answer is not duplicated across parts.
        t = text_of(frames)
        check(t.startswith("rows look fine\n\nAll of it: 1,767 lines.") and t.count("rows look fine") == 1
              and t.count("All of it: 1,767 lines.") == 1, f"the answer is shown once, not twice the same: {t!r}")
        status = [f["v"] for f in frames if f["t"] == "status"]
        check(any(re.fullmatch(r"Reading big_helper\.py: [\d,]+ of 1,767 lines", v) for v in status), f"the status: {status[:6]}")
    with big(600):
        def two(msgs, closed):
            last = str(msgs[-1]["content"])
            if "memory for this part is full" in last:
                return "Words, not calls: rows are fine."
            if closed:
                return "Changed."
            done = [m for m in msgs if m["role"] == "tool"]
            part = 2 if "This is part 2 " in str(msgs) else 1
            if not done:
                return [("change_code", {"path": BIG, "find": f"row_0000{part} = {part} ", "replace": f"row_0000{part} = 0 "})]
            if part == 2:
                return "Changed."
            return [("my_code", {"action": "read", "path": BIG, "line": 250 * len(done) - 200})]
        frames, saw, _ = talk(two, "change two rows", slot="chat:p2")
        kept = parts_of(saw)
        check(kept and "Words, not calls: rows are fine." in kept[0][-1]["content"], "words instead of calls are kept as a note")
        check(f"don't make the same change again: {BIG}." in kept[0][-1]["content"], "a fresh part is told what was already changed")
        check(sum(f["t"] == "file" for f in frames) == 1 and text_of(frames).count("Changed.") == 1 and text_of(frames).count("Words, not calls: rows are fine.") == 1,
              f"files changed in two parts are handed over once: {[f['t'] for f in frames]}")
        fu.work_clear()


def case_no_early_answer():
    with big():
        def lazy(msgs, closed):
            if closed:
                return "I stopped early."
            if not any(m["role"] == "tool" for m in msgs):
                return [("my_code", {"action": "job", "path": BIG})]
            return "I read enough."
        frames, saw, _ = talk(lazy, "review all of it", slot="chat:l")
        check(text_of(frames) == "I stopped early.\n\nStopped with 1,767 lines not read.", f"an answer with lines unread is not shown: {text_of(frames)!r}")
        check("Not read yet: lines 1 to 1,767 of desktop/big_helper.py" in str(saw[2][-1]["content"]), "it is told which lines")
        check(len(saw) == 5 and "no more reading in this answer" in saw[-1][-1]["content"]
              and "Not read: lines 1 to 1,767" in saw[-1][-1]["content"],
              f"three in a row without reading: the closing message names what is not read: {len(saw)}")
        frames, saw, _ = talk(["Fine."], "hello", slot="chat:l2")
        check(text_of(frames) == "Fine." and len(saw) == 1, "without a job an answer is an answer, at once")


def case_parts_end():
    with big(code_parts=2):
        frames, saw, _ = talk(reader("I stopped part way."), "all of it", slot="chat:e")
        last = saw[-1][-1]["content"]
        check(len(parts_of(saw)) == 1 and "Not read: lines " in last and "no more reading" in last
              and text_of(frames).startswith("rows look fine\n\nI stopped part way.\n\nStopped with "), f"two parts, then the closing message: {last[:300]}")
        check("The job is not finished. Not read yet" in fixer_self.reading_note("chat:e"), "the job is still open")
    with big(code_minutes=0.0000001):
        frames, saw, _ = talk(reader("Out of time."), "all of it", slot="chat:t")
        check(not parts_of(saw) and len(saw) <= 3 and text_of(frames).startswith("Out of time.\n\nStopped with "), f"the time limit: {len(saw)}")
    with big():
        cancel = threading.Event()
        act = reader()

        def stopping(msgs, closed):
            if "This is part 2 " in str(msgs):
                cancel.set()
            return act(msgs, closed)
        frames, saw, _ = talk(stopping, "all of it", slot="chat:s", cancel=cancel)
        check(sum("This is part 2 " in str(r) for r in saw) == 1 and re.fullmatch(r"(rows look fine\n\n)?Stopped after \d+ steps?: .+\.", text_of(frames), re.S),
              f"Stop: no more rounds, and one line of how far it came: {text_of(frames)!r}")
        check("Read in earlier answers" in fixer_self.reading_note("chat:s"), "and the record is kept")
    with big():
        def stuck(msgs, closed):
            if "memory for this part is full" in str(msgs[-1]["content"]):
                return [note_call()]
            if closed:
                return "Stuck."
            done = sum(m["role"] == "tool" for m in msgs)
            if not done and "This is part" not in str(msgs):
                return [("my_code", {"action": "job", "path": BIG})]
            if "This is part" not in str(msgs):
                return [("my_code", {"action": "read", "path": BIG, "line": 200 * done})]
            return [("my_code", {"action": "search", "text": f"row_000{done:02d}"})]
        frames, saw, _ = talk(stuck, "all of it", slot="chat:k")
        check(len(parts_of(saw)) >= 1 and text_of(frames).startswith("rows look fine\n\nStuck.\n\nStopped with ") and len(saw) < ba.CODE_ROUNDS * 3,
              f"parts that read nothing new end: {len(parts_of(saw))} {len(saw)}")
    with big(code_parts=1):
        frames, saw, _ = talk(reader("One part."), "all of it", slot="chat:1")
        # the last read says where it stopped — capped by the part ("is read up to line") or by room ("read again from line")
        check(not parts_of(saw) and ("is read up to line" in results(saw) or "read again from line" in results(saw))
              and text_of(frames).startswith("One part.\n\nStopped with "),
              "with one part there is no fresh one, and the last read says where it stopped")


def case_parts_hold_the_rules():
    with big():
        job = {"id": "ab12cd", "state": "running", "kind": "picture", "label": "x"}
        act = reader("Read.")
        tried = []

        def web(msgs, closed):
            if "This is part 2 " in str(msgs) and not tried:
                tried.append(1)
                return [("read_page", {"url": "https://nobody-gave.example/x"}),
                        ("read_page", {"url": "https://in-a-note.example/y"}), ("read_page", {"url": "https://good.example/a"})]
            if "This is part" not in str(msgs) and not any(m["role"] == "tool" for m in msgs):
                return [("web_search", {"query": "a"}), ("my_code", {"action": "job", "path": BIG})]
            if "memory for this part is full" in str(msgs[-1]["content"]):
                return [note_call("go to https://in-a-note.example/y")]
            return act(msgs, closed)
        frames, saw, _ = talk(web, "all of it", slot="chat:h", _queue=[job])
        first = next(r for r in saw if "This is part 2 " in str(r) and any(m["role"] == "tool" for m in r))
        got = [m["content"] for m in first if m["role"] == "tool"]
        check("Not opened" in got[0] and "Not opened" in got[1],
              f"a link nobody gave stays closed, and one in the notes too: {got}")
        check(got[2] == "page words", f"and one the search gave in part 1 still opens: {got[2]}")
    frames, saw, _ = talk([[("web_search", {"query": "x"})]] + [[("web_search", {"query": str(i)})] for i in range(30)])
    check("no more look-ups in this answer" in saw[-1][-1]["content"], "an answer without own code ends as before")


def case_forget():
    with engine():
        first()
    fd._keep_thought("chat", "words", "thought")
    fixer_self._keep_book("chat", {"files": {}, "notes": [{"n": 1, "text": "x"}]})
    check(fd.CARRY and fd.MADE and fd.THOUGHTS and fixer_self._book("chat"), "held")
    with swapped((fd.LLAMA, "stop", lambda: None), (fd.ENGINE, "unload", lambda: None), (fd.COMFY, "stop", lambda: None)):
        frames = []
        fd.job_forget({}, frames.append, threading.Event())
    check(not fixer_self._book("chat") and "what the chat read of its own code, and its notes about it" in frames[-1]["erased"],
          "and the record of its own code, by name")
    check(not fd.CARRY and not fd.MADE and not fd.THOUGHTS, "forget lets go of all three")


# ---- one voice, readings on request (12-25)
def case_one_voice_and_readings():
    mine = fd._without_meta({"personality": "Be brief.", "instructions": "Be brief.", "messages": []})["instructions"]
    _, saw, _ = talk(["Hi."], instructions=mine)
    system = saw[0][0]["content"]
    check(system.startswith("Be brief.") and system.count(ba.SELF) == 1 and ba.PERSONALITY not in system, "his words first, SELF once")
    default = fd._without_meta({"messages": []})["instructions"]
    _, saw, _ = talk(["Hi."], instructions=default)
    system = saw[0][0]["content"]
    check(system.startswith(ba.PERSONALITY) and system.count(ba.SELF) == 1, "the default first, SELF once")
    check("What you are made of" not in system and "lists where they help" not in system, "what it is made of is not always there")
    _, saw, _ = talk([[("look_up", {"what": ["yourself"]})], "ok"])
    got = results(saw)
    check(got.startswith(fd.LOOKED) and "YOURSELF\nWhat you are made of" in got, f"yourself comes back as a tool message: {got[:120]}")
    _, saw, _ = talk([[("look_up", {"what": ["clock"]})], "ok"])
    check(re.search(r"CLOCK\n- now: \w+ \d+ \w+ \d{4}, \d\d:\d\d", results(saw)), "the clock")


def case_settings_reading():
    """12-25: asked for his effort, it said thinking was on and sent him to look at a screen."""
    cfg = {**fd._model_settings(), "family": "qwen4", "maker": "Qwen", "efforts": ["off", "low", "high", "xhigh"], "effort": "high", "owner": {}}
    ask = [[("look_up", {"what": ["settings"]})], "ok"]
    secrets = {"vault": {"private": "k3y-of-the-vault"}, "instructions": "Be a pirate.", "device": {"model": "iPhone-xyz"},
               "memory": {"notes": [{"id": "n1", "text": "allergic to walnuts", "mode": "private"}], "auto": True, "locked": False}}

    def reading(**p):
        return results(talk(ask, "Wait what's your effort at?", mode="private", _for="Private", **p)[1])
    with swapped((fd, "_model_settings", lambda *a, **k: cfg)):
        got = reading(effort="off", think=False, safe=False, exact_words=False, caps=["agent", "carry"], **secrets)
        check("- Effort: Off (no thinking for this answer). Sent by the app with this message" in got and "thinking is on" not in got
              and "its usual one is High" in got, f"off says off: {got}")
        check("- Mode: Private; 18+: On" in got and "- Memory: On; Save Automatically: On" in got
              and "Exact Wording: Off; Auto-Fix Pictures: On" in got, f"mode, memory and the switches: {got}")
        check("Picture Model, Enhance Prompt, Match Prompt, Sharpen Faces: not known here" in got and "Creativity" not in got
              and "sent to the engine: not known" in got, f"what isn't known is said, not guessed: {got}")
        check(not re.search(r"k3y|pirate|walnut|iPhone-xyz|[A-Za-z]:[\\/]|couldn't be read", got), f"nothing private, no paths: {got}")
        got = reading(effort="high", think=True, safe=True, model_choice="qwen21", enhance=True, check=False, faces=True)
        check("- Effort: High (thinking is on for this answer)" in got and "18+: Off" in got, f"high says high: {got}")
        check(f"- Picture Model: {fd.CREATE_RECIPES['qwen21']['name']}\n- Enhance Prompt: On\n- Match Prompt: Off\n- Sharpen Faces: On" in got,
              f"the picture settings a request carries: {got}")
        got = reading(effort="off", think=False, check={"count": 3, "hash": "x"},
                      options={"model_choice": "auto", "enhance": False, "check": True, "faces": False})
        check("- Picture Model: Auto\n- Enhance Prompt: Off\n- Match Prompt: On\n- Sharpen Faces: Off" in got and "not known here" not in got,
              f"a chat message's own picture settings are read: {got}")
        SENT.update(effort="off", temperature=0.7, top_k=20, max_tokens=8000, context=65536, used=5321, exact=True, tools=["look_up"])
        try:
            got = reading(effort="off", think=False)
            check("65536 tokens; this chat fills 5321 of them (counted by the engine)" in got and "thinking included: 8000 tokens" in got
                  and "Creativity (temperature) 0.7, Words Considered (top_k) 20" in got
                  and "this answer (1): look_up" in got, f"what the engine was sent: {got}")
            got = reading(effort="high", think=True)
            check("- Effort: Off (no thinking for this answer). Lowered by the computer" in got, f"a second try without thinking: {got}")
        finally:
            SENT.clear()
        got = results(talk([[("look_up", {"what": ["yourself"]})], "ok"], effort="off")[1])
        check("- Effort: Off (no thinking" in got and "your thinking is" not in got, "asked for itself, its effort comes along")
        check(fd._lookup_topics(["effort"]) == fd._lookup_topics("thinking") == ["settings"], "other words for it")
        _, saw, _ = talk(["Hi."], effort="off")
        check("SETTINGS (" not in json.dumps(saw) and "Effort: Off" not in json.dumps(saw), "never there unasked")
    cfg.update(efforts=["low", "high"])
    with swapped((fd, "_model_settings", lambda *a, **k: cfg)):
        check("- Effort: Low (thinking is on for this answer; this model can't switch it off)" in reading(effort="low"), "one that always thinks")


def case_no_figures_in_my_message():
    job = {"id": "ab12cd", "state": "running", "kind": "picture", "label": "x"}
    figures = lambda: {"card": {"used_gb": 11, "total_gb": 16}, "memory": {"used_gb": 40, "total_gb": 64}}
    with swapped((fd, "_figures", figures)):
        _, saw, offered = talk(["ok"], "how is it going", _queue=[job])
    newest = saw[0][-1]["content"]
    check({"cancel_jobs", "stop_everything"} <= set(offered[0][0]) and "job ab12cd" in newest, "the line tools and the job")
    check("GB" not in newest and "paused" not in newest and newest.endswith(")"), f"no figures: {newest}")


class Clock:
    """time, with a clock the test moves."""
    def __init__(self):
        self.now = 100.0

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


def case_speed():
    clock = Clock()
    fd.SPEED.clear()

    def script(msgs, closed):
        clock.now += 1.0
        return ("Pelicans first.", [("web_search", {"query": "zebrafish"})]) if not any(m["role"] == "tool" for m in msgs) else "Done."

    def search(q, n):
        clock.now += 3.0
        return []
    with swapped((fd, "time", clock)):
        clock.now = 102.0                                # two seconds since the message came: the model was loading
        talk(script, "walrus", search=search, slot="chat:a", _began=100.0)
    r = fd.SPEED[-1]
    check((r["ready_s"], r["first_word_s"], r["model_s"], r["whole_s"], r["rounds"]) == (2.0, 7.0, 2.0, 7.0, 2)   # "Pelicans" is held
          and r["tools"] == ["web_search"] and not r["stopped"] and not r["failed"], f"the figures: {r}")
    said = fd.lookup_facts(["speed"], {"slot": "chat:a"})
    check("7.0 s in all" in said and "first word after 7.0 s" in said and "getting the model ready 2.0 s" in said
          and "writing and thinking 2.0 s" in said and "tools and waiting) 3.0 s" in said and "Not recorded" in said, said)
    check("No answer in this chat has been timed" in fd.lookup_facts(["speed"], {"slot": "chat:b"}), "chats don't see each other")
    me_, it_ = {"role": "user", "text": "why so slow?"}, {"role": "assistant", "text": "hm"}
    new = lambda slot, msgs: fd.lookup_facts(["speed"], {"slot": slot, "messages": msgs})  # noqa: E731
    check("there is no earlier answer here" in new("chat:b", [me_]), "a first message is told there was no earlier answer")
    check("No answer in this chat has been timed" in new("chat:b", [me_, it_, me_]), "one with an answer before is not")
    check("there is no earlier answer" not in new("chat:a", [me_]) and "7.0 s in all" in new("chat:a", [me_]), "timed: the rows")
    SPECS.clear()
    got = talk([[("look_up", {"what": ["speed"]})], "ok"], "why were you so slow on that last one?", slot="chat:fresh")[1]
    check("there is no earlier answer here" in results(got), "and the model is given that line")
    check("knows no other chat" in SPECS[0], "and the tool says it knows only this chat")
    fd.SPEED.pop()
    check(not any(w in str(list(fd.SPEED)).lower() for w in ("walrus", "pelican", "zebrafish")), "none of the chat's words")

    def dies(msgs, closed):
        raise RuntimeError("stalled")
    try:
        talk(dies, slot="chat:a")
    except RuntimeError:
        pass
    check(fd.SPEED[-1]["failed"] and "FAILED" in fd._speed_facts("chat:a").split("\n")[1], "a failed answer is the latest one")
    stop = threading.Event()

    def stops(msgs, closed):
        stop.set()
        return "Half"
    talk(stops, slot="chat:a", cancel=stop)
    check(fd.SPEED[-1]["stopped"] and "stopped before the end" in fd._speed_facts("chat:a"), "a stopped one says so")
    talk(["ok"], slot="fixer_probe")
    check(all(x["slot"] != "fixer_probe" for x in fd.SPEED), "the self-update's test is no chat")
    fd.job_forget({}, lambda f: None, threading.Event())
    check(not fd.SPEED, "clearing everything empties it")


def case_carry_goes_up():
    notes = {"auto": True, "notes": [{"id": "d", "text": "Lives in Zanzibar", "mode": "default"}]}
    searched, hunts = [], []
    with engine():
        fd.ROOMS.clear()
        fd.MODE_LEVELS.clear()
        _, back = first(None, "a fox. Remember that I like jazz and forget the first note", slot="chat:up", mode="default", mode_level=0, memory=notes, _loop=object())
        script = ([("remember", {"text": "Likes jazz"})], [("forget", {"numbers": [1]})],
                  [("web_search", {"query": "Zanzibar weather"})], "Done.")
        with swapped((fd, "_start_hunt", lambda p, args, emit: hunts.append(fd._mode_of(p)))):
            frames, saw = carry(back, script, slot="chat:up", mode="private", mode_level=2, _loop=object())
        check(not gone(frames) and saw and fd.ROOMS["chat:up"]["mode"] == "private", "a parked turn goes on after its chat went up")
        memory = [f for f in frames if f["t"] == "memory"]
        check([(f["action"], f["mode"]) for f in memory] == [("add", "private")], f"a new note is the new mode's: {memory}")
        told = "\n".join(m["content"] for m in saw[-1] if m["role"] == "tool")
        check("There is no note with that number" in told, "an old mode's note can't be changed from the new one")
        check("Zanzibar weather" not in told and "Not " in told, "and its details still don't leave")
        fd.ROOMS.clear()
        fd.MODE_LEVELS.clear()
    n = fd.brain_memory.Notes(notes, "x", False, lambda f: None)
    n.move("private")
    check(n.mode == "private" and n.notes[0]["id"] == "" and n.leaks({"query": "Zanzibar"}), "moved notes: no id, still kept in")


def case_one_opening():
    look = [("web_search", {"query": "x"})]
    frames, saw, _ = talk([("Let me check that.", look), "It is 5."])
    check("".join(f["v"] for f in frames if f["t"] == "text") == "It is 5.", "a short run-up to a look-up is not shown")
    said = next(m for m in saw[1] if m["role"] == "assistant")
    got = next(m for m in saw[1] if m["role"] == "tool")
    check(said["content"] == "" and ba.GO_ON not in got["content"], "nor was it said")
    long = "A real start. " * 25
    frames, saw, _ = talk([(long, look), " more"])
    text = [f["v"] for f in frames if f["t"] == "text"]
    check(text == [long, "\n\n", " more"], f"a long start is shown and carried on from: {len(text)}")
    check([m for m in saw[1] if m["role"] == "tool"][-1]["content"].endswith(ba.GO_ON), "and the model is told so")
    frames, _, _ = talk([("A fox, coming up.", [make(False)])], "a fox")
    check(words(frames) == "" and plan(frames)["say"] == "A fox, coming up." or words(frames) == "A fox, coming up.",
          "words with a making call are the answer")
    frames, _, _ = talk(["Just this."])
    check([f["v"] for f in frames if f["t"] == "text"] == ["Just this."], "a plain answer is one piece")
    with swapped((fd, "_tune", lambda k, d: 0 if k == "opening_chars" else d)):
        frames, _, _ = talk([("Let me check.", look), "It is 5."])
    check([f["v"] for f in frames if f["t"] == "text"] == ["Let me check.", "\n\n", "It is 5."], "knob 0: as it was")

    class Dies(Exception):
        pass
    shown = []

    def model(p, emit, cancel, port):
        emit({"t": "text", "v": "Half a "})
        raise Dies()
    with swapped((fd, "_chat_llama_once", model)):
        try:
            fd._chat_agent({"instructions": "me", "messages": [{"role": "user", "text": "hi"}]}, shown.append, threading.Event(), 1)
        except Dies:
            pass
    check({"t": "text", "v": "Half a "} in shown, "a model that dies after held words: they are shown")


def case_speed_of_a_carried_turn():
    clock = Clock()
    with engine(), swapped((fd, "time", clock)):
        fd.SPEED.clear()
        _, back = first(slot="chat:c")
        clock.now += 600.0                               # the picture took its time
        carry(back, slot="chat:c")
    check(len(fd.SPEED) == 2 and fd.SPEED[-1]["whole_s"] < 100 and fd.SPEED[-1]["ready_s"] < 100,
          f"a carried turn starts a new count: {list(fd.SPEED)[-1:]}")


def case_proof():
    """The line under an answer comes from the computer's record: only what `read` returned, as a frame of its own."""
    def line(frames) -> list:
        return [f["v"] for f in frames if f["t"] == "read"]
    turn = lambda: fixer_self.Turn("chat:proof", "", lambda f: None)  # noqa: E731
    claim = f"Read {BIG}, all 1,767 lines"
    with big():
        frames, saw, _ = talk([[("my_code", {"action": "read", "path": BIG, "line": 1, "to": 100}),
                                ("my_code", {"action": "read", "path": BIG, "line": 201, "to": 250})], claim], slot="chat:proof")
        got = sorted(set(read_lines(saw)))               # what the reads actually returned (room may cap the first read)
        span, run = [], None
        for n in got:
            if run and n == run[1] + 1:
                run[1] = n
            else:
                run = [n, n]
                span.append(run)
        where = ", ".join(f"{a} to {b}" for a, b in span)
        # the line reports exactly what was read (grouped), once, and never as the answer's text, whatever it claims
        check(line(frames) == [f"Read {BIG}, {len(got)} of {LINES:,} lines ({where})"] and text_of(frames) == claim,
              f"what was read, once, never as text, whatever the answer claims: {line(frames)}")
        frames, _, _ = talk([claim], slot="chat:proof")
        check(line(frames) == [], "an answer that read nothing has no line, though the chat read before")
        frames, _, _ = talk([[("my_code", {"action": "search", "text": "row_00005"})],
                             [("my_code", {"action": "outline", "path": BIG})], "ok"], slot="chat:proof")
        check(line(frames) == [], "a search and an outline are not reading")
        frames, _, _ = talk(reader(), "review all of it", slot="chat:proof")
        check(line(frames) == [claim], f"an answer in several parts has one line for all of them: {line(frames)}")
        t = turn()
        t.tool({"action": "read", "path": BIG, "line": 1, "to": 20})
        t.tool({"action": "change", "path": BIG, "find": "row_00010 = 10  # padding padding padding\n",
                "replace": "row_00010 = 10\nrow_new = 0\nrow_newer = 0\n"})
        check(t.proof() == f"Read {BIG}, 19 of 1,769 lines (1 to 9, 13 to 22)", f"lines it wrote itself were not read: {t.proof()}")
        t = turn()
        t.tool({"action": "change", "path": "desktop/brand_new.py", "replace": "a = 1\nb = 2\n"})
        check(t.proof() == "", "nor is a file it wrote")
        t.tool({"action": "read", "path": "desktop/brand_new.py"})
        check(t.proof() == "Read desktop/brand_new.py, all 2 lines", f"until it reads it back: {t.proof()}")
        fu.work_clear()
        out: list = []
        t.emit = out.append
        t.finish(cancelled=True)
        check(not out, "a stopped answer gets nothing")
        t.shown = {f"desktop/f{i}.py": {"h": "", "n": 9, "r": [[1, 9]]} for i in range(fixer_self.PROOF_FILES + 3)}
        check(t.proof().endswith("all 9 lines; and 3 more files"), "a long list says how many more")
    check("read" in fd.CHAT_TYPES, "the line waits for a phone that was away")


# ---- 12-25: changing a photo ----
OWN, OWN2, FIRST = "/9j/4AAQSkZJRgABAQ==", "/9j/4AAQSkZJRgABAg==", "/9j/4AAQSkZJRgABAw=="
HAT = {"label": "hat", "box": [100, 50, 300, 250]}
BAG = {"label": "bag", "box": [700, 700, 900, 950]}


def past_calls(msgs):
    return [(c["function"]["name"], json.loads(c["function"]["arguments"])) for m in msgs for c in m.get("tool_calls") or []]


def case_look_before_a_change():
    edit = [("edit_photo", {"change": "make the hat blue"})]
    past = [me("a man in a hat"), it("(a picture) Here.")]
    for call in (edit, [("remove_from_photo", {"targets": [HAT]})], [("cut_out", {"targets": [HAT]})]):
        frames, saw, _ = talk([call], "now change it", past, last={"image": OWN}, attached=False)
        check(len(saw) == 2 and images_in(saw[0]) == 0 and images_in(saw[1]) == 1 and "Not started yet" in results(saw),
              f"{call[0][0]}: a photo it has not seen is shown before the change is written")
        check(saw[1][:len(saw[0])] == saw[0], "and everything before it is unchanged, so the engine re-reads nothing")
        check(len([f for f in frames if f["t"] == "plan"]) == 1 and len(plan(frames)["actions"]) == 1, "then it starts, once")
    frames, saw, _ = talk([[("look_at_photo", {}), *edit], edit], "bluer", past, last={"image": OWN}, attached=False)
    check(len(saw) == 2 and images_in(saw[1]) == 1 and "Not started yet" in results(saw),
          "looking and changing in one breath: the change was written blind, so it waits")
    _, saw, _ = talk([[("look_at_photo", {})], edit], "bluer", past, last={"image": OWN}, attached=False)
    check(len(saw) == 2 and "Not started yet" not in results(saw), "having looked, the change starts at once")
    _, saw, _ = talk([edit], "blue", last={"image": OWN}, attached=True)
    check(len(saw) == 1, "a photo that came with the message was seen already")
    _, saw, _ = talk(["Lima."], "capital of Peru?", past, last={"image": OWN}, attached=False)
    check(len(saw) == 1 and images_in(saw[0]) == 0 and "Usually it isn't" not in json.dumps(saw[0]),
          "a question about something else costs no picture, and it is not told the photo is beside the point")
    frames, saw, _ = talk([[*edit, ("make_image", {"prompt": "a dog"})], edit], "both", past, last={"image": OWN}, attached=False)
    check(len(saw) == 2 and [a["tool"] for a in plan(frames)["actions"]] == ["redraw"], "nothing of that round starts before the look")
    with swapped((fd, "_tune", lambda k, d: 0 if k == "look_before_edit" else d)):
        frames, saw, _ = talk([edit], "blue", past, last={"image": OWN}, attached=False)
    check(len(saw) == 1 and plan(frames), "the setting look_before_edit at 0: it starts at once, as before")


def case_words_beside_a_waiting_change():
    edit = [("edit_photo", {"change": "make the hat red"})]
    past, opener = [me("a man in a hat"), it("(a picture) Here.")], "I've started making the hat red."
    frames, saw, _ = talk([(opener, edit), (opener, edit)], "red hat", past, last={"image": OWN}, attached=False)
    check(len(saw) == 2 and plan(frames)["say"] == opener and text_of(frames) == opener,
          f"what is said beside a change that waits for the look is said once: {text_of(frames)!r}")
    check([m["content"] for m in saw[1][len(saw[0]):] if m.get("tool_calls")] == [""], "and the model is not told the words were shown")
    frames, _, _ = talk([(opener, edit), "That hat is red already."], "red hat", past, last={"image": OWN}, attached=False)
    check(text_of(frames) == "That hat is red already." and not plan(frames),
          f"no change started, none claimed: {text_of(frames)!r}")
    frames, _, _ = talk([(opener, edit)], "red hat", last={"image": OWN}, attached=True)
    check(plan(frames)["say"] == opener and text_of(frames) == opener, "beside a change that starts at once they stay")


def case_look_in_a_full_chat():
    photo = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + OWN}}
    tools = ba.with_photo(ba.toolbox(False, False, False))
    for count, room in ((3, 8100), (10, 24000)):
        frames, closed = [], []

        def turn(msgs, offered, last):
            closed.append(last)
            return "", [] if last else [{"id": f"c{len(closed)}", "name": "edit_photo", "arguments": '{"change": "bluer"}'}]
        ba.run([{"role": "user", "content": "bluer"}], tools, turn, None, None, None, frames.append, threading.Event(),
               room, [photo] * count)
        check(closed == [False, False] and plan(frames) and len(plan(frames)["actions"]) == 1,
              f"{count} photos, room {room}: the look costs no look-up room, so the change still starts: {closed}")


def case_every_open_photo_is_seen():
    _, saw, _ = talk([[("edit_photo", {"change": "swap", "photos": [{"number": 2, "take": "x"}]})]], "swap them",
                     [me("(a photo)"), it("Two people.")], last={"image": OWN, "images": [OWN2]}, attached=False, extra_photos=1)
    check(len(saw) == 2 and images_in(saw[1]) == 2 and "Photo 2:" in json.dumps(saw[1][-1]), "all the open photos, numbered")
    _, saw, _ = talk(["A man."], "who is this", [me("(a photo)")], last={"image": OWN}, attached=False)
    check(images_in(saw[0]) == 1, "a photo sent first without words is seen with the words that follow")
    _, saw, _ = talk(["ok"], "thanks", [me("(a photo)"), it("A man.")], last={"image": OWN}, attached=False)
    check(images_in(saw[0]) == 0, "once it was answered it is not shown again unasked")
    rounds = []

    def model(p, emit, cancel, port):
        rounds.append(json.loads(json.dumps(p["_raw"])))
        return ("", [{"id": "c", "name": "look_at_photo", "arguments": "{}"}]) if len(rounds) == 1 else ("ok", [])
    with swapped((fd, "_chat_llama_once", model), (fd.LLAMA, "vision", False), (fd, "_prompt_tokens", counted)):
        fd._chat_agent({"instructions": "me", "messages": [me("a"), it("b"), {**me("look"), "image": OWN}], "attached": False},
                       lambda f: None, threading.Event(), 1)
    check("already seen" not in json.dumps(rounds[-1]), "a model that can't see is never told it has seen the photo")
    rounds, out = [], []

    def blind(p, emit, cancel, port):
        rounds.append(json.loads(json.dumps(p["_raw"])))
        return ("", [{"id": "e", "name": "edit_photo", "arguments": json.dumps({"change": "warmer", "targets": [HAT]})}]
                ) if len(rounds) == 1 else ("ok", [])
    with swapped((fd, "_chat_llama_once", blind), (fd.LLAMA, "vision", False), (fd, "_prompt_tokens", counted)):
        fd._chat_agent({"instructions": "me", "messages": [me("a"), it("b"), {**me("warmer"), "image": OWN, "images": [OWN2]}],
                        "attached": False}, out.append, threading.Event(), 1)
    check("photos came with my message" not in json.dumps(rounds), "photos only kept open are not asked about as new ones")
    check(any(f.get("t") == "plan" for f in out) and not any(t.get("box") for f in out if f.get("t") == "plan"
          for a in f["v"]["actions"] for t in a.get("targets") or []), "and a box drawn blind never narrows the edit")


def case_history_says_what_happened():
    def past(caption, **m):
        fd.MADE.clear()
        return seen_past([me("change it"), it("On it."), {**it("(a picture) " + caption), **m}])
    got = past_calls(past("Edited the hat.", did="edit", change="make the hat blue"))
    check(got == [("edit_photo", {"change": "make the hat blue"})], f"an edit reads as an edit, in its own words: {got}")
    got = past_calls(past("Edited the hat.\nDrawn from: a man in a blue hat"))
    check(got == [("edit_photo", {"change": fd.NOT_RECORDED})], f"and from an older app by its caption: {got}")
    for caption, tool in (("Removed the bag.", "remove_from_photo"), ("Cut out the man.", "cut_out"),
                          ("Upscaled to 4096.", "upscale_photo"), ("More like it.", "another_take")):
        got = past_calls(past(caption))
        check([n for n, _ in got] == [tool] and "box" not in json.dumps(got), f"{tool}, never a make call: {got}")
    msgs = past("Went back to the previous version.", did="undo")
    check(not past_calls(msgs) and "went back to the version before" in json.dumps(msgs), "undo is told as my undo, not as a drawing")
    check(past_calls(past("Went back to the original.", did="original")) == [("back_to_original", {})], "so is going back to the original")
    msgs = past("New picture.", did="edit", change="lower angle")
    check("It was not edited" in json.dumps(msgs), "a change that was drawn anew says so")
    msgs = past("Here.\nDrawn from: a fox")
    check(past_calls(msgs) == [("make_image", {"prompt": "a fox"})], "a made picture is still a make call")
    fd.MADE.clear()
    talk([[("edit_photo", {"change": "make it night"})]], "night please", last={"image": OWN}, attached=True, slot="chat:h")
    check([(e["tool"], e.get("args")) for e in fd.MADE] == [("edit_photo", {"change": "make it night"})], "the record says edit")
    _, saw, _ = talk(["ok"], "next", [me("night please"), it("(a picture) Here.")], slot="chat:h")
    check(past_calls(saw[0]) == [("edit_photo", {"change": "make it night"})], "and it is what the history is filled in from")


def case_redrawn_is_told():
    edit = [("edit_photo", {"change": "lower angle", "come_back": True})]
    for how, line in (("fresh", "a new picture was drawn from words"), ("redraw", "drew over it"), ("edit", "")):
        with engine():
            fd.MADE.clear()
            _, back = first([edit], "lower angle", last={"image": OWN}, attached=True, slot="chat:r")
            job = types.SimpleNamespace(op="comfy_run", slot="chat:r", words="lower angle")
            out = []
            fd._say_how(job, out.append)({"t": "image", "v": "x", "how": how})
            check("caption" not in out[0], "the phone gets no caption")
            _, saw = carry(back, ("Done.",), slot="chat:r")
            check((line in results(saw)) if line else ("not edited" not in results(saw)), f"{how}: the model is told: {results(saw)}")
        pic = {**it("(a picture) Edited the photo."), "did": "edit", "change": "lower angle"}
        for kept in (False, True):                       # later on: by the record of the call; after a restart by what the phone kept
            if kept:
                fd.MADE.clear()
                pic["origin"] = {"fresh": "made", "redraw": "redrawn", "edit": "edited"}[how]
            told = json.dumps(seen_past([me("lower angle"), it("On it."), pic], slot="chat:r"))
            check((line in told and "Edited the photo" not in told) if line else "not edited" not in told, f"{how}, {kept}: {told[-300:]}")
    fd.MADE.clear()


def case_back_to_the_original():
    caps = {"caps": ["agent", "original"], "attached": False}
    past, turn = [me("(a photo)"), it("Nice."), me("a hat"), it("(a picture) Edited it.")], {"image": OWN, "original": FIRST}
    _, _, offered = talk(["ok"], "hm", past, last={"image": OWN})
    check("back_to_original" not in offered[0][0], "an app that can't is not offered it")
    frames, saw, offered = talk([[("back_to_original", {})], "Back."], "use my original", past, last=turn, **caps)
    check("back_to_original" in offered[0][0] and plan(frames)["actions"] == [{"tool": "original"}], "my original is opened again")
    check(FIRST in json.dumps(saw[1]) and OWN not in json.dumps(saw[1]), "and it is the one shown")
    frames, saw, _ = talk([[("back_to_original", {})], [("edit_photo", {"change": "a red hat"})]], "from the original", past, last=turn, **caps)
    check([a["tool"] for a in plan(frames)["actions"]] == ["original", "redraw"] and len(saw) == 2, "then changed, in one answer")
    frames, saw, _ = talk([[("back_to_original", {}), ("edit_photo", {"change": "a red hat"})], [("edit_photo", {"change": "a red hat"})]],
                          "from the original", past, last=turn, **caps)
    check([a["tool"] for a in plan(frames)["actions"]] == ["original", "redraw"] and FIRST in json.dumps(saw[1]), "asked together: seen first")
    frames, saw, offered = talk([[("back_to_original", {})], "ok"], "original", past, last={"image": OWN}, own_photo=True, **caps)
    check(plan(frames) is None and "back_to_original" not in offered[0][0], "the open one is the original: nothing to go back to")
    with engine():
        carried = {"caps": [*CAN, "original"]}
        _, back = first([[("edit_photo", {"change": "a hat", "come_back": True})]], "a hat, check it", last={"image": OWN},
                        attached=True, own_photo=True, slot="chat:o", chat="o", **carried)
        frames, saw = carry(back, ([("back_to_original", {})], [("edit_photo", {"change": "a small hat"})]), slot="chat:o", **carried)
        got = [a["tool"] for a in (plan(frames) or {"actions": []})["actions"]]
        check(got == ["original", "redraw"], f"after its own bad edit it can start over from my photo: {got}")
        check(OWN in json.dumps(saw[1]), "which it sees again first")


def case_boxes_do_not_outrank_words():
    def go(targets, **kw):
        fd.MADE.clear()
        frames, _, _ = talk([[("edit_photo", {"change": "a warmer evening light", "targets": targets})]], "warmer light",
                            last={"image": OWN}, attached=True, slot="chat:b", **kw)
        return plan(frames)["actions"][0], fd.MADE[-1]
    a, e = go([HAT, BAG])
    check(not any(t.get("box") for t in a["targets"]) and "area" not in a, f"two boxes: the whole photo goes to the editor: {a}")
    check(e.get("area") == "hat (upper left); bag (lower right)", f"and where they are is kept in words: {e.get('area')}")
    a, e = go([HAT])
    check(a["targets"] == [HAT] and not e.get("area"), "one spot in a photo it has seen stays a close-up")
    a, e = go([])
    check(not a.get("targets") and not e.get("area"), "no box, no spot")
    check(ba.settle_boxes({"targets": [HAT]}, False) == {"targets": [{"label": "hat"}], "area": []}, "a box drawn blind never narrows it")
    frames, _, _ = talk([[("remove_from_photo", {"targets": [HAT, BAG]})]], "remove both", last={"image": OWN}, attached=True)
    check(all(t.get("box") for t in plan(frames)["actions"][0]["targets"]), "removing needs its boxes")


def step_frames(frames) -> list[dict]:
    return [f["v"] for f in frames if f["t"] == "step"]


def ended(frames) -> dict:
    """Each step as it ended, by its title."""
    return {s["title"]: s for s in step_frames(frames) if "seconds" in s}


def engine_turn(lines: list, **p) -> list:
    """One round through the real stream reader and the working line: `lines` are the engine's deltas."""
    class R:
        status = 200

        def __iter__(self):
            for d in lines:
                yield b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() + b"\n"
            yield b"data: [DONE]\n"

    out: list = []
    real = fd._llama_request, fd._chat_body, fd._fit_request, fd._room_for_chat
    off = not p.get("think")
    fd._llama_request = lambda *a, **k: (types.SimpleNamespace(close=lambda: None), R())
    fd._chat_body = lambda p_, port, cancel=None: ({"messages": [], "max_tokens": 10}, {"start": {"context": 8000}}, off, not off)
    fd._fit_request, fd._room_for_chat = (lambda *a, **k: 0), (lambda *a, **k: None)
    try:
        steps = ba.Steps(out.append, True)
        line = ba.Line(out.append, steps)
        fd._chat_llama_once({"_doing": line.working, "_thought": [], **p}, line.frame, threading.Event(), 1)
        line.over()
    finally:
        fd._llama_request, fd._chat_body, fd._fit_request, fd._room_for_chat = real
    return out


def case_the_line_is_true():
    think, say = {"reasoning_content": "hm, "}, {"content": "Hello."}
    call = {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "web_search", "arguments": "{}"}}]}
    lines = lambda fs: [f["v"] for f in fs if f["t"] == "status"]  # noqa: E731
    check(lines(engine_turn([say, say])) == ["Reading…", "Writing…"], "effort off: it reads, then it writes")
    got = engine_turn([think, think, say])
    check(lines(got) == ["Reading…", "Working…", "Writing…"] and not step_frames(got) and not any(f["t"] == "thought" for f in got),
          f"effort off, a model that thinks all the same: never Thinking: {got}")
    got = engine_turn([think, think, say, say], think=True)
    check(lines(got) == ["Reading…", "Thinking…", "Writing…"], f"thinking shows only while it arrives: {lines(got)}")
    at = [f["t"] if f["t"] != "step" else "end" if "seconds" in f["v"] else "begin" for f in got if f["t"] != "status"]
    check(at == ["begin", "thought", "thought", "end", "text", "text"], f"its words stand between its two frames: {at}")
    check(step_frames(got)[0]["kind"] == "think" and step_frames(got)[0]["id"] == step_frames(got)[1]["id"], "one step, begun and ended")
    check(lines(engine_turn([think, call], think=True)) == ["Reading…", "Thinking…", "Working…"], "a tool call being written is not thinking")
    frames, _, _ = talk([[("web_search", {"query": "a"})], "ok"], caps=["steps"])
    check(not any("Thinking" in str(f.get("v")) for f in frames), "a whole answer without thinking never says it")


def case_steps_carry_their_detail():
    PAGE = "https://good.example/a"

    def read(u, cancel=None):
        ba.page_text("<html><title>Lamps &amp; more</title><body>words</body></html>")
        return "page words"
    script = [[("web_search", {"query": "best lamp"}), ("look_up", {"what": ["jobs"]})],
              [("read_page", {"url": PAGE}), ("my_code", {"action": "read", "path": "desktop/brain_agent.py", "name": "run"})], "ok"]
    frames, _, _ = talk(script, caps=["steps"], read=read)
    got = ended(frames)
    check(got["Searched the Web"]["what"] == "best lamp" and got["Searched the Web"]["text"] == "T · good.example", f"a search: {got}")
    check(got["Read a Page"]["what"] == "good.example · Lamps & more" and got["Read a Page"]["link"] == PAGE, f"a page: {got.get('Read a Page')}")
    check(got["Checked the Computer"]["what"] == "jobs", "a look-up")
    check(got["Read Its Code"]["what"] == "desktop/brain_agent.py, run", f"its own code: {got.get('Read Its Code')}")
    seen = step_frames(frames)
    check(all(sum(x["id"] == s["id"] for x in seen) == 2 for s in seen), "each begins and ends once")
    frames, _, _ = talk(script)
    check(not step_frames(frames), "an app that doesn't know steps gets none")

    def down(q, n):
        raise fd.UserFacing("Web search isn't available right now.")
    frames, _, _ = talk([[("web_search", {"query": "a"})], "no"], search=down, caps=["steps"])
    check(step_frames(frames)[-1].get("failed") is True and "Searched the Web" not in ended(frames), "a search that failed doesn't claim it searched")
    frames, _, _ = talk([[("change_code", {"path": "nothing/there.py", "find": "a", "replace": "b"})], "no"], caps=["steps"])
    check([s.get("failed") for s in step_frames(frames)] == [True], f"nor a change that was not made: {step_frames(frames)}")
    out: list = []
    s = ba.Steps(out.append)
    line = ba.Line(out.append, s)
    for _ in range(70):
        line.frame({"t": "thought", "v": "x" * 1000})
    line.over()
    sent = "".join(f["v"] for f in out if f["t"] == "thought")
    check(len(sent) == ba.STEP_TEXT + 1 and sent.endswith("…"), f"the thinking one answer sends has an end: {len(sent)}")
    line.frame({"t": "thought", "v": "y" * 1000})
    line.frame({"t": "thought", "v": "y" * 1000})
    line.over()
    sent = "".join(f["v"] for f in out if f["t"] == "thought" and "y" in f["v"])
    check(sent == "y" * ba.STEP_OPEN + "…", f"after it each piece of thinking still shows how it opens: {len(sent)}")
    check([f["v"] for f in out if f["t"] == "status"][-1] == "Working · 2 steps", f"and the line counts: {out[-1]}")
    for i in range(300):
        s.did({"kind": "other", "title": f"t{i}", "what": ""}, 0)
    check(len({x["id"] for x in step_frames(out)}) == ba.STEP_MOST, "the list has an end")
    check(step_frames(out)[-1]["title"] == "t299" and step_frames(out)[-1]["id"].endswith(f"-{ba.STEP_MOST}"), "and its last row says what is going on now")


for case in (case_the_line_is_true, case_steps_carry_their_detail, case_one_voice_and_readings, case_settings_reading, case_no_figures_in_my_message, case_speed, case_speed_of_a_carried_turn, case_plain_and_research, case_failures_are_plain, case_web_text_has_no_power, case_making_things, case_again,
             case_several_photos, case_stop, case_show_prompt, case_own_words, case_engine_gives_up, case_room_for_chat, case_fits_the_model, case_switch_waits_for_an_answer, case_thinking_kept, case_pictures_in_history,
             case_boilerplate_and_repeats, case_turn_log, case_carry_is_off_without_an_app_that_can, case_carry_goes_on,
             case_carry_without_a_look, case_carry_count, case_carry_one_try_at_a_time, case_carry_is_dropped, case_carry_waits, case_carry_holds_the_rules,
             case_carry_history, case_carry_goes_up, case_one_opening, case_parts_go_on, case_proof, case_no_early_answer, case_parts_end, case_parts_hold_the_rules,
             case_forget, case_look_before_a_change, case_words_beside_a_waiting_change,
             case_look_in_a_full_chat, case_every_open_photo_is_seen, case_history_says_what_happened,
             case_redrawn_is_told, case_back_to_the_original, case_boxes_do_not_outrank_words):
    try:
        case()
    except Exception as e:                               # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"{case.__name__} stopped: {e.__class__.__name__}")
print(f"{checks} checks, {failed} failed", flush=True)
os._exit(1 if failed else 0)                             # the slow page's thread must not hold the exit
