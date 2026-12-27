"""Saved workflows a chat can run: ComfyUI's API format, read from one folder, checked, and filled in only where a workflow
exposes something. Standard library only, with no engine and no Fixer import: the server says what it knows. Nothing here logs
or writes, a file's own name stays in here (a flow goes by its id and its cleaned title), and a chat can never add, remove or
rewire a node."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import stat

MOST_FILES, MOST_BYTES, DEEPEST = 100, 1_000_000, 20
MOST_NODES, MOST_RUN = 400, 200                          # in a file; of them, those that would run
MOST_PICTURES = 8                                        # in one request
MOST_BUILT = 100_000                                     # characters of a text the file puts together
MOST_TITLE, MOST_UNUSABLE = 40, 10
SOCKET, FRAMES = "SaveImageWebsocket", "FixerFrames"     # the only two that take a result out

REASONS = {                                              # label for the list, sentence for the job; checked in this order
    "unreadable": ("Not Readable", "That workflow file can't be read."),
    "format": ("Wrong Format", "That workflow was saved in the wrong format. Export it with Export (API)."),
    "shape": ("Not a Workflow", "That file isn't a workflow."),
    "value": ("Unsupported Value", "That workflow holds a value Fixer doesn't take."),
    "large": ("Too Large", "That workflow is too large."),
    "nothing": ("No Picture", "That workflow makes no picture or video."),
    "output": ("Unknown Output", "That workflow saves something Fixer can't show."),
    "both": ("Pictures and Video", "That workflow makes both pictures and a video."),
    "sound": ("Adds Sound", "That workflow adds sound, which isn't supported."),
    "node": ("Missing Node", "That workflow uses a node your picture engine doesn't have."),
    "added": ("Added Node", "That workflow uses an added node, which Fixer doesn't run."),
    "unsupported": ("Unsupported Node", "That workflow uses a node Fixer doesn't run."),
    "files": ("Uses Other Files", "That workflow opens or saves files itself."),
    "photos": ("Several Photos", "That workflow needs more than one photo."),
    "mask": ("Needs a Mask", "That workflow needs a painted mask."),
    "model": ("Missing Model", "That workflow uses a model that isn't on your computer."),
    "addon": ("Missing Add-on", "That workflow uses an add-on that isn't on your computer."),
    "test": ("In a Test", "That workflow uses a model that is being compared right now."),
}
SETTINGS = {"strength": (0.05, 1), "guidance": (1, 20), "steps": (1, 100), "add-on strength": (0, 2)}

PICTURE_SAVES = ("SaveImage", SOCKET, "PreviewImage")
ANIMATED = ("SaveAnimatedWEBP", "SaveAnimatedPNG", "SaveWEBM")
OUTPUTS = frozenset(PICTURE_SAVES + ANIMATED + ("SaveVideo", "PreviewAny"))   # besides what the engine's list calls one
OWN_MODULES = ("custom_nodes.fixer_frames", "custom_nodes.websocket_image_save")
PATH_WORDS = ("path", "folder", "directory", "filename", "url", "file")
UPLOADS = ("image_upload", "video_upload", "audio_upload", "file_upload")
PRIMITIVES = frozenset(("PrimitiveInt", "PrimitiveFloat", "PrimitiveString", "PrimitiveStringMultiline"))
JOINER, JOINED = "StringConcatenate", ("string_a", "string_b", "delimiter")
STRING_MAKERS = frozenset(("PrimitiveString", "PrimitiveStringMultiline", JOINER))     # no other allowed node puts out text
SAMPLERS = frozenset(("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced"))
ADDON_LOADERS = ("LoraLoaderModelOnly", "LoraLoader")
TEXT_KEYS = ("text", "prompt", "text_g", "text_l", "clip_l", "t5xxl")
CONDITIONING = ("positive", "conditioning", "conditioning_1", "conditioning_2", "conditioning_to", "conditioning_from")
WORD_TITLES = ("prompt", "positive", "positive prompt", "words")
MODEL_ENDS = (".safetensors", ".sft", ".ckpt", ".pt", ".pt2", ".pth", ".bin", ".gguf", ".onnx", ".pkl", ".yaml", ".yml")
SAFE_ENDS = (".safetensors", ".sft")                     # the others can carry code
LOADERS = {("UNETLoader", "unet_name"): "diffusion_models", ("CLIPLoader", "clip_name"): "text_encoders",
           **{(c, f"clip_name{i}"): "text_encoders" for c, n in (("DualCLIPLoader", 2), ("TripleCLIPLoader", 3), ("QuadrupleCLIPLoader", 4))
              for i in range(1, n + 1)},
           ("VAELoader", "vae_name"): "vae", ("CheckpointLoaderSimple", "ckpt_name"): "checkpoints",
           ("UpscaleModelLoader", "model_name"): "upscale_models", **{(c, "lora_name"): "loras" for c in ADDON_LOADERS}}

# Every node a workflow may hold, besides what takes the result out (Fixer's own, put there by outputs()). Core nodes of the
# picture engine whose file access is known. Anything else is "Unsupported Node", whatever it does.
ALLOWED = frozenset((
    # read one model file from the engine's model folders, by a name Fixer has checked against the install
    *{cls for cls, _ in LOADERS},
    # reads the one photo, which Fixer writes there itself
    "LoadImage",
    # hold a value written in the file
    *PRIMITIVES, "PrimitiveBoolean",
    # join and encode words; the one file a text can name, an "embedding:", is refused
    JOINER, "CLIPTextEncode", "CLIPTextEncodeSDXL", "CLIPTextEncodeSDXLRefiner", "CLIPTextEncodeSD3", "CLIPTextEncodeFlux",
    "CLIPTextEncodeHunyuanDiT", "TextEncodeQwenImageEdit", "TextEncodeQwenImageEditPlus", "TextEncodeQwenImage21",
    "TextEncodeMOSSImageEdit",
    # conditioning arithmetic, in memory
    "CLIPSetLastLayer", "ConditioningZeroOut", "ConditioningCombine", "ConditioningConcat", "ConditioningAverage",
    "ConditioningSetArea", "ConditioningSetAreaPercentage", "ConditioningSetMask", "ConditioningSetTimestepRange",
    "FluxGuidance", "FluxKontextMultiReferenceLatentMethod", "ReferenceLatent", "InpaintModelConditioning",
    "WanImageToVideo", "WanFirstLastFrameToVideo",
    # settings of a loaded model, in memory
    "ModelSamplingAuraFlow", "ModelSamplingFlux", "ModelSamplingSD3", "ModelSamplingDiscrete", "CFGNorm",
    "DifferentialDiffusion", "QwenImage21Cache",
    # samplers, schedulers, guiders and noise
    "KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced", "KSamplerSelect", "BasicScheduler",
    "KarrasScheduler", "ExponentialScheduler", "BetaSamplingScheduler", "Flux2Scheduler", "SplitSigmas", "SplitSigmasDenoise",
    "RandomNoise", "DisableNoise", "BasicGuider", "CFGGuider", "DualCFGGuider",
    # latent and image arithmetic, in memory (none that repeats or joins batches: how many pictures come must stay known)
    "EmptyLatentImage", "EmptySD3LatentImage", "EmptyFlux2LatentImage", "EmptyHunyuanLatentVideo", "Wan22ImageToVideoLatent",
    "VAEEncode", "VAEEncodeTiled", "VAEEncodeForInpaint", "VAEDecode", "VAEDecodeTiled", "SetLatentNoiseMask",
    "LatentUpscale", "LatentUpscaleBy", "ImageScale", "ImageScaleBy", "ImageScaleToTotalPixels", "FluxKontextImageScale",
    "ImageUpscaleWithModel", "ImageSharpen", "ImageBlur", "ImageBlend", "ImageCrop", "ImageInvert", "ImageCompositeMasked",
))

# What each allowed type declares, read from the engine's own source (flows_test ties TABLE_FROM to the installer's version):
# type: (every input, those of them that take pictures or latents, the picture or latent kinds it puts out)
TABLE_FROM = "0.49.0"  # ComfyUI: this line and the table under it are written by ci/flow_inputs.py, never by hand
TABLE = {
    "BasicGuider": ("model conditioning", "", ""),
    "BasicScheduler": ("model scheduler steps denoise", "", ""),
    "BetaSamplingScheduler": ("model steps alpha beta", "", ""),
    "CFGGuider": ("model positive negative cfg", "", ""),
    "CFGNorm": ("model strength pre_cfg", "", ""),
    "CLIPLoader": ("clip_name type device", "", ""),
    "CLIPSetLastLayer": ("clip stop_at_clip_layer", "", ""),
    "CLIPTextEncode": ("text clip", "", ""),
    "CLIPTextEncodeFlux": ("clip clip_l t5xxl guidance", "", ""),
    "CLIPTextEncodeHunyuanDiT": ("clip bert mt5xl", "", ""),
    "CLIPTextEncodeSD3": ("clip clip_l clip_g t5xxl empty_padding", "", ""),
    "CLIPTextEncodeSDXL": ("clip width height crop_w crop_h target_width target_height text_g text_l", "", ""),
    "CLIPTextEncodeSDXLRefiner": ("ascore width height text clip", "", ""),
    "CheckpointLoaderSimple": ("ckpt_name", "", ""),
    "ConditioningAverage": ("conditioning_to conditioning_from conditioning_to_strength", "", ""),
    "ConditioningCombine": ("conditioning_1 conditioning_2", "", ""),
    "ConditioningConcat": ("conditioning_to conditioning_from", "", ""),
    "ConditioningSetArea": ("conditioning width height x y strength", "", ""),
    "ConditioningSetAreaPercentage": ("conditioning width height x y strength", "", ""),
    "ConditioningSetMask": ("conditioning mask strength set_cond_area", "", ""),
    "ConditioningSetTimestepRange": ("conditioning start end", "", ""),
    "ConditioningZeroOut": ("conditioning", "", ""),
    "DifferentialDiffusion": ("model strength", "", ""),
    "DisableNoise": ("", "", ""),
    "DualCFGGuider": ("model cond1 cond2 negative cfg_conds cfg_cond2_negative style", "", ""),
    "DualCLIPLoader": ("clip_name1 clip_name2 type device", "", ""),
    "EmptyFlux2LatentImage": ("width height batch_size", "", "LATENT"),
    "EmptyHunyuanLatentVideo": ("width height length batch_size", "", "LATENT"),
    "EmptyLatentImage": ("width height batch_size", "", "LATENT"),
    "EmptySD3LatentImage": ("width height batch_size", "", "LATENT"),
    "ExponentialScheduler": ("steps sigma_max sigma_min", "", ""),
    "Flux2Scheduler": ("steps width height", "", ""),
    "FluxGuidance": ("conditioning guidance", "", ""),
    "FluxKontextImageScale": ("image", "image", "IMAGE"),
    "FluxKontextMultiReferenceLatentMethod": ("conditioning reference_latents_method", "", ""),
    "ImageBlend": ("image1 image2 blend_factor blend_mode", "image1 image2", "IMAGE"),
    "ImageBlur": ("image blur_radius sigma", "image", "IMAGE"),
    "ImageCompositeMasked": ("destination source x y resize_source mask", "destination source", "IMAGE"),
    "ImageCrop": ("image width height x y", "image", "IMAGE"),
    "ImageInvert": ("image", "image", "IMAGE"),
    "ImageScale": ("image upscale_method width height crop", "image", "IMAGE"),
    "ImageScaleBy": ("image upscale_method scale_by", "image", "IMAGE"),
    "ImageScaleToTotalPixels": ("image upscale_method megapixels resolution_steps", "image", "IMAGE"),
    "ImageSharpen": ("image sharpen_radius sigma alpha", "image", "IMAGE"),
    "ImageUpscaleWithModel": ("upscale_model image", "image", "IMAGE"),
    "InpaintModelConditioning": ("positive negative vae pixels mask noise_mask", "pixels", "LATENT"),
    "KSampler": ("model seed steps cfg sampler_name scheduler positive negative latent_image denoise", "latent_image", "LATENT"),
    "KSamplerAdvanced": ("model add_noise noise_seed steps cfg sampler_name scheduler positive negative latent_image "
                         "start_at_step end_at_step return_with_leftover_noise", "latent_image", "LATENT"),
    "KSamplerSelect": ("sampler_name", "", ""),
    "KarrasScheduler": ("steps sigma_max sigma_min rho", "", ""),
    "LatentUpscale": ("samples upscale_method width height crop", "samples", "LATENT"),
    "LatentUpscaleBy": ("samples upscale_method scale_by", "samples", "LATENT"),
    "LoadImage": ("image upload", "", "IMAGE"),
    "LoraLoader": ("model clip lora_name strength_model strength_clip", "", ""),
    "LoraLoaderModelOnly": ("model lora_name strength_model", "", ""),
    "ModelSamplingAuraFlow": ("model shift sampling", "", ""),
    "ModelSamplingDiscrete": ("model sampling zsnr", "", ""),
    "ModelSamplingFlux": ("model max_shift base_shift width height", "", ""),
    "ModelSamplingSD3": ("model shift", "", ""),
    "PrimitiveBoolean": ("value", "", ""),
    "PrimitiveFloat": ("value", "", ""),
    "PrimitiveInt": ("value", "", ""),
    "PrimitiveString": ("value", "", ""),
    "PrimitiveStringMultiline": ("value", "", ""),
    "QuadrupleCLIPLoader": ("clip_name1 clip_name2 clip_name3 clip_name4", "", ""),
    "QwenImage21Cache": ("model device dtype", "", ""),
    "RandomNoise": ("noise_seed", "", ""),
    "ReferenceLatent": ("conditioning latent", "latent", ""),
    "SamplerCustom": ("model add_noise noise_seed cfg positive negative sampler sigmas latent_image", "latent_image", "LATENT"),
    "SamplerCustomAdvanced": ("noise guider sampler sigmas latent_image", "latent_image", "LATENT"),
    "SetLatentNoiseMask": ("samples mask", "samples", "LATENT"),
    "SplitSigmas": ("sigmas step", "", ""),
    "SplitSigmasDenoise": ("sigmas denoise", "", ""),
    "StringConcatenate": ("string_a string_b delimiter", "", ""),
    "TextEncodeMOSSImageEdit": ("clip prompt vae edit_format images.image_0 images.image_1 images.image_2 images.image_3 "
                                "images.image_4 images.image_5 images.image_6 images.image_7 images.image_8 images.image_9 "
                                "image_strength", "images.image_0 images.image_1 images.image_2 images.image_3 images.image_4 images.image_5 "
                                "images.image_6 images.image_7 images.image_8 images.image_9", ""),
    "TextEncodeQwenImage21": ("clip prompt negative_prompt vae resolution images.image_1 images.image_2 images.image_3 "
                              "images.image_4 images.image_5 images.image_6 images.image_7 images.image_8 images.image_9 "
                              "images.image_10 images.image_11 images.image_12 images.image_13 images.image_14 images.image_15 "
                              "images.image_16", "images.image_1 images.image_2 images.image_3 images.image_4 images.image_5 images.image_6 "
                              "images.image_7 images.image_8 images.image_9 images.image_10 images.image_11 images.image_12 "
                              "images.image_13 images.image_14 images.image_15 images.image_16", "LATENT"),
    "TextEncodeQwenImageEdit": ("clip prompt vae image", "image", ""),
    "TextEncodeQwenImageEditPlus": ("clip prompt vae image1 image2 image3", "image1 image2 image3", ""),
    "TripleCLIPLoader": ("clip_name1 clip_name2 clip_name3", "", ""),
    "UNETLoader": ("unet_name weight_dtype", "", ""),
    "UpscaleModelLoader": ("model_name", "", ""),
    "VAEDecode": ("samples vae", "samples", "IMAGE"),
    "VAEDecodeTiled": ("samples vae tile_size overlap temporal_size temporal_overlap", "samples", "IMAGE"),
    "VAEEncode": ("pixels vae", "pixels", "LATENT"),
    "VAEEncodeForInpaint": ("pixels vae mask grow_mask_by", "pixels", "LATENT"),
    "VAEEncodeTiled": ("pixels vae tile_size overlap temporal_size temporal_overlap", "pixels", "LATENT"),
    "VAELoader": ("vae_name", "", ""),
    "Wan22ImageToVideoLatent": ("vae width height length batch_size start_image", "start_image", "LATENT"),
    "WanFirstLastFrameToVideo": ("positive negative vae width height length batch_size clip_vision_start_image clip_vision_end_image "
                                 "start_image end_image", "start_image end_image", "LATENT"),
    "WanImageToVideo": ("positive negative vae width height length batch_size clip_vision_output start_image ref_pad_image",
                        "start_image ref_pad_image",
                        "LATENT"),
}
DECLARED = {cls: frozenset(inputs.split()) for cls, (inputs, _, _) in TABLE.items()}
# The only nodes that make a batch, from their batch_size: a latent comes out and a batch_size goes in.
MAKERS = frozenset(cls for cls, (inputs, _, out) in TABLE.items() if out == "LATENT" and "batch_size" in inputs.split())
NEEDS = {"Wan22ImageToVideoLatent": "start_image"}        # (without it the engine puts out one latent, whatever batch_size says)
# What doesn't pass through, though the types say it could (read in the engine's source): the source of a composite is cut or
# repeated to the destination's batch, and the latent Qwen 2.1's encoder puts out is an empty one of 1, whatever it reads.
STOPS = {"ImageCompositeMasked": ("source",), "TextEncodeQwenImage21": tuple(f"images.image_{i}" for i in range(1, 17))}
# For each node that passes pictures on, what they come in by.
CARRIES = {**{cls: tuple(x for x in pictures.split() if x not in STOPS.get(cls, ()))
              for cls, (_, pictures, out) in TABLE.items() if pictures and out and cls not in MAKERS},
           SOCKET: ("images",), FRAMES: ("images",)}
CARRIES = {cls: names for cls, names in CARRIES.items() if names}


class Unusable(Exception):
    """Why a workflow isn't run: a key of REASONS."""


class Flow:
    def __init__(self, name: str, title: str, size: int, mtime_ns: int):
        self.id, self.name, self.title, self.stamp = flow_id(name), name, title, (flow_id(name), size, mtime_ns)
        self.reason, self.adult, self.video, self.fps = "", False, False, 0.0
        self.graph, self.roots, self.files, self.places = {}, [], {}, {}
        self.batches: list = []                          # for each picture output: the batch written for it, 0 = none is
        self.fields = {"words": False, "seed": False, "photo": False, "count": False, "settings": {}}


# ---------------------------------------------------------------- the folder and the names

def flow_id(name: str) -> str:
    return "wf_" + hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def titles(names: list, kept) -> dict:
    """{file name: title}. `kept`: what of a name may be said. Names that needed no cleaning get the plain title first."""
    def title(name: str) -> str:
        return " ".join(re.split(r"[ _\-]+", kept(name[:-5]))).strip()[:MOST_TITLE].strip() or "Workflow"
    out, taken = {}, set()
    for name in sorted(names, key=lambda n: title(n) != n[:-5]):
        said, k = title(name), 2
        while said.casefold() in taken:
            mark, k = f" ({k})", k + 1
            said = title(name)[:MOST_TITLE - len(mark)].rstrip() + mark
        taken.add(said.casefold())
        out[name] = said
    return out


def _a_link(st) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)      # (a reparse point)


def listing(folder) -> list:
    """[(name, path, size, mtime_ns)] of the workflow files directly in the folder: no folder, no link of any kind, no name
    that starts with a dot; by lower-case name, MOST_FILES at most."""
    out = []
    try:
        if _a_link(os.lstat(folder)):
            return []
        names = os.listdir(folder)
    except OSError:
        return []
    for name in sorted(names, key=lambda n: (n.lower(), n)):
        if name.startswith(".") or not name.lower().endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if _a_link(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:     # (a second name of a file is a link too)
            continue
        out.append((name, path, st.st_size, st.st_mtime_ns))
        if len(out) >= MOST_FILES:
            break
    return out


# ---------------------------------------------------------------- reading

def _no_number(_):
    raise ValueError("not a number")


def _finite(s: str) -> float:
    v = float(s)
    return v if math.isfinite(v) else _no_number(s)


def _links(node: dict):
    """(input's name, node it comes from, slot). In this format a list is always a link."""
    return ((k, v[0], v[1]) for k, v in node["inputs"].items() if isinstance(v, list))


def _reach(graph: dict, roots) -> set:
    seen, todo = set(), list(roots)
    while todo:
        k = todo.pop()
        if k not in seen:
            seen.add(k)
            todo += [from_ for _, from_, _ in _links(graph[k])]
    return seen


def load(data: bytes) -> dict:
    """The graph in a file, or Unusable. Every input of every node of it is a plain string, number or boolean, or a link
    [node of the file, slot]: nothing else gets past here."""
    if len(data) > MOST_BYTES:
        raise Unusable("unreadable")
    try:
        graph = json.loads(data.decode("utf-8-sig"), parse_constant=_no_number, parse_float=_finite)
        todo = [(graph, 1)]
        while todo:
            x, deep = todo.pop()
            if deep > DEEPEST:
                raise Unusable("unreadable")
            if isinstance(x, (dict, list)):
                todo += [(y, deep + 1) for y in (x.values() if isinstance(x, dict) else x)]
    except (ValueError, RecursionError):
        raise Unusable("unreadable") from None
    if isinstance(graph, dict) and isinstance(graph.get("nodes"), list) and isinstance(graph.get("links"), list):
        raise Unusable("format")
    if not isinstance(graph, dict) or not graph or not all(isinstance(n, dict) and isinstance(n.get("class_type"), str) and n["class_type"]
                                                           and isinstance(n.get("inputs"), dict) for n in graph.values()):
        raise Unusable("shape")
    plain = (str, int, float)                            # (a boolean is an int)
    for n in graph.values():
        for name, v in n["inputs"].items():
            if isinstance(v, list):
                if not (len(v) == 2 and isinstance(v[0], str) and v[0] in graph and type(v[1]) is int and v[1] >= 0):
                    raise Unusable("shape")
            elif isinstance(v, dict) and set(v) == {"__value__"} and isinstance(v["__value__"], plain):
                n["inputs"][name] = v["__value__"]       # the engine unwraps it too, and would follow a list in it as a link
            elif not isinstance(v, plain):
                raise Unusable("value")
    done, open_ = set(), set()
    for start in graph:                                  # no circle
        todo = [(start, False)]
        while todo:
            k, leaving = todo.pop()
            if leaving:
                open_.discard(k)
                done.add(k)
            elif k in open_:
                raise Unusable("shape")
            elif k not in done:
                open_.add(k)
                todo.append((k, True))
                todo += [(from_, False) for _, from_, _ in _links(graph[k])]
    if len(graph) > MOST_NODES:
        raise Unusable("large")
    return graph


# ---------------------------------------------------------------- what would run

def _source(graph: dict, nid: str, key: str):
    """((node, input) holding the value, the value). Links are followed through primitives, however many; any other link has
    no holder."""
    while True:
        v = graph[nid]["inputs"].get(key)
        if not isinstance(v, list):
            return (nid, key), v
        if graph[v[0]]["class_type"] not in PRIMITIVES or v[1] != 0:
            return None, v
        nid, key = v[0], "value"


def _number(v) -> bool:
    """A plain number of a size anything here can print and count with."""
    return type(v) in (int, float) and -1e20 < v < 1e20   # (no float() of it: a 400-digit integer would raise)


def outputs(graph: dict, nodes: dict | None):
    """(the graph that would run, is it a video, its frames a second, the nodes that take the result out). Everything that
    saves is replaced by Fixer's own, so no node that writes a file reaches the engine."""
    outs = [k for k, n in graph.items() if n["class_type"] in OUTPUTS or bool(nodes and nodes.get(n["class_type"], {}).get("output"))]
    kept = _reach(graph, outs)
    if len(kept) > MOST_RUN:
        raise Unusable("large")
    cls = lambda k: graph[k]["class_type"]  # noqa: E731
    rest = [k for k in outs if cls(k) != "PreviewAny"]
    if any(cls(k) != "PreviewImage" for k in rest):
        rest = [k for k in rest if cls(k) != "PreviewImage"]
    pictures, videos, sound = [], [], False
    unknown = any(from_ in outs for k in kept for _, from_, _ in _links(graph[k]))     # an output something else reads
    for k in rest:
        ins = graph[k]["inputs"]
        if cls(k) in PICTURE_SAVES and isinstance(ins.get("images"), list):
            if ins["images"] not in pictures:
                pictures.append(ins["images"])
            continue
        frames = None
        if cls(k) in ANIMATED:
            frames, fps = ins.get("images"), _source(graph, k, "fps")[1]
        elif cls(k) == "SaveVideo" and isinstance(ins.get("video"), list) and cls(ins["video"][0]) == "CreateVideo":
            made = ins["video"][0]
            frames, fps = graph[made]["inputs"].get("images"), _source(graph, made, "fps")[1]
            sound = sound or graph[made]["inputs"].get("audio") is not None
        if not isinstance(frames, list) or not _number(fps) or not 1 <= fps <= 60:
            unknown = True
        elif (frames, fps) not in videos:
            videos.append((frames, fps))
    for why, so in (("nothing", not rest), ("output", unknown or len(videos) > 1), ("both", bool(pictures and videos)), ("sound", sound)):
        if so:
            raise Unusable(why)
    new = {f"\0{i}": {"class_type": FRAMES if videos else SOCKET, "inputs": {"images": list(link)}}
           for i, link in enumerate([v[0] for v in videos] or pictures)}
    whole = {**graph, **new}
    kept = _reach(whole, new)
    return {k: n for k, n in whole.items() if k in kept}, bool(videos), float(videos[0][1]) if videos else 0.0, list(new)


def _text_slot(cls: str, key: str) -> bool:
    return "TextEncode" in cls and key in TEXT_KEYS


def _readers(graph: dict) -> dict:
    out: dict = {}
    for k, n in graph.items():
        for name, from_, _ in _links(n):
            out.setdefault(from_, []).append((n["class_type"], name))
    return out


def _engine_rule(run: dict, roots: list, nodes: dict) -> None:
    classes = [n["class_type"] for k, n in run.items() if k not in roots]
    if any(c not in nodes for c in classes):
        raise Unusable("node")
    for c in classes:
        module = nodes[c].get("module", "")
        if not (module == "nodes" or module.startswith("comfy_extras.") or module in OWN_MODULES):
            raise Unusable("added")


def _allow_rule(run: dict, roots: list) -> None:
    for k, n in run.items():
        if k in roots:
            continue
        if n["class_type"] not in ALLOWED or (n["class_type"] == JOINER and set(n["inputs"]) - set(JOINED)):
            raise Unusable("unsupported")


def _input_rule(run: dict, roots: list) -> None:
    """No input the node's type doesn't declare: the engine ignores one, so it could stand there for Fixer alone to read."""
    for k, n in run.items():
        if k not in roots and not n["inputs"].keys() <= DECLARED.get(n["class_type"], frozenset()):
            raise Unusable("value")


def _built(run: dict) -> set:
    """The nodes whose text is put together by the engine, straight or through primitives."""
    built = {k for k, n in run.items() if n["class_type"] == JOINER}
    while more := {k for k, n in run.items() if k not in built and n["class_type"] in PRIMITIVES
                   and isinstance(n["inputs"].get("value"), list) and n["inputs"]["value"][0] in built}:
        built |= more
    return built


def _words_only(run: dict) -> set:
    """The nodes whose text only ever ends up as words for a model."""
    readers: dict = {}
    for k, n in run.items():
        for name, from_, _ in _links(n):
            readers.setdefault(from_, []).append((k, name))
    only = {k for k, n in run.items() if n["class_type"] in STRING_MAKERS and k in readers}
    while bad := {k for k in only if not all(r in only or _text_slot(run[r]["class_type"], name) for r, name in readers[k])}:
        only -= bad
    return only


def _texts(graph: dict) -> dict:
    """{node: the text it puts out}, joined as the engine will join it; None where that is over MOST_BUILT characters."""
    makers = {k for k, n in graph.items() if n["class_type"] in STRING_MAKERS}
    out: dict = {}

    def part(v):
        if isinstance(v, list):
            return out.get(v[0], "")
        return "" if v is None else str(v)               # (the engine makes text of a number or a yes too; None = not there)
    todo = list(makers)
    while todo:                                          # (no circle: load() saw to that)
        k = todo[-1]
        if k in out:
            todo.pop()
            continue
        ins, joins = graph[k]["inputs"], graph[k]["class_type"] == JOINER
        used = [ins.get(x) for x in (JOINED if joins else ("value",))]
        if wait := [v[0] for v in used if isinstance(v, list) and v[0] in makers and v[0] not in out]:
            todo += wait
            continue
        todo.pop()
        got = [part(v) for v in used]
        if any(x is None for x in got) or sum(map(len, got)) > MOST_BUILT:
            out[k] = None
        else:
            out[k] = got[2].join(got[:2]) if joins else got[0]
    return out


def _path_like(s: str) -> bool:
    t = s.strip().casefold()
    return bool(re.match(r"[a-z]:|[\\/~]|file:|https?:", t)) or "../" in t or "..\\" in t


def _file_rule(run: dict, roots: list, nodes: dict | None) -> None:
    """No node that reads or writes a file on its own, and no path, file name or address that hasn't been looked at: a text
    the engine puts together may only become words for a model; every other text is written in the file and checked."""
    built, words = _built(run), _words_only(run)
    for k, n in run.items():
        if k in roots:
            continue
        cls, listed = n["class_type"], (nodes or {}).get(n["class_type"], {})
        if str(listed.get("category", "")).casefold().startswith("api node"):
            raise Unusable("files")
        if any(x in n["inputs"] and not (cls == "LoadImage" and x == "image") for x in listed.get("uploads", ())):
            raise Unusable("files")
        for name, v in n["inputs"].items():
            if any(w in name.casefold() for w in PATH_WORDS):      # written there or linked: a path could be put together
                raise Unusable("files")
            if isinstance(v, list):
                if v[0] in built and not (cls in STRING_MAKERS or _text_slot(cls, name)):
                    raise Unusable("files")
            elif k not in words and not _text_slot(cls, name) and isinstance(v, str) and _path_like(v):
                raise Unusable("files")


def _photo_rule(run: dict) -> None:
    loads = {k for k, n in run.items() if n["class_type"] == "LoadImage"}
    named = set()
    for k in loads:
        holder, v = _source(run, k, "image")
        named.add(v if holder and isinstance(v, str) else k)
    if len(named) > 1:
        raise Unusable("photos")
    if any(from_ in loads and slot == 1 for n in run.values() for _, from_, slot in _links(n)):
        raise Unusable("mask")


def resolve(graph: dict, files):
    """Every model and add-on file the graph names: ({(node, input): the engine's name}, a model is missing, an add-on is,
    18+). `files(kind, name)` -> (the engine's name, is it 18+) or None. One that can't be placed counts as 18+."""
    names, model, addon, adult, readers = {}, False, False, False, _readers(graph)
    words = _words_only(graph)
    for text in _texts(graph).values():
        if text is None:
            adult = True                                 # (too long to look at, so nothing is known of it)
        elif "embedding:" in text.casefold():
            addon = adult = True
    for k, n in graph.items():
        cls = n["class_type"]
        known = cls in PRIMITIVES and bool(readers.get(k)) and all(_text_slot(*r) or r in LOADERS for r in readers[k])
        for name, v in n["inputs"].items():
            if isinstance(v, str) and "embedding:" in v.casefold():
                addon = adult = True                     # (no folder of those is set up)
            kind = LOADERS.get((cls, name))
            if kind:
                holder, value = _source(graph, k, name)
                if kind == "vae" and value == "pixel_space":
                    continue
                got = None
                if holder and isinstance(value, str) and value.lower().endswith(SAFE_ENDS):
                    got = files(kind, value.replace("\\", "/").rsplit("/", 1)[-1])
                if got is None:
                    adult, model, addon = True, model or kind != "loras", addon or kind == "loras"
                else:
                    names[(k, name)], adult = got[0], adult or got[1]
            elif (isinstance(v, str) and not known and k not in words and not _text_slot(cls, name)
                  and v.strip().lower().endswith(MODEL_ENDS)):
                model = adult = True
    return names, model, addon, adult


def _size_rule(run: dict, video: bool) -> None:
    """Every size comes to a small plain number that is written in the file; a text put together stays short."""
    most = {"width": 4096, "height": 4096, "batch_size": 241 if video else 4, "length": 241 if video else 1,   # (a picture
            "steps": 150, "scale_by": 8, "megapixels": 16, "resolution": 4096}   # workflow's every frame would be one)
    for k, n in run.items():
        for name in most.keys() & n["inputs"].keys():
            v = _source(run, k, name)[1]
            if not (_number(v) and v <= most[name]) or (name == "batch_size" and (v < 1 or v != int(v))):
                raise Unusable("large")
    if None in _texts(run).values():
        raise Unusable("large")


def _batches(run: dict, roots: list) -> list:
    """For each picture a run takes out: the batch size written for the latent or image it comes from, 0 when none is."""
    out = []
    for root in roots:
        seen, todo, most = set(), [root], 0
        while todo:
            k = todo.pop()
            if k in seen:
                continue
            seen.add(k)
            cls = run[k]["class_type"]
            if cls in MAKERS:
                if cls not in NEEDS or isinstance(run[k]["inputs"].get(NEEDS[cls]), list):
                    v = _source(run, k, "batch_size")[1]
                    most = max(most, int(v)) if _number(v) else most
            else:
                todo += [from_ for name, from_, _ in _links(run[k]) if name in CARRIES.get(cls, ())]
        out.append(most)
    return out


def _batch_to(places: dict, count: int | None, compare: bool) -> int | None:
    """The batch size a run is given instead of the file's (None = the file's): 1 when the count is made by seeds or when
    settings are compared, one picture each."""
    if count is not None:
        return 1 if "seed" in places else count
    return 1 if compare else None


def shape(flow: Flow, count: int | None, values) -> tuple:
    """(runs for each value, pictures or videos that will come) of one request."""
    if flow.video:
        return 1, 1
    runs = count if count and flow.fields["seed"] else 1
    batch = _batch_to(flow.places, count, len(values or ()) > 1)
    return runs, len(values or [1]) * runs * sum((batch or b) if b else 1 for b in flow.batches)


# ---------------------------------------------------------------- what it exposes

def _held_by(run: dict, key: str, classes) -> dict:
    """{where a number is written: (the number, [the inputs that use it])} for input `key` of the nodes `classes` picks."""
    out: dict = {}
    for k, n in run.items():
        if key in n["inputs"] and classes(n["class_type"]):
            holder, v = _source(run, k, key)
            if holder and _number(v):
                out.setdefault(holder, (v, []))[1].append((k, key))
    return out


def _words(run: dict) -> list:
    """Where the words are written: followed back from every sampler's positive to the text encoders."""
    todo = []
    for k, n in run.items():
        ins, key = n["inputs"], "positive"
        if n["class_type"] not in SAMPLERS:
            continue
        if n["class_type"] == "SamplerCustomAdvanced":
            guider = ins.get("guider")
            if not isinstance(guider, list):
                continue
            guide = run[guider[0]]
            ins, key = guide["inputs"], {"CFGGuider": "positive", "BasicGuider": "conditioning"}.get(guide["class_type"], "")
        if isinstance(ins.get(key), list):
            todo.append(ins[key][0])
    seen, encoders = set(), []
    while todo:
        k = todo.pop(0)
        if k in seen:
            continue
        seen.add(k)
        if "TextEncode" in run[k]["class_type"]:
            encoders.append(k)
        else:
            todo += [from_ for name, from_, _ in _links(run[k]) if name in CONDITIONING]
    found = []
    for k in encoders:
        for name in TEXT_KEYS:
            holder, v = _source(run, k, name) if name in run[k]["inputs"] else (None, None)
            if holder and isinstance(v, str):
                found.append((k, name, v))
    texts = {v for _, _, v in found}
    if len(texts) > 1:
        titled = [k for k in encoders
                  if str((run[k].get("_meta") if isinstance(run[k].get("_meta"), dict) else {}).get("title", "")).strip().casefold() in WORD_TITLES]
        mine = {v for k, _, v in found if titled and k == titled[0]}
        texts = mine if len(titled) == 1 and len(mine) == 1 else set()
    return [(k, name) for k, name, v in found if v in texts] if len(texts) == 1 else []


def find_fields(run: dict, video: bool, batches: list):
    """(what a chat may fill in, where each is written). What isn't clear isn't offered."""
    places: dict = {}
    if words := _words(run):
        places["words"] = words
    seeds = [(k, name) for k, n in run.items() if n["class_type"] in SAMPLERS or n["class_type"] == "RandomNoise"
             for name in ("seed", "noise_seed") if name in n["inputs"] and _number(_source(run, k, name)[1])]
    if seeds:
        places["seed"] = seeds
    settings: dict = {}

    def setting(name: str, found: dict) -> None:
        if len(found) == 1:
            now, where = next(iter(found.values()))
            lo, hi = SETTINGS[name]
            settings[name], places[name] = {"lo": lo, "hi": hi, "now": now}, where
    denoise = _held_by(run, "denoise", lambda c: c in SAMPLERS or c == "BasicScheduler")
    setting("strength", denoise if len(denoise) == 1 else {h: x for h, x in denoise.items() if x[0] < 1})
    cfg = _held_by(run, "cfg", lambda c: c in SAMPLERS or c == "CFGGuider")
    setting("guidance", cfg or _held_by(run, "guidance", lambda c: c == "FluxGuidance"))
    setting("steps", _held_by(run, "steps", lambda c: c in SAMPLERS or c.endswith("Scheduler")))
    addons = [k for k, n in run.items() if n["class_type"] in ADDON_LOADERS]
    if len(addons) == 1:
        found = _held_by(run, "strength_model", lambda c: c in ADDON_LOADERS)
        setting("add-on strength", found)
        if "add-on strength" in settings and "strength_clip" in run[addons[0]]["inputs"]:
            if _source(run, addons[0], "strength_clip")[1] == settings["add-on strength"]["now"]:
                places["add-on strength"] = places["add-on strength"] + [(addons[0], "strength_clip")]
    if not video and (sized := [(k, "batch_size") for k, n in run.items() if n["class_type"] in MAKERS and "batch_size" in n["inputs"]]):
        places["batch"] = sized
    fields = {"words": bool(words), "seed": bool(seeds), "photo": any(n["class_type"] == "LoadImage" for n in run.values()),
              "count": not video and bool(seeds or any(batches)), "settings": settings}
    return fields, places


# ---------------------------------------------------------------- the list

_READ: dict = {}                                         # (path, size, mtime) -> the graph or why not; never changed


def _read(path: str, size: int, mtime: int, fresh: bool) -> dict:
    key = (path, size, mtime)
    got = None if fresh else _READ.get(key)
    if got is None:
        try:
            with open(path, "rb") as f:
                got = load(f.read(MOST_BYTES + 1))
        except OSError:
            raise Unusable("unreadable") from None
        except Unusable as e:
            got = e.args[0]
        if len(_READ) >= 2 * MOST_FILES:
            _READ.clear()
        _READ[key] = got
    if isinstance(got, str):
        raise Unusable(got)
    return got


def _judge(flow: Flow, path: str, size: int, mtime: int, nodes, files, held, fresh: bool) -> None:
    try:
        graph = _read(path, size, mtime, fresh)
    except Unusable as e:
        flow.reason = e.args[0]                          # nothing to go by: only its title says whether it is 18+
        return
    try:
        run, flow.video, flow.fps, roots = outputs(graph, nodes)
        if nodes:
            _engine_rule(run, roots, nodes)
        _allow_rule(run, roots)
        _file_rule(run, roots, nodes)
        _photo_rule(run)
        names, model, addon, adult = resolve(run, files)
        if model or addon:
            raise Unusable("model" if model else "addon")
        if any(x.replace("\\", "/").rsplit("/", 1)[-1].casefold() in held for x in names.values()):
            raise Unusable("test")
        _size_rule(run, flow.video)
        _input_rule(run, roots)
        flow.adult, flow.graph, flow.roots, flow.files = adult, run, roots, names
        flow.batches = _batches(run, roots)
        flow.fields, flow.places = find_fields(run, flow.video, flow.batches)
        if shape(flow, None, [])[1] > MOST_PICTURES:     # (several outputs, each a batch)
            raise Unusable("large")
    except Unusable as e:
        flow.reason, flow.adult = e.args[0], resolve(graph, files)[3]


def survey(folder, nodes, files, held, kept, explicit, bad=None, only: str | None = None, fresh: bool = False) -> list:
    """The workflows in the folder, judged. `nodes`: the engine's list (reduce_nodes), None = not known yet, so what it has is
    checked when a job runs. `held`: file names a blind test holds. `explicit(title)`: a title with 18+ words. `bad`:
    {stamp: reason} of those a run found wanting. `only`: the one with this id (no other, also when it is empty)."""
    rows = listing(folder)
    said, out = titles([r[0] for r in rows], kept), []
    for name, path, size, mtime in rows:
        if only is not None and flow_id(name) != only:
            continue
        flow = Flow(name, said[name], size, mtime)
        try:
            _judge(flow, path, size, mtime, nodes, files, held, fresh)
        except Exception:                                # noqa: BLE001 - one strange file is one unusable row
            flow.reason, flow.adult = "unreadable", True
        flow.reason = flow.reason or (bad or {}).get(flow.stamp, "")
        flow.adult = flow.adult or bool(explicit(flow.title))
        out.append(flow)
    return out


def peek(folder, id_: str, nodes) -> Flow | None:
    """One workflow as far as the kind its job goes by needs it, unchecked; None = not found."""
    for name, path, size, mtime in listing(folder):
        if flow_id(name) == id_:
            flow = Flow(name, "", size, mtime)
            run, flow.video, _, roots = outputs(_read(path, size, mtime, False), nodes)
            flow.batches = _batches(run, roots)
            flow.fields, flow.places = find_fields(run, flow.video, flow.batches)
            return flow
    return None


def reduce_nodes(info) -> dict:
    """What the checks need of the engine's /object_info: class names and four facts, nothing of the owner's."""
    out = {}
    for cls, d in (info.items() if isinstance(info, dict) else ()):
        if not isinstance(d, dict):
            continue
        uploads = []
        for part in ("required", "optional"):
            for name, spec in ((d.get("input") or {}).get(part) or {}).items():
                if isinstance(spec, list) and len(spec) > 1 and isinstance(spec[1], dict) and any(spec[1].get(u) for u in UPLOADS):
                    uploads.append(name)
        out[cls] = {"module": str(d.get("python_module") or ""), "output": d.get("output_node") is True,
                    "category": str(d.get("category") or ""), "uploads": uploads}
    return out


# ---------------------------------------------------------------- filling in

def fill(flow: Flow, words: str = "", seed: int | None = None, count: int | None = None, setting: str = "", value=None,
         photo: str = "", compare: bool = False) -> dict:
    """The graph to run: a copy with only what is exposed written over, the photo's name, the files under the engine's names,
    and node ids of its own. Everything else is as the file has it."""
    g = copy.deepcopy(flow.graph)

    def put(field: str, v) -> None:
        for k, name in flow.places.get(field, ()):
            g[k]["inputs"][name] = v
    if words:
        put("words", words)
    if seed is not None:
        put("seed", seed)
    if (batch := _batch_to(flow.places, count, compare)) is not None:
        put("batch", batch)
    if setting:
        put(setting, int(round(value)) if setting == "steps" else float(value))
    for n in g.values():
        if photo and n["class_type"] == "LoadImage":
            n["inputs"]["image"] = photo
    for (k, name), file in flow.files.items():
        g[k]["inputs"][name] = file
    kept = _reach(g, flow.roots)
    ids = {k: f"w{i}" for i, k in enumerate((k for k in g if k in kept), 1)}
    return {ids[k]: {"class_type": n["class_type"],
                     "inputs": {name: [ids[v[0]], v[1]] if isinstance(v, list) else v for name, v in n["inputs"].items()}}
            for k, n in g.items() if k in kept}


# ---------------------------------------------------------------- the chat's tool

def _takes(flow: Flow) -> str:
    f = flow.fields
    said = [x for x in ("words", "seed", "count") if f[x]]
    said += [f"{name} {s['lo']:g} to {s['hi']:g} (now {s['now']:g})" for name, s in f["settings"].items()]
    parts = [*(["a video"] if flow.video else []), *(["needs a photo"] if f["photo"] else []), *([", ".join(said)] if said else [])]
    return "; ".join(parts) or "runs as it is"


def tool(rows: list, own_words: str, instead: dict, whole: bool = False) -> dict:
    """run_workflow for these rows (the ones that may be named). A property is there only when one of them takes it; `whole`:
    all of them, for the page of instructions. `own_words`: what is said about "words" when prompts are to be mine."""
    usable, bad = [f for f in rows if not f.reason], [f for f in rows if f.reason]
    takes = lambda x: whole or any(f.fields[x] for f in usable)  # noqa: E731
    settings = [s for s in SETTINGS if whole or any(s in f.fields["settings"] for f in usable)]
    said = ("Run one of my saved picture workflows on the computer. Only when I ask for one, by name or clearly. The result comes "
            "into the chat by itself. Fill in only what the workflow takes; leave out the rest and its own values stay. My workflows:"
            + "".join(f"\n- {f.title}: {_takes(f)}" for f in usable))
    if bad:
        said += "\nNot usable: " + ", ".join(f"{f.title} ({REASONS[f.reason][0]})" for f in bad[:MOST_UNUSABLE])
    props = {"name": {"type": "string", "enum": [f.title for f in usable]}}
    if takes("words"):
        props["words"] = {"type": "string", "description": own_words or "what the picture shows; replaces the workflow's own words"}
    if takes("seed"):
        props["seed"] = {"type": "integer"}
    if takes("count"):
        props["count"] = {"type": "integer", "description": "how many, 1 to 4"}
    if settings:
        props["setting"] = {"type": "string", "enum": settings, "description": "the one setting to change"}
        props["values"] = {"type": "array", "items": {"type": "number"}, "description": "one value to set it, or up to 8 to compare them"}
    props["instead"] = instead
    return {"type": "function", "function": {"name": "run_workflow", "description": said,
                                             "parameters": {"type": "object", "properties": props, "required": ["name"]}}}
