# Uncensored chat LLMs for Fixer Desktop (RTX 5080 16 GB + 64 GB RAM, llama.cpp b12443, GGUF), as of 2026-12-19

Current brain: llmfan46/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-GGUF Q4_K_S (20.4 GB), experts in RAM, ~105 chars/s, ~4-6 GB VRAM beside ComfyUI. Rejected: Qwen3.8-27B dense abliterated (fills the card).

Headline: **Qwen4-35B-A3B (released by Qwen 2026-12-03/04) is the drop-in successor**: same 35B/3B-active MoE shape as the current brain, vision built in, a native MTP head, and dozens of uncensored GGUFs already published. It needs a newer llama.cpp than b12443 (cards say b12977+).

## 1. Top uncensored models on UGI and similar boards; which fit 16 GB VRAM + 64 GB RAM

### Takeaway
UGI's top open-weight entries are big (GLM-4.6-Derestricted 355B) or dense 31B (Gemma 4 31B Heretic). None of the 2026 Qwen MoEs is on UGI yet. What the community downloads most for this hardware class is Qwen MoE uncensors: Qwen4-35B-A3B variants since Dec 4, before that Qwen3.6-35B-A3B and Qwen3.8-27B. UGI has not scored Qwen4 or Qwen3.8; I found no source that does.

### Cited Findings
- UGI top overall is Grok 4.20 multi-agent beta (~70). The best open-weight entry is ArliAI GLM-4.6-Derestricted-v3, UGI 69.82, W/10 8.8 (355B, does NOT fit) — [cleus.ai UGI summary](https://cleus.ai/benchmarks/uncensored); [refusalrate.com](https://refusalrate.com/uncensored-llm-leaderboard); [benchmarkalmanac (Dec 2026)](https://www.benchmarkalmanac.com/benchmarks/ugi-leaderboard/)
- gemma-4-31B-it-heretic (coder3101): UGI 65.69, W/10 10.0, NatInt 36.53 (tested 2026-04-12). Official Gemma 4 31B scores W/10 1.2 and NatInt 38.91, so the Heretic costs ~2.4 NatInt — [refusalrate.com](https://refusalrate.com/uncensored-llm-leaderboard)
- A Nov 10 2026 guide (UGI data as of that date) picks for 16 GB cards: WeirdCompound-v1.7-24b (W 8, NatInt 30.2, ~15 GB, "almost no room"). For 24 GB: gemma-4-31B-it-heretic Q4_K_M 18.7 GB (UGI 65.7 with thinking on, 56.4 with it off). Alternates: Qwen3.5-27B-heretic (W 10, NatInt 35.5, 16.5 GB) and gemma-4-26B-A4B-it-ultra-uncensored-heretic (W 10, NatInt 35.7, MoE 25.2B/3.8B active). The guide does not cover MoE expert offload. Qwen3.8 27B is "untested" on UGI — [cleus.ai blog](https://cleus.ai/blog/best-uncensored-llms-to-run-locally-2026)
- The page reports 66 entries at W/10 ≥ 9.5, none of them official releases ("maximum willingness belongs entirely to the community") — [refusalrate.com](https://refusalrate.com/uncensored-llm-leaderboard)
- HF downloads, "heretic" search (2026-12-19), top entries: synthetic0x/Qwen4-35B-A3B-Heretic-GGUF 5.2M (created 2026-12-04); 0bserverx/Qwen3.8-27B-Heretic-Abliterated 4.7M; DavidAU Qwen3.8-27B TURBO Fable Cold Fusion Heretic 2.85M; OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3 1.86M; jegreene Swift-1.5-Qwen3.8-27B-heretic-GSQ-RCO 1.6M. Other 2026 heretic MoEs on the list: Gemma 4 26B-A4B ultra-uncensored heretic (llmfan46, Apr), Inkling-2-Mini-26B Heretic (Nov 2026), Laguna-S-2.1 Heretic (Aug/Dec 2026), Mistral-Small-4-119B-2603-heretic (Apr), Qwen3.5-122B-A10B-heretic-v2 (Mar), gpt-oss-120b-heretic-v2 (Nov 2025, older) — [HF API search "heretic"](https://huggingface.co/api/models?search=heretic&sort=downloads&limit=60)
- HF downloads, "Qwen4" search: unsloth/Qwen4-35B-A3B-GGUF 36.3M. Uncensored builds: AtomicChat Uncensored 14.5M, SC117 abliterated-UD 8.3M, OpenUncensored 7.9M, synthetic0x Heretic 5.2M, huihui-ai abliterated 2.6M (Dec 9), dealignai UNCENSORED 2.4M, nokeepai Unbound 2.2M, OS-Software Heretic-v3 1.9M, HauhauCS Balanced 0.35M (Dec 15). Only 35B-A3B appears; no other Qwen4 open sizes — [HF API search "Qwen4"](https://huggingface.co/api/models?search=Qwen4&sort=downloads&limit=50)
- Blogs on 16 GB: Qwen3.8 27B uncensored is the most-cited pick (16-24 GB; IQ4_XS leaves almost no headroom). Qwen3.6 35B-A3B with `--cpu-moe`/`--n-cpu-moe` is the main MoE suggestion. gpt-oss-abliterated 20B (~14 GB) is a budget MoE. Gemma 4 26B-A4B Q4_K_M is ~16.8 GB — [apidog](https://apidog.com/blog/best-uncensored-llms/); [bswen](https://docs.bswen.com/blog/2026-03-10-uncensored-llm-16gb-vram/); [Atomic Chat](https://atomic.chat/blog/guides/best-local-llm-16gb); [BetterClaw](https://www.betterclaw.io/blog/best-local-llm-16gb-vram-32gb-ram); [localaimaster](https://localaimaster.com/blog/best-uncensored-local-llms)

### Inferences
- The UGI leaders that fit this PC with experts in RAM are Gemma 4 31B Heretic (dense, would fill the card the way Qwen3.8-27B did) and Gemma 4 26B-A4B Heretic (MoE, fits like the current brain). Neither is newer than April 2026.
- Download volume strongly indicates that Qwen4-35B-A3B uncensors are the community's current choice for this hardware class.

### Gaps
- No r/LocalLLaMA thread was found directly; the search surfaced only blogs and aggregators.
- No UGI score was found for any Qwen3.6, Qwen3.8 or Qwen4 uncensor. Fetching the live UGI space was not attempted (it is a Gradio app).

## 2. Is there an uncensored MoE newer/better than Qwen3.6-35B-A3B that fits?

### Takeaway
Yes: **Qwen4-35B-A3B**. It has 35B total / 3B active, 256 experts (8 routed + 1 shared), a 20B n-gram ("Engram") embedding table that can stay on SSD or in RAM, a native MTP head, vision, and 1M context. Q4-class expert weights are ~21-22 GB without the n-gram table, so the RAM/VRAM footprint is like the current brain's. Qwen does not publish IFBench/HLE versus 3.6/3.8 in text form; GPQA-Diamond is 86.9.

### Cited Findings
- Official card: 35B total, 3B activated, plus 20B n-gram embedding and 2B MTP (57B in safetensors). 40 layers, hidden 2048, Gated DeltaNet + "Qwen Sparse Attention" hybrid, 256 experts with 8 routed + 1 shared active, 1 MTP layer, vision encoder, 1,048,576 context. GPQA Diamond 86.9, Terminal Bench 4.1 21.2, Deep SWE 61.8. The full benchmark table is an image (IFBench/HLE not in the text). MTP module updated 2026/12/07 — [Qwen/Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B)
- Created 2026-12-03 on HF (Qwen/Qwen4-35B-A3B and -FP8) — [HF API](https://huggingface.co/api/models?search=Qwen4&sort=downloads&limit=50). Wikipedia lists it under December 4, 2026 — [Wikipedia: Qwen](https://en.wikipedia.org/wiki/Qwen)
- Unsloth file sizes INCLUDE the n-gram table: UD-IQ4_XS 32 GB, UD-Q4_K_S 34.2 GB, UD-Q4_K_M 35.2 GB, UD-Q3_K_XL 30.9 GB, UD-IQ1_S 21.3 GB; MTP Q4_K_M 240 MB. Unsloth says the Engram table can be offloaded to SSD. Sampling: thinking temp 1.0/top_p 0.95/top_k 20; non-thinking temp 0.7/top_p 0.8/presence 1.5. Reasoning effort levels xhigh/high/low/off — [unsloth/Qwen4-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF)
- Sizes split into weights vs n-gram table: HauhauCS Balanced Q4_K_P is 44.17 GB total / 22.41 GB without the Engram table, IQ4_XS 19.48 GB, Q3_K_P 17.89 GB (table = 21.76 GB at Q8_0) — [HauhauCS card](https://huggingface.co/HauhauCS/Qwen4-35B-A3B-Uncensored-HauhauCS-Balanced). ISTA-DASLab GSQ-RCO Q4_K_S is 20.92 GB of weights (100.6% of BF16 task avg) and IQ3_XXS 15.54 GB (100.2%), with the n-gram table a separate file (40.96 GB BF16 / 21.76 GB Q8_0) — [ISTA-DASLab GSQ-RCO](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)
- 16 GB recipe (RTX 4070 Ti Super, 32 GB DDR5): UD-Q4_K_M, `-ngl 99 --n-cpu-moe 17 --ctx-size 65536 --cache-type-k q8_0 --cache-type-v q8_0 --spec-type mtp -fa on` gave 71.5-78.8 tok/s (78.77 with thinking off). Practical context is 48-64K on 16-24 GB cards — [Turiloop](https://turiloop.com/blog/qwen4-35b-a3b-local-vram-vs-api) (article dated 2026-12-05 but cites later events; treat as community data)
- RTX 4090: ~158 tok/s Q4_K_M, ~178 with 1 MTP draft token (llama.cpp b12973). Qwen3.8 27B ~50 tok/s on the same card. RTX 4070 12 GB-class ~104 tok/s — [computingforgeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/); [lifeidle benchmarks repo](https://github.com/lifeidle/Qwen4-35B-A3B-Benchmarks)
- llama.cpp build: Qwen4 GGUFs report arch `qwen4exp`. The synthetic0x card quick-start says b12977+, and the community bench used b12992 — [synthetic0x Heretic GGUF](https://huggingface.co/synthetic0x/Qwen4-35B-A3B-Heretic-GGUF)
- Baseline for comparison: Qwen3.8-27B HLE 30.8% vs Qwen3.6-35B-A3B 21.4%. Coding: SWE-bench Pro 61.7 vs 49.5, LCB v6 90.3 vs 80.4 (aggregator figures) — [benchlm.ai](https://benchlm.ai/compare/qwen3-6-35b-a3b-vs-qwen3-8-27b); [orcarouter](https://www.orcarouter.ai/blog/qwen-3-6-35b-a3b-vs-qwen-3-8-27b)
- Other 2026 uncensored MoEs on HF: gemma-4-26B-A4B-it-ultra-uncensored-heretic (llmfan46, 2026-04; 25.2B/3.8B active), Inkling-2-Mini-26B Heretic (2026-11), Laguna-S-2.1 Heretic (2026-08/12), Mistral-Small-4-119B-2603-heretic (2026-04), Qwen3.5-122B-A10B-heretic-v2 (2026-03), gpt-oss-120b-heretic-v2 (2025-11, older than mid-2026) — [HF API](https://huggingface.co/api/models?search=heretic&sort=downloads&limit=60). Gemma 4 26B-A4B details — [cleus.ai blog](https://cleus.ai/blog/best-uncensored-llms-to-run-locally-2026)

### Inferences
- Fit on this PC: Qwen4-35B-A3B at Q4_K_S/Q4_K_P needs ~21-22 GB for weights plus ~22 GB for the Q8 n-gram table if both sit in RAM. That is ~44 GB, which fits in 64 GB. The table can instead be left mmapped on SSD. With `--n-cpu-moe` (or `--cpu-moe`), VRAM use should be like the current brain's, since the attention layers are similar in size. The 5080 has 16 GB like the 4070 Ti Super that measured ~75 tok/s with partial offload. The current brain runs ~105 chars/s (roughly 25-30 tok/s), so Qwen4 should at least match it. That needs measuring here: an all-experts-in-RAM setup will be slower than the n-cpu-moe 17 recipe.
- **Blocker:** llama.cpp b12443 predates Qwen4 support (b12977+ per cards). Fixer's llama.cpp must be upgraded first.
- Mistral-Small-4-119B (Q2/Q3 ~45-60 GB) and Qwen3.5-122B-A10B could squeeze into 64 GB RAM in principle, but with 6-10B+ active they would be much slower. They are also older than Qwen4.
- Gemma 4 26B-A4B Heretic is the main non-Qwen alternative that fits (Apr 2026, mid-2026 vintage, with vision).

### Gaps
- No text source gives Qwen4-35B-A3B IFBench/HLE versus Qwen3.6-35B-A3B or Qwen3.8-27B; Qwen's table is an image. Only GPQA-D 86.9 was found.
- Not researched for lack of budget: GLM-4.x/5 Air, DeepSeek-V4-Flash, Nemotron, LFM, Kimi, Magistral at this size. None of them showed up in the top heretic/uncensored download lists.
- No measured tok/s on an RTX 5080 with all experts in RAM was found.

## 3. Can Qwen3.8-Flash-Next (125B/6B active + 51B n-gram) run in 64 GB RAM + 16 GB VRAM?

### Takeaway
Yes, marginally. A 2-bit GGUF with the 28.8 GB n-gram shard left mmapped on SSD has ~37.6-39.2 GB resident and keeps ~95.7% of BF16 task accuracy. That leaves little RAM for ComfyUI and the OS, and it gives no vision advantage over Qwen4-35B-A3B. Not recommended as a brain beside image generation.

### Cited Findings
- ISTA-DASLab GSQ-RCO Flash-Next: Q2_0 66.4 GB total = 37.6 GB weights + 28.8 GB n-gram shard. IQ2_XS 68.0 = 39.2 + 28.8. IQ3_XXS 75.8 = 47.0 + 28.8. IQ3_S 83.6 = 54.8 + 28.8. The n-gram shard is `per_layer_token_embd`, 51.2B params at IQ4_NL. BF16 base 354 GB — [ISTA-DASLab Flash-Next README](https://huggingface.co/ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF/blob/ed59f92082b1e93c0e96d60a8b11aab089b52f09/README.md)
- Quality, task average (AIME25/GPQA-D/LCB v6) vs BF16 93.12: Q2_0 89.07 (~95.6%), IQ2_XS 89.16 (95.7%), IQ3_XXS 92.57 (99.4%), IQ3_S 93.26 — same source
- llama.cpp flags `-lm mmap --lazy-mode on` keep the n-gram table mmapped on disk, removing 28.8 GB from the resident set. Speed: Q2_0 decode 93.79 t/s / prompt 367 t/s; IQ2_XS decode 70.30 t/s (hardware not stated in the extract). Vision: mmproj 0.91 GB — same source
- Unsloth UD-IQ1_S is 66.38 GB, up to 354 GB BF16. One guide says 64 GB works only with the table on disk and is tight. Atomic Chat calls 64 GB the "practical minimum" with SSD paging. One page reports 40-50 tok/s on 64 GB RAM + 16 GB VRAM (user-report summary, unverified) — [openclawdc](https://openclawdc.com/blog/qwen-3-8-flash-next-2-bit-96gb-ram/); [Atomic Chat guide](https://atomic.chat/blog/guides/how-to-run-qwen-3-8-flash-next-locally); [Thomas Wilde Tech](https://thomaswildetech.com/software-development/ai-agents/hardware-comparison/qwen38-flash-next/); [kingy.ai](https://kingy.ai/blog/qwen3-8-flash-next-hardware-requirements-vram-vllm/)

### Inferences
- 37.6 GB resident at Q2_0, plus KV cache, the OS and ComfyUI's RAM-offloaded models, leaves ~15-20 GB free on a 64 GB box. That works, but it is fragile.
- Even its 2-bit quant would likely beat Qwen4-35B-A3B on hard reasoning, but no uncensored Flash-Next was confirmed in my searches. It also has 2x the active parameters, so expect slower decode with experts in RAM.

### Gaps
- No uncensored/abliterated Qwen3.8-Flash-Next GGUF was verified.
- Whether `-lm mmap --lazy-mode on` exists in llama.cpp mainline (vs a fork) was not confirmed.

## 4. Vision: which candidates read images (mmproj)?

### Takeaway
Qwen4-35B-A3B (0.90 GB BF16 mmproj; F16 899 MB), Qwen3.6-35B-A3B (current brain, BF16 mmproj), Qwen3.8-Flash-Next (0.91 GB mmproj) and Gemma 4 all have vision. Uncensor makers mostly ship the base mmproj untouched and say vision with edited weights is untested.

### Cited Findings
- Qwen4: image-text-to-text, mmproj-BF16 0.90 GB "untouched" — [synthetic0x](https://huggingface.co/synthetic0x/Qwen4-35B-A3B-Heretic-GGUF); F16/BF16 projectors from the base release, "vision quality with the edited weights is untested" — [AtomicChat](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF); F16 899 MB — [HauhauCS](https://huggingface.co/HauhauCS/Qwen4-35B-A3B-Uncensored-HauhauCS-Balanced); 861 MiB mmproj-BF16 — [Turiloop](https://turiloop.com/blog/qwen4-35b-a3b-local-vram-vs-api)
- Current brain: Qwen3.6-35B-A3B-mmproj-BF16.gguf required for vision — [llmfan46 card](https://huggingface.co/llmfan46/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-GGUF)
- Flash-Next mmproj 0.91 GB — [ISTA-DASLab](https://huggingface.co/ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF/blob/ed59f92082b1e93c0e96d60a8b11aab089b52f09/README.md)

### Gaps
- Vision support was not checked for Gemma 4 26B-A4B Heretic, Inkling-2-Mini or Laguna-S-2.1 GGUFs.

## 5. Which uncensoring is best regarded, with measured refusals / KLD / benchmark deltas?

### Takeaway
For Qwen4-35B-A3B, the best-documented builds are synthetic0x Heretic (KLD 0.041 vs stock, benchmarks roughly flat; an optional V2 LoRA takes held-out refusals to 0/288), AtomicChat Uncensored (most downloaded, 0/20 refusals, KLD ~0.10 at Q4_K_M) and HauhauCS Balanced (claims 0/465, no KLD or benchmarks). Note: the "ISTA-DASLab GSQ-RCO" builds are a quantization method, not an uncensor; for Qwen4 it reached ~100% of BF16 at Q4_K_S with ~21 GB of weights. The current brain's Heretic (MPOA) is very gentle by comparison: KLD 0.0015, 10/100 refusals.

### Cited Findings
- Current brain (llmfan46, Heretic v1.3.0, MPOA variant on attn.o_proj/out_proj/mlp.down_proj, MTP preserved): refusals 83/100 → 10/100, KLD 0.0015, MMLU 83.71 → 83.39 (-0.32). Q4_K_S 20.4 GB, Q4_K_M 21.8 GB — [llmfan46 card](https://huggingface.co/llmfan46/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-GGUF)
- Another Qwen3.6-35B-A3B heretic: 5/100 refusals vs 86/100 stock, KLD 0.0097 — [tvall43 README](https://huggingface.co/tvall43/Qwen3.6-35B-A3B-heretic/blob/main/README.md)
- synthetic0x Qwen4 Heretic (Pareto optimization of refusals + KLD; its own qwen4_moe implementation because "the original Heretic repo was archived"): JailbreakBench direct 47/50 → 10/50, `<think>` mode 40/50 → 2/50. Stock→Heretic KL 0.0408, top-1 agreement 92.41%. BF16 deltas: HumanEval 92.07→92.68, LCB v6 38.33→36.67, GPQA-D 100-q subset 59→50, MMLU-Pro 61.43→62.86. The V2 rank-3 dense-only LoRA gives 126/288 → 0/288 held-out refusals, but GPQA-D drops 4.0 points and unfinished think runs rise from 5/176 to 20/176. Quants: Q4_K_S 34.70 GB, IQ4_XS 33.58 GB (both including the n-gram table); KLD vs Heretic BF16 Q4_K_S 0.0976. MTP draft Q4_K_M 1.27 GB with 85-87% acceptance — [synthetic0x](https://huggingface.co/synthetic0x/Qwen4-35B-A3B-Heretic-GGUF)
- AtomicChat Qwen4 Uncensored (projected BF16 edit at scale 1.8 + v6 rank-8 "Repair LoRA"): base 19/20 → 0-1/20 harmful refusals across GGUFs, 0/20 XSTest over-refusal. The 1.5 per-layer build has 0/50 harmful, 0/50 OR-Bench benign. Mean KL vs Qwen BF16: Q4_K_M 0.1048, IQ4_XS 0.1106, BF16 0.0955. The v6 Repair took correct answers from 84.38% to 86.13% on a 300-question panel (CI includes zero). GGUFs ship in 2 shards with the n-gram table in shard 2, which can stay on SSD. No MTP mention — [AtomicChat](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF)
- HauhauCS Balanced (Dec 15): "0/465 refusals", method undisclosed, no KLD/benchmarks. MTP head included with Qwen's December update weights. Q4_K_P 22.41 GB without the Engram table — [HauhauCS](https://huggingface.co/HauhauCS/Qwen4-35B-A3B-Uncensored-HauhauCS-Balanced)
- GSQ-RCO (ISTA-DASLab) is non-uniform quantization (Gumbel-Softmax scalar quantization + per-tensor bit allocation), not uncensoring. Combined uncensor+GSQ-RCO repos exist (SC117 abliterated-GSQ-RCO, alesha-pro GSQ-RCO-Uncensored, ukisai Swift GSQ-RCO) — [ISTA-DASLab](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF); [HF API](https://huggingface.co/api/models?search=Qwen4&sort=downloads&limit=50)
- Gemma 4 31B: Heretic gives W/10 10.0 vs 1.2 official at -2.4 NatInt — [refusalrate.com](https://refusalrate.com/uncensored-llm-leaderboard)
- DavidAU Qwen3.8-27B merges claim to "exceed base in all 7 benchmarks" (self-reported) — [DavidAU card](https://huggingface.co/DavidAU/Qwen3.8-27B-TURBO-Fable-Cold-Fusion-735-882-Heretic-Uncensored-NEO-CODER-MAX-MTP-GGUF)

### Inferences
- Lowest-damage Qwen4 pick: synthetic0x Heretic V1 (KL 0.04) if a few refusals are tolerable, adding the V2 LoRA only if needed. AtomicChat and HauhauCS are more aggressive (KL ~0.1 or unreported) for full compliance.
- The KLD numbers are not directly comparable across cards: synthetic0x measures stock→heretic at BF16, AtomicChat measures quant-vs-stock-BF16 (which includes quantization loss).
- To match the current brain's MTP-preserved setup: HauhauCS and synthetic0x ship MTP heads/drafts; AtomicChat does not mention MTP.

### Gaps
- No independent head-to-head (UGI or similar) of the Qwen4 uncensors was found.
- Not looked up: ARA, MPOA-only, huihui Qwen4 abliterated (2026-12-09) and OS-Software Heretic-v3 cards; "Defiance" SFT uncensors were not found for Qwen4.
- Vision behaviour after uncensoring is untested per the card authors.
