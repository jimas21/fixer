# Open-weight image generation, image editing and video models for Fixer (RTX 5080 16 GB, 64 GB RAM, ComfyUI 0.45.5) — state as of 2026-12-19

Scope note: current Fixer lineup = Juggernaut XL Ragnarok (SDXL), Chroma1-HD fp8, Qwen-Image 2.1 Turbo; edits by Qwen-Image-Edit-2511 Lightning + Phr00t Rapid-AIO NSFW v19; camera moves via fal's 2511 Multiple-Angles LoRA. FLUX.1 dev and FLUX 3 Image klein already rejected. Adult capability matters only for fictional characters and the owner's own likeness. Most sources below are Hugging Face model cards/API listings (primary) and a few community overviews (secondary); Reddit itself could not be reached directly, so community opinion comes from a Japanese community overview (note.com), Civitai comments and download/like counts.

## 1. Best photoreal + NSFW-capable text-to-image bases and finetunes (late 2026)

### Takeaway
The late-2026 landscape has moved past Chroma1/Z-Image/Qwen-Image-2512: the three bases the community now ranks highest for photoreal are **Krea 2** (Jun 2026, 12-13B, filtered training, community NSFW finetunes), **Qwen-Image-2.1** (Sep 2026, 7B, already in Fixer, soft-NSFW only in base, many uncensored finetunes) and **MOSS-Image** (Oct 2026, 5B, Apache-2.0, described as uncensored, and the base of lodestones' Chroma successor **Kromoss**). MOSS-Image / Kromoss is the strongest new candidate for Fixer because it is the only top-tier new base that is uncensored by default, Apache-licensed and small enough (5B) to run at full BF16 on 16 GB.

### Cited Findings
**Community ranking (secondary, Nov/Dec 2026 overview)**
- A continuously updated Japanese community overview (December 2026 edition) lists the "current major models" as Illustrious/NoobAI (2D), Qwen-Image-Edit-2511, FLUX.2 Klein 9B, Anima, Krea 2 (Jun 2026), Qwen-Image-2.1 (Sep 2026), FLUX 3 Image Klein (Oct 2026), MOSS-Image (Oct 2026), P-Image-OSS (Nov 2026), MiniMax-H3-Image (Nov 2026), Ideogram 4.6 dev (Dec 2026) — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Same source moves to "rarely used now": Qwen-Image/-2512 ("replaced by Qwen-Image-2.1 and Krea 2"), Z-Image/Z-Image-Turbo ("replaced by Krea 2"), FLUX.2 dev ("too heavy", 32B), HiDream-O1-Image ("quality too low"), Pony V7 ("failed spectacularly"), Lumina 2/Neta Lumina, Boogu-Image, Ideogram 4.0 — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Its recommendations for 3D/photoreal txt2img: "Krea 2 for expressive power; MOSS-Image for NSFW and Japanese text"; Qwen-Image-2.1 is "comparable" to Krea 2 for 3D; FLUX 3 does not exceed Krea 2 — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- NSFW status per that overview: Krea 2 "censored; narrow base NSFW"; Qwen-Image-2.1 "trained only on soft NSFW"; FLUX 3 Klein "censored; broken anatomy when NSFW is attempted" (matches Fixer's own test); MOSS-Image "uncensored; NSFW easy" — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Chroma, HunyuanImage and SenseNova are not covered by that overview at all — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- ComfyUI core v0.46.0 (released 2026-11-18) README lists supported image models: Flux.1, Flux.2, Qwen Image, Z-Image, Krea 2, Anima, Moss Image; native fp8, nvfp4 and mxfp8 weights load on GPU; MOSS-Image edit LoRAs got core support — [offlinecreator ComfyUI NSFW workflow 2026](https://offlinecreator.com/workflow/comfyui-flux-nsfw-2026). (Fixer is on 0.45.5, so MOSS/Kromoss may need 0.46+ or the plugin.)

**MOSS-Image (OpenMOSS, Oct 2026)**
- MOSS-Image-SFT: 5B params, FLUX.2 small decoder VAE, 50 steps / CFG 3 / flow-match Euler shift 5, Apache-2.0, ComfyUI via plugin (official core integration "in progress" at card time); no benchmark scores and no content-filtering statement on the card — [HF: OpenMOSS-Team/MOSS-Image-SFT](https://huggingface.co/OpenMOSS-Team/MOSS-Image-SFT)
- The overview lists its text encoder as Qwen3.5-9B and calls it the strongest 2D model — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Ecosystem in 2 months: Comfy-Org/MOSS-Image 4.87M downloads; unsloth SFT GGUF 456k and SFT-FP8 26k; lodestones 8-step DMD distills for SFT (71.7k) and Base (22.3k); akhaliq 4-step SFT; an "nsfw-uncensored" LoRA (axiomofmind, 76.9k downloads, 1,286 likes); a "Heretic" (abliterated) MOSS text encoder GGUF; pose-control LoRA — [HF API search MOSS-Image](https://huggingface.co/api/models?search=MOSS-Image&sort=downloads&limit=20)
- Civitai commenters (anecdotal): one called MOSS "a new top model … slightly superior to Krea 2"; contradicted by gradually.ai's own benchmark, which scores Krea 2 Medium Turbo 74 vs MOSS-Image-SFT 45 (not photoreal-specific; typography 74 vs 28) — [search summary of civarchive / gradually.ai](https://www.gradually.ai/en/ai-image-model-comparison/krea-2-medium-turbo-vs-moss-image-sft/)

**Kromoss = the Chroma successor (lodestones, Oct–Dec 2026)**
- lodestones (Chroma author) lineage: Chroma1-HD (Aug 2025) → Chroma2-Kaleidoscope (Jan 2026, on FLUX.2-klein-base-4B) → Zeta-Chroma (on Z-Image) → Kroma (Jul 2026, Krea-tagged) → **Kromoss** (2026-10-19, on MOSS-Image-Base, last updated 2026-12-12, 47.7k downloads, 474 likes, Apache-2.0); also chroma-h3 (a LoRA on MiniMax-H3) — [HF API lodestones](https://huggingface.co/api/models?author=lodestones&sort=lastModified&limit=25)
- Kromoss: full finetune of MOSS-Image-Base at 1024 px, ~5B, text encoder Qwen3.5-9B; 704k images through update 11000; recommended checkpoint v3 "OPD-priming" (update 69800); full model 50 steps / CFG 3 / shift 5; 8-step DMD LoRAs (and DMD2 with GAN stage vs real images) run at 4 or 8 steps CFG 1; W8A8 int8 ConvRot ≈5.4 GB; native support in ComfyUI master; card says nothing about adult content; Apache-2.0 — [HF: lodestones/Kromoss](https://huggingface.co/lodestones/Kromoss)

**Krea 2 (Krea AI, Jun 2026)**
- Krea 2 Turbo: card dated 2026-06-22; 12B DiT on the card vs 13B in HF metadata (minor conflict); Turbo = 8 steps CFG 0; Raw = undistilled base; Krea 2 Community License, gated, requires an Acceptable Use Policy and says deployers must implement content filtering; "training data was filtered to remove certain categories of harmful content" — [HF: krea/Krea-2-Turbo](https://huggingface.co/krea/Krea-2-Turbo)
- Overview says text encoder Qwen3-VL-4B, released Jun 2026 — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Ecosystem: Comfy-Org/Krea-2 6.35M downloads; unsloth Krea-2-Turbo-FP8 and multiple GGUFs; community uncensored finetunes (Noctaluna Krea2-Noct-Uncensored 104k, Quiho Krea2_NSFW_Uncensored_Complete 98.8k, f23gg Krea-2-NSFW-V5 49k, Nov 2026) — [HF API search krea-2](https://huggingface.co/api/models?search=krea-2&sort=downloads&limit=20)
- Civitai NSFW LoRA "[KREA 2] Mystic XXX" recommends euler/beta, 12 steps on Krea 2 Turbo — [offlinecreator](https://offlinecreator.com/workflow/comfyui-flux-nsfw-2026)

**Qwen-Image-2.1 (Alibaba, Sep 2026) — already in Fixer**
- 7B visual generator (32 single-stream DiT layers); t2i AND edit, up to 10 reference images, local edits via circles/painted annotations/masks, identity preservation claimed for people and products; examples use 40 steps; **licence changed to Qwen Research License** (not Apache); no GenEval/DPG/GEdit/ImgEdit numbers on the card (only VDEBench 0.81 local / 0.83 global) — [HF: Qwen/Qwen-Image-2.1](https://huggingface.co/Qwen/Qwen-Image-2.1); licence change also noted by [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Most-downloaded uncensored derivative: chatrlabs **Qwen-Image-2.1-Uncensored-Omni** (1.63M downloads, 1,986 likes, Nov 2026): rank-128 "Omni" LoRA merged at 1.0 (step 90,000), TE/VAE unmodified, no added safety checker; FP8 E4M3 7.12 GB, NVFP4 4.20 GB, GGUF Q8 7.69 GB, BF16 14.23 GB; on an RTX 5090 at 35 steps 768x1152: BF16 ~14 GB peak / ~28 s, Q5_K_M ~8 GB, NVFP4 ~4 GB / ~30 s; 35 steps true-CFG 5 standard, separate Turbo LoRA for 8 or 4 steps CFG 1 (~6-7x faster at 8); supports editing; stated limits: NVFP4 "clearly lower quality", VAE tiling causes colour streaks, occasional over-sharpened skin speckle, anatomy no better than base — [HF: chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized](https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized)
- Other derivatives: AtomicChat Qwen-Image-2.1-Turbo-Uncensored-GGUF (527k, 963 likes), Noctaluna Noct-Q-Uncensored (209k), abenzerps Turbo-Quantized (340k, 5,717 likes), madebyollin texture-fix VAE for 2.1 (223k, 248 likes), "Heretic" abliterated 2.1 text encoder GGUF (pottokao, 71.7k, 372 likes) — [HF API search Qwen-Image-2.1](https://huggingface.co/api/models?search=Qwen-Image-2.1&sort=downloads&limit=25)
- An earlier Nov 2026 summary said NSFW LoRAs were "not yet well established" for Qwen-Image-2.1 — [search summary, note.com](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en); the download counts above suggest that has changed.

**Z-Image (Tongyi)**
- Z-Image-Base released 2026-01-27; Z-Image-Edit still "to be released" as of 2026-11-02; an Oct 2026 GitHub issue said there was no notable NSFW finetune of the base DiT — [localaimaster Z-Image Base & Edit guide](https://localaimaster.com/blog/z-image-base-edit-guide); [GitHub chrbayer/AI issue #29](https://github.com/chrbayer/AI/issues/29)
- Community overview: Z-Image/Turbo "replaced by Krea 2" — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)

**Big multi-model systems (do not fit well)**
- P-Image-OSS (Pruna, Oct/Nov 2026, based on MiniMax-H3): t2i + edit with up to 8 input images, 8 steps no CFG; peak VRAM at 8 MP 56 GB bf16 / 31 GB int8 / 21 GB w4a8 (diffusion model alone 13.4 GB at w4a8 + TE 3.6 + prompt upsampler 6.7 + VAE 3.1); **MiniMax H3 Community License excludes the EU, UK, Korea and US** without a separate licence, requires "Powered by MiniMax H3" — [HF: PrunaAI/P-Image-OSS-Comfy](https://huggingface.co/PrunaAI/P-Image-OSS-Comfy)
- MiniMax-H3-Image: 33.1B DiT + Qwen3-VL-32B TE, "weak VAE decoder" — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)

**SDXL class / 2D**
- Illustrious/NoobAI remain the 2D standard; SDXL Base itself "replaced by Illustrious/NoobAI"; Anima (2B, Jan 2026) "fully supported" NSFW for 2D — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en). No newer photoreal SDXL-class successor surfaced in my searches.

### Inferences
- **16 GB fit:** Qwen-Image-2.1 FP8 (7.1 GB transformer) fits easily; MOSS-Image/Kromoss 5B BF16 (~10 GB) fits on GPU, but its Qwen3.5-9B text encoder (~18 GB BF16) must sit in system RAM or be FP8/GGUF — fine with 64 GB RAM; Krea 2 at 12-13B needs FP8 (~13 GB) or GGUF Q6/Q5 to fit alongside activations; P-Image-OSS (21 GB at w4a8) and MiniMax-H3-Image do not fit without heavy offload and have a licence that excludes the US.
- **Kromoss is the natural replacement for Chroma1-HD**: same author, Apache-2.0, half the parameters of Chroma1 (5B vs 8.9B) and a 4/8-step DMD LoRA, which addresses Chroma's "slow, 40 steps" weakness. Whether it keeps Chroma's photoreal skin detail is unverified — test it.
- **MOSS-Image SFT + 8-step DMD (+ optional NSFW LoRA)** is the strongest candidate to add for uncensored photoreal; Krea 2 is the best-rated photoreal but its base is filtered and the licence requires content filtering by deployers, so it relies on community uncensored finetunes (same problem as FLUX).
- Fixer's ComfyUI 0.45.5 likely predates core MOSS/Kromoss support (core v0.46.0 on 2026-11-18 lists Moss Image); an upgrade to ≥0.46 is probably needed.

### Gaps
- No direct r/StableDiffusion threads could be fetched; no head-to-head photoreal comparison of MOSS/Kromoss vs Krea 2 vs Qwen-Image-2.1 found.
- No measured seconds/image on an RTX 5080 for any of these models.
- HunyuanImage 3.x, HiDream successors and Lumina successors: not researched beyond the overview's "HiDream-O1 quality too low"; no evidence any is a current recommendation.
- Civitai leaderboards not checked directly.

## 2. Best open editing models (identity-preserving, pose/camera, outfit/colour, explicit)

### Takeaway
Qwen-Image-Edit-2511 and Qwen-Image-2.1's built-in editing remain the community's most stable open editors in late 2026, with 2511 still preferred for hard NSFW edits; nothing found clearly replaces Fixer's current 2511 + Rapid-AIO setup. Worth testing: the Qwen-Image-2.1 Uncensored Omni build (t2i + edit in one, 10 refs) and the community Krea 2 Identity Edit LoRAs (pose/camera/wardrobe restaging, SFW-trained, non-commercial).

### Cited Findings
- Editing recommendation (Dec 2026 overview): "Qwen-Image-2.1 and Qwen-Image-Edit-2511 for the most stable performance (2511 for some hard NSFW cases)"; Ideogram 4.6 dev for changing one area at a time with little degradation; MiniMax-H3-Image and P-Image-OSS for consistency but quality degrades each edit; P-Image-OSS edit "rated equal to or above Qwen-Image-2.1" — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- Base Qwen-Image-Edit "not trained on NSFW material", NSFW is LoRA-dependent — [note.com overview](https://note.com/hirorohi03/n/n2fc8e0f0e68b?hl=en)
- GEdit-Bench: original Qwen-Image-Edit (Aug 2025, older) 7.56 EN / 7.52 CN; a Dec 2026 third-party paper found Qwen-Image-Edit-2511 the best editor on GEdit-Bench among systems compared (quality 7.63 vs 7.39 for the next editor) — [MarkTechPost (2025)](https://www.marktechpost.com/2025/08/18/qwen-team-introduces-qwen-image-edit-the-image-editing-version-of-qwen-image-with-advanced-capabilities-for-semantic-and-appearance-editing/); [ReSwap arXiv 2612.16052](https://arxiv.org/pdf/2612.16052)
- Qwen-Image-2.1 card: up to 10 reference images, mask/annotation local edits, identity preserved for people — [HF: Qwen/Qwen-Image-2.1](https://huggingface.co/Qwen/Qwen-Image-2.1)
- Phr00t Rapid-AIO line: NSFW **v23** exists in NVFP4-GGUF repackages (FreedomAISVR, May 2026, 7.5k downloads) — newer than Fixer's v19; v19 repackages still being made in Oct 2026 (RunningHub Q6_K) — [HF API search Rapid-AIO](https://huggingface.co/api/models?search=Rapid-AIO&sort=downloads&limit=20). No Rapid-AIO built on Qwen-Image-2.1 found.
- ScottzillaSystems qwen-image-edit-plus-nsfw-lora (Mar 2026): 110k downloads, 699 likes, openrail++ — [HF API search P-Image](https://huggingface.co/api/models?search=P-Image&sort=downloads&limit=15)
- Krea 2 Identity Edit V2 (conradlocke, 282k downloads, 991 likes): LoRAs on Krea-2-Raw; Identity Edit restages a person from one photo into new scenes, poses, camera angles, lighting, wardrobe; General Edit does removal, recolour, relight, background swap, outfit change; Turbo 8 steps CFG 1 or Raw 20 steps CFG 3; low-VRAM LoRAs 0.91 GB/0.46 GB; requires the ComfyUI-Krea2Edit node pack ≥2.0.0 (stock nodes lack its dual conditioning); limits: Identity Edit "often ignores removals, recolors, and camera changes", reference clothing leaks, head swaps become whole-person swaps; **trained only on SFW data**; personal/non-commercial only — [HF: conradlocke/krea2-identity-edit](https://huggingface.co/conradlocke/krea2-identity-edit)
- MOSS-Image: "controlled editing" via JSON layout/bounding boxes, plus MOSS-Image edit LoRAs in ComfyUI core and a pose-control LoRA — [HF: MOSS-Image-SFT](https://huggingface.co/OpenMOSS-Team/MOSS-Image-SFT); [offlinecreator](https://offlinecreator.com/workflow/comfyui-flux-nsfw-2026); [HF API MOSS-Image](https://huggingface.co/api/models?search=MOSS-Image&sort=downloads&limit=20)
- SenseNova-U1.6-8B-MoT (Nov 2026, Apache-2.0): unified t2i + editing + self-correction, 50 steps; GGUF Q4_0 12.28 GB, Q6_K 16.62 GB, Q8_0 20.70 GB; ~10% aesthetic gain over U1.5 in user evaluations; runs through its own Python runtime (card does not mention ComfyUI, though Comfy-Org/SenseNova-U1 exists, 324k downloads) — [HF: SenseNova-U1.6-8B-MoT-GGUF](https://huggingface.co/sensenova/SenseNova-U1.6-8B-MoT-GGUF); [HF API search SenseNova](https://huggingface.co/api/models?search=SenseNova&sort=downloads&limit=20)

### Inferences
- Keep 2511 Lightning + Rapid-AIO for explicit edits; consider trying Rapid-AIO NSFW v23 (NVFP4 GGUF suits the 5080's FP4 support) as a drop-in upgrade over v19.
- For pose/camera restaging, fal's Multiple-Angles LoRA on 2511 is still the established route; Krea 2 Identity Edit is an alternative for SFW restaging but its own card says camera changes are a weak point, and it needs a custom node pack.
- SenseNova-U1.6 Q4_0 (12.3 GB) fits 16 GB but has no published GEdit/ImgEdit numbers in what I read and no stated NSFW capability; low priority.

### Gaps
- No GEdit-Bench / ImgEdit numbers found for Qwen-Image-2.1, SenseNova-U1.6, P-Image-OSS, MOSS edit LoRAs or Krea 2 Identity Edit. Step1X-Edit, OmniGen, BAGEL newer versions not researched (no late-2026 evidence surfaced that they lead).
- Whether a Qwen-Image-Edit "2512/2601" exists: none found; Qwen appears to have folded editing into Qwen-Image-2.x.

## 3. Speed-up LoRAs / distills for the top candidates

### Takeaway
Every leading candidate already has a 4-8 step path: MOSS-Image and Kromoss via lodestones' DMD LoRAs, Krea 2 via its official 8-step Turbo, Qwen-Image-2.1 via community Turbo LoRAs/merges.

### Cited Findings
- MOSS-Image SFT/Base 8-step DMD (lodestones), 4-step SFT (akhaliq), INT8 ConvRot Turbo (toxicdog) — [HF API MOSS-Image](https://huggingface.co/api/models?search=MOSS-Image&sort=downloads&limit=20)
- Kromoss: opd-priming 8-step DMD LoRA works at 4 or 8 steps CFG 1; DMD2 variant adds a GAN stage against real images — [HF: lodestones/Kromoss](https://huggingface.co/lodestones/Kromoss)
- Krea 2 Turbo: official 8 steps CFG 0 — [HF: krea/Krea-2-Turbo](https://huggingface.co/krea/Krea-2-Turbo)
- Qwen-Image-2.1 Uncensored Omni Turbo LoRA: 8 or 4 steps CFG 1, ~6-7x faster at 8 steps; 4-step not benchmarked on quantized builds — [HF: chatrlabs](https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized)
- A Qwen-Image-Flash paper (Jun 2026) studies few-step distillation recipes for Qwen-Image 2.0 — [arXiv 2606.03746](https://arxiv.org/pdf/2606.03746)

### Inferences
- With NVFP4/FP8 + 8-step distills, a 5B MOSS/Kromoss image on a 5080 should be several times faster than Chroma1-HD at 40 steps; unmeasured.

### Gaps
- No lightx2v/Lightning releases specifically for Qwen-Image-2.1 or MOSS found; no RTX 5080 timings.

## 4. Video: anything clearly better than Wan 2.2 14B I2V + lightx2v for 16 GB

### Takeaway
No. Wan 2.6/2.7/3.0 are API-only, and the newer open models (LTX-2.5, MiniMax H3, SenseNova-Realita) are either heavier than 16 GB or unproven; Wan 2.2 A14B with a 4-step LoRA remains the best-quality 16 GB option. LTX-2.5 (audio) and HunyuanVideo 1.5 (faces) are the only realistic side options.

### Cited Findings
- Wan 2.6, 2.7 and 3.0 are API-only; Wan 2.2 (Apache-2.0) ranked "best overall" for local; A14B runs on 12-16 GB with TE in system RAM, Q8 (15.4 GB per expert) "tight"; A14B Q4 + 4-step LoRA: 5.1 min/clip on RTX 3060, 1.9 min on RTX 3090 (article updated 2026-12-09) — [insiderllm local video guide](https://insiderllm.com/guides/local-ai-video-generation/)
- LTX-2.5 (Lightricks): open weights 2026-08-11, 22B, synchronized audio, distilled fixed 8-step; publisher minimum "32GB+"; community Q4-Q5 GGUF reported to work on 16 GB with encoder offload; Q4 4.7 min/clip on 3060, 1.6 min on 3090; LTX-2.x Community License (free under $10M revenue); per-frame quality judged below Wan A14B and HunyuanVideo — [insiderllm](https://insiderllm.com/guides/local-ai-video-generation/)
- HunyuanVideo 1.5: 14 GB minimum with offload (ComfyUI docs say 24 GB); 480p step-distilled I2V within 75 s on a 4090; best for faces/cinematic; licence excludes EU/UK/South Korea — [insiderllm](https://insiderllm.com/guides/local-ai-video-generation/)
- MiniMax H3 (Aug 2026): 33B dense, 123.6 GB full / 42.5 GB smallest int8; "3090-class experiment at best"; licence excludes US/EU/UK/Korea — [insiderllm](https://insiderllm.com/guides/local-ai-video-generation/); a blog claims it is the strongest open-weight video model on leaderboards — [search summary of video sources](https://pinggy.io/blog/best_video_generation_ai_models/)
- Kandinsky 5.0 Video Lite (2B, MIT) fits 12 GB; Pro 19B — [insiderllm](https://insiderllm.com/guides/local-ai-video-generation/)
- SenseNova-Realita V1.0 (Dec 2026): image-text-to-video, a finetune of MiniMax-H3; lightx2v published FP8 and GGUF builds on 2026-12-08 for its `minimax_h3_causal` runner; Comfy-Org repackage 2026-12-10; card gives no VRAM, licence, or comparison — [HF: lightx2v/SenseNova-Realita-V1.0-FP8](https://huggingface.co/lightx2v/SenseNova-Realita-V1.0-FP8); [HF API SenseNova](https://huggingface.co/api/models?search=SenseNova&sort=downloads&limit=20)
- A "Wan2.2-I2V-Rapid-AIO" Q6_K merge exists (Sep 2026) — [HF API Rapid-AIO](https://huggingface.co/api/models?search=Rapid-AIO&sort=downloads&limit=20)

### Inferences
- Keep Wan 2.2 14B I2V + lightx2v. SenseNova-Realita inherits MiniMax-H3's size and US-excluding licence (likely), so it is not a 16 GB candidate.

### Gaps
- NSFW capability of LTX-2.5, HunyuanVideo 1.5, SenseNova-Realita: no sources found.
- No RTX 5080 timings for any video model.
