# Fixer — video scan & what's next: handoff (2026-12-21)

## 12-21: after Jim tested build 154 (read this before the 12-20 section below)
Jim, on build 154: it misidentified something in one video, found nothing in another, and after 10+ minutes had 7
of 9 videos still to go. "It's not perfect yet and I'd sure like to see the suspected results as it identifies
them, in a clean way of course. I can even be of assistance and have my eyes on it, collaborating. If there was a
way to train it or provide feedback or input for it to grow and remember that'd be good but not necessary."

**Done and live on the computer (no app update needed for the first two):**
- **The close-ups had NEVER reached the phone.** `job_video_scan` built the frame as `{"t": "scan_find", **f}` and the
  suspect's own `"t"` (its time) overwrote the type. Fixed (`{**f, "t": "scan_find", "at": ...}`). Any frame built
  with `**` must put its type LAST.
- **Suspects:** `Progress.found` sends one suspect per sighting (none within 12 s of it), with an id
  (`<video id>@<t>@<thing>`). The phone answers with queue `update` + `{"verdict": {"id", "ok"}}`; the answer stands
  in the double-check instead of a brain look (`Progress.judged`), and the summary tells the brain what was said.
- **Speed for plain finds and many videos:** without a moment the survey reads only its looks (the 0.1 s motion grid
  was most of a 71 s survey); a bounded zoom pass is spread evenly over the video (6% of its length each, 15 s
  minimum); many videos share 2,400 looks (`scan_looks_total`). Measured live: two 5-minute videos in 2 min 13 s.
- **Learning is OFF (`scan_remember` 0), on purpose.** Both ways of USING a learned look-alike name made the test
  video worse: handed to the finder, "voltage tester" halved the real screwdriver finds; told to the brain's check,
  it rejected real screwdrivers as "a hand tool". The memory file code (`ScanMemory`, words only, wiped by Clear
  everything) stays for the day there is something better to do with it. Real learning needs pictures compared
  with pictures: an embedding model (SigLIP 2, Google, Apache 2.0, 1.43 GB), which is a download Jim paused.

**In the app build pushed 12-21 (reviewed once, no compile findings):** suspect tiles on the scan card (close-up,
time, "that's it" / "not it"), a Skip button beside the current video, `Chat.judgeSuspect` / `skipScanVideo`.
Never run on a device: ASK JIM WHICH BUILD HE IS ON.

**Open:** the app shows up to 40 tiles in one row, newest first: watch whether that is "clean" enough for him;
verdicts given after a video has finished only change the answer's words, not that video's pictures; the hand /
face zoom of pass 3 is bounded now but untested on a long video since; LLMDet and SigLIP 2 were never downloaded.

---
# The 12-20 evening handoff

## READ THIS FIRST: where the evening session left it
Jim's bar, in his words (12-20 evening): "there is no world where this will take longer than the video and be
fine"; "This needs to be super fast. That's the only way this is useful at all"; "just detecting is good" (do NOT
spend time on when an action starts or stops); "The zoom needs to be on the thing I'm asking for, and it needs the
full frame as well. We can't limit zooms"; and, three times: is there an already-developed solution? (Answer given:
the developed method is an embedding index as the fast first pass, SigLIP/CLIP class; it needs a model download =
Jim's OK. A research agent was checking ready-made tools when this was written; ask Jim what he decided.)

**Measured through the LIVE server with the real brain, 3-minute 1080p60 test video (8i0GJ6-cG8k, "screwdriver"):**
| | time | result |
|---|---|---|
| afternoon code, moment asked | 5 min 52 s | right |
| evening code, moment asked | 2 min 12 s | right (same stretches, tester rejected, put-down at 2:40) |
| evening code, plain find | **63 s** | right |
Bench numbers (no brain loaded) are NOT what Jim gets: always time through the server (`client_test.py scan`).
A real 19-minute video (7zl2c_b-Ntk, where a screwdriver hardly appears) took 6 min 19 s: 1 min 45 s for the quick
passes, then 4 min 30 s of tiled search of every look. Jim: unacceptable as a default, AND "the zoom runs when / if /
as needed for accuracy" (never only on request). The rule since then: a thing hardly found gets a zoom into each
anchor in every look (cheap); only a thing nothing carries gets the tiled search, bounded to 15% of the video's
length (`scan_deep_share`). Re-timed with that rule: **3 min 58 s** (quick passes done at 1 min 40 s, then 2 min 13 s
zooming into each hand in all 688 looks, which found nothing: a candidate for a time bound of its own).
TestFlight build for `43a845b`: green.

**The scan is now a cascade (video_scan.py `_find_path`):** 1. quick look at every step: one whole-frame picture
at 640 px, plus a zoom on each spot where the thing shows faintly; 2. the zoomed search (tiles + anchors) only on
flagged looks (faint, lost to a look-alike, or right beside a find); 3. the zoomed search of everything only for a
thing still found in fewer than 3 looks, and bounded (anchors first; tiles only when nothing carries the thing);
4. frame-by-frame looks only when a moment is asked, following the thing first; 5. the brain's checks are time-boxed (5% of the video's length, 15 s / 30 s minimum) and cover every stretch
once before any twice. Pace follows the video's length (600 looks at most: 1 s to 10 min, 2 s at 20 min, 4 s max).

**What was measured and must not be re-tried:** one native-1080 whole-frame look finds NOTHING (the finder is
trained on 480-800 px); 640 px finds more than 800 px on close-up video and costs 40 ms vs 57 ms; preparing
pictures on the card saves 20 ms a picture; reusing an "unchanged" tile is useless on handheld video (<3% of tiles
unchanged); decode is not a bottleneck (OpenCV reads 1080p60 at ~2,000 frames/s); with the brain loaded the card
is at its limit, so the finder sizes each call to the free memory (`GroundingDino._room`) and frees memory when the
picture size changes (without this ONE batch took over two minutes).

**Phone:** the scan runs beside the chat (own task), the brain steers it with `scan_control`, the card's Stop is
split from the composer's Stop, the card sits under the message that started it, a pill in the composer shows a
scan is running. Reviewed once (Sonnet, compile lens; one compile error fixed). Pushed 12-20 evening: ASK JIM WHICH
BUILD HE IS ON before debugging. The server's `update` action is verified end to end (by id and by place).

**Accuracy rules added:** an absent thing comes back "not seen" (when the double-check rejects more than it keeps,
the stretches it had no time to look at are dropped too; otherwise unchecked stretches are kept and SAID to be
unchecked). Tested on the local file with "banana" and "wedding ring". YouTube showed its "confirm you're not a
bot" check once after a dozen fetches of the test video in one afternoon: test from a file on disk when the
network isn't the point (the scratch script was `local_scan.py`: `vs.scan_one` on a local mp4), and never add
anything to get past that check.

**Commits:** `43a845b` is pushed (the app + the cascade). One later commit is LOCAL ONLY on purpose (desktop files
and this handoff: the automatic zoom rules, the accuracy rules): pushing it would start a second TestFlight build of
the same app. It is deployed (live == repo). Push it with the next app change.

**Not done:** the embedding first pass (needs Jim's OK for a download); the LLMDet finder A/B
(Apache 2.0, no Meta parts, same loader, better on rare objects: also a download); plans for the self-update agent
(#2) and Ask Claude (#3) (research done, see the end of this file).

---
(The afternoon's handoff follows; where it disagrees with the section above, the section above wins.)

> Read `CLAUDE.md` first (intent and safety rules). Jim approved continuing THIS work on Fable (2026-12-20: "prep a
> resume to begin this work on fable"); his global rule otherwise still says no Fable until he says so.

## What Jim asked for (his first message, 2026-12-20)
1. **Video analysis as a chat tool** (from a spec: yt-dlp, scenedetect, OpenCV motion, adaptive sampling
   1 s / 0.3 s / 0.1 s, vision labels + confidence, JSON with title / timestamp / thumbnail / label / confidence).
   Since refined by Jim: find *anything*, down to small details ("the moment he sets his screwdriver down and every
   frame it appears in after"); anatomy-aware zoom (shoes → feet, glasses → face); high resolution; results with
   pictures, timestamps and YouTube links; live visibility; control over which videos; partial results on stop;
   "find me a denim skirt" discovery; everything private and local; **chat must stay usable during a scan and
   be able to steer it** (latest ask).
2. **Fixer updates itself through chat** with a LOCAL coding model (Jim: sovereign, "not send it to you"), not
   Claude. NOT STARTED. Approval mode never answered by Jim; default planned: nothing ships until he taps Approve.
3. **Claude inside Fixer, only when explicitly invoked**, clearly marked as leaving the local ecosystem. NOT STARTED.

Jim's decisions on the way: vision local only; **no Meta models** (SAM 3 dropped → Grounding DINO, Apache 2.0);
model folder cap 200 → 250 GB; **scan pictures are NOT run through the content filter** (Jim: "Remove it is fine");
"Let me pick the videos" = a saved toggle, off by default (rules in chat otherwise); "Look every 1/2/3 s" option.

## Where things are
- **PC (live, `C:\FixerDesktop`, deployed with `python desktop/fixerctl.py deploy`):** `desktop/video_scan.py` (the
  pipeline) + `job_video_scan` in `desktop/fixer_desktop.py`. Live code = commit `ef608b5` (see below for the
  uncommitted-then-WIP part). yt-dlp 2026.12.12 (2026.10.26 403'd), opencv-python 5.1.0.95, scenedetect 0.7.4.
- **Phone:** last TestFlight build `7d7d917` (green, installed by Jim): live scan card with status line, Stop and
  show me, "Let me pick the videos", "Video scans look every", scan only on link/video words (`Plan.mayWatch`),
  scan sheets marked `Message.scan` (never the working photo), scroll fix, results adopted after a restart.
- **Brain instructions are live-editable** in `desktop/phone_config.json` → copy to `C:\FixerDesktop\phone_config.json`
  (`base_instructions` carries the watch_video tool text; the Swift `Brain.videoTool` is only the fallback).
- Everything through `a7e229e` was pushed 12-20 afternoon (TestFlight build green). Pushing main starts a
  TestFlight build (~23-32 min); batch phone changes (memory: one release per batch).

## The pipeline (video_scan.py), as built
`scan()`: resolve the source (link / `channel: NAME` / `person: NAME` / `search: WORDS` / `find: THING` → brain-planned
YouTube searches with a built-in fallback table) → list → `pick_videos` (rules: sort, since/until, min/max minutes,
title_has/not; every pick has a "why", every non-pick a "why_not") → optional checklist (`choose` → `scan_candidates`)
→ look-alikes (brain) → where to look (`plan_zoom`: brain + `ZOOM_WORDS` table: person regions / face / hand / none)
→ load Grounding DINO → per video (next one downloads in parallel): `_find_path` = **survey** (ONE decode: motion
on a 0.1 s grid, HSV shot cuts, a frame every `scan_survey_s`, finder on its own thread, 8 frames per call) →
**focus** only around `change_points` (appear / disappear / move > `scan_move`, flicker smoothed) with motion-based
1/0.3/0.1 s sampling, read by seeking → **double-check** (brain names what is in close-ups, capped) → **moments**
(brain on frame strips, ranked with stillness evidence: put down / pick up) → contact sheets of close-ups, report
zip (report.json + thumbs/, thumbnail_path / crop_path / strip_path, YouTube `?t=` links), `summary_text` for the
brain (braces stripped: untrusted text). No object named → `_label_pass` (brain labels the busiest frames).
Frames to the phone: status, progress, `scan_state` (Progress: videos, steps with timers/why, counts),
`scan_find` (close-ups, ≤1 per 2 s), `scan_video` + `file` + `info` (kept for 6 h: `scan_keep_minutes`),
`scan_candidates`. Queue actions: `finish` (stop and show me), `cancel`, and (WIP) `update`.

**Measured** (3-min 60 fps video, clean card): old design 547 s → now 166 s. Survey ≈ 50 s, focus ≈ 85 s.
Find mode, 2 long try-on videos: 655 s at 1 s survey (person/legs zoom is ~2x the cost of hands) → now 2 s.

## Knobs added 12-20 evening (same file, same rules)
`scan_deep` -1 (auto: zoomed search only where needed; 1 = every look, also a request's `"deep": true`; 0 = never) ·
`scan_deep_under` 3 · `scan_whole_px` 640 · `scan_maybe_threshold` 0.2 · `scan_maybes_per_frame` 3 ·
`scan_sure_score` 0.4 · `scan_tiles_always` 1 · `scan_follow` 1 · `scan_focus_on` -1 (auto: only with a moment) ·
`scan_focus_cap` 600 · `scan_looks_budget` 600 · `scan_survey_max_s` 4 · `scan_brain_share` 0.05 ·
`scan_verify_min_s` 15 · `scan_moments_min_s` 30 · `scan_strip_cell` 384 · `scan_verify_strict` 1 (0 = trust the
brain's yes even when it words the thing differently) · `scan_deep_share` 0.15 · `scan_deep_auto` 0 (1 = the tiled
search for any hardly-found thing, unbounded) · `scan_call_mpx` 6 (set in code, not a knob yet).

## Knobs (C:\FixerDesktop\local.json, read live; numbers only — `_tune` floats everything)
`scan_survey_s` 1 · `scan_multi_survey_s` 2 (Auto for >1 video) · `scan_discover_survey_s` 2 · `scan_focus_all` 0 ·
`scan_focus_change_s` 1 · `scan_move` 0.12 · `scan_focus_cap` 1500 · `scan_verify_cap` 16 · `scan_event_checks` 10 ·
`scan_height_find` 1080 · `scan_height` 720 · `scan_discover_videos` 3 · `scan_discover_focus` 0 ·
`scan_thumbs_per_video` 80 · `scan_max_videos` 25 · `scan_list_cap` 500 · `scan_keep_minutes` 360 ·
`scan_detector_repo` (text: default IDEA-Research/grounding-dino-base) · `scan_box_threshold` 0.30.

## IN PROGRESS when paused — PC half TESTED and LIVE (12-20 14:40), phone half not started
Jim: "I may need to update fixer through chat while scans happen… if I tell fixer to stop things or change things
or refine its scope it needs to adapt and react."
- **PC (written):** `Progress.changes` queue + `apply_changes()` in `scan()` (called between videos and, via
  `prog.apply`, before every finder batch): `find` (replace), `add_find`, `remove_find`, `event`, `videos` (trim or
  extend from not-picked), `skip` (current video wraps up with what it found, marked `skipped_by_you`), `survey_s`
  (next video). `find`/`where` are mutated in place so the finder thread sees them. Server: `Job.changes` +
  `SCAN_CHANGES`, queue action `update` ({id | slot, change}) — a waiting job gets the change in its payload.
  Tested in-process (add_find at 41 s took effect, skip at 68 s kept the partial) and deployed. Not yet tested:
  the server `update` action end to end (client_test), `videos` trim/extend. Watch: `tune` is rebound inside `scan()` (lambdas chain); the label path ignores `skip`.
- **Phone (not started):**
  1. Move the scan OUT of the chat turn: today `watchVideos` runs in `Chat.task` with `busy` set, so `canSend` is
     false for the whole scan. Run it as its own task (like `startJob` jobs), keep its line in `ScanLive` (not
     `busy`), and post the answer (`answerScan`) when the chat is free.
  2. While `scanLive != nil`, add a note to each chat turn ("a video scan is running: video 2 of 5, looking for …")
     plus a `scan_control` tool: `{"tool":"scan_control","action":"stop"|"finish"|"update", …change}` → parse into
     `Plan.scanControl`; Chat sends `Desktop.call("queue", ["action": "update"/"finish"/"cancel", "slot": …])`.
  3. Card Stop = stop the scan; the composer's Stop = stop the chat reply only (today `stop()` does both).
  4. Show changes on the card (`counts.changed`).
  Get it reviewed (one Sonnet reviewer, compile lens) before pushing; Swift never compiles locally.

## Next after that
- **Self-update agent (Jim's #2):** local coding agent (OpenCode or Pi or Qwen Code CLI) on llama.cpp's
  OpenAI-compatible server with a local coding model (the current brain Qwen4-35B-A3B, or a coder model that fits
  16 GB VRAM + 64 GB RAM). Runs in a worktree of this repo, protected paths (ContentGate, Rules thresholds, pairing,
  `fixer_secure.py`, crypto) refused, tests run, summary + diff to the phone, nothing committed / deployed / pushed
  until Jim approves. Must run while scans run (card and brain contention: the scan already yields to chat).
- **Ask Claude (Jim's #3):** explicit "Ask Claude" mode, a visible marker that the chat left the device; Claude
  Code headless on Jim's subscription (never ANTHROPIC_API_KEY), like the HealthHub coach.
- Video scan open items: reference photo for one specific item (crop similarity); face zoom for tiny details
  (freckles); optional VPN for YouTube fetches; minors from the 12-20 reviews (event thumbs keyed per video done;
  label path ignores Stop-and-show; zip as one big frame for 25 videos).

## Gotchas learned today (each cost real time)
- **The card is shared**: brain (7.7 GB) + finder + ComfyUI on 16 GB. A test beside a running job crawls (Windows
  spills VRAM to RAM). Free it first (`free_memory` op). The scan now waits while a chat reply is written.
- **Jim's phone may be on an older build** — ask the TestFlight build before debugging phone behaviour.
- `fixerctl deploy` refuses while busy (no --force over Jim's job); `fixerctl restart` reloads packages.
- YouTube 403s at random: `fetch` retries 3x with a fresh lookup; keep yt-dlp current.
- A test script with no `socket_timeout` hangs forever on a stalled download (the server sets 20 s).
- Windows console + emoji titles: run tests with `PYTHONIOENCODING=utf-8`.
- To see what the phone gets: `client_test` with `"ack": True` and a `slot`, or `queue` `watch` by job id.
- The server log never records what was asked (privacy); to see a running scan's request, `queue watch` it and
  read `scan_state.head`.
- Swift: `@ViewBuilder` stacks max 10 children; `lineLimit(n, reservesSpace: true)` keeps the card's height.

## Test
`C:\FixerDesktop\venv\Scripts\python.exe desktop\video_scan_e2e.py` (see its docstring). Through the server:
`python desktop\client_test.py scan "<link>" --find screwdriver --event "..." --out <dir>`.

## Research for Jim's #2 and #3 (12-20 evening, two Sonnet agents; unverified where it says so)
- **Agent CLI for the local self-update agent:** Qwen Code ranked first (Apache 2.0; headless `qwen -p` with
  `-o json`, turn and time limits with exit codes 53 / 55; `permissions.allow/ask/deny` rules such as
  `Edit(/path/**)` and `Bash(<test command>)`; telemetry and auto-update can be turned off). Aider second (text
  diffs, so no tool-call template trouble with llama.cpp, but no path permissions: the driver must revert
  protected paths). OpenCode third (docs unstable, a reported local-model write bug). Pi has no permission system.
  Whatever is chosen, the DRIVER reverts protected paths after every run; never rely on the agent's own rules alone.
- **Model:** the brain already loaded (Qwen4-35B-A3B, Apache 2.0, released 2026-12-04) is good enough for a first
  trial; no coder sibling was found. Fallback with the best published agentic-coding numbers in this size:
  `unsloth/Qwen3.6-35B-A3B-GGUF`, UD-Q4_K_M, 22.1 GB (a download: Jim's OK). llama-server needs `--jinja`, a
  context of 64k or more, one slot; known tool-call problems with Qwen under llama.cpp are in issues 19382, 20164
  and 20809 (test the tool-call loop first).
- **Ask Claude (#3):** as the HealthHub coach does it: Claude Code headless on the subscription token
  (`claude setup-token`), never ANTHROPIC_API_KEY, never `--bare`; only on an explicit "Ask Claude" switch, with a
  visible marker that the message leaves the device. Not planned in detail yet. Confirm both plans with Jim first.

