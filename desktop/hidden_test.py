"""Checks that nothing Fixer runs for its own work is seen on the PC's screen (fixer_wall.py, fixer_term.py), and that its runs can
read one of its own models and put what they made into its libraries (fixer_place.py). Real programs behind the real wall, in throwaway
folders. No live Fixer, no graphics card, no internet, no window on the screen.

    python desktop/run_tests.py hidden"""
from __future__ import annotations

import ast
import contextlib
import ctypes
import hashlib
import http.server
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

LAB = os.path.realpath(tempfile.mkdtemp(prefix="fixer-hidden-test-"))
os.environ.update(FIXER_HOME=os.path.join(LAB, "install"), FIXER_COMFY="0", FIXER_GPU_VIDEO="0")
Path(os.environ["FIXER_HOME"]).mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixer_desktop as fd  # noqa: E402
import fixer_fetch as ff  # noqa: E402
import fixer_hands as fh  # noqa: E402
import fixer_place as place  # noqa: E402
import fixer_secure as sec  # noqa: E402
import fixer_self as fs  # noqa: E402
import fixer_term as term  # noqa: E402
import fixer_wall as wall  # noqa: E402
import fixer_work as fw  # noqa: E402

ROOT, HERE, PY = wall.HOME, Path(__file__).resolve().parent, str(Path(sys.base_prefix) / "python.exe")
u = ctypes.WinDLL("user32", use_last_error=True)
u.OpenDesktopW.restype = u.GetThreadDesktop.restype = ctypes.c_void_p
checks = failed = 0
MY_DESK = ('import ctypes; u = ctypes.WinDLL("user32"); u.GetThreadDesktop.restype = ctypes.c_void_p; b = ctypes.create_unicode_buffer(99); '
           'u.GetUserObjectInformationW(ctypes.c_void_p(u.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())), 2, b, 198, None); ')


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what[:1500])


def desk() -> str:
    b = ctypes.create_unicode_buffer(256)
    u.GetUserObjectInformationW(ctypes.c_void_p(u.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())), 2, b, 512, None)
    return b.value


ON_HIS = desk().casefold() == "default"                  # (not when these checks are themselves run behind a wall: then all of it is unseen)


def windows(name: str) -> list[tuple[int, str, str]]:
    """The visible windows of a desktop: (process, class, title)."""
    out, h = [], u.OpenDesktopW(name, 0, False, 0x41)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def one(x, _):
        pid, c, t = ctypes.c_uint32(), ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(200)
        if u.IsWindowVisible(ctypes.c_void_p(x)):
            u.GetWindowThreadProcessId(ctypes.c_void_p(x), ctypes.byref(pid))
            u.GetClassNameW(ctypes.c_void_p(x), c, 200)
            u.GetWindowTextW(ctypes.c_void_p(x), t, 200)
            out.append((pid.value, c.value, t.value))
        return True
    if h:
        u.EnumDesktopWindows(ctypes.c_void_p(h), one, None)
        u.CloseDesktop(ctypes.c_void_p(h))
    return out


def run(argv, until: str = "", **k) -> tuple[int | None, str, bool, bool]:
    """(exit code, output, was a window called `until` on the desktop nobody sees, was it on his)."""
    r, w = os.pipe()
    out, there, his = bytearray(), False, False
    try:
        p = wall.start(argv, ROOT / "tmp", stdout=w, **k)
    finally:
        os.close(w)
    ear = threading.Thread(target=lambda: [out.extend(b) for b in iter(lambda: os.read(r, 65536), b"")], daemon=True)
    ear.start()
    with p:
        end = time.monotonic() + 60
        while p.wait(0.05) is None and time.monotonic() < end:
            if until:
                there = there or any(until in x[2] for x in windows(wall._unseen() or desk()))
                his = his or ON_HIS and any(until in x[2] for x in windows("Default"))
        code = p.wait(0)
    ear.join(10)
    os.close(r)
    return code, out.decode("utf-8", "replace"), there, his


def st_file(path: Path, keys: dict, notes: dict | None = None) -> None:
    head = json.dumps({**({"__metadata__": notes} if notes else {}), **{k: {"dtype": "F16", "shape": [4], "data_offsets": [i * 8, i * 8 + 8]} for i, k in enumerate(keys)}}).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(head)) + head + b"\0" * 8 * len(keys))


class Env(fd._HandsEnv):
    """The server's half, with a stand-in for the list of models."""
    PACKS: list = []

    @classmethod
    def models(cls):
        return cls.PACKS

    @classmethod
    def model_files(cls, ident):
        return next((m["at"] for m in cls.PACKS if m["id"] == ident), [])


class Chat:
    """One answer in one chat, with the project tools and the hands."""

    def __init__(self, slot="chat:a", said="do it"):
        self.cancel, self.me = threading.Event(), fs.Turn(slot, said, lambda f: None)
        self.work = fw.Work(slot, "default", self.me, lambda f: None, self.cancel, held=dict, fetch=None, moved=True)
        self.hands = fh.Hands(slot, "default", "", said, self.me, lambda f: None, self.cancel, Env({"slot": slot}), self.work)

    def do(self, name, /, **args) -> str:
        return (self.hands if name in fh.NAMES else self.work).call(name, args)[0]


# ---------------------------------------------------------------- A: nothing on the screen

def case_window():
    name = "fixer-hidden-" + os.urandom(4).hex()
    code, out, there, his = run([PY, "-c", f"import tkinter as t; r = t.Tk(); r.title('{name}'); r.geometry('90x40'); r.after(2500, r.destroy); r.mainloop(); print('done')"], name)
    check((code, out.strip()) == (0, "done"), f"a program with a window runs to its end: {code} {out[-300:]}")
    check(there and not his, f"its window is where nobody sees it: {there} {his}")
    code, out, there, his = run([PY, "-c", "import subprocess, sys; print(subprocess.run([sys.executable, '-c', \"import ctypes, time; ctypes.windll.kernel32.SetConsoleTitleW('"
                                 + name + "'); time.sleep(2.5)\"], creationflags=0x10).returncode)"], name)
    check((code, out.strip()) == (0, "0") and there and not his, f"nor a console of its own that a program in it opens: {code} {out[-300:]} {there} {his}")


def case_desktop():
    code, out, *_ = run([PY, "-c", MY_DESK + "print(b.value)\nu.OpenDesktopW.restype = ctypes.c_void_p\nprint([bool(u.OpenDesktopW(b.value, 0, False, a)) for a in (0x2, 0x100, 0x40000, 0x80000)])"])
    name, rights = out.split()[0], out.strip().splitlines()[-1]
    check(name.startswith("Fixer-") if ON_HIS else name == desk(), f"it has a desktop of its own: {name}")
    if ON_HIS:
        check(rights == "[True, False, False, False]", f"which it can use, not show, and not open further: {rights}")
        check(run([PY, "-c", MY_DESK + "print(b.value)"], shown=True)[1].strip() == desk(), "only one that is to be shown is on his")
    code, out, *_ = run([PY, "-c", "import os; print(os.environ.get('MPLBACKEND'), 'BROWSER' in os.environ)"], shown=True)
    check(out.strip() == "None False", f"and that one opens what it likes: {out}")
    real, got = wall._launch, []

    def fake(*a, **k):
        got.append((a[4], k.get("shown")))
        raise wall.Off("not started")
    wall._launch = fake
    try:
        for more in ([], ["--window"]):
            with contextlib.redirect_stderr(io.StringIO()):
                wall.main(["--cwd", str(ROOT / "tmp"), *more, "--", PY, "-V"])
    finally:
        wall._launch = real
    check(got == [(0, False), (0x10, True)], f"the command line: only --window is shown: {got}")


def case_opening():
    """What asks Windows to open a link or a file in his programs."""
    hits = []

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        link = f"http://127.0.0.1:{server.server_port}/?a=1&b=2"
        code, out, *_ = run([PY, "-c", f"import webbrowser; print(webbrowser.open('{link}'))"])
        check((code, out.strip()) == (0, "True") and not hits, f"a link opened by Python goes nowhere: {code} {out[-300:]} {hits}")
    finally:
        server.shutdown()
        server.server_close()
    # his Explorer, through which Windows shows folders and the newer apps, does not answer a program of this rank
    code, out, *_ = run(["powershell.exe", "-NoProfile", "-Command", "try{[void][Activator]::CreateInstance([type]::GetTypeFromCLSID('9BA05972-F6A8-11CF-A442-00A0C90A8F39'));'open'}catch{'refused'}"])
    check(out.strip() == "refused", f"his Explorer is out of reach: {out[-300:]}")


def case_terminal():
    c = Chat()
    c.do("projects", action="new", name="unseen")
    (fw._at(c.work.turn.pid) / "e.py").write_text(MY_DESK + "import os; print(b.value, os.environ.get('MPLBACKEND'))", encoding="utf-8")
    got = c.do("terminal", command=f'& "{PY}" e.py')
    check(("Fixer-" if ON_HIS else desk()) in got and "Agg" in got, f"a command is not seen: {got[-400:]}")
    (fw._at(c.work.turn.pid) / "d.py").write_text(MY_DESK + "print('desk', b.value)", encoding="utf-8")
    got = c.do("run_code", what="file", path="d.py")
    check(("desk Fixer-" if ON_HIS else "desk " + desk()) in got, f"nor the project's own code: {got[-400:]}")
    real, shown = wall.start, []

    def start(*a, **k):
        shown.append(k.get("shown"))
        return real(*a, **{**k, "shown": False})
    wall.start = start
    try:
        c.do("terminal", command="echo a", window=True)
        c.do("terminal", command="echo b")
        c.do("terminal", command="echo c", window="yes")
    finally:
        wall.start = real
    check(shown == [True, False, False], f"his screen is for the one call that says so: {shown}")
    tools = {t["function"]["name"]: t["function"] for t in fh.tools()}
    check(tools["terminal"]["parameters"]["properties"]["window"]["type"] == "boolean" and "window" not in tools["terminal"]["parameters"]["required"], "the choice is there")


def case_starts():
    """Every program these files start themselves is started without a console window."""
    for f in ("fixer_desktop.py", "fixer_box.py", "fixer_tools.py", "fixer_engines.py", "fixer_links.py", "fixer_place.py", "fixer_work.py", "fixer_term.py",
              "browser_service.py", "fixer_secure.py"):
        text = (HERE / f).read_text(encoding="utf-8")
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) \
                    and n.func.value.id == "subprocess" and n.func.attr in ("run", "Popen", "call", "check_call", "check_output"):
                own = f == "fixer_box.py" and "import socket" in ast.unparse(n)      # (what its check starts, from inside the box)
                check(own or any(k.arg == "creationflags" for k in n.keywords), f"{f}:{n.lineno} starts a program with a window")
        if f != "fixer_tools.py":                        # (there: an installer he said yes to)
            check("os.startfile" not in text and "webbrowser." not in text, f"{f} opens something on his screen")


# ---------------------------------------------------------------- B: its own models

def case_models():
    hub = ROOT / "models" / "q7secret" / "hub"
    one, two = hub / "models--a--one" / "snapshots" / "r1", hub / "models--b--two" / "snapshots" / "r1"
    st_file(one / "unet" / "one.safetensors", {"a": 0})
    st_file(two / "two.safetensors", {"a": 0})
    (ROOT / "local.json").write_text("{}", encoding="utf-8")
    Env.PACKS = [{"id": "a/one", "name": "One", "kind": "picture", "size": 5, "at": [one]}, {"id": "b/two", "name": "Two", "kind": "chat", "size": 7, "at": [two / "two.safetensors"]}]
    c = Chat()
    c.do("projects", action="new", name="uses-models")
    got = c.do("models", action="list")
    check("picture: One" in got and "chat: Two" in got and "q7secret" not in got, f"which are here, not where: {got}")
    file = one / "unet" / "one.safetensors"
    size = f'& "{PY}" -c "import os,sys; print(\'size\', os.path.getsize(sys.argv[1]))" "{file}"'
    check("a part of Fixer itself" in c.do("terminal", command=size), "not before it was asked for")
    got = c.do("models", action="open", name="one")
    check(str(one) in got and "one.safetensors" in got and "two" not in got.casefold(), f"where one is, and only that one: {got}")
    got = c.do("terminal", command=size)
    check(f"size {file.stat().st_size}" in got, f"a run reads it: {got[-400:]}")
    was = file.read_bytes()
    got = c.do("terminal", command=f'Set-Content -LiteralPath "{file}" -Value x; Set-Content -LiteralPath "{one}\\new.txt" -Value x; Remove-Item -LiteralPath "{file}"')
    check(file.read_bytes() == was and not (one / "new.txt").exists(), f"and changes nothing there: {got[-300:]}")
    for p in (two / "two.safetensors", hub, one.parent, Path(str(one) + "x"), f"{one}\\..\\..\\..", ROOT / "local.json", ROOT / "fixer_desktop.py", ROOT / "self" / "yes.json"):
        check("a part of Fixer itself" in c.do("terminal", command=f'type "{p}"'), f"still refused: {str(p)[len(str(ROOT)):]}")
    check("a part of Fixer itself" in Chat("chat:b").do("terminal", command=size), "nor in another chat")
    c.do("models", action="open", name="b/two")
    check("a part of Fixer itself" not in c.do("terminal", command=f'& "{PY}" -c "print(1)" "{two}\\two.safetensors"'), "a model that is one file")
    check("a part of Fixer itself" in c.do("terminal", command=f'dir "{two}"'), "is that file and not its folder")
    Env.PACKS = [*Env.PACKS, {"id": "added/vae/one", "name": "One", "kind": "picture", "size": 5, "at": [one]}]
    got = c.do("models", action="list")
    check("One (a/one)" in got and "One (added/vae/one)" in got and "Two (" not in got, f"two of one name are told apart: {got}")
    check("more than one: One (a/one), One (added/vae/one)" in c.do("models", action="open", name="one") and str(one) in c.do("models", action="open", name="a/one"), "and opened by that")
    real, c.work.isolated = c.work.isolated, lambda: True
    check("isolated" in c.do("models", action="open", name="b/two"), "an isolated project is told that it can't read one")
    c.work.isolated = real
    check("no such model" in c.do("models", action="open", name="three") and "say which" in c.do("models", action="open"), "one that is not here")


def case_server():
    """The real list, on a stand-in for the server's folders."""
    real = fd._chat_packs, fd._installed_models, fd._snapshot, fd.PICTURES_ADDED
    d = Path(LAB) / "real"
    st_file(d / "added" / "vae" / "mine.safetensors", {"decoder.x": 0})
    (d / "p.basalt").write_bytes(b"x")
    try:
        fd._chat_packs = lambda: {"basalt/p": d / "p.basalt"}
        fd._installed_models = lambda: [{"id": "pic", "name": "Pic", "kind": "picture", "repos": ["a/x", "a/y"], "size": 3, "in_use": False},
                                        {"id": "basalt/p", "name": "p", "kind": "chat", "repos": [], "size": 1, "in_use": False}]
        fd._snapshot, fd.PICTURES_ADDED = lambda repo: d / repo if repo == "a/x" else None, d / "added"
        rows = fd._HandsEnv.models()
        check([(m["kind"], m["name"]) for m in rows] == [("picture", "Pic"), ("chat", "p"), ("picture", "mine")], f"all kinds: {rows}")
        check([fd._HandsEnv.model_files(m["id"]) for m in rows] == [[d / "a/x"], [d / "p.basalt"], [d / "added" / "vae" / "mine.safetensors"]], "and where each is")
        check(fd._HandsEnv.model_files("nope") == [], "one that is not")
    finally:
        fd._chat_packs, fd._installed_models, fd._snapshot, fd.PICTURES_ADDED = real


def case_made():
    """A trained add-on and a model of the project go into the libraries by the same way as fetched ones."""
    c = Chat()
    c.do("projects", action="new", name="trains")
    top = fw._at(c.work.turn.pid)
    st_file(top / "out" / "style.safetensors", {"unet.a.lora_A.weight": 0, "unet.a.lora_B.weight": 0}, {"note": "x"})
    was = (top / "out" / "style.safetensors").read_bytes()
    family = next(iter(fd.LORA_FAMILIES))
    got = c.do("place", item="out/style.safetensors", **{"as": "add_on", "to": family, "name": "my style"})
    lib = fd._lora_lib()
    check("is with the add-ons" in got and [e["family"] for e in lib.values()] == [family], f"an add-on it trained: {got} {list(lib.values())}")
    f = fd._lora_path(next(iter(lib), "none"))
    check(f is not None and f.is_file() and not wall._low(wall._marked(f)), "in the store, closed to programs")
    check((top / "out" / "style.safetensors").read_bytes() == was, "the project keeps its own")
    check(not any(ff.held_file(x).exists() for x in ff.cards("chat:a")), "and no copy is left between")
    (top / "bad.safetensors").write_bytes(b"not weights")
    n = len(ff.cards("chat:a"))
    got = c.do("place", item="bad.safetensors", **{"as": "add_on", "to": family})
    check(got.startswith("Not done") and len(ff.cards("chat:a")) == n and len(fd._lora_lib()) == 1, f"what is none is not taken: {got}")
    check((top / "bad.safetensors").is_file(), "and stays in the project")
    st_file(top / "vae.safetensors", {"decoder.a": 0, "quant_conv.b": 0})
    got = c.do("place", item="vae.safetensors", **{"as": "picture_model"})
    to = fd.PICTURES_ADDED / "vae" / "vae.safetensors"
    check("picture models" in got and to.is_file() and not wall._low(wall._marked(to)), f"a part of a picture model: {got}")
    check("taken back" in c.do("place", **{"as": "undo"}) and not to.exists(), "and back again")
    ident = next(x["id"] for x in ff.cards("chat:a") if x["name"] == "vae.safetensors")
    check("`vae.safetensors`" in c.do("place", item=ident, **{"as": "picture_model"}) and to.is_file(), "and again by its id, under its own name")
    check(c.do("place", item="nothing.safetensors", **{"as": "add_on"}).startswith("Not done"), "a file that is not there")

    st_file(top / "merged" / "model.safetensors", {"model.layers.0.a": 0})
    (top / "merged" / "config.json").write_text('{"model_type": "x"}', encoding="utf-8")
    (top / "merged" / "tokenizer.json").write_text("{}", encoding="utf-8")
    (top / "merged" / "train.py").write_text("x", encoding="utf-8")
    copies: list = []
    card = place._from_project("chat_model", "merged", c.hands, copies)
    check(card["name"] == "model.safetensors" and set(place._repo(card)) == {"model.safetensors", "config.json", "tokenizer.json"},
          f"the weights of a chat model with what belongs to them, and no code: {set(place._repo(card))}")

    asks = fh.Hands.web_asks
    fh.Hands.web_asks = lambda self: True
    try:
        got = c.hands.call("place", {"item": "out/style.safetensors", "as": "add_on", "to": family}, True)[0]
        text = c.hands.question()
        check("Waits for my yes" in got and "`trains`" not in text and "out/style.safetensors" in text and "from the project" in text, f"after web reading he is asked, as for any other: {got} {text}")
    finally:
        fh.Hands.web_asks = asks


def case_made_anew():
    """Train, add, train again, add again: what goes in is the file as it is in the project now; and his folders still get it."""
    c = Chat("chat:n")
    c.do("projects", action="new", name="again")
    top, family = fw._at(c.work.turn.pid), next(iter(fd.LORA_FAMILIES))
    lora = lambda n, at="lora.safetensors": st_file(top / at, {"unet.a.lora_A.weight": 0, "unet.a.lora_B.weight": 0}, {"n": str(n)})  # noqa: E731
    sums = lambda: {e["sha256"] for e in fd._lora_lib().values()}  # noqa: E731
    sha = lambda at="lora.safetensors": hashlib.sha256((top / at).read_bytes()).hexdigest()  # noqa: E731
    was = len(sums())
    for n in range(3):
        lora(n)
        got = c.do("place", item="lora.safetensors", **{"as": "add_on", "to": family})
        check("is with the add-ons" in got and sha() in sums() and len(sums()) == was + n + 1, f"trained and added, time {n + 1}: {got}")
    row = len(ff.cards("chat:n"))
    got = c.do("place", item="lora.safetensors", **{"as": "add_on", "to": family})
    check("in place already" in got and len(sums()) == was + 3 and len(ff.cards("chat:n")) == row, f"the same one again is said: {got}")
    lora(7, "out/lora.safetensors")
    c.do("place", item="out/lora.safetensors", **{"as": "add_on", "to": family})
    lora(8)
    c.do("place", item="lora.safetensors", **{"as": "add_on", "to": family})
    check(sha("out/lora.safetensors") in sums() and sha() in sums(), "one of the same name in a folder does not stand for it")
    ident = ff.cards("chat:n")[-1]["id"]
    lora(9)
    c.do("place", item=ident, **{"as": "add_on", "to": family})
    check(sha() in sums(), "by the id of an earlier copy it is the newest too")

    # a folder of his, before and after
    his, put, real = Path(LAB) / "his", [], (place._folder, place._courier)
    his.mkdir()
    place._folder = lambda said, env: his

    def courier(job):
        put.extend((n, Path(f).read_bytes()) for f, n, _ in job["files"])
        return [[f, str(his / n), "", ""] for f, n, _ in job["files"]]
    place._courier = courier
    try:
        lora(10)
        for item in ("lora.safetensors", "out/lora.safetensors", ident, "again/lora.safetensors", "lora.safetensors"):
            c.hands.needs.clear()
            got = c.do("place", item=item, to="desktop", **{"as": "pc_folder"})
            if "Waits for my yes" in got:
                part = c.hands.needs[0]["part"]
                got = place.approved(part, c.hands)
            now = (top / ("out/lora.safetensors" if item.startswith("out") else "lora.safetensors")).read_bytes()
            check(put and put[-1] == ("lora.safetensors", now), f"in his folder, by {item}: {got}")
            c.do("place", item="lora.safetensors", **{"as": "add_on", "to": family})
        lora(11, "deep/only.safetensors")
        c.do("place", item="deep/only.safetensors", **{"as": "add_on", "to": family})
        c.hands.needs.clear()
        got = c.do("place", item="only.safetensors", to="desktop", **{"as": "pc_folder"})
        got = place.approved(c.hands.needs[0]["part"], c.hands) if c.hands.needs else got
        check(put[-1] == ("only.safetensors", (top / "deep/only.safetensors").read_bytes()), f"and by its bare name once it was added: {got}")
    finally:
        place._folder, place._courier = real
        c.hands.needs.clear()

    # models: beside the earlier one
    part = lambda n: st_file(top / "v.safetensors", {"decoder.a": 0, "quant_conv.b": 0}, {"n": str(n)})  # noqa: E731
    added = fd.PICTURES_ADDED / "vae"
    for n, name in enumerate(("v", "v-2", "v-3")):
        part(n)
        got = c.do("place", item="v.safetensors", **{"as": "picture_model"})
        check(f"`{name}.safetensors`" in got and (added / f"{name}.safetensors").read_bytes() == (top / "v.safetensors").read_bytes(), f"a model trained again: {got}")
    check("in place already" in c.do("place", item="v.safetensors", **{"as": "picture_model"}) and not (added / "v-4.safetensors").exists(), "the same one twice is not")

    for n, name in enumerate(("m.basalt", "m-2.basalt")):
        (top / "m.basalt").write_bytes(struct.pack("<8sIIQBB6s32s", b"BASALTMF", 1, 1, 0, 0, 0, b"", b"") + struct.pack("<64sQQ32sB15s", b"a", 0, 8, b"", 0, bytes([n])))
        got = c.do("place", item="m.basalt", **{"as": "chat_model"})
        to = Env.chat_folder() / name
        check(f"`{name}`" in got and to.is_file() and to.read_bytes() == (top / "m.basalt").read_bytes(), f"a chat model made again: {got}")

    # a question between: what is there at his yes
    asks = fh.Hands.web_asks
    fh.Hands.web_asks = lambda self: True
    try:
        ask = lambda: c.hands.call("place", {"item": "v.safetensors", "as": "picture_model"}, True)[0]  # noqa: E731
        part(20)
        check("Waits for my yes" in ask(), "after web reading he is asked")
        part(21)
        check("Waits for my yes" in ask() and len(c.hands.needs) == 1, f"asked again it is one question: {c.hands.needs}")
        one = c.hands.needs[0]["part"]
        part(22)
        got = place.approved(one, c.hands)
        check((added / "v-4.safetensors").is_file() and (added / "v-4.safetensors").read_bytes() == (top / "v.safetensors").read_bytes(), f"his yes puts in what is there now: {got}")
        c.hands.needs.clear()
        part(23)
        ask()
        one = c.hands.needs[0]["part"]
        check(ff.load(one["item"]) is not None, "a copy waits")
        place.dropped(one, c.hands)
        check(ff.load(one["item"]) is None and (top / "v.safetensors").is_file(), "and goes with his no")
        ask()
        one = c.hands.needs[-1]["part"]
    finally:
        fh.Hands.web_asks = asks
        c.hands.needs.clear()
    part(24)
    got = c.do("place", item="v.safetensors", **{"as": "picture_model"})
    check((added / "v-5.safetensors").read_bytes() == (top / "v.safetensors").read_bytes(), f"nor does a copy left by an open question go in: {got}")
    check(not any(ff.held_file(x).exists() for x in ff.cards("chat:n")), "no copy is left between")

    was = (top / "v.safetensors").read_bytes()
    ident = ff.cards("chat:n")[-1]["id"]
    c.do("place", **{"as": "undo"})
    (top / "v.safetensors").unlink()
    c.do("place", item="v.safetensors", **{"as": "picture_model"})
    check((added / "v-5.safetensors").read_bytes() == was and ff.load(ident)["state"] == "placed", "what was taken back goes in again when the project has it no more")
    check(c.do("place", item="v.safetensors", **{"as": "picture_model"}).startswith("Not done"), "but not twice")

    # fetched ones keep their name
    card = ff.new_card("chat:n", "default", "", name="lora.safetensors", source="him", state="ready")
    ff.held_file(card).write_bytes(b"fetched")
    check(place._find("add_on", "lora.safetensors", c.hands, [])[0]["id"] == card["id"], "a fetched one that waits is what its name says")
    ff.held_file(card).unlink()
    ff.change(card["id"], state="placed")
    copies: list = []
    check(place._find("add_on", "lora.safetensors", c.hands, copies)[0].get("made"), "one that is in place does not hide the project's")
    for x in copies:
        ff.remove(x["id"])


def case_converted_once():
    """A chat model that has to be converted: unchanged it is not converted or added again, trained again it goes in beside the earlier one.
    The converter is a stand-in."""
    c, ran, jobs = Chat("chat:v"), [], []
    c.do("projects", action="new", name="conv")
    top, models = fw._at(c.work.turn.pid), Env.chat_folder()
    pack = lambda n: struct.pack("<8sIIQBB6s32s", b"BASALTMF", 1, 1, 0, 0, 0, b"", b"") + struct.pack("<64sQQ32sB15s", b"a", 0, 8, b"", 0, bytes([n]))  # noqa: E731
    breaks: list = []

    def convert(tool, source, out, *_):
        ran.append(source)
        if breaks:
            raise breaks[0] if isinstance(breaks[0], Exception) else place.fe.Bad("no")
        out.write_bytes(pack(len(ran)))
    there = lambda: sorted(p.name for p in models.glob("*") if p.name.startswith(("tuned", "small", "odd")))  # noqa: E731
    left = lambda: [x["name"] for x in ff.cards("chat:v") if ff.held_file(x).exists()]  # noqa: E731

    def raw(n):
        st_file(top / "tuned" / "model.safetensors", {"model.layers.0.a": 0}, {"n": str(n)})
        (top / "tuned" / "config.json").write_text('{"model_type": "x"}', encoding="utf-8")
        (top / "tuned" / "tokenizer.json").write_text("{}", encoding="utf-8")
        (top / "tuned" / "train.py").write_text("x", encoding="utf-8")

    def job(self, card):
        jobs.append(card["id"])
        place.put(card, card["then"], self)
        return True
    names = ("converter", "start", "engine_for", "engine_name", "model_room", "free", "use_model", "model_back")
    was, real = {k: Env.__dict__[k] for k in names if k in Env.__dict__}, (place.fe.convert, place.fe.family, place.fe.gguf_fits, place._folder, place._courier)
    Env.converter, Env.start, Env.engine_for = staticmethod(lambda: Path(PY)), job, staticmethod(lambda kind: False)
    Env.engine_name, Env.model_room = staticmethod(lambda: "one"), staticmethod(lambda: 0)
    place.fe.convert, place.fe.family, place.fe.gguf_fits = convert, lambda kind: "x", lambda files, names: {"general.architecture": "x"}
    put = lambda item, **more: c.do("place", item=item, **{"as": "chat_model", **more})  # noqa: E731
    try:
        raw(1)
        got = put("tuned")
        check("being converted" in got and there() == ["tuned.basalt"] and len(ran) == 1, f"a folder of weights is converted: {got} {there()}")
        for item in ("tuned", "conv/tuned", "model.safetensors", ff.cards("chat:v")[-1]["id"]):
            got = put(item)
            check("in place already" in got and "`tuned.basalt`" in got and len(ran) == len(jobs) == 1 and there() == ["tuned.basalt"] and not left(), f"unchanged, by {item}: said, and not again: {got} {there()} {left()}")
        other = Chat("chat:w")
        other.do("projects", action="open", name="conv")
        got = other.do("place", item="tuned", **{"as": "chat_model"})
        check("in place already" in got and len(ran) == 1, f"nor from another chat: {got}")
        raw(2)
        got = put("tuned")
        check("being converted" in got and there() == ["tuned-2.basalt", "tuned.basalt"] and (models / "tuned-2.basalt").read_bytes() == pack(2), f"trained again it goes in as the newest: {got} {there()}")
        check("`tuned-2.basalt`" in put("tuned") and len(ran) == 2, "and that one is not made twice either")
        place.forget({"chat:v"})
        check("in place already" in put("tuned"), "still known when the chat that made it is gone")

        # his yes for what was added meanwhile
        asks = fh.Hands.web_asks
        raw(3)
        fh.Hands.web_asks = lambda self: True
        try:
            check("Waits for my yes" in c.hands.call("place", {"item": "tuned", "as": "chat_model"}, True)[0], "after web reading he is asked")
            part = c.hands.needs[0]["part"]
            raw(2)
            got = ""
            try:
                place.approved(part, c.hands)
            except ff.Trouble as e:
                got = str(e)
            check("in place already" in got and len(ran) == 2 and not left(), f"his yes makes no second one: {got} {left()}")
        finally:
            fh.Hands.web_asks = asks
            c.hands.needs.clear()

        # a GGUF file, and taking back
        (top / "small.gguf").write_bytes(b"GGUF" + b"1" * 40)
        put("small.gguf")
        check("small.basalt" in there() and len(ran) == 3, f"a GGUF file is converted: {there()}")
        got = put("small.gguf")
        check("in place already" in got and len(ran) == 3 and "small-2.basalt" not in there(), f"once: {got}")
        c.do("place", **{"as": "undo"})
        check("small.basalt" not in there() and "being converted" in put("small.gguf") and "small.basalt" in there() and len(ran) == 4, "taken back, it is made again")
        (models / "small.basalt").write_bytes(pack(99) + b"x")
        check("being converted" in put("small.gguf") and "small-2.basalt" in there(), "another file of that name does not stand for it")
        (top / "small.gguf").write_bytes(b"GGUF" + b"2" * 40)
        put("small.gguf")
        check("small-3.basalt" in there() and len(ran) == 6, f"made anew it goes in: {there()}")

        # one the converter can't do goes in as it is, once
        breaks.append(1)
        Env.engine_for = staticmethod(lambda kind: True)
        (top / "odd.gguf").write_bytes(b"GGUF" + b"3" * 40)
        put("odd.gguf")
        check("odd.gguf" in there() and len(ran) == 7, f"it is there for the other engine: {there()}")
        check("in place already" in put("odd.gguf") and len(ran) == 7 and "odd-2.gguf" not in there(), "and not tried again")
        breaks.clear()
        Env.engine_name = staticmethod(lambda: "two")
        check("being converted" in put("odd.gguf") and "odd.basalt" in there(), "until the engine is another")

        # what passes is tried again when asked: only the file's own fault is written down
        Env.free = staticmethod(lambda: 10 ** 12)
        for n, why in enumerate((place.fe.Bad("the engine's converter does not start here"), place.fe.Bad("the engine's converter did not end in six hours"),
                                 ff.Trouble("programs can't be run just now"), "no room")):
            name = f"odd-pass{n}"
            (top / f"{name}.gguf").write_bytes(b"GGUF" + bytes([65 + n]) * 40)
            breaks[:], count = [why], len(ran)
            Env.free = staticmethod(lambda: 10 ** 12)
            if why == "no room":                         # it ran out while the converter wrote
                breaks[:] = [place.fe.Bad("the engine's converter gave up")]
                Env.free = staticmethod(lambda c=count: 10 ** 12 if len(ran) == c else 5)
            put(f"{name}.gguf")
            check(f"{name}.gguf" in there() and len(ran) == count + 1, f"{why}: it goes in as it is: {there()}")
            Env.free = staticmethod(lambda: 10 ** 12)
            got = put(f"{name}.gguf")
            check(len(ran) == count + 2 and "It was not converted" in got and "in place already" in got and f"{name}-2.gguf" not in there(), f"{why}: tried again, and said why: {got}")
            breaks.clear()
            check("being converted" in put(f"{name}.gguf") and f"{name}.basalt" in there(), f"{why}: and done once it works")
        (top / "odd-bad.gguf").write_bytes(b"GGUF" + b"9" * 40)
        real_pack, pack = pack, lambda n: b"not a model"
        put("odd-bad.gguf")
        pack, count = real_pack, len(ran)
        check("odd-bad.gguf" in there() and "in place already" in put("odd-bad.gguf") and len(ran) == count, "one that comes out broken is not made again")
        ended = place.fe._ended
        for code, words, final in ((1, "ValueError: this architecture is not supported", True), (2, "error: no such layer", True),
                                   (1, "Traceback\nMemoryError", False), (1, "numpy ArrayMemoryError: Unable to allocate 9 GiB", False),
                                   (1, "OSError: [WinError 1455] The paging file is too small", False), (1, "OSError: [Errno 28] No space left on device", False),
                                   (1, "layer 12 of 48", False), (1, "", False), (0, "done", False), (0xC0000017, "error", False), (0xC000013A, "error", False),
                                   (-1, "error", False), (1, "PermissionError: [WinError 32]", False), (1, "error\n" + "\u2588" * 21900, False), (None, "error", False)):
            check((not ended(code, words).endswith(place.PASSES)) is final, f"{code} {words[:50]!r}: {ended(code, words)}")
        # with "use", and it could not be converted this time either: the reason is said
        (top / "odd-why.gguf").write_bytes(b"GGUF" + b"7" * 40)
        breaks[:] = [place.fe.Bad("the engine's converter was cut off")]
        put("odd-why.gguf")
        told = []
        Env.use_model = staticmethod(lambda slot, pack: ("Open", "before"))
        Env.start = lambda self, card: bool(told.append(place.put(card, card["then"], self))) or True
        put("odd-why.gguf", use=True)
        if c.hands.needs:
            place.approved(c.hands.needs[0]["part"], c.hands)
            c.hands.needs.clear()
        Env.start, got = job, "".join(told)
        check("It was not converted" in got and "was cut off" in got and "uses it" in got, f"in use, and why it is as it was: {got}")
        breaks.clear()
        for words in ("the engine's converter gave up", "the engine's converter does not say how it is used"):
            check(not words.endswith(place.PASSES), f"final: {words}")
        source = Path(place.fe.__file__).read_text(encoding="utf-8")
        check(all(f"the engine's converter {x.partition(' without')[0]}" in source and x.partition("gave up")[2] in source for x in place.PASSES), "the words are the converter's own")

        # unchanged and with use: it is put in use, not made again
        used, back = [], []
        Env.use_model, Env.model_back = staticmethod(lambda slot, pack: used.append(pack.name) or ("Open", "before")), staticmethod(lambda slot, pack, before: back.append((slot, pack.name, before)))
        count, whole = len(ran), there()
        for item, name in (("odd.gguf", "odd.basalt"), ("tuned", "tuned-2.basalt")):
            if item == "tuned":
                raw(2)
            got = put(item, use=True)
            if c.hands.needs:
                got = place.approved(c.hands.needs[0]["part"], c.hands)
                c.hands.needs.clear()
            check(used[-1:] == [name] and "uses it" in got and len(ran) == count and there() == whole and not left(), f"{item} is put in use: {got} {used} {left()}")
            c.do("place", **{"as": "undo"})
            check(back[-1:] == [("Open", name, "before")] and there() == whole, f"taken back, the model stays: {back} {there()}")
        (top / "small-own.basalt").write_bytes(pack(120))
        put("small-own.basalt")
        put("small-own.basalt", use=True)
        if c.hands.needs:
            place.approved(c.hands.needs[0]["part"], c.hands)
            c.hands.needs.clear()
        check(used[-1] == "small-own.basalt" and "small-own-2.basalt" not in there(), f"a finished model of ours too: {used} {there()}")
        c.do("place", **{"as": "undo"})
        # one that was fetched: its card says placed, its file is in the models
        card = ff.new_card("chat:v", c.hands.mode, c.hands.phone, name="small-web.basalt", url="https://f.example/small-web.basalt", state="ready")
        ff.held_file(card).write_bytes(pack(121))
        put(card["id"])
        check("in place already" in put(card["id"]) and "small-web.basalt" in there(), "in place, and said")
        got = put(card["id"], use=True)
        check(used[-1] != "small-web.basalt" and c.hands.needs, f"his yes is asked, as for a new one: {got}")
        if c.hands.needs:
            got = place.approved(c.hands.needs[0]["part"], c.hands)
            c.hands.needs.clear()
        check(used[-1] == "small-web.basalt" and "uses it" in got, f"and it is in use: {got}")
        c.do("place", **{"as": "undo"})
        check(back[-1][1] == "small-web.basalt" and "small-web.basalt" in there() and ff.load(card["id"])["state"] == "placed", "taken back: only the use")
        (models / "small-web.basalt").unlink()
        check("in place already" in put(card["id"], use=True), "one that is gone can't be put in use")
        c.hands.needs.clear()

        # one file of the folder, by its name, to a folder of his
        his, out = Path(LAB) / "his2", []
        his.mkdir()
        place._folder = lambda said, env: his
        place._courier = lambda job: [out.append(n) or [f, str(his / n), "", ""] for f, n, _ in job["files"]]
        got = c.do("place", item="model.safetensors", to="desktop", **{"as": "pc_folder"})
        if c.hands.needs:
            got = place.approved(c.hands.needs[0]["part"], c.hands)
        check(out == ["model.safetensors"], f"only that file: {out} {got}")
        place.forget(None)
        check(not sec.load_json_object(place._notes_file()).get("converted"), "erased with the rest")
    finally:
        place.fe.convert, place.fe.family, place.fe.gguf_fits, place._folder, place._courier = real
        for k in names:
            delattr(Env, k)
            if k in was:
                setattr(Env, k, was[k])
        c.hands.needs.clear()


def case_a_copy_into_the_project():
    """Into the project goes the file as it is now, and what waits for his yes goes on waiting."""
    c = Chat("chat:j")
    c.do("projects", action="new", name="copies")
    top, asks = fw._at(c.work.turn.pid), fh.Hands.web_asks
    part = lambda n: st_file(top / "s.safetensors", {"decoder.a": 0, "quant_conv.b": 0}, {"n": str(n)})  # noqa: E731
    part(1)
    fh.Hands.web_asks = lambda self: True
    try:
        c.hands.call("place", {"item": "s.safetensors", "as": "picture_model"}, True)
        one = c.hands.needs[0]["part"]
        part(2)
        got = c.do("place", item="s.safetensors", to="copy", **{"as": "project"})
        check((top / "copy" / "s.safetensors").read_bytes() == (top / "s.safetensors").read_bytes(), f"the file as it is now: {got}")
        check(len(c.hands.needs) == 1 and ff.load(one["item"]) is not None, "the question is still there")
        check("picture models" in place.approved(one, c.hands), "and his yes still counts")
        check(not any(ff.held_file(x).exists() for x in ff.cards("chat:j")), "no copy is left between")
    finally:
        fh.Hands.web_asks = asks
        c.hands.needs.clear()


def main() -> int:
    wall.open_places()
    for d in ("run", "self", "yes"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    check(wall.guard_me() and not wall.ready(), f"the wall holds: {wall.ready()}")
    try:
        for name, case in list(globals().items()):
            if name.startswith("case_") and (not sys.argv[1:] or any(w in name for w in sys.argv[1:])):
                try:
                    case()
                except Exception as e:                   # noqa: BLE001
                    import traceback
                    check(False, f"{name}: {type(e).__name__}: {e} {traceback.format_exc()[-700:]}")
    finally:
        term.forget(None)
        for d in ("work", "run"):
            with contextlib.suppress(Exception):
                sec.show_names(ROOT / d)
        fw._wipe(Path(LAB))
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    done = main()
    sys.stdout.flush()
    os._exit(done)
