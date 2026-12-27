"""Checks of saved workflows in chat (12-27, fixer_flows.py and its part of the server). Made-up graphs and file names, a made-up
list of nodes, a scripted model and a stand-in for the picture engine: no GPU, no engine, no network, nothing outside a
throwaway folder.

    python desktop/run_tests.py flows          (or this file alone, with the install's venv)
"""
from __future__ import annotations

import base64
import contextlib
import copy
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="fixer-flows-test-")
os.environ.update(FIXER_HOME=TMP, FIXER_COMFY="0", FIXER_GPU_VIDEO="0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402
import brain_agent as ba  # noqa: E402
import fixer_code  # noqa: E402
import fixer_desktop as fd  # noqa: E402
import fixer_flows as ff  # noqa: E402
import fixer_secure as sec  # noqa: E402

checks = failed = 0
LOGGED: list[str] = []
SAID = ("SECRET", "w1,", "model.safetensors", "safetensors", "nodetitle")    # what may never leave: see case_names


def check(ok, what: str) -> None:
    global checks, failed
    checks += 1
    if not ok:
        failed += 1
        print("FAIL:", what)


class Keep(logging.Handler):
    def emit(self, record):
        LOGGED.append(record.getMessage())


fd.log.addHandler(Keep())
fd.log.setLevel(logging.INFO)

UNET, TE, VAE = fd.KREA2_UNETS["int8"], fd.KREA2_TE, fd.KREA2_VAE
AIO = "Qwen-Rapid-AIO-NSFW-v23.safetensors"
ROOT = Path(TMP)
fd.LOCAL_FILE = ROOT / "local.json"                     # never the one beside the server


def put(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def snap(repo: str, *files: str) -> None:
    for f in files:
        put(fd.MODELS / "hub" / f"models--{repo.replace('/', '--')}" / "snapshots" / "abc123" / f)


def addon(name: str, **entry) -> None:
    fd._ensure_lora_store()
    put(fd.COMFY_LORAS / name)
    lib = fd._lora_lib()
    lib[name] = entry
    fd._lora_lib_write(lib)


def install() -> None:
    snap(fd.KREA2_REPO, f"diffusion_models/{UNET}", f"text_encoders/{TE}", f"vae/{VAE}", "diffusion_models/strange_model.safetensors")
    snap(fd.QWEN_AIO_REPO, f"v23/{AIO}")
    snap(fd.WAN_EXPLICIT_REPO, fd.WAN_EXPLICIT[0])
    snap(fd.QWEN21_LORA_REPO, fd.QWEN21_LORA_FILE)
    snap(fd.ANGLE_REPO, fd.ANGLE_FILE)
    addon("detail.safetensors", explicit=False)
    addon("spicy.safetensors", explicit=True)
    addon("stored-1a2b3c4d.safetensors", explicit=False)
    addon("twice-aaaaaaaa.safetensors", explicit=False)
    addon("twice-bbbbbbbb.safetensors", explicit=False)


OUTS = ("SaveImage", "SaveImageWebsocket", "PreviewImage", "PreviewAny", "SaveAnimatedWEBP", "SaveWEBM", "SaveVideo", "SaveAudio",
        "FixerFrames", "SaveLatent")
CLASSES = OUTS + ("UNETLoader", "CLIPLoader", "VAELoader", "CheckpointLoaderSimple", "CLIPTextEncode", "CLIPTextEncodeSDXL",
                  "EmptyLatentImage", "KSampler", "VAEDecode", "VAEEncode", "LoadImage", "LoadAudio", "LoadImageMask", "CreateVideo",
                  "LoraLoader", "LoraLoaderModelOnly", "UpscaleModelLoader", "PrimitiveString", "PrimitiveInt", "PrimitiveFloat",
                  "StringConcatenate", "ControlNetLoader", "FluxGuidance", "BasicScheduler", "RandomNoise", "BasicGuider",
                  "SamplerCustomAdvanced", "ConditioningCombine", "ImageScale", "ApiThing", "PackNode", "ReadsFolder",
                  "ImageScaleBy", "ImageScaleToTotalPixels", "WebcamCapture", "PythonEval", "SaveImageToPath")
NODES = {c: {"module": "nodes", "output": c in OUTS, "category": "x", "uploads": []} for c in CLASSES}
NODES["LoadImage"]["uploads"] = ["image"]
NODES["LoadAudio"]["uploads"] = ["audio"]
NODES["FixerFrames"]["module"] = "custom_nodes.fixer_frames"
NODES["SaveImageWebsocket"]["module"] = "custom_nodes.websocket_image_save"
NODES["ApiThing"].update(module="comfy_extras.nodes_api", category="api node/image")
NODES["PackNode"]["module"] = "custom_nodes.somebodys_pack"
NODES["CreateVideo"]["module"] = "comfy_extras.nodes_video"


def node(cls: str, **inputs) -> dict:
    return {"class_type": cls, "inputs": inputs}


def base(prompt: str = "a red fox", seed: int = 5, denoise: float = 0.6) -> dict:
    g = {"1": node("UNETLoader", unet_name=UNET, weight_dtype="default"),
         "2": node("CLIPLoader", clip_name=TE, type="krea2"),
         "3": node("VAELoader", vae_name=VAE),
         "4": node("CLIPTextEncode", text=prompt, clip=["2", 0]),
         "5": node("CLIPTextEncode", text="ugly", clip=["2", 0]),
         "6": node("EmptyLatentImage", width=1024, height=1024, batch_size=1),
         "7": node("KSampler", model=["1", 0], seed=seed, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple",
                   positive=["4", 0], negative=["5", 0], latent_image=["6", 0], denoise=denoise),
         "8": node("VAEDecode", samples=["7", 0], vae=["3", 0]),
         "9": node("SaveImage", images=["8", 0], filename_prefix="SECRET-prefix")}
    g["4"]["_meta"] = {"title": "SECRET nodetitle"}
    return g


def with_(g: dict, nid: str, **inputs) -> dict:
    g = copy.deepcopy(g)
    g[nid]["inputs"].update(inputs)
    return g


def adds(g: dict, **nodes) -> dict:
    g = copy.deepcopy(g)
    g.update({k.lstrip("n"): v for k, v in nodes.items()})
    return g


def photo_flow() -> dict:
    g = base()
    del g["6"]
    g.update({"20": node("LoadImage", image="example.png"), "21": node("VAEEncode", pixels=["20", 0], vae=["3", 0])})
    g["7"]["inputs"]["latent_image"] = ["21", 0]
    return g


def video_flow(**create) -> dict:
    g = base()
    del g["9"]
    g.update({"30": node("CreateVideo", images=["8", 0], fps=16, **create),
              "31": node("SaveVideo", video=["30", 0], filename_prefix="v", format="auto")})
    return g


def folder() -> Path:
    return fd._flows_dir()


def save(**files) -> None:
    """The workflow folder holds exactly these: name (without .json) -> graph, or bytes as they are."""
    shutil.rmtree(folder(), ignore_errors=True)
    folder().mkdir(parents=True)
    ff._READ.clear()                                    # (two made-up files can have one size and one time)
    for name, g in files.items():
        (folder() / f"{name}.json").write_bytes(g if isinstance(g, bytes) else json.dumps(g).encode())


def switch(on: bool) -> None:
    fd._change_local(lambda d: d.__setitem__("workflows", 1 if on else 0))


def one(g, nodes=NODES, safe: bool = False):
    """The one workflow `g` as it is judged."""
    save(only=g)
    return fd._flows(safe, nodes)[0]


def said(g, nodes=NODES) -> str:
    f = one(g, nodes)
    return ff.REASONS[f.reason][0] if f.reason else "Ready"


# ---------------------------------------------------------------- the engine, stood in for

PNG = (lambda b: (Image.new("RGB", (32, 32), (10, 20, 30)).save(b, "PNG"), b.getvalue())[1])(io.BytesIO())
RUNS: list = []                                          # (graph, the photo's size if it was there)
ENGINE: dict = {}


async def fake_run(wf, emit, cancel, previews=False, frames=False, label="x", audio=False):
    load = next((n["inputs"]["image"] for n in wf.values() if n["class_type"] == "LoadImage"), None)
    photo = fd.COMFY_PRIVATE / "input" / load if load else None
    RUNS.append((copy.deepcopy(wf), Image.open(photo).size if photo and photo.is_file() else None, photo))
    if ENGINE.get("fail"):
        raise ENGINE["fail"]
    if ENGINE.get("no_raw") and any(n["class_type"] == fd.FRAMES_NODE for n in wf.values()):
        raise fd._NoRawFrames("the job was refused")
    emit({"t": "status", "v": label})
    emit({"t": "progress", "v": 0.5, "node": "w7"})
    emit({"t": "preview", "v": "UA=="})
    emit({"t": "progress", "v": 1.0, "node": "w7"})
    if ENGINE.get("stop"):
        cancel.set()
        return []
    if any(n["class_type"] == fd.FRAMES_NODE for n in wf.values()):
        import numpy as np
        return [np.zeros((32, 32, 3), np.uint8) for _ in range(5)]
    if any(n["class_type"] == "CreateVideo" or n["class_type"] == ff.SOCKET for n in wf.values()) and ENGINE.get("video"):
        return [PNG] * 5
    takes = sum(n["class_type"] == ff.SOCKET for n in wf.values())         # one batch for each way out
    return [PNG] * takes * next((n["inputs"]["batch_size"] for n in wf.values() if "batch_size" in n["inputs"]), 1)


@contextlib.contextmanager
def engine(**how):
    saved = (fd._comfy_run, fd.COMFY.available, fd.COMFY.ensure_current, fd.COMFY.node_list, fd.COMFY.raw_frames, fd._room_for_pictures,
             fd._room_for_video, fd._worker_alive)
    fd._comfy_run = fake_run
    fd.COMFY.available, fd.COMFY.ensure_current = lambda: True, lambda status: None
    fd.COMFY.node_list, fd.COMFY.raw_frames = lambda: ENGINE.get("nodes", NODES), lambda: ENGINE.get("raw", True)
    fd._room_for_pictures, fd._room_for_video, fd._worker_alive = lambda: None, lambda status: None, lambda: False
    ENGINE.clear()
    ENGINE.update(how)
    RUNS.clear()
    try:
        yield
    finally:
        (fd._comfy_run, fd.COMFY.available, fd.COMFY.ensure_current, fd.COMFY.node_list, fd.COMFY.raw_frames, fd._room_for_pictures,
         fd._room_for_video, fd._worker_alive) = saved


def job(run: dict, prompt: str = "", safe=False, image: str = "", cancel=None, **more):
    """(frames, "" or why it was refused)."""
    out: list = []
    p = {"run": run, "prompt": prompt, "mode": "default", "mode_level": 0, "slot": "chat:t", "ack": True, **more}
    if safe is not None:
        p["safe"] = safe
    if image:
        p["image"] = image
    try:
        fd.job_workflow(p, out.append, cancel or threading.Event())
    except fd.UserFacing as e:
        return out, str(e)
    return out, ""


def photo_b64(w: int = 2000, h: int = 1100) -> str:
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


# ---------------------------------------------------------------- the chat

def talk(script: list, text: str = "hi", history=(), **payload):
    """One chat turn through the server's own code, the model a script: (frames, messages each round, tools each round as JSON)."""
    frames, saw, specs = [], [], []

    def model(p, emit, cancel, port):
        saw.append(json.loads(json.dumps(p["_raw"])))
        specs.append(json.dumps(p["_tools"]))
        step = script[min(len(saw), len(script)) - 1]
        if isinstance(step, str):
            emit({"t": "text", "v": step})
            return step, []
        return "", [{"id": f"c{len(saw)}_{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(step)]
    real = fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision, fd._prompt_tokens
    fd._chat_llama_once, fd.LLAMA.vision = model, True
    fd._prompt_tokens = lambda port, body, cancel=None, written=None: (len(json.dumps(body.get("messages"))) // 3, True)
    fd._web_results, fd._read_page = lambda q, n: [], lambda u, cancel=None: ""
    try:
        fd._chat_agent({"instructions": "me", "messages": [*history, {"role": "user", "text": text, **payload.pop("last", {})}],
                        **payload}, frames.append, threading.Event(), 1)
    finally:
        fd._chat_llama_once, fd._web_results, fd._read_page, fd.LLAMA.vision, fd._prompt_tokens = real
    return frames, saw, specs


def plan(frames):
    return next((f["v"] for f in frames if f["t"] == "plan"), None)


def tool_of(specs) -> dict | None:
    return next((t for t in json.loads(specs[0]) if t["function"]["name"] == "run_workflow"), None)


def act(args: dict, safe=False, has_photo: bool = False, **p) -> tuple:
    return fd._flow_action(args, {"caps": ["workflows"], "safe": safe, **p}, {"has_photo": has_photo})


# ---------------------------------------------------------------- cases

def case_off_changes_nothing():
    shutil.rmtree(folder(), ignore_errors=True)
    switch(False)
    plain = talk(["ok"], safe=False)
    cap = talk(["ok"], safe=False, caps=["workflows"])
    check(not folder().exists(), "off: the folder is not made")
    save(Poster=base())
    real, read = ff.survey, []
    ff.survey = lambda *a, **k: read.append(1) or real(*a, **k)
    try:
        off = talk(["ok"], safe=False, caps=["workflows"])
        check(not read and fd._flow_offer({"caps": ["workflows"], "safe": False}) == [], "off: the folder is not read")
        items = []
        fd.job_workflows({"action": "list", "safe": False}, items.append, threading.Event())
        check(items == [{"t": "info", "workflows": {"on": False, "items": []}}] and not read, f"off: the page gets nothing: {items}")
    finally:
        ff.survey = real
    switch(True)
    no_cap = talk(["ok"], safe=False)
    save(Broken=b"{", Empty=with_(base(), "1", unet_name="gone.safetensors"))
    unusable = talk(["ok"], safe=False, caps=["workflows"])
    save(Poster=base())
    code = fixer_code.tools([ff.tool(fd._flows(False, NODES), "", ba._INSTEAD)])
    for what, got in (("a phone that has it, off", cap), ("files in the folder, off", off), ("on, without the cap", no_cap),
                      ("on, only unusable files", unusable)):
        check(got[2] == plain[2], f"{what}: the tools are byte for byte the same")
        check(got[1] == plain[1], f"{what}: the prompt is byte for byte the same")
    check(not code, "a code chat leaves it out")
    on = talk(["ok"], safe=False, caps=["workflows"])
    check(tool_of(on[2]) and not tool_of(plain[2]) and on[1][0][0] == plain[1][0][0], "on with a usable one: the tool, and the system text as it was")
    check(on[2] == talk(["ok"], safe=False, caps=["workflows"])[2], "the same from message to message")


def case_tool_words():
    switch(True)
    two = adds(photo_flow(), n40=node("LoraLoaderModelOnly", model=["1", 0], lora_name="detail.safetensors", strength_model=0.8))
    two["7"]["inputs"]["model"] = ["40", 0]
    save(Poster=base(), Old_Photo=two, Turntable=video_flow(), Big_Mix=adds(base(), n50=node("Nowhere", x=1), n51=node("VAEDecode", samples=["50", 0], vae=["3", 0]),
                                                                            n52=node("SaveImage", images=["51", 0])))
    with engine():
        t = tool_of(talk(["ok"], safe=False, caps=["workflows", "carry"], exact_words=True)[2])["function"]
    props, about = t["parameters"]["properties"], t["description"]
    check(props["name"]["enum"] == ["Old Photo", "Poster", "Turntable"], f"the usable ones by title: {props['name']['enum']}")
    check("- Poster: words, seed, count, strength 0.05 to 1 (now 0.6)" in about, about)
    check("- Old Photo: needs a photo; words, seed, count, strength 0.05 to 1 (now 0.6)" in about and "add-on strength 0 to 2 (now 0.8)" in about, about)
    check("- Turntable: a video; words, seed, strength" in about, about)
    check(props["words"]["description"] == ba.PROMPT_OWN_WORDS and props["instead"] == ba._INSTEAD and "come_back" in props, f"{props}")
    check(props["setting"]["enum"] == ["strength", "guidance", "steps", "add-on strength"], f"{props['setting']}")
    check("a red fox" not in about + json.dumps(props), "the workflow's own words are never told")
    with engine():
        about = tool_of(talk(["ok"], safe=False, caps=["workflows"])[2])["function"]["description"]
    check(about.endswith("Not usable: Big Mix (Missing Node)"), about[-80:])
    bare = {"1": node("LoadImage", image="x.png"), "2": node("SaveImage", images=["1", 0])}
    save(Just=bare)
    t = ff.tool(fd._flows(False, NODES), "", ba._INSTEAD)["function"]
    check(set(t["parameters"]["properties"]) == {"name", "instead"} and "- Just: needs a photo" in t["description"],
          f"a property is there only if some workflow takes it: {t}")


def case_refusals():
    switch(True)
    link = ["8", 0]
    rows = [
        (b"{", "Not Readable"), (b'{"1": NaN}', "Not Readable"), (b'{"a":' * 40 + b"1" + b"}" * 40, "Not Readable"),
        (b"[" * 100_000, "Not Readable"), (json.dumps(base()).encode() + b" " * ff.MOST_BYTES, "Not Readable"), (b"\xff\xfe{}", "Not Readable"),
        (b'{"1": 1e999}', "Not Readable"),
        ({"nodes": [], "links": [], "version": 0.4}, "Wrong Format"),
        ({}, "Not a Workflow"), ([1], "Not a Workflow"), ({"1": {"inputs": {}}}, "Not a Workflow"),
        (with_(base(), "8", samples=["99", 0]), "Not a Workflow"), (with_(base(), "8", samples=["7", -1]), "Not a Workflow"),
        (with_(base(), "8", samples=["7", 0.5]), "Not a Workflow"), (with_(base(), "8", samples=[1, 2, 3]), "Not a Workflow"),
        (with_(base(), "7", model=["8", 0]), "Not a Workflow"),
        ({str(i): node("VAEDecode") for i in range(401)}, "Too Large"),
        ({**{str(i): node("ImageScale", image=[str(i - 1), 0]) for i in range(2, 202)}, "1": node("ImageScale"),
          "s": node("SaveImage", images=["201", 0])}, "Too Large"),
        ({"1": node("VAEDecode")}, "No Picture"), ({"1": node("PreviewAny", source=1)}, "No Picture"),
        (adds(base(), n60=node("SaveAudio", audio=link)), "Unknown Output"),
        (adds(base(), n60=node("SaveAnimatedWEBP", images=link, fps=8)), "Pictures and Video"),
        (video_flow(audio=["3", 0]), "Adds Sound"),
        (adds(base(), n60=node("Nowhere"), n8=node("VAEDecode", samples=["7", 0], vae=["60", 0])), "Missing Node"),
        (adds(base(), n60=node("PackNode"), n8=node("VAEDecode", samples=["60", 0], vae=["3", 0])), "Added Node"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("ApiThing")}, "Unsupported Node"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("LoadImageMask", image="a.png")}, "Unsupported Node"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("LoadAudio", audio="a.wav")}, "Unsupported Node"),
        (with_(base(), "8", folder="abc"), "Uses Other Files"), (with_(base(), "8", output_path="abc"), "Uses Other Files"),
        (with_(base(), "8", file_name=["60", 0]) | {"60": node("StringConcatenate", string_a="C", string_b="x")}, "Uses Other Files"),
        (with_(base(), "8", note=r"C:\Users\x"), "Uses Other Files"), (with_(base(), "8", note=r"\\nas\share"), "Uses Other Files"),
        (with_(base(), "8", note="/etc/passwd"), "Uses Other Files"), (with_(base(), "8", note="~/x"), "Uses Other Files"),
        (with_(base(), "8", note="a/../../b"), "Uses Other Files"), (with_(base(), "8", note="https://example.com/x"), "Uses Other Files"),
        (with_(base(), "8", note="FILE:x"), "Uses Other Files"), (with_(base(), "8", note={"__value__": "D:/x"}), "Uses Other Files"),
        (adds(photo_flow(), n22=node("LoadImage", image="other.png"), n8=node("VAEDecode", samples=["7", 0], vae=["22", 0])), "Several Photos"),
        (with_(photo_flow(), "8", mask=["20", 1]), "Needs a Mask"),
        (with_(base(), "1", unet_name="gone.safetensors"), "Missing Model"), (with_(base(), "1", unet_name="old.ckpt"), "Missing Model"),
        (with_(base(), "1", unet_name=["60", 0]) | {"60": node("StringConcatenate", string_a="a", string_b="b")}, "Uses Other Files"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("ControlNetLoader", control_net_name="c.safetensors")}, "Unsupported Node"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("LoraLoaderModelOnly", lora_name="gone.safetensors")}, "Missing Add-on"),
        (with_(base(), "8", x=["60", 0]) | {"60": node("LoraLoaderModelOnly", lora_name="twice.safetensors")}, "Missing Add-on"),
        (with_(base(), "4", text="a fox, embedding:thing"), "Missing Add-on"), (with_(base(), "5", text="EMBEDDING:x"), "Missing Add-on"),
        (with_(base(), "6", width=5000), "Too Large"), (with_(base(), "6", height="99999"), "Too Large"), (with_(base(), "6", batch_size=5), "Too Large"),
        (with_(base(), "7", steps=151), "Too Large"), (with_(video_flow(), "6", length=242), "Too Large"),
    ]
    for g, label in rows:
        check(said(g) == label, f"{label}: got {said(g)} for {str(g)[:200]}")
    for key, (label, sentence) in ff.REASONS.items():
        check(len(label) <= 22, f"a label of 22 at most: {label}")
    held = fd._held_files
    fd._held_files = lambda: {UNET.casefold()}
    try:
        check(said(base()) == "In a Test", "a model a blind test holds")
        check(said(with_(base(), "6", width=5000)) == "In a Test", "the first that applies wins: the test before the size")
    finally:
        fd._held_files = held
    check(said(with_(video_flow(), "6", batch_size=200)) == "Ready", "a video's batch may be larger")
    check(said(with_(base(), "1", unet_name="SUB/" + UNET.upper())) == "Ready", "by the last part of the name, any case")
    both = with_(adds(base(), n60=node("SaveAudio", audio=["8", 0]), n61=node("Nowhere"), n8=node("VAEDecode", samples=["61", 0], vae=["3", 0])), "1",
                 unet_name="gone.safetensors")
    check(said(both) == "Unknown Output", "the output before the node and the model")
    check(said(with_(both, "8", folder="x")) == "Unknown Output" and said(with_(base(), "8", folder="x") | {"9": node("SaveImage", images=["8", 0])}) == "Uses Other Files", "order")
    check(said(adds(base(), n60=node("Nowhere"))) == "Ready", "what no output reaches is dropped and not checked")
    with engine():
        for g, key in ((with_(base(), "6", width=5000), "large"), (with_(base(), "1", unet_name="gone.safetensors"), "model")):
            f = one(g)
            frames, why = job({"id": f.id})
            check(why == ff.REASONS[key][1] and not RUNS and not frames, f"the job says why and runs nothing: {why}")
        check(job({"id": "wf_000000000000"})[1] == fd._FLOW_GONE, "an id that isn't there")
    later = with_(adds(base(), n60=node("ConditioningZeroOut", conditioning=["5", 0])), "7", negative=["60", 0])   # allowed, not here
    save(Later=later)
    real_saved, f = fd._flow_nodes, None
    fd._flow_nodes = lambda ask=True: None
    try:
        f = fd._flows(False)[0]
        check(f.reason == "", "with no list it is offered")
        with engine():
            check(job({"id": f.id})[1] == ff.REASONS["node"][1] and not RUNS, "and refused when it runs")
        check(fd._flows(False)[0].reason == "node", "and listed as unusable from then on")
    finally:
        fd._flow_nodes = real_saved
        fd._FLOW_BAD.clear()


def case_fields():
    switch(True)
    f = one(base())
    check(f.fields == {"words": True, "seed": True, "photo": False, "count": True,
                       "settings": {"strength": {"lo": 0.05, "hi": 1, "now": 0.6}, "guidance": {"lo": 1, "hi": 20, "now": 1.0},
                                    "steps": {"lo": 1, "hi": 100, "now": 8}}}, f"{f.fields}")
    sdxl = adds(base(), n4=node("CLIPTextEncodeSDXL", text_g="one", text_l="one", clip=["2", 0]))
    check(one(sdxl).places["words"] == [("4", "text_g"), ("4", "text_l")], "one text under two names: both filled")
    check(not one(with_(sdxl, "4", text_l="two")).fields["words"], "two texts: not offered")
    two = adds(base(), n10=node("KSampler", model=["1", 0], seed=9, steps=8, cfg=1.0, positive=["4", 0], negative=["5", 0], latent_image=["7", 0], denoise=1.0),
               n8=node("VAEDecode", samples=["10", 0], vae=["3", 0]))
    f = one(two)
    check(f.places["words"] == [("4", "text")] and len(f.places["seed"]) == 2, "two samplers sharing one text")
    check("guidance" not in f.fields["settings"] and "steps" not in f.fields["settings"], "two cfg and steps literals: neither")
    check(f.fields["settings"]["strength"]["now"] == 0.6, "of two, the one below 1")
    check("strength" not in one(with_(two, "10", denoise=0.5)).fields["settings"], "two below 1: not offered")
    mixed = adds(base(), n11=node("CLIPTextEncode", text="other", clip=["2", 0]), n12=node("ConditioningCombine", conditioning_1=["4", 0], conditioning_2=["11", 0]))
    mixed["7"]["inputs"]["positive"] = ["12", 0]
    mixed["4"]["_meta"] = {}
    check(not one(mixed).fields["words"], "several texts and no title: not offered")
    mixed["11"]["_meta"] = {"title": "Positive Prompt"}
    check(one(mixed).places["words"] == [("11", "text")], "the one titled so is the words")
    linked = adds(with_(base(), "4", text=["40", 0]), n40=node("PrimitiveString", value="from a primitive"), n41=node("PrimitiveInt", value=77))
    linked["7"]["inputs"]["seed"] = ["41", 0]
    f = one(linked)
    g = ff.fill(f, "new words", 3)
    check(f.fields["words"] and f.fields["seed"] and "new words" in json.dumps(g) and "from a primitive" not in json.dumps(g)
          and not any(n["class_type"].startswith("Primitive") for n in g.values()), f"a linked primitive is the value: {g}")
    check(not one(with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", string_a="x", string_b="y")}).fields["words"], "text that is put together")
    custom = adds(base(), n50=node("RandomNoise", noise_seed=4), n51=node("BasicScheduler", model=["1", 0], steps=20, denoise=1.0, scheduler="simple"),
                  n52=node("FluxGuidance", conditioning=["4", 0], guidance=3.5), n53=node("BasicGuider", model=["1", 0], conditioning=["52", 0]),
                  n7=node("SamplerCustomAdvanced", noise=["50", 0], guider=["53", 0], sigmas=["51", 0], latent_image=["6", 0]))
    f = one(custom)
    check(f.places["words"] == [("4", "text")] and f.places["seed"] == [("50", "noise_seed")]
          and f.fields["settings"] == {"strength": {"lo": 0.05, "hi": 1, "now": 1.0}, "guidance": {"lo": 1, "hi": 20, "now": 3.5},
                                       "steps": {"lo": 1, "hi": 100, "now": 20}}, f"the custom sampler: {f.fields}")
    lora = adds(base(), n60=node("LoraLoader", model=["1", 0], clip=["2", 0], lora_name="detail.safetensors", strength_model=0.7, strength_clip=0.7))
    lora["7"]["inputs"]["model"] = ["60", 0]
    f = one(lora)
    check(f.places["add-on strength"] == [("60", "strength_model"), ("60", "strength_clip")], "both strengths when equal")
    check(one(with_(lora, "60", strength_clip=1.0)).places["add-on strength"] == [("60", "strength_model")], "else the model's")
    more = adds(lora, n61=node("LoraLoaderModelOnly", model=["60", 0], lora_name="detail.safetensors", strength_model=0.2))
    more["7"]["inputs"]["model"] = ["61", 0]
    check("add-on strength" not in one(more).fields["settings"], "two add-ons: not offered")
    bare = {"1": node("LoadImage", image="x.png"), "2": node("SaveImage", images=["1", 0])}
    check(one(bare).fields == {"words": False, "seed": False, "photo": True, "count": False, "settings": {}}, "nothing exposed is fine")
    batch = {"1": node("EmptyLatentImage", width=64, height=64, batch_size=2), "2": node("VAELoader", vae_name=VAE),
             "3": node("VAEDecode", samples=["1", 0], vae=["2", 0]), "4": node("SaveImage", images=["3", 0])}
    f = one(batch)
    check(f.fields["count"] and ff.fill(f, count=4)["w1"]["inputs"]["batch_size"] == 4, "no seed: the batch is the count")
    f = one(with_(base(), "6", batch_size=3))
    check(ff.fill(f, seed=1, count=2)["w6"]["inputs"]["batch_size"] == 1, "with a seed the batch is 1")
    check(not one(video_flow()).fields["count"], "a video has no count")


def case_fill_and_outputs():
    switch(True)
    g = adds(photo_flow(), n60=node("PreviewImage", images=["8", 0]), n61=node("PreviewAny", source=["4", 0]), n62=node("SaveImage", images=["8", 0]),
             n63=node("ImageScale", image=["8", 0]))
    g["7"]["_meta"] = {"title": "x"}
    g["7"]["extra"] = 1
    f = one(g)
    out = ff.fill(f, "a wolf", 11, None, "strength", 0.3, "wf_abc.png")
    classes = sorted(n["class_type"] for n in out.values())
    check(classes == sorted(["UNETLoader", "CLIPLoader", "VAELoader", "CLIPTextEncode", "CLIPTextEncode", "KSampler", "VAEDecode",
                             "LoadImage", "VAEEncode", "SaveImageWebsocket"]), f"saves replaced, previews and the unused dropped: {classes}")
    check(all(k.startswith("w") for k in out) and all(set(n) == {"class_type", "inputs"} for n in out.values()), "ids of its own, nothing else kept")

    def flat(graph):                                     # class and inputs, links as the class they come from
        return sorted((n["class_type"], name, f"<{graph[v[0]]['class_type']}:{v[1]}>" if isinstance(v, list) else v)
                      for n in graph.values() for name, v in n["inputs"].items() if n["class_type"] not in ff.OUTPUTS)
    before, after = flat({k: v for k, v in g.items() if k != "63"}), flat(out)
    changed = sorted(set(after) - set(before))
    check(changed == sorted([("CLIPTextEncode", "text", "a wolf"), ("KSampler", "seed", 11), ("KSampler", "denoise", 0.3),
                             ("LoadImage", "image", "wf_abc.png")]) and len(before) == len(after), f"nothing but the exposed changed: {changed}")
    check(f.graph["4"]["inputs"]["text"] == "a red fox", "the flow itself is not written over")
    v = ff.fill(one(video_flow()))
    check([n["class_type"] for n in v.values()].count("FixerFrames") == 1 and not any(n["class_type"] in ("CreateVideo", "SaveVideo") for n in v.values()), "a video ends in the frames node")
    for g in (video_flow(), adds(base(), n60=node("PreviewImage", images=["8", 0])), {**{k: v for k, v in base().items() if k != "9"}, "9": node("PreviewImage", images=["8", 0])},
              {**{k: v for k, v in base().items() if k != "9"}, "9": node("SaveWEBM", images=["8", 0], fps=24.0, filename_prefix="x")}):
        out = ff.fill(one(g))
        check(not any(n["class_type"] in ff.OUTPUTS - {ff.SOCKET} for n in out.values())
              and not any(x in n["inputs"] for n in out.values() for x in ("filename_prefix",)), f"no node that saves: {out}")


def case_folder():
    switch(True)
    save(Good=base(), Another=base())
    put(folder() / ".hidden.json", json.dumps(base()).encode())
    put(folder() / "note.txt")
    put(folder() / "Sub" / "in.json", json.dumps(base()).encode())
    outside = put(ROOT / "elsewhere.json", json.dumps(base()).encode())
    os.link(outside, folder() / "Linked.json")
    with contextlib.suppress(OSError, NotImplementedError):      # (needs a right Windows may not give)
        os.symlink(outside, folder() / "Pointed.json")
    check([f.title for f in fd._flows(False, NODES)] == ["Another", "Good"], f"only plain files directly in it: {[f.title for f in fd._flows(False, NODES)]}")
    save(**{f"n{i:03}": base() for i in range(105)})
    check(len(fd._flows(False, NODES)) == ff.MOST_FILES, "100 at most")


def case_names():
    switch(True)
    LOGGED.clear()
    long = "L" * 200
    save(**{"Zed__SECRET!!‮name": base(), long: base(), "my-flow": base(), "my flow": base(), "my_flow": base(), "‮!": base(),
            "a\x85b": with_(base(), "1", unet_name="SECRET-model.safetensors")})
    rows = fd._flows(False, NODES)
    titles = {f.name[:-5]: f.title for f in rows}
    check(titles["Zed__SECRET!!‮name"] == "Zed SECRETname" and titles[long] == "L" * 40 and titles["‮!"] == "Workflow" and titles["a\x85b"] == "ab",
          f"cleaned and capped: {titles}")
    check(sorted([titles["my flow"], titles["my-flow"], titles["my_flow"]]) == ["my flow", "my flow (2)", "my flow (3)"] and titles["my flow"] == "my flow",
          f"one title twice: {titles}")
    check(all(f.id.startswith("wf_") and len(f.id) == 15 for f in rows) and len({f.id for f in rows}) == len(rows), "ids")
    with engine():
        t = json.dumps(ff.tool(rows, "", ba._INSTEAD))
        page: list = []
        fd.job_workflows({"action": "list", "safe": False}, page.append, threading.Event())
        frames, why = job({"id": next(f.id for f in rows if f.title == "Zed SECRETname")}, "a fox")
        ENGINE["fail"] = fd._EngineSaid("The picture engine failed: SECRET-model.safetensors w1, nodetitle")
        frames2, why2 = job({"id": next(f.id for f in rows if f.title == "Zed SECRETname")})
    check(why == "" and why2 == "That workflow failed on the picture engine.", f"the engine's words don't pass: {why} / {why2}")
    everything = t + json.dumps(page) + json.dumps(frames + frames2) + "\n".join(LOGGED) + why2
    for x in ("Zed__SECRET", "!!", "‮", "\\u202e", "\x85", "\\u0085", "SECRET-model", "nodetitle", UNET, TE, "safetensors", "SECRET-prefix", ".json"):
        check(x not in everything, f"never shown: {x!r}")
    check(any("workflow wf_" in x for x in LOGGED), "a log line goes by the id")
    src = Path(fd.__file__).read_text(encoding="utf-8")
    check(src.count("raise _EngineSaid(") == 2 and issubclass(fd._EngineSaid, fd.UserFacing), "both of the engine's messages are marked")


def case_18():
    switch(True)

    def adult(g) -> bool:
        return one(g).adult

    def ck(name):                                        # (hung on an input the node does declare)
        return with_(base(), "8", vae=["60", 2]) | {"60": node("CheckpointLoaderSimple", ckpt_name=name)}

    def lora(name):
        return with_(base(), "7", model=["60", 0]) | {"60": node("LoraLoaderModelOnly", model=["1", 0], lora_name=name, strength_model=1.0)}
    check(not adult(base()), "the built-in maker's own files are everyday")
    check(not adult(lora("detail.safetensors")) and not adult(lora(fd.ANGLE_FILE)) and not adult(lora("stored.safetensors")), "an everyday add-on")
    g = lora("stored.safetensors")
    filled = json.dumps(ff.fill(one(g)))
    check("stored-1a2b3c4d.safetensors" in filled and '"stored.safetensors"' not in filled, f"the app's name for a stored add-on: {filled}")
    for what, g in (("the explicit merge", ck(AIO)), ("the Wan add-on", lora(fd.WAN_EXPLICIT[0])), ("2.1's explicit repo", lora(fd.QWEN21_LORA_FILE)),
                    ("my add-on marked 18+", lora("spicy.safetensors")), ("an unknown file", with_(base(), "1", unet_name="strange_model.safetensors")),
                    ("a missing model", with_(base(), "1", unet_name="gone.safetensors")), ("a missing add-on", lora("gone.safetensors")),
                    ("a file of no folder", with_(base(), "8", x=["60", 0]) | {"60": node("ControlNetLoader", control_net_name="c.safetensors")}),
                    ("unknown and too large", with_(with_(base(), "1", unet_name="strange_model.safetensors"), "6", width=9999))):
        check(adult(g), f"18+: {what}")
    real = fd._adult_models, fd._file_family
    fd._adult_models = lambda: {"krea2"}
    try:
        check(adult(base()), "18+: a maker that is")
    finally:
        fd._adult_models = real[0]
    put(fd.PICTURES_ADDED / "diffusion_models" / "Mine.safetensors")
    mine = with_(base(), "1", unet_name="Mine.safetensors")
    try:
        fd._file_family = lambda f: ""
        check(adult(mine), "18+: an added model of no family")
        fd._file_family = lambda f: "krea2"
        check(not adult(mine), "an added model of an everyday family is everyday")
        fd._adult_models = lambda: {"krea2"}
        check(adult(mine), "18+: of an 18+ family")
    finally:
        fd._adult_models, fd._file_family = real
    put(fd.PICTURES_ADDED / "upscale_models" / fd.UPSCALER[1])
    up = with_(base(), "8", vae=["60", 0]) | {"60": node("UpscaleModelLoader", model_name=fd.UPSCALER[1])}
    check(adult(up), "18+: a known name in models added is not the built-in file")
    shutil.rmtree(fd.PICTURES_ADDED)
    put(fd.PICTURES_ADDED / "vae" / VAE)
    check(not adult(base()), "but a reader or VAE of a known name is")
    put(fd.PICTURES_ADDED / "vae" / "other.safetensors")
    check(adult(with_(base(), "3", vae_name="other.safetensors")), "and another is not")
    shutil.rmtree(fd.PICTURES_ADDED)
    save(**{"nude study": base(), "nude broken": b"{", "Plain broken": b"{", "Strange": with_(base(), "1", unet_name="strange_model.safetensors"),
            "Gone": with_(base(), "1", unet_name="gone.safetensors"), "Spicy": lora("spicy.safetensors"), "Poster": base()})
    check([f.title for f in fd._flows(True, NODES)] == ["Plain broken", "Poster"], f"18+ off: {[f.title for f in fd._flows(True, NODES)]}")
    check(len(fd._flows(False, NODES)) == 7, "18+ on: all")
    hidden = [f for f in fd._flows(False, NODES) if f.title in ("Strange", "Spicy", "nude study")]
    with engine():
        for safe in (True, None):
            check(tool_of(talk(["ok"], caps=["workflows"], **({} if safe is None else {"safe": safe}))[2])["function"]["parameters"]["properties"]["name"]["enum"]
                  == ["Poster"], f"the tool with safe {safe}")
        about = tool_of(talk(["ok"], caps=["workflows"], safe=True)[2])["function"]["description"]
        check(not any(x in about for x in ("Strange", "Spicy", "nude", "Gone")), about)
        page: list = []
        fd.job_workflows({"action": "list"}, page.append, threading.Event())
        check([x["name"] for x in page[0]["workflows"]["items"]] == ["Plain broken", "Poster"], f"the page, safe missing: {page}")
        for f in hidden:
            for safe in (True, None, 0, "false"):
                check(job({"id": f.id}, safe=safe)[1] == fd._FLOW_GONE and not RUNS, f"refused with safe {safe!r}")
        check(act({"name": "Spicy"}, safe=True)[0].startswith("There is no workflow with that name. There are: Poster."), "not there for the chat")
        why, a = act({"name": "Spicy"}, safe=False)
        check(why == "" and job(a["run"], safe=True)[1] == fd._FLOW_GONE and not RUNS, "18+ went off between the plan and the job")
        check(job(a["run"], safe=False)[1] == "", "on, it runs")


def case_action():
    switch(True)
    save(Poster=base(), Old=photo_flow(), Turn=video_flow(), Bare={"1": node("LoadImage", image="x.png"), "2": node("SaveImage", images=["1", 0])})
    refusals = [
        ({"name": "nope"}, "There is no workflow with that name. There are: Bare, Old, Poster, Turn."),
        ({"name": "old"}, ba.CANT_PHOTO),
        ({"name": "Bare", "words": "x"}, None),
        ({"name": "Poster", "setting": "add-on strength", "values": [1]}, "Not started: Poster doesn't take that setting."),
        ({"name": "Poster", "values": [1]}, "Not started: give the setting and its values."),
        ({"name": "Poster", "setting": "strength"}, "Not started: give the setting and its values."),
        ({"name": "Poster", "setting": "strength", "values": [2]}, "Not started: strength goes from 0.05 to 1."),
        ({"name": "Poster", "setting": "steps", "values": [True]}, "Not started: steps goes from 1 to 100."),
        ({"name": "Poster", "setting": "guidance", "values": ["x"]}, "Not started: guidance goes from 1 to 20."),
        ({"name": "Poster", "setting": "strength", "values": [0.1] * 9}, "Not started: at most 8 pictures at once."),
        ({"name": "Poster", "setting": "strength", "values": [0.1] * 1000}, "Not started: at most 8 pictures at once."),
        ({"name": "Poster", "setting": "strength", "values": [0.1, 0.2, 0.3], "count": 3}, "Not started: at most 8 pictures at once."),
        ({"name": "Poster", "count": 9}, "Not started: count goes from 1 to 4."),
        ({"name": "Turn", "count": 2}, "Not started: a video is made one at a time."),
        ({"name": "Turn", "setting": "strength", "values": [0.2, 0.3]}, "Not started: a video is made one at a time."),
    ]
    for args, why in refusals:
        got = act(args, has_photo=args["name"] == "Bare")
        if why is None:
            check(got[0] == "Not started: Bare doesn't take words." and got[1] is None, f"{args}: {got}")
        else:
            check(got == (why, None), f"{args}: {got[0]}")
    check(act({"name": "Bare", "seed": 1}, has_photo=True)[0] == "Not started: Bare doesn't take a seed."
          and act({"name": "Bare", "count": 2}, has_photo=True)[0] == "Not started: Bare doesn't take a count.", "seed and count")
    why, a = act({"name": "poster", "words": "a\x00 wolf\nin embembedding:edding:x snow " + "y" * 5000, "seed": "7", "count": 2, "setting": "Strength",
                  "values": 0.3, "instead": True, "unet_name": "other.safetensors", "graph": {"1": {}}, "width": 4000})
    check(why == "" and a["tool"] == "workflow" and a["title"] == "Poster" and a["photo"] is False and a["video"] is False and a["line_up"] is False
          and set(a) == {"tool", "title", "photo", "video", "prompt", "run", "line_up", "asked", "answer"}, f"the action: {why} {a}")
    check(a["run"] == {"id": fd.fixer_flows.flow_id("Poster.json"), "seed": 7, "count": 2, "setting": "strength", "values": [0.3]}, f"{a['run']}")
    check("embedding:" not in a["prompt"] and "\x00" not in a["prompt"] and len(a["prompt"]) <= 4000 and a["prompt"].startswith("a wolf in x snow"), a["prompt"][:60])
    check(act({"name": "Poster"})[1]["line_up"] is True and act({"name": "Poster"})[1]["prompt"] == "" and act({"name": "Poster"})[1]["run"] == {"id": a["run"]["id"]},
          "nothing asked, nothing set")
    with engine():
        frames, saw, specs = talk([[("run_workflow", {"name": "Poster", "words": "a wolf", "setting": "strength", "values": [0.3, 0.5]})], "done"],
                                  "try my poster at two strengths", caps=["workflows", "steps"], safe=False)
    v = plan(frames)
    check(v and len(v["actions"]) == 1 and v["actions"][0]["tool"] == "workflow" and not {"asked", "answer"} & set(v["actions"][0])
          and v["actions"][0]["run"]["values"] == [0.3, 0.5] and "back" not in v and len(saw) == 1, f"the plan ends the answer: {v}")
    made = fd.MADE[-1]
    check(made["tool"] == "run_workflow" and made["args"] == {"name": "Poster", "words": "a wolf", "setting": "strength", "values": [0.3, 0.5]}
          and made["prompt"] == "a wolf", f"on record: {made}")
    with engine():
        frames, saw, _ = talk([[("run_workflow", {"name": "Poster", "come_back": True})], "done"], caps=["workflows", "carry"], safe=False, slot="chat:cb")
    v = plan(frames)
    check(v and v.get("back") and "come_back" not in json.dumps(v["actions"]), f"come back: {v}")
    with engine():
        frames, saw, _ = talk([[("run_workflow", {"name": "nope"})], "sorry"], caps=["workflows"], safe=False)
    check(plan(frames) is None and any(m["role"] == "tool" and m["content"].startswith("There is no workflow") for m in saw[-1]), "a refusal goes to the model")
    switch(False)
    frames, saw, _ = talk([[("run_workflow", {"name": "Poster"})], "sorry"], caps=["workflows"], safe=False)
    check(plan(frames) is None and any(m["role"] == "tool" and "no tool called run_workflow" in m["content"] for m in saw[-1]), "off, a call starts nothing")
    switch(True)
    past = [{"role": "user", "text": "run my poster"}, {"role": "assistant", "text": "(a picture) Drawn from: a heron", "did": "workflow"}]
    _, saw, _ = talk(["ok"], "again", history=past, caps=["workflows"], safe=False, slot="chat:past")
    calls = [c["function"]["name"] for m in saw[0] for c in m.get("tool_calls") or ()]
    check(calls == ["run_workflow"] and not any("It was not edited" in str(m.get("content")) for m in saw[0]), f"the history: {calls}")
    check(fd._past_tool({"did": "workflow"}, "", True) == "run_workflow" and fd._past_tool({}, "", True) == "make_video", "a video of one")


def case_echo():
    switch(True)
    save(Poster=base(), Turn=video_flow(), Old=photo_flow())
    ids = {f.title: f.id for f in fd._flows(False, NODES)}
    good = {"id": ids["Poster"], "seed": 1, "count": 1, "setting": "strength", "values": [0.5]}
    changed = "That workflow has changed. Ask for it again."
    with engine():
        for bad in ({**good, "values": [2]}, {**good, "values": [0.5] * 9}, {**good, "values": [0.5] * 1000}, {**good, "values": "0.5"}, {**good, "values": []},
                    {**good, "values": [True]}, {**good, "setting": "add-on strength"}, {**good, "setting": ["strength"]}, {**good, "seed": -1},
                    {**good, "seed": 2 ** 64}, {**good, "seed": "1"}, {**good, "count": 5}, {**good, "count": True}, {**good, "count": 4, "values": [0.5] * 3},
                    {**good, "graph": {}}, {**good, "width": 4000}, {"id": ids["Poster"], "values": [0.5]}, {"id": ids["Poster"], "setting": "steps"},
                    {"id": ids["Turn"], "count": 1}, {"id": ids["Turn"], "setting": "strength", "values": [0.2, 0.3]}):
            frames, why = job(bad)
            check(why == changed and not RUNS, f"refused: {str(bad)[:120]} -> {why}")
        for bad in (None, "x", [], {"id": "wf_123"}, {"id": ["a"]}):
            check(job(bad)[1] == fd._FLOW_GONE and not RUNS, f"no such run: {bad!r}")
        check(job({"id": ids["Old"]})[1] == "Add a photo first." and not RUNS, "a photo that isn't there")
        check(job({"id": ids["Old"]}, image="bm90IGEgcGljdHVyZQ==")[1] == "That photo can't be read." and not RUNS, "not a picture")
        save(Poster=with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", string_a="x", string_b="y")})
        check(job(good, "a wolf")[1] == changed and not RUNS, "the file no longer takes words")
        save()
        check(job(good)[1] == fd._FLOW_GONE, "the file is gone")
    switch(False)
    check(job(good)[1] == "Saved Workflows is off.", "off")
    switch(True)


def case_job():
    switch(True)
    save(Poster=base(), Old=photo_flow(), Turn=video_flow())
    ids = {f.title: f.id for f in fd._flows(False, NODES)}
    with engine():
        frames, why = job({"id": ids["Poster"], "seed": 7, "count": 2, "setting": "strength", "values": [0.3, 0.45]}, "a wolf")
        images = [f for f in frames if f["t"] == "image"]
        check(why == "" and len(RUNS) == 4 and len(images) == 4, f"two values twice: {why} {len(RUNS)}")
        check([(r[0]["w7"]["inputs"]["denoise"], r[0]["w7"]["inputs"]["seed"]) for r in RUNS] == [(0.3, 7), (0.3, 8), (0.45, 7), (0.45, 8)], "one seed per value, +1 per count")
        check([(f["index"], f["seed"], f["caption"]) for f in images] == [(0, 7, "Strength 0.3"), (1, 8, "Strength 0.3"), (2, 7, "Strength 0.45"), (3, 8, "Strength 0.45")],
              f"order and captions: {[(f['index'], f['seed'], f['caption']) for f in images]}")
        check(set(images[0]) == {"t", "v", "seed", "index", "words", "how", "note", "origin", "tool", "did", "caption"} and images[0]["words"] == "a wolf"
              and images[0]["tool"] == "Poster" and images[0]["did"] == "workflow" and images[0]["origin"] == "made", f"the frame: {images[0].keys()}")
        bar = [f["v"] for f in frames if f["t"] == "progress"]
        check(bar == sorted(bar) and bar[0] == 0.125 and bar[-1] == 1.0 and all(set(f) == {"t", "v"} for f in frames if f["t"] == "progress"), f"one bar: {bar}")
        check(any(f["t"] == "status" and f["v"] == "Running Poster… 2 of 4" for f in frames) and any(f["t"] == "preview" for f in frames), "status and previews pass")
        check(all(f["t"] in ("status", "progress", "preview", "image") for f in frames) and fd.COMFY.last_recipe is None, "nothing else")
        RUNS.clear()
        frames, why = job({"id": ids["Poster"]})
        frames2, _ = job({"id": ids["Poster"]})
        seeds = [f["seed"] for f in frames + frames2 if f["t"] == "image"]
        check(len(seeds) == 2 and seeds[0] != seeds[1] and RUNS[0][0]["w4"]["inputs"]["text"] == "a red fox" and frames[-1]["words"] == "",
              "a fresh seed, the file's own words, and they are not sent back")
        check([f["caption"] for f in frames if f["t"] == "image"] == [""], "no caption for one")
        RUNS.clear()
        frames, why = job({"id": ids["Old"]}, image=photo_b64())
        photo = RUNS[0][2]
        check(why == "" and RUNS[0][1] == (1536, 832) and photo.name.startswith("wf_") and not photo.exists() and frames[-1]["origin"] == "edited",
              f"the photo: {why} {RUNS[0][1]}")
        ENGINE["fail"] = fd._EngineSaid("x")
        RUNS.clear()
        check(job({"id": ids["Old"]}, image=photo_b64())[1] and RUNS[0][1] and not RUNS[0][2].exists(), "gone after a failure")
        ENGINE.clear()
        ENGINE["stop"] = True
        RUNS.clear()
        frames, why = job({"id": ids["Old"], "count": 3}, image=photo_b64())
        check(len(RUNS) == 1 and not RUNS[0][2].exists() and not [f for f in frames if f["t"] == "image"], "Stop: no more runs, no photo left")
    with engine():
        cancel = threading.Event()
        real = fake_run

        async def stop_after(wf, emit, c, **k):
            got = await real(wf, emit, c, **k)
            if len(RUNS) == 2:
                cancel.set()
                return []
            return got
        fd._comfy_run = stop_after
        frames, why = job({"id": ids["Poster"], "count": 4}, cancel=cancel)
        check(len(RUNS) == 2 and len([f for f in frames if f["t"] == "image"]) == 1, "Stop between runs")
    save(Turn=video_flow())
    turn = fd._flows(False, NODES)[0].id
    for how, runs in (({"raw": True}, 1), ({"raw": False, "video": True}, 1), ({"no_raw": True, "video": True}, 2)):
        with engine(**how):
            frames, why = job({"id": turn, "seed": 3})
            video = [f for f in frames if f["t"] == "video"]
            check(why == "" and len(RUNS) == runs and len(video) == 1 and not [f for f in frames if f["t"] == "image"], f"video {how}: {why} {len(RUNS)}")
            if video:
                v = video[0]
                check(set(v) == {"t", "v", "seconds", "width", "height", "seed", "origin", "tool", "did", "caption"} and v["seconds"] == 0.25
                      and (v["width"], v["height"], v["seed"], v["origin"], v["tool"], v["did"], v["caption"]) == (32, 32, 3, "made", "Turn", "workflow", "")
                      and base64.b64decode(v["v"])[4:8] == b"ftyp", f"the video frame: { {k: x for k, x in v.items() if k != 'v'} }")
    fd.COMFY.frames_ok = None
    with engine(stop=True):
        check(not [f for f in job({"id": turn})[0] if f["t"] == "video"] and not fd.VIDEO_BUSY.is_set(), "a stopped video sends nothing")


def case_server():
    switch(True)
    save(Poster=base(), Old=photo_flow(), Turn=video_flow(), Many=with_(base(), "6", batch_size=3))
    ids = {f.title: f.id for f in fd._flows(False, NODES)}
    kind = lambda name, **run: fd._job_kind("workflow", {"run": {"id": ids.get(name, name), **run}, "prompt": "x"})  # noqa: E731
    got = [kind("Poster"), kind("Old"), kind("Turn"), kind("Poster", count=2), kind("Poster", values=[1, 2]), kind("Many"), kind("wf_0"),
           fd._job_kind("workflow", {}), fd._job_kind("workflow", {"run": "x"})]
    check(got == ["picture", "edit", "video", "pictures", "pictures", "pictures", "picture", "picture", "picture"], f"the kinds: {got}")
    check("workflow" in fd.QUEUED_OPS and "workflows" in fd.IMMEDIATE and fd.JOBS["workflow"] is fd.job_workflow and fd.JOBS["workflows"] is fd.job_workflows
          and fd._target("workflow", {"run": {}, "safe": True}) is fd.job_workflow, "registered")
    check(fd._job_prompt({"prompt": "a wolf", "run": {}}) == "a wolf" and "run_workflow" in fd.fixer_self.MAKES, "the line's words; running one brings nothing in")
    out: list = []
    for on in (False, True):
        out.clear()
        fd.job_workflows({"action": "set", "on": on, "safe": False}, out.append, threading.Event())
        check(out[0]["workflows"]["on"] is on and fd._flows_on() is on and fd._phone_config_for_send()["workflows"] == int(on), f"set {on}: {str(out)[:200]}")
    items = out[0]["workflows"]["items"]
    check([x["name"] for x in items] == ["Many", "Old", "Poster", "Turn"] and all(set(x) == {"id", "name", "ok", "state"} and x["ok"] and x["state"] == "Ready" for x in items), f"{items}")
    for bad in ({"action": "set", "on": 1}, {"action": "set", "on": "true"}, {"action": "set"}, {"action": "delete"}, {}):
        try:
            fd.job_workflows(bad, out.append, threading.Event())
            check(False, f"refused: {bad}")
        except fd.UserFacing:
            check(fd._flows_on(), f"and nothing changed: {bad}")
    shutil.rmtree(folder())
    fd.job_workflows({"action": "list", "safe": False}, out.append, threading.Event())
    check(folder().is_dir(), "on: the folder is there")
    page = next(s["text"] for s in fd.instruction_sections() if s["title"].startswith("Its tools"))
    check("run_workflow" in page and "my saved picture workflows" in page, "on the page of instructions")
    y, paths = fd._comfy_paths_yaml(), fd._comfy_paths()
    check(y == "fixer:\n" + "".join(f"  {k}: |\n" + "".join(f"    {x.as_posix()}\n" for x in v) for k, v in paths.items())
          and list(paths) == ["diffusion_models", "text_encoders", "upscale_models", "vae", "checkpoints", "loras"] and paths["loras"][0] == fd.COMFY_LORAS,
          "the folders file is as it was")
    info = {"LoadImage": {"input": {"required": {"image": [["a.png"], {"image_upload": True}]}}, "python_module": "nodes", "category": "image", "output_node": False},
            "Up": {"input": {"optional": {"f": ["COMBO", {"file_upload": True}], "g": ["INT"]}}, "python_module": "comfy_extras.nodes_x", "output_node": True}}
    check(ff.reduce_nodes(info) == {"LoadImage": {"module": "nodes", "output": False, "category": "image", "uploads": ["image"]},
                                    "Up": {"module": "comfy_extras.nodes_x", "output": True, "category": "", "uploads": ["f"]}}, f"{ff.reduce_nodes(info)}")
    c, real = fd.Comfy(), fd._comfy_version
    check(c.node_list() is None, "a stopped engine is not asked")
    c.running, c._get = lambda: True, lambda path, timeout=3: info
    fd._comfy_version = lambda: (9, 9, 9)
    try:
        fd.COMFY_DIR.mkdir(parents=True, exist_ok=True)
        check(set(c.node_list()) == {"LoadImage", "Up"} and set(fd._flow_nodes(ask=False) or {}) == {"LoadImage", "Up"}, "asked once, and kept beside the engine")
        fd._comfy_version = lambda: (9, 9, 8)
        check(fd._flow_nodes(ask=False) is None, "another version's list does not count")
    finally:
        fd._comfy_version = real


def case_counts():
    """What is counted, what is compared and what the file's own batch makes agree, and the model hears how many come."""
    switch(True)
    four = with_(base(), "6", batch_size=4)
    twin = adds(four, n70=node("VAEDecode", samples=["7", 0], vae=["3", 0]), n71=node("ImageScale", image=["70", 0], width=64, height=64),
                n72=node("SaveImage", images=["71", 0]))              # two ways out
    noseed = {"1": node("EmptyLatentImage", width=64, height=64, batch_size=2), "2": node("VAELoader", vae_name=VAE),
              "3": node("VAEDecode", samples=["1", 0], vae=["2", 0]), "4": node("SaveImage", images=["3", 0])}
    save(Four=four, Twin=twin, Bare=noseed)
    ids = {f.title: f.id for f in fd._flows(False, NODES)}
    eight = [round(0.1 * i, 1) for i in range(2, 10)]
    rows = [                                             # what is asked, then (pictures, runs, batch written)
        ({"name": "Four"}, 4, 1, 4),
        ({"name": "Four", "setting": "strength", "values": eight}, 8, 8, 1),
        ({"name": "Four", "setting": "strength", "values": [0.5]}, 4, 1, 4),
        ({"name": "Four", "count": 1}, 1, 1, 1),
        ({"name": "Four", "count": 4, "setting": "strength", "values": [0.2, 0.3]}, 8, 8, 1),
        ({"name": "Twin"}, 8, 1, 4),
        ({"name": "Twin", "count": 3}, 6, 3, 1),
        ({"name": "Twin", "setting": "strength", "values": [0.2, 0.3, 0.4, 0.5]}, 8, 4, 1),
        ({"name": "Bare"}, 2, 1, 2),
        ({"name": "Bare", "count": 3}, 3, 1, 3),
    ]
    with engine():
        for args, pictures, runs, batch in rows:
            why, a = act(args)
            check(why == "" and a.get("answer") == f"Started. {pictures} picture{'' if pictures == 1 else 's'} will come.", f"{args}: {why} {a and a.get('answer')}")
            if why:
                continue
            RUNS.clear()
            frames, why = job(a["run"])
            images = [f for f in frames if f["t"] == "image"]
            sizes = {n["inputs"]["batch_size"] for r in RUNS for n in r[0].values() if "batch_size" in n["inputs"]}
            check(why == "" and (len(images), len(RUNS), sizes) == (pictures, runs, {batch}), f"{args}: {why} {len(images)} {len(RUNS)} {sizes}")
        frames, why = job({"id": ids["Four"], "setting": "strength", "values": eight})
        check([f["caption"] for f in frames if f["t"] == "image"] == [f"Strength {x:g}" for x in eight], "one picture for each setting, every one drawn")
        for args in ({"name": "Twin", "count": 4, "setting": "strength", "values": [0.2, 0.3]},
                     {"name": "Twin", "setting": "strength", "values": [0.2, 0.3, 0.4, 0.5, 0.6]}):
            check(act(args) == ("Not started: at most 8 pictures at once.", None), f"{args}: {act(args)[0]}")
        RUNS.clear()
        check(job({"id": ids["Twin"], "setting": "strength", "values": [0.2, 0.3, 0.4, 0.5, 0.6]})[1] == "That workflow has changed. Ask for it again."
              and not RUNS, "refused before anything is drawn, never cut short")
    check(fd._job_kind("workflow", {"run": {"id": ids["Twin"], "count": 1}}) == "pictures"
          and fd._job_kind("workflow", {"run": {"id": ids["Four"], "count": 1}}) == "picture", "the kind goes by the same count")
    three = adds(twin, n73=node("VAEDecode", samples=["7", 0], vae=["3", 0]), n74=node("ImageScale", image=["73", 0], width=32, height=32),
                 n75=node("SaveImage", images=["74", 0]))
    check(said(three) == "Too Large", "a file that alone makes more than 8")
    save(Turn=video_flow())
    check(act({"name": "Turn"})[1].get("answer") == "Started. 1 video will come.", "a video")
    save(Four=four)
    heard: list = []                                     # a making call ends the answer: it hears when the answer goes on

    def model(p, emit, cancel, port):
        heard.extend(m["content"] for m in p["_raw"] if m["role"] == "tool")
        emit({"t": "text", "v": "Three."})
        return "Three.", []
    real = fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure, fd._chat_llama_once
    fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure = lambda said="": "made/up-7b", lambda repo: "file", lambda *a, **k: 1
    try:
        fd.CARRY.clear()
        with engine():
            frames, _, _ = talk([[("run_workflow", {"name": "Four", "setting": "strength", "values": [0.2, 0.3, 0.4], "come_back": True})]],
                                caps=["workflows", "carry"], safe=False, slot="chat:n", _phone="p1")
        parked = fd.CARRY["chat:n"]["state"]["msgs"]
        check([m["content"] for m in parked if m["role"] == "tool"] == ["Started. 3 pictures will come."], "the tool's answer says how many")
        fd._chat_llama_once = model
        fd.job_chat({"carry": {"turn": (plan(frames) or {}).get("back"), "outcome": "shown", "images": []}, "messages": [], "slot": "chat:n",
                     "caps": ["workflows", "carry"], "_phone": "p1"}, lambda f: None, threading.Event())
    finally:
        fd._chat_model, fd.gguf_choice, fd.LLAMA.ensure, fd._chat_llama_once = real
    check(len(heard) == 1 and heard[0].startswith("Done: it is shown in the chat.") and "It was to be 3 pictures." in heard[0],
          f"the model hears how many: {heard}")


def case_paths():
    """No node gets a path, file name or address that wasn't looked at."""
    switch(True)

    def spare(cls: str, **inputs) -> dict:              # a node some other node reads, so that it runs
        return with_(base(), "8", x=["60", 0]) | {"60": node(cls, **inputs)}
    joined = {"40": node("StringConcatenate", string_a="C", string_b=":/x/y.png", delimiter="")}
    for cls in ("WebcamCapture", "PythonEval", "SaveImageToPath", "ReadsFolder", "ApiThing"):
        g = spare(cls, image=["40", 0]) | joined
        check(said(g) == "Unsupported Node", f"{cls}: {said(g)}")
        check(said(spare(cls)) == "Unsupported Node", f"{cls} with nothing written: {said(spare(cls))}")
        check(said(spare(cls), None) == "Unsupported Node", f"{cls} with no list from the engine")
    check(said(spare("ControlNetLoader", control_net_name="x.safetensors")) == "Unsupported Node", "a loader that isn't listed")
    for end in ("x.pkl", "x.pt2", "x.yaml"):
        f = one(spare("ControlNetLoader", control_net_name=end))
        check(f.reason == "unsupported" and f.adult, f"{end}: {f.reason} {f.adult}")
        check(said(with_(base(), "1", unet_name=end)) == "Missing Model", f"a loader's {end}")
    loaders = {c for c, _ in ff.LOADERS} | {"LoadImage"}
    check(not [c for c in ff.ALLOWED if "Loader" in c and c not in loaders] and loaders <= ff.ALLOWED, "every allowed loader has its folder")
    into = [("a sampler's name", with_(base(), "7", sampler_name=["40", 0]) | joined),
            ("a kind", with_(base(), "2", type=["40", 0]) | joined),
            ("through a primitive", with_(base(), "7", scheduler=["41", 0]) | joined | {"41": node("PrimitiveString", value=["40", 0])}),
            ("a model's name through a primitive", with_(base(), "1", unet_name=["41", 0]) | joined | {"41": node("PrimitiveString", value=["40", 0])}),
            ("words and a setting at once", with_(with_(base(), "4", text=["40", 0]), "7", sampler_name=["40", 0]) | joined),
            ("a primitive for words and a setting", with_(with_(base(), "4", text=["41", 0]), "7", sampler_name=["41", 0])
             | {"41": node("PrimitiveString", value="C:/x")})]
    for what, g in into:
        check(said(g) == "Uses Other Files", f"a built or shared text into {what}: {said(g)}")
    words = with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", string_a=["41", 0], string_b="/imagine a fox.bin", delimiter=["42", 0]),
                                                  "41": node("PrimitiveString", value="~ soft light"), "42": node("StringConcatenate", string_a=" ", string_b="", delimiter="")}
    check(said(words) == "Ready" and not one(words).adult, f"built words are words: {said(words)}")
    split = with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", string_a=["41", 0], string_b="ding:thing", delimiter=""),
                                                  "41": node("PrimitiveString", value="a fox, embed")}
    check(said(split) == "Missing Add-on" and one(split).adult, f"an embedding put together: {said(split)}")
    between = with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", string_a="embed", string_b="x", delimiter="ding:")}
    check(said(between) == "Missing Add-on", "or joined by the delimiter")
    check(said(with_(base(), "4", text=["40", 0]) | {"40": node("StringConcatenate", a="x", b="y")}) == "Unsupported Node", "a joiner of other inputs")
    grow = {f"{i}": node("StringConcatenate", string_a=[f"{i - 1}", 0], string_b=[f"{i - 1}", 0], delimiter="") for i in range(101, 180)}
    grow["100"] = node("PrimitiveString", value="ab")
    began = time.monotonic()
    g = with_(base(), "4", text=["179", 0]) | grow
    check(said(g) == "Too Large" and one(g).adult and time.monotonic() - began < 3, f"a text that doubles 79 times: {said(g)}")


def case_small():
    switch(True)
    save(Poster=base())
    with engine():
        for run in ({"id": ""}, {}, {"seed": 1}, {"id": None}, {"id": 0}):
            frames, why = job(run)
            check(why == fd._FLOW_GONE and not RUNS and not frames, f"no id, no workflow: {run} -> {why!r} {len(RUNS)}")
    check(fd._flows(False, NODES, "") == [], "an empty id names none")

    def wide(value, **more):
        return with_(base(), "6", width=value) | {k.lstrip("n"): v for k, v in more.items()}
    two = {"n41": node("PrimitiveInt", value=["42", 0])}
    for what, g in (("two primitives", wide(["41", 0], **two, n42=node("PrimitiveInt", value=20000))),
                    ("a wrapped value", wide({"__value__": 20000})),
                    ("a wrapped value in a primitive", wide(["42", 0], n42=node("PrimitiveInt", value={"__value__": 20000}))),
                    ("400 digits", wide(10 ** 400)), ("400 digits in a primitive", wide(["42", 0], n42=node("PrimitiveInt", value=10 ** 400))),
                    ("below nothing by 400 digits, a batch", with_(base(), "6", batch_size=-10 ** 400)),
                    ("worked out by another node", wide(["1", 0])),
                    ("words for a number", wide("wide")), ("a yes", wide(True)), ("half a batch", with_(base(), "6", batch_size=1.5)),
                    ("no batch", with_(base(), "6", batch_size=0)),
                    ("a scale", adds(base(), n8=node("VAEDecode", samples=["7", 0], vae=["3", 0]), n9=node("SaveImage", images=["43", 0]),
                                     n43=node("ImageScaleBy", image=["8", 0], scale_by=100))),
                    ("megapixels", adds(base(), n9=node("SaveImage", images=["43", 0]), n43=node("ImageScaleToTotalPixels", image=["8", 0], megapixels=4000))),
                    ("a picture's frames", with_(base(), "6", length=5)), ("a reader's resolution", with_(base(), "4", resolution=100000))):
        check(said(g) == "Too Large", f"{what}: {said(g)}")
    for what, g in (("two primitives", wide(["41", 0], **two, n42=node("PrimitiveInt", value=512))), ("a wrapped value", wide({"__value__": 512}))):
        check(said(g) == "Ready", f"{what} of a small number: {said(g)}")
    huge = with_(base(), "7", cfg=10 ** 400)
    save(Poster=huge)
    check(fd._flows(False, NODES)[0].reason == "" and ff.tool(fd._flows(False, NODES), "", ba._INSTEAD), "a setting of 400 digits is no setting")
    for what, text in (("nested", "emb" * 20_000 + "edding:" * 20_000), ("plain", "a " * 100_000), ("repeated", "embedding:" * 20_000)):
        began = time.monotonic()
        got = fd._flow_words(text)
        took = time.monotonic() - began
        check(took < 1 and "embedding:" not in got.casefold() and (got == "" or what == "plain"), f"{what}, 200,000 characters: {took:.2f} s")
    check(fd._flow_words("EMBembedding:EDDİNG:x embembedding:edding:y") == "x y", fd._flow_words("EMBembedding:EDDİNG:x embembedding:edding:y"))


def case_values():
    """An input is a plain string, number or boolean, or a link to a node of the file: no check sees less than the engine."""
    switch(True)

    def joined(a, b, delimiter="") -> dict:
        return node("StringConcatenate", string_a=a, string_b=b, delimiter=delimiter)
    four = adds(with_(base(), "8", x=["60", 0]), n60=node("EmptyLatentImage", width=64, height=64, batch_size=4))
    check(said(with_(four, "7", latent_image={"__value__": ["w9", 0]})) == "Unsupported Value", "a batch of 4 behind a wrapped link")
    pathed = with_(base(), "4", text=["40", 0]) | {"40": node("PrimitiveString", value="C:/x")}
    check(said(with_(pathed, "7", sampler_name={"__value__": ["40", 0]})) == "Unsupported Value", "a path behind a wrapped link")
    for v in (None, {}, {"a": 1}, {"__value__": 1, "z": 1}, {"__value__": {"__value__": 1}}, {"__value__": None}, {"__value__": []},
              {"__value__": [1]}, {"__value__": ["6", 0]}, {"__value__": {" embedding:x ": 1}}):
        check(said(with_(base(), "7", sampler_name=v)) == "Unsupported Value", f"{v!r}: {said(with_(base(), '7', sampler_name=v))}")
        check(said(adds(base(), n60=node("Nowhere", x=v))) == "Unsupported Value", f"{v!r} in a node nothing reaches")
    for v in ([], ["6"], ["6", 0, 0], [["6", 0], 0], ["6", "0"], ["6", True], [None, 0], ["99", 0], [{"__value__": "6"}, 0]):
        check(said(with_(base(), "7", sampler_name=v)) == "Not a Workflow", f"{v!r}: {said(with_(base(), '7', sampler_name=v))}")
    wrapped = with_(with_(base(), "6", width={"__value__": 512}), "4", text={"__value__": "a heron"})
    got = ff.load(json.dumps(wrapped).encode())
    check(got["6"]["inputs"]["width"] == 512 and got["4"]["inputs"]["text"] == "a heron", "a wrapped plain value is unwrapped at load")
    check(all(isinstance(v, (str, int, float)) or (isinstance(v, list) and v[0] in got) for n in got.values() for v in n["inputs"].values()),
          "nothing else is left")
    check(ff.fill(one(wrapped))["w6"]["inputs"]["width"] == 512 and one(wrapped).fields["words"], "and runs as the plain value")
    check(said(with_(base(), "5", text={"__value__": "embedding:x"})) == "Missing Add-on", "wrapped words are looked at")

    # A joiner makes text of a number or a yes, as the engine does
    check(said(with_(base(), "4", text=["40", 0]) | {"40": joined(True, "mbedding:x")}) == "Missing Add-on", "a yes and the rest of the word")
    grow = {f"{i}": joined([f"{i - 1}", 0], [f"{i - 1}", 0]) for i in range(101, 140)}
    grow["100"] = joined(1234567890, 1234567890)
    check(said(with_(base(), "4", text=["139", 0]) | grow) == "Too Large", "a number that doubles 39 times")

    # The chat's words go into an encoder's own input, never through a joiner: what is joined is what was looked at
    behind = with_(base(), "4", text=["40", 0]) | {"40": node("PrimitiveString", value="cat"), "41": joined("embed", ["40", 0])}
    behind["5"] = node("CLIPTextEncode", text=["41", 0], clip=["2", 0])
    grown = with_(base(), "4", text=["100", 0]) | {"100": node("PrimitiveString", value="")}
    grown.update({f"{i}": joined([f"{i - 1}", 0], [f"{i - 1}", 0]) for i in range(101, 140)})
    grown["5"] = node("CLIPTextEncode", text=["139", 0], clip=["2", 0])
    for what, g, words, text in (("words that would end an 'embed'", behind, "ding:x", "embedcat"), ("the longest words", grown, "w" * 4000, "")):
        f = one(g)
        built = list(ff._texts(ff.fill(f, words, 1)).values())
        check(f.reason == "" and f.places["words"] == [("4", "text")] and text in built and max(map(len, built)) == len(text),
              f"{what}: {f.reason} {sorted(set(built))[:3]}")


def case_batches():
    """A batch is read only where a node makes one: the engine ignores an input a node doesn't declare."""
    switch(True)
    four = with_(base(), "6", batch_size=4)
    three = adds(with_(four, "8", batch_size=1), n60=node("SaveImage", images=["8", 0]), n61=node("ImageScale", image=["8", 0], width=64, height=64),
                 n62=node("SaveImage", images=["61", 0]))
    for what, g in (("decode says 1, latent 4", with_(four, "8", batch_size=1)), ("sampler says 1, latent 4", with_(four, "7", batch_size=1)),
                    ("the same with two outputs", three), ("decode says 4, latent 1", with_(base(), "8", batch_size=4)),
                    ("sampler says 4, latent 1", with_(base(), "7", batch_size=4))):
        check(said(g) == "Unsupported Value", f"{what}: {said(g)}")
    for what, g, comes in (("latent 4", four, 4), ("latent 1", base(), 1)):
        for nid in ("7", "8"):
            run, _, _, roots = ff.outputs(with_(g, nid, batch_size=5 - comes), NODES)
            check(ff._batches(run, roots) == [comes], f"{what}, the walk alone, node {nid}: {ff._batches(run, roots)}")

    # Every name the count could read, on every node of the ordinary graph that doesn't declare it
    big = {"70": node("EmptyLatentImage", width=64, height=64, batch_size=4)}
    counting = ("amount", "batch_size", "count", "repeat")
    tried = 0
    for nid in "12345678":
        cls = base()[nid]["class_type"]
        for name in (*counting, "image", "images", "samples", "latent", "pixels", "destination"):
            if name in ff.DECLARED[cls]:
                continue
            for v in (1, 4) if name in counting else (["70", 0],):
                g = with_(base() if v != 1 else four, nid, **{name: v}) | big
                tried += 1
                check(said(g) == "Unsupported Value", f"{cls}.{name}={v!r}: {said(g)}")
    check(tried > 80, f"{tried} tried")
    check(said(with_(four, "9", batch_size=1)) == "Ready" and one(with_(four, "9", batch_size=1)).batches == [4], "a saving node is Fixer's own")

    # Further types the same: an input it doesn't declare is refused, and the walk alone follows only what it passes pictures on by
    more = {**NODES, **{c: NODES["VAEDecode"] for c in ("ImageInvert", "VAEDecodeTiled", "EmptyHunyuanLatentVideo")}}

    def after(g, **inputs):
        return with_(adds(g, n60=node("ImageInvert", image=["8", 0])) | {"70": big["70"]}, "9", images=["60", 0]) | {
            "60": node("ImageInvert", image=["8", 0], **inputs)}
    for name in counting:
        f = one(after(four, **{name: 1}), more)
        check(f.reason == "value", f"ImageInvert.{name}: {f.reason}")
    for name in ("image2", "images", "samples", "latent", "pixels", "destination"):
        g = after(base(), **{name: ["70", 0]})
        run, _, _, roots = ff.outputs(g, more)
        check(one(g, more).reason == "value" and ff._batches(run, roots) == [1], f"ImageInvert.{name}: refused, and not followed")
    check(one(after(four), more).batches == [4], "a batch comes through it")
    tiled = adds(four, n8=node("VAEDecodeTiled", samples=["7", 0], vae=["3", 0]))
    check(one(tiled, more).batches == [4], "and through a tiled decode")
    check(said(with_(tiled, "8", batch_size=1), more) == "Unsupported Value", "which makes none")
    video = adds(base(), n6=node("EmptyHunyuanLatentVideo", width=64, height=64, length=1, batch_size=3))
    f = one(video, more)
    check(f.reason == "" and f.batches == [3] and ff.shape(f, None, [])[1] == 3, f"a video latent's batch is told: {f.reason} {f.batches}")

    check(set(ff.DECLARED) | ff.MAKERS | set(ff.CARRIES) - {ff.SOCKET, ff.FRAMES} <= ff.ALLOWED, "the tables name allowed nodes")
    for cls, names in ff.CARRIES.items():
        check(cls not in ff.DECLARED or set(names) <= ff.DECLARED[cls], f"{cls} passes pictures on by inputs it declares")
    for cls, name, ok in (("TextEncodeQwenImage21", "images.image_3", True), ("TextEncodeQwenImage21", "images.image_16", True),
                          ("TextEncodeQwenImage21", "images.image_x", False), ("TextEncodeQwenImage21", "images.image_0", False),
                          ("TextEncodeQwenImage21", "images.image_17", False), ("TextEncodeMOSSImageEdit", "images.image_0", True),
                          ("TextEncodeMOSSImageEdit", "images.image_10", False)):
        check(taken(cls, name) == ok, f"{cls}.{name}: {'refused' if ok else 'taken'}")


def taken(cls: str, *names: str) -> bool:
    try:
        ff._input_rule({"1": node(cls, **{n: 1 for n in names})}, [])
        return True
    except ff.Unusable:
        return False


# ---- ordinary workflows, as the engine's Export (API) writes them: every input each node declares

def ksampler(model, positive, negative, latent, denoise: float = 1.0) -> dict:
    return node("KSampler", model=model, seed=1, steps=20, cfg=4.0, sampler_name="euler", scheduler="simple", positive=positive,
                negative=negative, latent_image=latent, denoise=denoise)


def advanced(model, latent, noise: str, start: int, end: int) -> dict:
    return node("KSamplerAdvanced", model=model, add_noise=noise, noise_seed=1, steps=4, cfg=1.0, sampler_name="euler", scheduler="simple",
                positive=["20", 0], negative=["20", 1], latent_image=latent, start_at_step=start, end_at_step=end,
                return_with_leftover_noise=noise)


def loaders(clip: str = "stable_diffusion") -> dict:
    return {"1": node("UNETLoader", unet_name="model.safetensors", weight_dtype="default"),
            "2": node("CLIPLoader", clip_name="words.safetensors", type=clip, device="default"),
            "3": node("VAELoader", vae_name="vae.safetensors")}


def encode(text: str, clip) -> dict:
    return node("CLIPTextEncode", text=text, clip=clip)


def shown(g: dict, samples, vae=("3", 0), frames: int = 0) -> dict:
    g["90"] = node("VAEDecode", samples=samples, vae=list(vae))
    if frames:
        g["91"] = node("CreateVideo", images=["90", 0], fps=frames)
        g["92"] = node("SaveVideo", video=["91", 0], filename_prefix="video/ComfyUI", format="auto", codec="auto")
    else:
        g["91"] = node("SaveImage", images=["90", 0], filename_prefix="ComfyUI")
    return g


def custom(g: dict, guider: dict, sigmas: dict, latent) -> dict:
    g.update({"40": node("RandomNoise", noise_seed=1), "41": guider, "42": node("KSamplerSelect", sampler_name="euler"), "43": sigmas,
              "44": node("SamplerCustomAdvanced", noise=["40", 0], guider=["41", 0], sampler=["42", 0], sigmas=["43", 0], latent_image=latent)})
    return g


def scheduler(model, denoise: float = 1.0) -> dict:
    return node("BasicScheduler", model=model, scheduler="simple", steps=8, denoise=denoise)


def empty(cls: str, **more) -> dict:
    return node(cls, width=1024, height=1024, batch_size=1, **more)


def photo(g: dict) -> dict:
    g["10"] = node("LoadImage", image="example.png", upload="image")
    g["11"] = node("ImageScaleToTotalPixels", image=["10", 0], upscale_method="lanczos", megapixels=1.0, resolution_steps=16)
    return g


def exported() -> dict:
    """{name: graph} for the model families Fixer draws with, and the common others."""
    out = {}
    g = loaders("krea2")
    g.update({"6": encode("a fox", ["2", 0]), "7": node("ConditioningZeroOut", conditioning=["6", 0]), "8": empty("EmptyLatentImage"),
              "9": ksampler(["1", 0], ["6", 0], ["7", 0], ["8", 0])})
    out["Krea 2"] = shown(g, ["9", 0])
    g = photo(loaders("krea2"))
    g.update({"6": encode("a fox", ["2", 0]), "7": node("ConditioningZeroOut", conditioning=["6", 0]),
              "12": node("ImageScale", image=["11", 0], upscale_method="area", width=1024, height=1024, crop="center"),
              "8": node("VAEEncode", pixels=["12", 0], vae=["3", 0]), "9": ksampler(["1", 0], ["6", 0], ["7", 0], ["8", 0], 0.6)})
    out["Krea 2 from a photo"] = shown(g, ["9", 0])

    def qwen_edit(g: dict, model, clip, vae) -> dict:
        photo(g)
        for nid, text in (("20", "make it night"), ("21", "")):
            g[nid] = node("TextEncodeQwenImageEditPlus", clip=clip, prompt=text, vae=vae, image1=["11", 0], image2=["10", 0], image3=["10", 0])
        g.update({"22": node("FluxKontextMultiReferenceLatentMethod", conditioning=["20", 0], reference_latents_method="index_timestep_zero"),
                  "23": node("FluxKontextMultiReferenceLatentMethod", conditioning=["21", 0], reference_latents_method="uxo/uno"),
                  "8": node("VAEEncode", pixels=["11", 0], vae=vae), "9": ksampler(model, ["22", 0], ["23", 0], ["8", 0])})
        return shown(g, ["9", 0], vae)
    g = loaders("qwen_image")
    g.update({"30": node("LoraLoaderModelOnly", model=["1", 0], lora_name="light.safetensors", strength_model=1.0),
              "31": node("ModelSamplingAuraFlow", model=["30", 0], shift=3.1, sampling="flow"),
              "32": node("CFGNorm", model=["31", 0], strength=1.0, pre_cfg=False)})
    out["Qwen Image Edit"] = qwen_edit(g, ["32", 0], ["2", 0], ["3", 0])
    out["Qwen Image Edit, one file"] = qwen_edit({"1": node("CheckpointLoaderSimple", ckpt_name="all.safetensors")},
                                                 ["1", 0], ["1", 1], ["1", 2])

    def qwen21(latent, sigmas, **images) -> dict:
        g = loaders("qwen_image")
        g["4"] = node("QwenImage21Cache", model=["1", 0], device="auto", dtype="default")
        g["6"] = empty("EmptyLatentImage")
        g["20"] = node("TextEncodeQwenImage21", clip=["2", 0], prompt="a fox", negative_prompt="", vae=["3", 0], resolution=1024, **images)
        if images:
            photo(g)
        custom(g, node("CFGGuider", model=["4", 0], positive=["20", 0], negative=["20", 1], cfg=1.0), sigmas, latent)
        return shown(g, ["44", 0])
    out["Qwen Image 2.1"] = qwen21(["6", 0], scheduler(["4", 0]))
    g = qwen21(["20", 2], node("SplitSigmasDenoise", sigmas=["45", 0], denoise=0.7), **{"images.image_1": ["11", 0], "images.image_2": ["10", 0]})
    g["45"] = scheduler(["4", 0])
    del g["6"]                                           # (its latent is the encoder's)
    out["Qwen Image 2.1 edit"] = g
    g = loaders("moss_image")
    g.update({"6": encode("a fox", ["2", 0]), "7": encode("bad", ["2", 0]), "8": empty("EmptyFlux2LatentImage"),
              "9": ksampler(["1", 0], ["6", 0], ["7", 0], ["8", 0])})
    out["MOSS Image"] = shown(g, ["9", 0])
    g = photo(loaders("moss_image"))
    for nid in ("6", "7"):
        g[nid] = node("TextEncodeMOSSImageEdit", clip=["2", 0], prompt="a hat", vae=["3", 0], edit_format="Moss-Image-Edit",
                      image_strength=1.0, **{"images.image_0": ["11", 0], "images.image_1": ["10", 0]})
    g.update({"8": empty("EmptyFlux2LatentImage"), "9": ksampler(["1", 0], ["6", 0], ["7", 0], ["8", 0])})
    out["MOSS edit"] = shown(g, ["9", 0])

    g = loaders("qwen_image")
    g.update({"30": node("ModelSamplingFlux", model=["1", 0], max_shift=1.15, base_shift=0.5, width=1024, height=1024),
              "6": encode("a poster", ["2", 0]), "8": empty("EmptyLatentImage")})
    custom(g, node("BasicGuider", model=["30", 0], conditioning=["6", 0]), scheduler(["30", 0]), ["8", 0])
    out["Ming Image"] = shown(g, ["44", 0])

    def wan(latent_node: dict, latent) -> dict:
        g = photo(loaders("wan"))
        g.update({"4": node("UNETLoader", unet_name="low.safetensors", weight_dtype="default"),
                  "5": node("ModelSamplingSD3", model=["1", 0], shift=5.0), "12": node("ModelSamplingSD3", model=["4", 0], shift=5.0),
                  "6": encode("a fox runs", ["2", 0]), "7": encode("", ["2", 0]), "20": latent_node,
                  "24": advanced(["5", 0], latent, "enable", 0, 2), "25": advanced(["12", 0], ["24", 0], "disable", 2, 4)})
        return shown(g, ["25", 0], frames=16)
    video = {"positive": ["6", 0], "negative": ["7", 0], "vae": ["3", 0], "width": 640, "height": 640, "length": 81, "batch_size": 1,
             "start_image": ["11", 0]}
    # (no allowed node puts out a clip_vision_output: it stands here for its name alone)
    out["Wan 2.2 14B video"] = wan(node("WanImageToVideo", **video, clip_vision_output=["10", 0], ref_pad_image=["10", 0]), ["20", 2])
    out["Wan first and last frame"] = wan(node("WanFirstLastFrameToVideo", **video, end_image=["10", 0], clip_vision_start_image=["10", 0],
                                               clip_vision_end_image=["10", 0]), ["20", 2])
    g = photo(loaders("wan"))
    g.update({"5": node("ModelSamplingSD3", model=["1", 0], shift=8.0), "6": encode("a fox runs", ["2", 0]), "7": encode("", ["2", 0]),
              "20": node("Wan22ImageToVideoLatent", vae=["3", 0], width=1280, height=704, length=121, batch_size=1, start_image=["11", 0]),
              "9": ksampler(["5", 0], ["6", 0], ["7", 0], ["20", 0])})
    out["Wan 2.2 5B video"] = shown(g, ["9", 0], frames=24)
    g = {**loaders(), "2": node("DualCLIPLoader", clip_name1="a.safetensors", clip_name2="b.safetensors", type="hunyuan_video", device="default"),
         "6": encode("a fox runs", ["2", 0]), "30": node("FluxGuidance", conditioning=["6", 0], guidance=6.0),
         "31": node("ModelSamplingSD3", model=["1", 0], shift=7.0), "8": node("EmptyHunyuanLatentVideo", width=848, height=480, length=73, batch_size=1)}
    custom(g, node("BasicGuider", model=["31", 0], conditioning=["30", 0]), scheduler(["31", 0]), ["8", 0])
    g = shown(g, ["44", 0], frames=24)
    g["90"] = node("VAEDecodeTiled", samples=["44", 0], vae=["3", 0], tile_size=256, overlap=64, temporal_size=64, temporal_overlap=8)
    out["HunyuanVideo"] = g

    xl = dict(width=1024, height=1024, crop_w=0, crop_h=0, target_width=1024, target_height=1024)
    g = {"1": node("CheckpointLoaderSimple", ckpt_name="base.safetensors"), "2": node("CheckpointLoaderSimple", ckpt_name="refiner.safetensors"),
         "5": node("CLIPSetLastLayer", clip=["1", 1], stop_at_clip_layer=-2),
         "6": node("CLIPTextEncodeSDXL", clip=["5", 0], text_g="a fox", text_l="a fox", **xl),
         "7": node("CLIPTextEncodeSDXL", clip=["5", 0], text_g="bad", text_l="bad", **xl),
         "15": node("CLIPTextEncodeSDXLRefiner", ascore=6.0, width=1024, height=1024, text="a fox", clip=["2", 1]),
         "16": node("CLIPTextEncodeSDXLRefiner", ascore=2.5, width=1024, height=1024, text="bad", clip=["2", 1]),
         "8": empty("EmptyLatentImage"),
         "20": node("KSamplerAdvanced", model=["1", 0], add_noise="enable", noise_seed=1, steps=25, cfg=8.0, sampler_name="euler",
                    scheduler="normal", positive=["6", 0], negative=["7", 0], latent_image=["8", 0], start_at_step=0, end_at_step=20,
                    return_with_leftover_noise="enable"),
         "21": node("KSamplerAdvanced", model=["2", 0], add_noise="disable", noise_seed=0, steps=25, cfg=8.0, sampler_name="euler",
                    scheduler="normal", positive=["15", 0], negative=["16", 0], latent_image=["20", 0], start_at_step=20,
                    end_at_step=10000, return_with_leftover_noise="disable")}
    out["SDXL with refiner"] = shown(g, ["21", 0], ("2", 2))
    g = {"1": node("CheckpointLoaderSimple", ckpt_name="old.safetensors"), "2": encode("a fox", ["1", 1]), "3": encode("bad", ["1", 1]),
         "4": node("LoraLoader", model=["1", 0], clip=["1", 1], lora_name="style.safetensors", strength_model=1.0, strength_clip=1.0),
         "8": empty("EmptyLatentImage"), "9": ksampler(["4", 0], ["2", 0], ["3", 0], ["8", 0]),
         "10": node("LatentUpscale", samples=["9", 0], upscale_method="nearest-exact", width=1536, height=1536, crop="disabled"),
         "11": node("LatentUpscaleBy", samples=["10", 0], upscale_method="bilinear", scale_by=1.0),
         "12": ksampler(["4", 0], ["2", 0], ["3", 0], ["11", 0], 0.5)}
    g = shown(g, ["12", 0], ("1", 2))
    g.update({"20": node("UpscaleModelLoader", model_name="4x.safetensors"),
              "21": node("ImageUpscaleWithModel", upscale_model=["20", 0], image=["90", 0]),
              "22": node("ImageScaleBy", image=["21", 0], upscale_method="lanczos", scale_by=0.5),
              "23": node("ImageSharpen", image=["22", 0], sharpen_radius=1, sigma=1.0, alpha=0.2),
              "91": node("SaveImage", images=["23", 0], filename_prefix="ComfyUI")})
    out["SD with add-on, two passes and an upscaler"] = g
    g = {**loaders("flux"), "2": node("DualCLIPLoader", clip_name1="a.safetensors", clip_name2="b.safetensors", type="flux", device="default"),
         "6": node("CLIPTextEncodeFlux", clip=["2", 0], clip_l="a fox", t5xxl="a fox", guidance=3.5),
         "30": node("ModelSamplingFlux", model=["1", 0], max_shift=1.15, base_shift=0.5, width=1024, height=1024),
         "31": node("FluxGuidance", conditioning=["6", 0], guidance=3.5), "8": empty("EmptySD3LatentImage")}
    custom(g, node("BasicGuider", model=["30", 0], conditioning=["31", 0]), scheduler(["30", 0]), ["8", 0])
    out["Flux"] = shown(g, ["44", 0])
    g = photo(loaders("flux2"))
    g.update({"6": encode("a fox", ["2", 0]), "12": node("VAEEncode", pixels=["11", 0], vae=["3", 0]),
              "13": node("ReferenceLatent", conditioning=["6", 0], latent=["12", 0]),
              "31": node("FluxGuidance", conditioning=["13", 0], guidance=4.0), "8": empty("EmptyFlux2LatentImage")})
    custom(g, node("BasicGuider", model=["1", 0], conditioning=["31", 0]),
           node("Flux2Scheduler", steps=20, width=1024, height=1024), ["8", 0])
    out["Flux 2"] = shown(g, ["44", 0])
    g = {**loaders("sd3"), "2": node("TripleCLIPLoader", clip_name1="a.safetensors", clip_name2="b.safetensors", clip_name3="c.safetensors"),
         "5": node("ModelSamplingSD3", model=["1", 0], shift=3.0), "6": encode("a fox", ["2", 0]), "7": encode("bad", ["2", 0]),
         "20": node("ConditioningZeroOut", conditioning=["7", 0]),
         "21": node("ConditioningSetTimestepRange", conditioning=["20", 0], start=0.1, end=1.0),
         "22": node("ConditioningSetTimestepRange", conditioning=["7", 0], start=0.0, end=0.1),
         "23": node("ConditioningCombine", conditioning_1=["21", 0], conditioning_2=["22", 0]), "8": empty("EmptySD3LatentImage"),
         "9": ksampler(["5", 0], ["6", 0], ["23", 0], ["8", 0])}
    out["SD 3.5"] = shown(g, ["9", 0])
    return out


def survey_of(g: dict) -> "ff.Flow":
    """`g` judged by the checks alone, with every file it names taken as installed."""
    nodes = {c: {"module": "nodes", "output": False, "category": "x", "uploads": []} for c in ff.ALLOWED}
    nodes.update({c: NODES[c] for c in (*OUTS, "CreateVideo")})
    nodes["LoadImage"]["uploads"] = ["image"]
    save(only=g)
    return ff.survey(folder(), nodes, lambda kind, name: (name, False), set(), str, lambda title: False, fresh=True)[0]


def case_table():
    """The table of inputs is the engine's own, for the engine the installer takes; what Export writes is taken, nothing else."""
    installer = HERE / "install.ps1"
    if installer.is_file():                              # (that one stays in the repository)
        takes = re.search(r'^\$ComfyVersion = "([^"]+)"', installer.read_text(encoding="utf-8-sig"), re.M).group(1)
        check(ff.TABLE_FROM == takes, f"the node inputs are from ComfyUI {ff.TABLE_FROM}, the installer takes {takes}: run ci/flow_inputs.py")
    check(set(ff.TABLE) == ff.ALLOWED, f"every allowed type has its row: {sorted(set(ff.TABLE) ^ ff.ALLOWED)}")
    for cls, names in ff.DECLARED.items():
        check(taken(cls, *names) and not taken(cls, *names, "bogus"), f"{cls}: its own inputs and no other")
    check(not [(c, n) for c, names in ff.DECLARED.items() for n in names if any(w in n for w in ff.PATH_WORDS)],
          "no declared input reads as a path")
    check(ff.MAKERS == {"EmptyLatentImage", "EmptySD3LatentImage", "EmptyFlux2LatentImage", "EmptyHunyuanLatentVideo",
                        "Wan22ImageToVideoLatent", "WanImageToVideo", "WanFirstLastFrameToVideo"}, f"the makers: {sorted(ff.MAKERS)}")
    one_image = ("FluxKontextImageScale", "ImageBlur", "ImageCrop", "ImageInvert", "ImageScale", "ImageScaleBy", "ImageScaleToTotalPixels",
                 "ImageSharpen", "ImageUpscaleWithModel")
    check(ff.CARRIES == {**{c: ("latent_image",) for c in ff.SAMPLERS},
                         **{c: ("samples",) for c in ("VAEDecode", "VAEDecodeTiled", "SetLatentNoiseMask", "LatentUpscale", "LatentUpscaleBy")},
                         **{c: ("pixels",) for c in ("VAEEncode", "VAEEncodeTiled", "VAEEncodeForInpaint", "InpaintModelConditioning")},
                         **{c: ("image",) for c in one_image}, "ImageBlend": ("image1", "image2"),
                         "ImageCompositeMasked": ("destination",), ff.SOCKET: ("images",), ff.FRAMES: ("images",)},
          f"what passes pictures on: {ff.CARRIES}")

    graphs = exported()
    check(len(graphs) >= 12, f"{len(graphs)} ordinary workflows")
    for label, g in graphs.items():
        f = survey_of(g)
        check(f.reason == "", f"{label}: {f.reason and ff.REASONS[f.reason][0]}")
        for nid, n in g.items():
            if n["class_type"] in ff.ALLOWED:
                left = ff.DECLARED[n["class_type"]] - set(n["inputs"])
                check(all(x.startswith("images.image_") for x in left), f"{label} writes every input of {n['class_type']}: not {sorted(left)}")
                check(survey_of(with_(g, nid, bogus=1)).reason == "value", f"{label}: {n['class_type']}.bogus is refused")
    with_lora = graphs["SD with add-on, two passes and an upscaler"]
    check(survey_of(with_(with_lora, "4", bogus=7)).reason == "value", "LoraLoader.bogus is refused")

    # Wan 2.2's latent puts out one, whatever its batch_size says, until it has a start image
    def latent(**more) -> dict:
        g = base()
        g["6"] = node("Wan22ImageToVideoLatent", vae=["3", 0], width=64, height=64, length=1, batch_size=4, **more)
        return g
    for what, g, comes in (("no start image", latent(), 1), ("a start image", latent(start_image=["40", 0]) | {
            "40": node("LoadImage", image="example.png")}, 4)):
        f = survey_of(g)
        check(f.reason == "" and ff.shape(f, None, [])[1] == comes, f"Wan 2.2 latent of 4, {what}: {f.reason} {f.batches}")
        made = next(n["inputs"] for n in ff.fill(f, "", 1, 3).values() if n["class_type"] == "Wan22ImageToVideoLatent")
        check(ff.shape(f, 3, [])[1] == 3 and made["batch_size"] == 1, f"{what}: asked for 3, three runs of one")
    g = latent()
    g.update({"60": node("EmptyLatentImage", width=64, height=64, batch_size=4), "61": ksampler(["1", 0], ["4", 0], ["5", 0], ["60", 0]),
              "62": node("VAEDecode", samples=["61", 0], vae=["3", 0]),
              "63": node("ImageBlend", image1=["8", 0], image2=["62", 0], blend_factor=0.5, blend_mode="normal")})
    g["9"]["inputs"]["images"] = ["63", 0]
    f = survey_of(g)
    check(f.reason == "" and f.batches == [4], f"blended with a batch of 4 it is 4: {f.reason} {f.batches}")


def case_generator():
    """ci/flow_inputs.py on a made-up source: both forms of a node, grown inputs, and what it won't guess at."""
    script = HERE.parent / "ci" / "flow_inputs.py"
    if not script.is_file():                             # (that one stays in the repository)
        return
    spec = importlib.util.spec_from_file_location("flow_inputs", script)
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    src = ROOT / "made-up-engine"
    put(src / "comfy_api" / "latest" / "_io.py", b"class TemplatePrefix:\n    def __init__(self, input, prefix, min: int=1, max: int=3):\n        pass\n")
    put(src / "nodes.py", b"""class Old:
    @classmethod
    def INPUT_TYPES(s):
        return {"required": {"image": (sorted(files), {"image_upload": True}), "how": (s.ways,)},
                "optional": {"latent": ("LATENT",)}, "hidden": {"who": "UNIQUE_ID"}}
    RETURN_TYPES = ("IMAGE", "MASK")
class Child(Old):
    pass
NODE_CLASS_MAPPINGS = {"Old": Old, "Child": Child}
""")
    put(src / "comfy_extras" / "nodes_new.py", b"""class New:
    def define_schema(cls):
        t = io.MatchType.Template("t", [io.Image, io.Mask])
        return io.Schema(node_id="New", inputs=[
            io.MatchType.Input("image", template=t), io.Int.Input("batch_size", default=1, optional=True),
            io.Autogrow.Input("a", template=io.Autogrow.TemplatePrefix(input=io.Image.Input("image"), prefix="p", min=1)),
            io.Autogrow.Input("b", template=io.Autogrow.TemplateNames(io.Latent.Input("l"), names=[f"l_{i}" for i in range(1, 3)]))],
            outputs=[io.MatchType.Output(template=t)])
class Changing:
    def define_schema(cls):
        return io.Schema(node_id="Changing", inputs=[io.DynamicCombo.Input("kind", options=[])], outputs=[])
""")
    got = made.rows(src, ["Old", "Child", "New"], ff.UPLOADS)
    old = ("image upload how latent", "latent", "IMAGE")
    check(got == {"Old": old, "Child": old,
                  "New": ("image batch_size a.p0 a.p1 a.p2 b.l_1 b.l_2", "image a.p0 a.p1 a.p2 b.l_1 b.l_2", "IMAGE")}, f"read: {got}")
    for cls in ("Changing", "Nowhere"):
        try:
            made.rows(src, [cls], ff.UPLOADS)
            check(False, f"{cls}: written without being read")
        except SystemExit as e:
            check(cls in str(e), f"{cls} is named: {e}")
    lines = made.written("9.9", got)
    space: dict = {}
    exec(compile(lines, "table", "exec"), space)         # noqa: S102 - the generator's own made-up table
    check(space["TABLE"] == got and space["TABLE_FROM"] == "9.9" and lines.startswith('TABLE_FROM = "9.9"'), "and written as it was read")


def main() -> int:
    install()
    for case in (case_off_changes_nothing, case_tool_words, case_refusals, case_fields, case_fill_and_outputs, case_folder, case_names,
                 case_18, case_action, case_echo, case_job, case_server,
                 case_counts, case_paths, case_small, case_values, case_batches, case_table, case_generator):
        try:
            case()
        except Exception:                                # noqa: BLE001
            import traceback
            check(False, f"{case.__name__} broke off:\n{traceback.format_exc()[-2500:]}")
    logging.getLogger().handlers.clear()
    sec.remove_tree(TMP)
    print(f"{checks} checks, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
