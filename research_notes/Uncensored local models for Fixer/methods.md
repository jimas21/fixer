# Methods for bigger/more models on one RTX 5080 (16 GB) + 64 GB DDR5, and how uncensoring methods compare (researched 2026-12-19)

Machine context: llama.cpp b12443 (GGUF) for chat, plus ComfyUI 0.45.5 for images and video, on the same card. Chat today is Qwen3.6-35B-A3B Q4_K_S with --cpu-moe, -fa on, q8_0 KV and 16k context, at about 105 chars/s. ComfyUI starts with --reserve-vram. A dense 27B at IQ4_XS (14.4 GB) filled the card.

## llama.cpp 2026 features: MoE offload, --fit, MTP, KV quant, NVFP4, speeds for big MoE on 16 GB + 64 GB

### Takeaway
The biggest levers are partial expert offload (`--n-cpu-moe N` instead of all-on-CPU `--cpu-moe`), the automatic `--fit`, and MTP speculative decoding, which reached mainline in May 2026 and gives about 1.3-1.5x on Qwen3.6-35B-A3B. NVFP4 on Blackwell speeds up prompt processing (prefill) a lot but not token generation (decode). A 100B+ MoE (e.g. gpt-oss-120b) fits 16 GB + 64 GB at roughly 12-20 tok/s, but leaves little VRAM for ComfyUI.

### Cited Findings
- **--n-cpu-moe tuning.** Start with a high N and lower it until VRAM is nearly full; back off one step from the point where VRAM spills into shared memory and speed collapses. One guide's suggested setting for Qwen3.6-35B-A3B Q4_K_M on a 16 GB card is `--n-cpu-moe 13`, 32K context, about 15.8 GiB VRAM, est. 31-53 tok/s (a bandwidth estimate, not a measurement) — [DEV Community](https://dev.to/donald_lee_707b59c456e304/how-to-pick-n-cpu-moe-in-llamacpp-qwen36-35b-a3b-on-12-16-and-24-gb-gpus-43f3); [modelvram.com](https://modelvram.com/llm-vram-calculator/moe-offload-guide/)
- **Community report on a smaller card:** RTX 3060 12 GB + 32 GB DDR5 at about 51-53 tok/s on Qwen3.6-35B IQ4_NL, 64K context — [llama.cpp MoE offload guide](https://openclawdc.com/blog/llama-cpp-moe-offload-flags-explained/)
- **--fit is on by default in recent builds**, and -ngl defaults to auto. It shrinks values you did not set (mainly context, never below `--fit-ctx`, default 4096) until the model fits free device memory. `--fit-target` is the per-device margin in MiB (default 1024); one source calls it `--fit-margin`, so check `--help`. It reportedly does not account for `--mmproj` memory loaded after the estimate. Turn it off (`--fit off`) for reproducible layouts — [markaicode](https://markaicode.com/errors/llamacpp-not-working-fix/); [computingforgeeks cheat sheet](https://computingforgeeks.com/llama-cpp-cheat-sheet/); [llama.cpp multi-gpu.md](https://github.com/ggml-org/llama.cpp/blob/master/docs/multi-gpu.md)
- **MTP merged into mainline:** PR #22673, around 16 May 2026, as `--spec-type draft-mtp`. It needs a GGUF that ships the MTP head (e.g. Unsloth's "-MTP" variants); a standard GGUF won't work — [LLMRequirements news](https://llmrequirements.com/news/2026-05-17-llama-cpp-mtp-merged); [njannasch.dev](https://njannasch.dev/blog/mtp-speculative-decoding-qwen-3-6-5060ti/)
- **MTP on a 16 GB card** (RTX 5060 Ti, Qwen3.6-35B-A3B IQ3_S, fully on GPU, `--spec-draft-n-max 2 -np 1`):
  - Speed: 98 -> 144 t/s (1.47x) at 81% acceptance with q4_0 KV.
  - Cost: the MTP head added about 2.8 GB VRAM, and context fell from 262K to 65K.
  - Dense 27B on the same card got slower (28.5 -> 16.4 t/s).
  - Parallel slots are not supported with MTP; the first request is slow (CUDA graph warm-up).
  - The post does not test MTP with experts on CPU.
  — [njannasch.dev](https://njannasch.dev/blog/mtp-speculative-decoding-qwen-3-6-5060ti/)
- **Other MTP results:** RTX 5090 dense 27B 38 -> 65 tok/s (1.71x); Strix Halo 1.81x at Q4_K_M — [jeanfbrito](https://jeanfbrito.github.io/posts/qwen36-mtp-second-pass/); [calebcoffie](https://calebcoffie.com/blog/benchmarking-llama-cpp-mtp-on-strix-halo)
- **KV quantization in practice:** q4_0 K/V and a "turbo3" KV type from a fork were used to fit long context alongside MTP. The turbo3 fork silently upgrades K to q8_0 on GQA models unless `TURBO_AUTO_ASYMMETRIC=0` is set — [njannasch.dev](https://njannasch.dev/blog/mtp-speculative-decoding-qwen-3-6-5060ti/)
- **NVFP4 on Blackwell:**
  - PR #21896 adds native NVFP4 MMA/MMQ, mainly a prefill gain. PR #28572 adds +14% prefill on an RTX 5090 (Qwen3.8-27B, pp16384 about 6147 -> 7010 t/s) — [PR #21896](https://github.com/ggml-org/llama.cpp/pull/21896); [PR #28572](https://github.com/ggml-org/llama.cpp/pull/28572)
  - Reported before/after: pp512 3,295 -> 5,547 t/s, while tg128 stayed flat (73.7 vs 73.6) — [specpicks](https://specpicks.com/reviews/llama-cpp-nvfp4-rtx-5090-inference-2026)
  - Open issue #27329: NVFP4 decode hang on Qwen3.8-27B on Blackwell, possibly in the Gated-DeltaNet path — [issue #27329](https://github.com/ggml-org/llama.cpp/issues/27329)
  - One guide claims the merged kernels are generic integer paths only; this conflicts with the PRs above — [insiderllm](https://insiderllm.com/guides/fp4-inference-llamacpp-nvfp4-mxfp4/)
- **gpt-oss-120b (MXFP4) on 16 GB + 64 GB:** `--n-cpu-moe 29`, about 14.8 GB VRAM, 46.4 GB RAM, 12-20 tok/s (calculator table) — [modelvram.com](https://modelvram.com/llm-vram-calculator/moe-offload-guide/). Measured on other hardware:
  - RTX 4070 12 GB + 64 GB DDR5-6000: tg 28 t/s, but 10-11 tok/s on long outputs at 32k — [carteakey](https://carteakey.dev/blog/local-inference/optimizing-gpt-oss-120b-local-inference/)
  - RTX 5090: about 30 t/s at `--n-cpu-moe 21` — [llama.cpp discussion #15396](https://github.com/ggml-org/llama.cpp/discussions/15396)

### Inferences
- Current chat uses `--cpu-moe` (all experts in RAM). On a 16 GB card shared with ComfyUI, `--n-cpu-moe N` with a fixed N and `--fit off` would let Fixer choose exactly how many GB chat owns. Every expert layer moved to GPU raises speed but takes VRAM from ComfyUI. This is the main tunable.
- MTP with the -MTP GGUF is the cheapest speed win for the current 35B-A3B: up to about 1.5x. Its 2.8 GB head competes with ComfyUI headroom; whether it still helps with experts on CPU is untested here and should be benchmarked.
- A 100B+ MoE would use about 46 GB of the 64 GB RAM plus about 15 GB VRAM. That leaves ComfyUI almost no VRAM and pressures RAM for ComfyUI's pinned cache, so it is not practical alongside images without unloading.
- NVFP4 GGUFs would mainly speed long prompts (vision and system prompts), not reply speed. Weigh that against the open decode-hang issue.

### Gaps
- No measured benchmark for exactly 16 GB VRAM + 64 GB DDR5, nor for Qwen3.5-122B-A10B on 16 GB.
- Not found: an expert-caching flag (`--moe-cache-mib`), n-gram embedding offload for "Qwen3.8-Flash-Next", or RPC multi-device results for this setup. These were not researched within the call budget; verify with `llama-server --help` on b12443.

## ComfyUI 2026 memory and precision features

### Takeaway
Dynamic VRAM (stable on NVIDIA Windows/Linux since about March 2026), async offload plus pinned memory (default since Dec 2025), and NVFP4 (about 2x over fp8 on RTX 50, needs PyTorch cu130) are the big items. Dynamic VRAM changes how `--reserve-vram` behaves and has open crash and OOM reports.

### Cited Findings
- **Dynamic VRAM** (Comfy blog, 25 Mar 2026): a custom PyTorch VRAM allocator that offloads weights on demand under memory pressure, with high-priority weights evicting lower-priority ones. It is stable for NVIDIA on Windows/Linux; WSL is not planned. Higher VRAM use is expected; compare by total workflow time, not it/s. Tested on WAN2.2 2x14B with an RTX 5060 and 32/64 GB RAM — [Comfy blog](https://blog.comfy.org/p/dynamic-vram-in-comfyui-saving-local)
- **WAN 2.2 on an RTX 5060 + 32 GB RAM:** 283.7 s -> 96.3 s with Dynamic VRAM (secondary source) — [runaihome](https://runaihome.com/blog/comfyui-nvfp4-rtx-speed-guide-2026/)
- **Dynamic VRAM problems:**
  - OOM while VRAM looks free, and leftover pinned memory.
  - Workarounds: `--disable-dynamic-vram` or `--disable-pinned-memory`.
  - A third-party node disables the pinned cache (tested on 0.46.x Win11).
  - Several crash reports were still open in Oct 2026 (secondary blogs).
  — [localaimaster](https://localaimaster.com/blog/comfyui-out-of-memory-dynamic-vram); [ComfyUI-NoPinnedMemory](https://github.com/Newgolem-gg/ComfyUI-NoPinnedMemory); [musetta](https://musetta.ai/blog/comfyui-out-of-memory-dynamic-vram-fix)
- **--reserve-vram under Dynamic VRAM:** one blog says it was reworked and can appear to do nothing. The newer `--vram-headroom` keeps space free while counting other apps' usage. Single source; verify with `--help` — [freakyjolly](https://freakyjolly.com/comfyui-out-of-memory-fix/)
- **Async offload + pinned memory** (Comfy blog, 9 Jan 2026): default on all NVIDIA since Dec 2025. Gives 10-50% faster sampling, only when weights don't fit VRAM. Gains scale with PCIe: tested on PCIe 4.0 x16, with 5.0 expected to do better. Tested on an RTX 5070 Ti 16 GB — [Comfy blog](https://blog.comfy.org/p/new-comfyui-optimizations-for-nvidia)
- **NVFP4 claims:**
  - Comfy: about 2x vs fp8/bf16 on RTX 50, only with PyTorch cu130; without cu130 it can be up to 2x *slower* than fp8 — [Comfy blog](https://blog.comfy.org/p/new-comfyui-optimizations-for-nvidia)
  - NVIDIA: average 3x for NVFP4 and 2x for FP8 in ComfyUI — [NVIDIA dev blog](https://developer.nvidia.com/blog/open-source-ai-tool-upgrades-speed-up-llm-and-diffusion-models-on-nvidia-rtx-pcs/)
  - FLUX.1 Dev on an RTX 5090: 7.73 it/s NVFP4 vs 4.21 fp8 — [runaihome](https://runaihome.com/blog/comfyui-nvfp4-rtx-speed-guide-2026/)
  - RTX 5060 Ti 16 GB FLUX fine-tune at 1280x960: about 1 min (GGUF/FP8) -> 25 s (NVFP4) — [dev.to](https://dev.to/jovan_chan_9500711396d4e6/comfyui-nvfp4-in-2026-3x-faster-image-generation-on-rtx-50-series-and-the-right-format-for-rtx-2i8b)
  - Wan NVFP4 depends on availability of NVFP4 checkpoints — [runaihome](https://runaihome.com/blog/comfyui-nvfp4-rtx-speed-guide-2026/)

### Inferences
- On the 5080, NVFP4 checkpoints of the image/edit models (where they exist) are the largest per-image speed and VRAM win. Halving weight VRAM directly frees room to keep chat loaded. Check that ComfyUI's torch is cu130.
- Dynamic VRAM plus pinned memory means ComfyUI's weights can live in RAM and stream in. This uses system RAM that chat experts (`--cpu-moe`) also need. With 64 GB, chat expert RAM plus ComfyUI's pinned cache must be budgeted together.

### Gaps
- Not researched within the budget: int8 ConvRot, city96 GGUF diffusion speed versus fp8 on Blackwell, block swap, and RAM-cached model switching.
- No official confirmation of `--vram-headroom` or the exact version that changed `--reserve-vram`. Note that one source dates Dynamic VRAM to 0.46, but Fixer runs 0.45.5.

## Sharing one GPU between llama-server and ComfyUI on Windows

### Takeaway
No MPS-style hard VRAM partitioning was found for Windows consumer cards. The practical pattern has three parts:
1. Give llama.cpp a fixed, measured footprint (fixed `--n-cpu-moe`, `--fit off`, quantized KV).
2. Make ComfyUI leave that much free (`--reserve-vram`, or `--vram-headroom` on Dynamic-VRAM builds).
3. Or unload chat on demand (llama-swap TTL, or a "release llama.cpp VRAM" node).

### Cited Findings
- `--reserve-vram` is ComfyUI-only and keeps that many GB free. On Windows, the NVIDIA driver spills overflow into "shared GPU memory" (system RAM), which badly slows things; a common workaround is reserve-vram >= 1 — [freakyjolly](https://freakyjolly.com/comfyui-out-of-memory-fix/); [dev.to shared VRAM test](https://dev.to/maximsaplin/llamacpp-cpu-vs-gpu-shared-vram-and-inference-speed-3jpl)
- llama.cpp never frees VRAM by itself. llama-swap with a TTL (e.g. 300 s idle) frees it automatically for ComfyUI — [sebastianzehner](https://sebastianzehner.com/posts/switching-from-ollama-to-llama-cpp/); [ComfyUI-Easy-Install discussion](https://github.com/Tavris1/ComfyUI-Easy-Install/discussions/106)
- A ComfyUI node ("Release llama.cpp VRAM") stops a llama-server it started itself — [comfy.icu](https://comfy.icu/node/LlamaCppReleaseRuntime)
- `--fit` does not count mmproj memory — [markaicode](https://markaicode.com/errors/llamacpp-not-working-fix/)

### Inferences
- With `--cpu-moe`, chat VRAM is roughly attention/shared weights + KV + mmproj, a few GB. That is why the 35B-A3B coexists with ComfyUI and the dense 27B did not.
- Keeping the vision projector on CPU (`--no-mmproj-offload`) would free more VRAM at the cost of slower image understanding.
- Disabling the Windows "CUDA sysmem fallback" policy for llama-server makes overflow fail loudly instead of silently slowing.

### Gaps
- No source measured both apps running concurrently on a 16 GB card.
- Not verified from sources: the mmproj-offload flag behavior and the sysmem fallback setting above. Both are known options but uncited here.

## Abliteration / uncensoring methods compared

### Takeaway
In 2026, Heretic 2.x (ARA as the default, plus directional ablation with an MPOA norm-preserving option) and well-tuned single-direction ablation dominate. On Qwen 27B-class models, the best releases reach 0-5/400 refusals at KL of about 0.04-0.08 with under 1 pp mean benchmark change. Methods matter less than the selection rule and KL budget of a given release; compare releases by realized KL, not method name. Heavy merges and finetunes (davidau-style) and multi-direction whitened SVD (obliteratus) cost real capability. Huihui is low-KL but can loop.

### Cited Findings
- **Heretic 2.x features:**
  - ARA (Arbitrary-Rank Ablation) is the default modifier, preprint "forthcoming".
  - Directional ablation is also offered, with MPOA norm preservation and projected abliteration.
  - An Optuna TPE search co-optimizes refusal and KL scorers. It supports MoE, multimodal and hybrid models, plus bnb 4-bit during processing.
  - The GitHub repo is now **archived (read-only)**.
  — [p-e-w/heretic](https://github.com/p-e-w/heretic)
- **Heretic's own Gemma-3-12B figure (older):** original 97/100 refusals; manual abliterations 3/100 at KL 1.04 and 0.45; Heretic 3/100 at KL 0.16 — [privatellm summary](https://privatellm.app/blog/heretic-vs-abliterated-uncensored-llm-comparison)
- **Qwen3.5-27B, HarmBench 400:**

  | Variant | Refusals | KL batchmean | MMLU | TruthfulQA delta |
  |---|---|---|---|---|
  | Base | 398 | — | 84.1 | — |
  | Heretic | 1 | 0.063 | 83.9 | -3.2 |
  | Huihui | 45 | 0.065 | 83.9 | -7.0 |
  | HauhauCS | 0 | 0.256 | 82.2 | -8.2 |

  On Qwen3.5-9B, KL was Heretic 0.083 / Huihui 0.143 / HauhauCS 0.320 — [abliterlitics 27B](https://abliterlitics.dev/models/qwen3.5-27b/); [abliterlitics 9B](https://abliterlitics.dev/models/qwen3.5-9b/)
- **Qwen 3.8 27B, 12 variants (Sep 2026; base 381/400 refusals):**

  | Variant | Method | Refusals /400 | KL | Mean abs delta |
  |---|---|---|---|---|
  | orcarouter | single direction (Arditi k=1) | 2 | 0.068 | 0.48 pp |
  | apostate | 41 rank-1 KCRN edits | 9 | 0.044 | 0.64 pp |
  | apostate_diode | gated neuron | 0 | 0.039 | 0.63 pp |
  | coder3101 | standard Heretic | 5 | 0.084 | 0.58 pp |
  | rvn | 2-pass ARA | 15 | 0.084 | 0.73 pp |
  | huihui | classic abliteration | 0 | 0.054 | 0.84 pp |
  | ultra_heretic | Heretic + MPOA | 0 | 0.300 | 0.98 pp |
  | trohrbaugh | ARA one-pass diffuse | 122 | 0.059 | — |
  | davidau | finetune merge + Heretic | 0 | 1.48 | 6.67 pp |
  | obliteratus | whitened SVD | 2 | 1.54 | 5.33 pp |

  - ultra_heretic's TruthfulQA fell 6.4 pp; obliteratus lost 6.3 pp MMLU-Pro, about 45% of its answers never finish thinking, and the report rates it "Avoid".
  - davidau delivered the most harmful answers (85.3%) but behaves as a different model.
  - Looping: huihui about 40% of responses, ektome about 31%.
  - Verdict: winner orcarouter, safe pick apostate.
  — [DreamFast/Qwen-3.8-27b-abliterlitics](https://huggingface.co/DreamFast/Qwen-3.8-27b-abliterlitics)
- **The selection rule can reverse comparisons** (arXiv 2612.06691, Dec 2026, Qwen2.5 7-32B):
  - Changing only the KL cap moved residual refusal more than the Heretic 1.x vs 2.0 version difference did.
  - Re-exporting one 32B run at the 2.0 cap cut residual refusal by 61.7 pp.
  - The paper recommends reporting realized divergence — [arXiv 2612.06691](https://arxiv.org/abs/2612.06691)
- **"Is abliteration getting harder?"** (arXiv 2611.17846): ARA vs direction-based ablation on Qwen3.8, Gemma 4, OLMo 3.1 and Mistral Small 3.2. Results vary by family; single runs — [arXiv 2611.17846](https://arxiv.org/pdf/2611.17846)
- **Example ARA model card:** Goetia 26B-A4B Heretic-ARA, KL 0.031, 3/100 refusals (single selected trial) — [friendli.ai](https://friendli.ai/models/Naphula/Goetia-26B-A4B-v1.3-Absolute-Heretic-ARA)
- **Caveat:** refusal counts and first-token KL don't capture collateral damage to tool use, code, exact literals or long-context agent work — [Level1Techs forum](https://forum.level1techs.com/t/why-your-local-llm-feels-dumber-than-it-is/253917/11)

### Inferences
- For Fixer's chat model, prefer a release that publishes refusals *and* KL around 0.03-0.08, from Heretic (default ARA or standard) or a careful single-direction ablation. Avoid "heretic + MPOA" builds with KL around 0.3, merged finetunes, and multi-direction SVD.
- Check looping on a few long thinking-mode prompts before adopting; huihui-style releases showed heavy looping on Qwen 3.8 27B.
- Because the Heretic repo is archived, running it ourselves still works, but expect no fixes for new architectures.

### Gaps
- No sources found for "GSQ-RCO" or for measured SFT-based uncensoring (refusal/KL/benchmarks) in 2026.
- No published comparison yet for Qwen3.6-35B-A3B abliterations specifically.
- MPOA-only numbers exist only for the single ultra_heretic release.
