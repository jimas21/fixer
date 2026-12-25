# Unified open-weight models (chat + image understanding + generation + editing in one model), as of 2026-12-19, for RTX 5080 16 GB + 64 GB RAM

Scope: can one open model replace the split stack (35B MoE chat brain + separate picture and edit models) without losing quality, and which unified models are worth testing as an extra picture/edit model. Research done 2026-12-19, about 22 tool calls. Items marked (older) predate mid-2026. Items marked (secondary) come only from blogs or aggregators.

## 1. Can any single open unified model replace the split stack? Benchmarks, sizes and 16 GB fit

### Takeaway
No. The best open unified model, SenseNova-U1.5/U1.6 (8B-MoT), is roughly as good as a 9B dense VLM at understanding and competitive with Qwen-Image / Qwen-Image-Edit at generation and editing. Its chat side is 9B-class, though, not 35B-class. It needs about 24 GB for the official "balanced" mode, and fits 16 GB only through ComfyUI's tower swapping with an int8 checkpoint. It is worth adding as an extra picture/edit model. It is not a replacement for the chat brain. HunyuanImage-3.0 (80B MoE) does not fit 16 GB in any form found.

### Cited Findings

**SenseNova-U1.6-8B-MoT (SenseTime, released 2026-11-24, Apache 2.0)**
- Variants: U1 (8B, A3B, interleaved), U1.5 8B-MoT (2026-08-20, tech report 2026-09-11), U1.5 TailSteer for multi-turn editing (2026-11-04), U1.6 8B-MoT (2026-11-24, aesthetics + native self-correction, 4- and 8-step distilled LoRAs). The repo is Apache 2.0, and each card says to check its own license. — [GitHub OpenSenseNova/SenseNova-U1](https://github.com/OpenSenseNova/SenseNova-U1)
- U1.6 card: Apache 2.0. Weights are BF16 sharded, Native repo (BF16 / FP8 W8A8 / INT8 ConvRot W8A8), GGUF repo (Q4_0 / Q6_K / Q8_0) and 4/8-step LoRAs. Known weak spots: complex layouts, dense text, small human details, occasional odd limb proportions in portraits. — [HF sensenova/SenseNova-U1.6-8B-MoT](https://huggingface.co/sensenova/SenseNova-U1.6-8B-MoT)
- U1.6 gains, self-reported with no absolute numbers: aesthetics +10% over U1.5 (subjective), +7% relative on UltraTextBench dense infographics from self-correction. — [HF card](https://huggingface.co/sensenova/SenseNova-U1.6-8B-MoT); [GitHub](https://github.com/OpenSenseNova/SenseNova-U1)
- Official hardware: "balanced" mode needs 24 GB GPU memory + 64 GB system RAM, about 35 GB disk. U1.5 and U1.6 need about the same memory. A ROCm guide exists for U1.6 Q4_0. — [HF card](https://huggingface.co/sensenova/SenseNova-U1.6-8B-MoT); [GitHub](https://github.com/OpenSenseNova/SenseNova-U1)
- Parameter split (U1.5 paper, Table 1): 8.2B understanding branch + 8.2B generation branch (Mixture-of-Transformers), despite the "8B" name. — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)

**U1.5 understanding vs 8-12B VLMs (U1.5 paper Table 3, "Think" mode)**
| Benchmark | U1.5 8B | U1 8B | Qwen3-VL-8B-Think | Qwen3.5-9B | Gemma4-12B |
|---|---|---|---|---|---|
| MMMU | 73.86 | 74.78 | 74.10 | 78.40 | 64.67 |
| MMMU-Pro | 66.47 | 67.69 | 60.40 | 70.10 | 69.10 |
| MathVista-mini | 85.85 | 84.20 | 81.40 | 85.70 | 74.70 |
| MMBench-EN | 90.47 | 90.25 | 87.50 | 90.10 | 83.85 |
| MMStar | 77.53 | 78.27 | 75.30 | 79.70 | 70.13 |
| OCRBench | 82.46 | 82.10 | 81.90 | 89.20 | 76.90 |
| InfoVQA | 82.51 | 82.46 | 86.00 | 90.76 | 88.40 |
| MMLU-Pro (text) | 86.67 | 81.44 | 77.30 | 82.50 | 77.20 |
| MMLU-Redux (text) | 86.33 | 87.61 | 88.80 | 91.10 | 88.33 |
| SuperGPQA (text) | 49.55 | 49.67 | 51.20 | 58.20 | 48.43 |
| IFEval | 93.35 | 91.13 | 83.20 | 91.50 | 97.20 |
— [arXiv 2609.11929 Table 3](https://arxiv.org/html/2609.11929v1). Plain MMLU is not reported. No 35B-class model is in the comparison.

**U1.5 generation and editing (same paper)**
- GenEval 0.92 (U1 0.91, Qwen-Image 0.87). DPG-Bench 88.11 (Qwen-Image 88.32, Z-Image 88.14, BAGEL 85.07). OneIG-EN 0.552 (Qwen-Image 0.539, BAGEL 0.361). WISE 0.81 with CoT (Qwen-Image 0.63, BAGEL 0.70 with CoT). — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)
- GEdit-Bench-EN overall 8.26 (Qwen-Image-Edit-2511 7.56, FLUX.2 [dev] 7.41, BAGEL 6.52). ImgEdit 4.59 (Qwen-Image-Edit-2511 4.51, FLUX.2 [dev] 4.35, OmniGen2 3.44). — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)
- U1.6 text rendering: single-pass 86.04 and 92.28 with self-correction on UltraTextBench, vs Qwen-Image-2.1 89.35 (GPT-Image-2 99.42). No controlled community test picks a winner yet. — [airmore.ai review](https://airmore.ai/ai-review/sensenova-u1-6-review) (secondary)

**ComfyUI packaging and 16 GB fit**
- Native ComfyUI nodes: SenseNova Conditioning, Sampling Options, Interleave Decode. No custom nodes. — [comfyui-wiki](https://comfyui-wiki.com/en/models/sensenova/sensenova-u1-6)
- Official templates need **ComfyUI 0.46.0 or newer**. Files: `sensenova_u1.6_8b_mot_int8_convrot.safetensors` plus the 8-step LoRA, and a separate Qwen3.5-9B prompt-enhancer encoder (8.82 GB, one for t2i and one for i2i). Turbo is 8 steps at CFG 1, Quality 50 steps at CFG 4. Default 4 MP (2368x1760). Edits take up to 5 reference images (1-4 useful). — [docs.comfy.org](https://docs.comfy.org/tutorials/image/sensenova/sensenova-u1-6)
- File sizes: int8 checkpoint about 17.6 GB, BF16 35 GB, 8-step LoRA about 815 MB. — [comfyui-wiki news](https://comfyui-wiki.com/en/news/2026-11-24-sensenova-u1-6)
- **16 GB data point:** on an RTX 4070 Ti SUPER (16 GB) with the int8 file, peak VRAM was 15.5-15.7 GB and a 4 MP turbo 8-step pass took about 10 s. It fits because ComfyUI swaps the two 8B towers. Edits were run at 2 MP because 4 MP inputs came out "crunchy". — [AGI Hunt summary](https://agihunt.info/en/p/1a2108a6a59c0ec83b902f496d7) of [r/StableDiffusion thread](https://www.reddit.com/r/StableDiffusion/comments/1y4vq8m/i_tested_sensenova_u16s_selfcorrection_on_32/)
- 24-32 GB data points: RTX 3090 peak 18-21 GB, turbo portrait 40 s, Quality 100-130 s, photo edit (Quality) 162 s, all including prompt enhancement. — [PromptLab](https://promptlab.cz/en/tutorial/sensenova-u1-6-pise-do-obrazku-cisty-text-a-sam-si-ho-po-sobe-kontroluje). RTX 5090 on Windows: 50 steps about 28 s, 8-step about 5.2-5.5 s, peak about 20.8 GB. — [airmore.ai](https://airmore.ai/ai-review/sensenova-u1-6-review)
- Another guide: the int8 checkpoint "might" run on 16 GB with heavy RAM offload but slowly, so it is a heavy daily model on 16 GB. — [freakyjolly](https://freakyjolly.com/sensenova-u1-6/) (secondary)

**HunyuanImage-3.0 / Instruct / Distil (Tencent, older: base 2025-09-28, Distil 2026-01-26)**
- 80B total / 13B active MoE. The card recommends at least 3x 80 GB GPUs. — [HF HunyuanImage-3.0 README](https://huggingface.co/tencent/HunyuanImage-3.0/blob/5738bbd3c2706cda08329f766b0bb7ccae0c2cf4/README.md); [Instruct-Distil README](https://huggingface.co/tencent/HunyuanImage-3.0-Instruct-Distil/blob/main/README.md)
- NF4 community quants list an expected VRAM of about 45 GB. A "Low VRAM+" loader keeps about 16 GB of weights on GPU and the rest in CPU RAM, verified on 24-32 GB cards, **not 16 GB**. The INT8 Distil metadata says 18 GB expected. No GGUF of Instruct was found. — [EricRollei/Comfy_HunyuanImage3](https://github.com/EricRollei/Comfy_HunyuanImage3); [NF4-v2 metadata](https://huggingface.co/EricRollei/HunyuanImage-3.0-Instruct-NF4-v2/blob/main/quantization_metadata.json); [Distil-INT8-v2 metadata](https://huggingface.co/EricRollei/HunyuanImage-3.0-Instruct-Distil-INT8-v2/blob/main/quantization_metadata.json)
- No official GEdit or ImgEdit score was found for Instruct. — search result only, [arXiv 2509.23951](https://www.arxiv.org/pdf/2509.23951)

**Others**
- **BAGEL-7B-MoT (ByteDance, older, May 2025):** 7B active, 14B total MoT. — [arXiv 2505.14683](https://arxiv.org/abs/2505.14683). Clearly behind U1.5 on everything measured: GEdit 6.52, DPG 85.07, OneIG-EN 0.361. — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)
- **OmniGen2 (older):** ImgEdit 3.44, well below U1.5 at 4.59. — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)
- **Lance (ByteDance, about 2026-05):** 3B active, initialized from Qwen2.5-VL-3B, covers image and video generation, editing and understanding. Official inference needs at least 40 GB VRAM. Community GGUF of the 3B video variant: Q4_K_M 4.96 GB to Q8_0 7.62 GB (file sizes, not measured VRAM). DPG 83.89, VBench 85.11. — [bytedance/lance GitHub](https://github.com/bytedance/lance); [Abiray/Lance_3B_Video-GGUF](https://huggingface.co/Abiray/Lance_3B_Video-GGUF); [MarkTechPost](https://www.marktechpost.com/2026/05/21/one-model-three-modalities-bytedance-releases-lance-for-image-and-video-understanding-generation-and-editing/)
- **InternVL-U (Shanghai AI Lab, about 2026-03):** 4B (2B MLLM + 1.7B generation head) on InternVL-3.5. The authors claim it beats BAGEL-14B on generation and editing. No VRAM figure published. — [arXiv 2603.09877](https://arxiv.org/abs/2603.09877); [HF InternVL-U](https://huggingface.co/InternVL-U/InternVL-U)
- **JoyAI-Image (JD, about mid-2026):** 8B MLLM + 16B MMDiT, unified understanding, t2i and editing. — [GitHub jd-opensource/JoyAI-Image](https://github.com/jd-opensource/JoyAI-Image)
- **Meta "Fuxi" (reported about 2026-12-02):** a unified understanding and generation stack under Apache-2.0. Only a blog was found, so this is **unverified**. — [explainx.ai blog](https://explainx.ai/blog/meta-fuxi-unified-multimodal-github-facebookresearch-december-2026)
- The HF any-to-any download ranking (2026-12-19) is dominated by Gemma 4 and LFM3/Qwen Omni models, which only understand images and do not generate them. Comfy-Org/SenseNova-U1 is the only image generator in the top 40 (324k downloads). — [HF API any-to-any](https://huggingface.co/api/models?pipeline_tag=any-to-any&sort=downloads&limit=40)

### Inferences
- U1.5's chat and understanding is in the Qwen3-VL-8B / Qwen3.5-9B class (MMLU-Redux 86, SuperGPQA 49.6). A 35B-class MoE brain will be clearly stronger at general chat, long reasoning and roleplay, so a unified model as the only model would lose chat quality.
- On paper, U1.5's editing (GEdit 8.26, ImgEdit 4.59) beats Qwen-Image-Edit-2511 and FLUX.2 dev. That is a real reason to test U1.6 as an extra edit model, but the scores are self-reported.
- Practical 16 GB plan: int8 ConvRot checkpoint + 8-step LoRA at 2 MP for edits. The 8.82 GB Qwen3.5-9B prompt enhancer also has to swap in and out, so time per job grows. It cannot sit resident beside a 35B chat model in VRAM. Expect swaps through the 64 GB RAM.
- **Version conflict:** docs.comfy.org says the templates need ComfyUI **0.46.0+**, while this PC runs 0.45.5. The brief says `comfy/ldm/sensenova` already exists here. That should be checked locally before testing (it may be U1.5-only support, or the templates may simply need newer nodes).

### Gaps
- Official U1.6 benchmark tables are an image on the card. Numbers here are U1.5's. U1.6 has no published MMMU or GEdit figures in text.
- No measured RTX 5080 runs. No measured VRAM or speed for the GGUF Q4_0/Q6_K builds in ComfyUI.
- Not researched in depth (time limit): Janus-Pro, Show-o2, Emu3.5, Lumina-DiMOO, and the exact InternVL-U and JoyAI scores. From the U1.5 comparisons, the older ones (Janus-Pro, Show-o2) are generally weaker generators, but this was not verified here.

## 2. Uncensored, abliterated or NSFW variants of unified models, and does abliterating the understanding branch change generation?

### Takeaway
No abliterated, uncensored or NSFW-tuned version of any image-generating unified model with a working pedigree was found. The abliterated and heretic SenseNova models are all of **SenseNova-Loop-9B, which is chat-only**. The one abliterated unified model (Lance-3B) says its own abliteration is mostly symbolic. Mechanically, abliteration targets text refusals in the understanding/LLM tower. The generation tower's content limits come from its training data, which refusal-direction removal does not touch.

### Cited Findings
- HF search for "SenseNova" (60 results): every abliterated, heretic or uncensored entry is a **Loop-9B** model (satellitedown/SenseNova-Loop-9B-abliterated-GGUF 28.9k downloads, leakked/...-UNCENSORED-ABLITERATED-HERETIC-GGUF, Kaleto/SenseNova-Loop-9B-heretic, NeosQ/SenseNova-Loop-9B-Uncensored-SFT-GGUF, RoundRobin237 heretic IQ2). No U1/U1.5/U1.6 uncensored variant exists. Community U1.6 GGUF exists (mradermacher i1/static). — [HF API search SenseNova](https://huggingface.co/api/models?search=SenseNova&sort=downloads&limit=60)
- HF any-to-any + "abliterated": only Gemma 4 and LFM3-Omni/Audio models, all understanding-only. — [HF API search](https://huggingface.co/api/models?search=abliterated&pipeline_tag=any-to-any&sort=downloads&limit=40)
- CyberNeurova-Lance-3B-abliterated: a refusal direction taken from Qwen2.5-VL-3B was applied to Lance's understanding half. The card says retraining for generation "incidentally removed most of the base model's safety RLHF", so Lance had no meaningful refusals and the intervention is "largely symbolic". Self-reported, not reviewed. — [HF CCSSNE/CyberNeurova-Lance-3B-abliterated](https://huggingface.co/CCSSNE/CyberNeurova-Lance-3B-abliterated)
- U1.6: one review found "insufficient reliable U1.6-specific evidence to promise explicit NSFW generation", ran no NSFW test, and says hosted-demo refusals do not describe the local checkpoint. — [airmore.ai](https://airmore.ai/ai-review/sensenova-u1-6-review). A community gore/horror stress test found the horror mood works but gore does not look realistic. — [AGI Hunt](https://agihunt.info/en/p/1a28223c28dca712f2df2a0a423) (secondary; that page was not opened)
- The U1.5 paper describes only quality filters (perceptual quality, prompt fidelity, corrupted or duplicate removal). No safety or content-moderation filter is described, which does not mean none was applied. — [arXiv 2609.11929](https://arxiv.org/html/2609.11929v1)
- HunyuanImage-3.0: community LoRA training code exists (PixoAI, released adapters are anime and pixel-art), and NVIDIA NeMo AutoModel supports LoRA and full fine-tuning. No NSFW LoRA found. — [PixoAI/hunyuan-image3-finetune](https://github.com/PixoAI/hunyuan-image3-finetune); [NeMo AutoModel](https://docs.nvidia.com/nemo/automodel/model-coverage/diffusion/tencent/HunyuanImage-3.0)
- No BAGEL or OmniGen2 uncensored finetunes were found in search. — [search result summary, BAGEL arXiv](https://arxiv.org/abs/2505.14683)
- Research on refusal directions: a shared cross-modal refusal direction exists in omni-modal LLMs (OmniSteer). Refusal-vector subtraction has been used the other way, to *erase* concepts in text-to-video. — [arXiv 2602.10161](https://arxiv.org/html/2602.10161); [arXiv 2506.07891](https://arxiv.org/html/2506.07891v1)

### Inferences
- For U1.x, the limit on adult content is probably what the generation tower learned (data), not a refusal circuit. Abliterating the understanding tower would at most stop the model from refusing in text or in prompt rewriting. It would not teach anatomy. Only a generation-side LoRA or finetune would, and none exists yet.
- The real path to uncensored editing in a unified model is a LoRA on the generation branch. The U1.6 distill LoRAs show the format works in ComfyUI. No community NSFW LoRA ecosystem exists for U1.x yet (about 4 weeks after release).
- Practical consequence for Fixer: keep the current uncensored chat brain plus the dedicated picture/edit models. U1.6 is worth testing as an extra SFW-leaning edit and text-in-image model, where its benchmarks are strongest.

### Gaps
- No direct NSFW acceptance test of local U1.6 or U1.5 exists. Whether it refuses, ignores or degrades on adult prompts is unknown until tested locally (adults only, owner's own likeness or fictional characters).
- No published experiment on abliterating SenseNova U1.x itself.

## 3. Community view of real-world quality (SenseNova-U1.6, HunyuanImage 3 quantized on 16 GB), and the roadmap

### Takeaway
The community rates U1.6 well for text in images and faithful edits, with known issues: over-saturation, unstable faces and hands, edit drift, and self-correction that misses about 1 in 5 errors. No HunyuanImage 3 runs on 16 GB were found. No announced model promises an uncensorable unified model that fits 16 GB.

### Cited Findings
- 32-poster test on 16 GB: 18 clean first try, 7 caught and fixed, 7 slipped through. The proofreader claimed a wrong clock and apple count was correct, missed a gibberish newspaper, and caught 0 of 8 errors in Chinese prompts. Issues inherited from U1.5: over-saturated colours, unstable faces and hands, edit drift. — [AGI Hunt / r/StableDiffusion](https://agihunt.info/en/p/1a2108a6a59c0ec83b902f496d7); [freakyjolly](https://freakyjolly.com/sensenova-u1-6/)
- RTX 3090 test: English text nearly error-free, photo edit kept faces and pose. Small print in dense layouts is unreliable, and self-correction sometimes loops until its limit. Officially supports only English and Chinese. — [PromptLab](https://promptlab.cz/en/tutorial/sensenova-u1-6-pise-do-obrazku-cisty-text-a-sam-si-ho-po-sobe-kontroluje)
- HunyuanImage 3: no Reddit 16 GB reports found. A third-party guide places it in the multi-GPU/cloud tier. — [nano-banana.live guide](https://nano-banana.live/guides/quickstart.html) (secondary); [EricRollei README](https://github.com/EricRollei/Comfy_HunyuanImage3)
- Roadmap signals: SenseTime ships about every 3 months (U1 about April, U1.5 Aug, U1.6 Nov 2026). — [GitHub](https://github.com/OpenSenseNova/SenseNova-U1); [NEO-unify blog](https://huggingface.co/blog/sensenova/neo-unify) (encoder-free, VAE-free MoT, 2B preview with ImgEdit 3.32). Meta Fuxi reportedly Apache-2.0 (unverified). — [explainx.ai](https://explainx.ai/blog/meta-fuxi-unified-multimodal-github-facebookresearch-december-2026)

### Inferences
- The smallest credible unified models (Lance 3B, InternVL-U 4B, NEO-unify 2B) fit 16 GB easily once quantized but trail U1.5 by a wide margin. "Fits 16 GB + as good as current models + uncensored" is not met by any released model as of 2026-12-19.
- The likeliest route within months is community NSFW LoRAs for U1.6 in ComfyUI, or a U1.x release with a smaller generation tower. Neither is announced.

### Gaps
- No Reddit threads were opened directly (only summaries). No announced SenseTime or Tencent roadmap for a 16 GB-class or uncensored unified model was found. Fuxi's existence, size and benchmarks need checking against facebookresearch's GitHub.
