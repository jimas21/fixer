# Fixer fix progress — FINISHED; kept as the per-finding record (updated 2026-11-22 17:40)

**COMMITTED AND PUSHED.** The encryption thread committed the whole working tree, every fix below included, as
`428206e` ("At-rest encryption on both ends, plus the 11-22 review fixes", 17:30) and pushed it to `origin/main`,
followed by `d270a5e`. Lines below that say "nothing committed" or "HEAD `a92743a`" were true when written and are
now stale; the times in the section headings below are estimates. The PC still runs the 15:19 deploy: none of these
desktop fixes are live. The summary for the next session is in `HANDOFF.md` ("11-22 code review fixes"). This file
and `REVIEW-2026-11-22.md` are untracked and not gitignored in a public repo: never `git add .` here.

## State at 17:25 (run 4 finished; supersedes the "Still open" list in the 16:30 section below)
HEAD still `a92743a`, **nothing committed**. Run 4 (4 sonnet agents: two fixers in sequence, one reviewer, one fix round) plus in-session edits. Raw results: `.../a7e62f25-c4c1-473f-adb9-b18681fa3086/subagents/workflows/wf_ddeb62d4-ed2/journal.jsonl`.

Tests at 17:20, FIXER_HOME in a temp dir, FIXER_COMFY=0: explicit_safe 41/0, lora_fixes 176/0, song 115/0, lookup 60/0, queue 93/0, session 208/0, qwen21 334/0, tray_test ok. Not run: guard_test, video_long_test, anything with real yt-dlp (not installed), pair.py's window, a real phone pairing, the live server, install.ps1 end to end. Swift still uncompiled.

**Done since 16:30**
- 25/79 closed at the connection level: `socket.socket.connect`/`connect_ex` wrappers refuse a non-public peer while a thread-local flag is set (`_SongNetGuard`), around the whole yt-dlp run and `_song_follow`; no proxy. `_ip_not_public` now also uses `not is_global` (covers 100.64.0.0/10, Tailscale). Not covered, by design: an ffmpeg subprocess, curl_cffi, threads yt-dlp spawns.
- 21 finished: `_clean_patch(ap, safe, ctx)` trims patch add-ons by family/cap/budget using the macro as context.
- Four reviewer minors: queued chat start gives up after a stop; song link checked before ComfyUI starts; advice-only suggestions kept; `cmd_stop` treats an unreadable listing as not confirmed.
- Step 4: 8 (`sec.file_lock` + `update_json`, cross-process, used by server, pair.py, client_test), Keys.get (read errors retried and not cached; unreadable file never overwritten), 31 (`LIB_LOCK`, fresh read in every writer, add merges after download), 39 (already sealed by the sealing work; tests added). Review found 2 majors, both fixed: transient keys.json read error no longer locks phones out; an unreadable keys.json/library.json can be moved aside (`pair.py --reset keys|library`, tray Pair window offers it; file renamed `.unreadable-<date>`, never deleted).
- 42: install.ps1 checks SHA-256 of the llama.cpp `b12443`, cudart and ComfyUI `v0.45.5` archives (hashes recorded 2026-11-22; change a tag, change its hash).
- 27 (Jim: use SDXL wording): SDXL recipes read the `sdxl` blocks of `prompt_toggles.json`, comma joined, falling back to Chroma wording for a toggle without one. Needs a look on the device.
- Jim's decisions: 10 and 16 stay unpinned; 76 skip accepted.

**Still open**
1. Run 4's three reviewer minors were fixed in-session at 17:45 (tests: lora_fixes 178/0, song 116/0, rest unchanged): `job_lora_remove` checks the library is readable before deleting anything; the guard's thread-local lives on the `socket` module and `connect_ex` returns EACCES; `_drop_expired_pairings` and `confirm_pairing` run in the executor. Deliberately NOT done: LORA_LOCK in remove (it would refuse every removal while any add-on downloads; a row left for a deleted file is never listed, `_lora_entries` globs the folder).
2. The in-session edits (those three, 27, `is_global`, 42, and the two 16:30 one-liners) are tested but not reviewed.
3. When to commit; `fixer_secure.py` goes in the same commit as its importers. Swift needs a CI compile run. A third session is live in the Swift tree (see 16:30 section).

## State at 16:30 (run 3 finished; supersedes the 15:45 checklist below)
HEAD still `a92743a`, **nothing committed**. Run 3 (6 sonnet agents: py-macros, py-recipes-http, swift-leftovers, desktop-minors, one reviewer, one fix round) did checklist steps 2, 3, 5, 6, 7. Raw results: `C:/Users/prosn/.claude/projects/C--Users-prosn-phone-start/a7e62f25-c4c1-473f-adb9-b18681fa3086/subagents/workflows/wf_c86b9f9f-fbe/journal.jsonl`.

Tests after the run, FIXER_HOME in a temp dir: lora_fixes 85/0, song 84/0, lookup 60/0 (the 2 old failures are gone), queue 93/0, session 206/0, qwen21 334/0, explicit_safe 37/0, tray_test ok. Not run: guard_test, video_long_test (no `av`). Swift still uncompiled.

**Done in run 3**
- Server macros: 18, 19, 20, 22 (approved scope only), 23, 24, 25/79, 26 fixed. 21 partly (family/cap/budget rules not applied to apply-patches: a patch has no model context). 27 skipped: needs Jim (use the sdxl phrasing, or delete the dead sdxl blocks in `prompt_toggles.json`).
- Server add-ons/HTTP: 28, 29 (new `_lora_path()`, used at every phone-supplied join to COMFY_LORAS; reviewer found no bypass), 30, 32, 34, 35, 36, 37, 38 fixed. 56: Make picture frames now carry optional `recipe`; `job_comfy_edit` and the older diffusers path do not, so the Swift fallback in `revise()` is still needed. 68 server half: stored add-on files are kept, only newly added uninstalled ones dropped; roles still blank a missing file.
- Swift leftovers: 64 (MediaViewer uses `fullImage`), 68 (`saveRoles`), 50 (ContentGate, `.completeFileProtectionUnlessOpen`), 56 (`adopt()` reads `recipe`), 59 (`macroModelKept` cleared on and off), 69 (draft reset in Keep-my-songs path).
- `fixerctl.py` minors: strict `process_rows`, deploy restores `.bak` on any failure after the swap.
- Review of the whole `fixer_desktop.py` diff (incl. py-core's LLAMA rework: no deadlock, double start or lost stop found, except the queued-caller minor below). 2 majors, both handled in the fix round: `_lora_lib()` now returns `{}` for a missing or non-dict file (this is the sealing session's function, changed at the source); song-link check now walks redirects with GET and checks yt-dlp's final URL.
- In-session after the run: `getaddrinfo` also catches ValueError; HF `rev` is unquoted before quoting.

**Still open**
1. Song-link residual (25/79): a redirect yt-dlp follows itself is refused only after the request is sent (blind request possible), and DNS rebinding between check and connect is open. Needs yt-dlp's no-redirect option checked on a machine that has it, or fetching the media ourselves.
2. Reviewer minors not fixed: (a) `LlamaBrain` start: a caller queued on `start_lock` captures `gen` after getting the lock, so it restarts the model after a stop; capture `gen`/`epoch` before `with self.start_lock`. (b) `job_song` now starts ComfyUI before the link is validated; validate the link first. (c) `job_analyze_macro` drops advice-only suggestions (`"apply": {}`); drop only when a non-empty apply cleaned to empty. (d) `fixerctl.py` `cmd_stop` final `find_trays` still treats an unreadable listing as empty.
3. Deferred to the sealing work: 8, 31, 39, the `Keys.get` json.loads note. `fixer_secure.py` must be committed with the code that imports it.
4. Jim's decisions: 10, 16, 27, 42, 76, and when to commit. Swift needs a CI compile run.
5. **A third session is live in the Swift tree**: `Fixer/Library/SealedFiles.swift` (untracked, 16:14) and edits to Chat.swift, ClearEverythingView.swift, SongMaker.swift, FixerApp.swift, RemoveEverywhere.swift, LibraryStore.swift after 16:00, files this work also changed. 44 files modified at 16:25 (31 at 15:40).

## 15:45 checklist (superseded; kept for the finding lists)
Checked at 15:40: no agents running; `desktop/fixer_desktop.py` compiles; HEAD is `a92743a`; 31 modified files, nothing committed. The interrupted py-macros fixer made **no code changes** (no diff hunks in its section; finding 18's order is still unfixed), so its whole list is open.

1. Read this file and `REVIEW-2026-11-22.md` (finding details by number). Run `git status` and `git log -3` in `C:/Users/prosn/fixer` to see whether the other (DPAPI sealing) session has committed or changed more. Read `desktop/ENCRYPTION-AT-REST-HANDOFF.md` (that session's note).
2. **Server file, macro section** (`desktop/fixer_desktop.py`): findings 18, 19, 20, 21, 23, 24, 25/79, 26, 27, and **22** (approved by Jim: use `_lora_is_explicit(fn, e)` in `_lora_catalog_for_ai` and enforce it plus explicit-role exclusion in `_clean_patch` when the session is safe; no filter setting changes).
3. **Server file, add-ons and HTTP**: 28, 29 (path traversal — highest priority of what is left), 30, 32, 34, 35, 36, 37, 38; add an optional `recipe` field on inbox picture frames for 56; and the server half of 68 (`job_macros_set` dropping uninstalled add-ons).
4. **Needs the sealing session's state first**: 8 (keys.json writers), 31 (library read-modify-write lock), 39 (Civitai key storage), the `Keys.get` uncaught `json.loads` note. Also tell that session: its `_lora_lib()` now returns `None` (from `json.loads(... or "null")`) when library.json is missing, which fails 2 checks in `lookup_test.py` and will crash callers on a fresh install; and `fixer_secure.py` must be committed with the code that imports it (install.ps1 `$Files` and DEPLOY_FILES now list it).
5. **Small leftovers in files no fixer owned** (see "Left for another file" below): `Fixer/Viewer/MediaViewer.swift:69` use `MakeMedia.shared.fullImage(rid)` and show a message when nil (64); `Fixer/Settings/RolesMacros.swift` ~91 call `desktop.saveRoles(roles)` (68); `Fixer/Imaging/ContentGate.swift:19` write with file protection (50); `CreateScreen.adopt()` pass `recipeID: (fr["recipe"] as? String) ?? ""` once the server sends it (56); optional `ClearEverythingView` song-draft reset (69).
6. **Reviewer's four minors** on run 1 (listed under "State at save time").
7. **One review of the whole `fixer_desktop.py` diff** (py-core's changes, incl. the LLAMA lock rework for finding 1, are unreviewed), one fix round for blockers/majors.
8. Decisions waiting on Jim: 10 and 16 (pinned Hugging Face revisions for BiRefNet and the Qwen enhance prompt), 42 (real SHA-256 hashes for the llama.cpp / cudart / ComfyUI downloads), 76 (file protection would break locked-screen playback — skipped), and when to commit. Swift needs a CI compile run before it can be trusted.

Rules in force: stay out of `C:/FixerDesktop` and its `.fixer-private` LoRA store; no commits until Jim says; no Fable for agents (sonnet); say the agent count before launching a workflow; no new record files beyond this one and the review; never run the server or anything that downloads models; run desktop tests only with `FIXER_HOME` pointed at a temp folder. One writer at a time in `fixer_desktop.py`.

---
(Original save follows.)

## Earlier save: Fixer fix progress — saved 2026-11-22 15:20 before a PC restart

Companion to `REVIEW-2026-11-22.md` (the 79 findings). **Nothing is committed.** All fixes sit uncommitted in the working tree, mixed with another session's uncommitted DPAPI sealing work (`desktop/fixer_secure.py`, `desktop/pair.py`, parts of `desktop/fixer_desktop.py`, `desktop/ENCRYPTION-AT-REST-HANDOFF.md` — that session's, not this one's).

## State at save time
- **Run 1 (phone + desktop tooling): all four fixers finished and the reviewer has reported (15:23): no blocker, no major, no compile-level problem found in any Swift hunk by reading.** Still **uncompiled** (Swift cannot be built on this PC) — needs a CI compile run. Four minors left open by the reviewer:
  - `desktop/fixerctl.py:306` — `process_rows` returns None only on timeout/bad JSON; a failed PowerShell call with blank stdout still reads as an empty list, and the final sweep treats None as empty. Treat blank stdout / non-zero exit as None and keep `ok` False when the final listing is unreadable.
  - `desktop/fixerctl.py:607` — `cmd_deploy` rolls back only when restart returned 0 and the server stayed silent; a non-zero restart rc skips the restore. Restore on any failure after files were swapped. Note a `.bak` rollback restores a server that cannot read config the new one already sealed with DPAPI.
  - `desktop/install.ps1:27` — `fixer_secure.py` was added to `$Files` (and DEPLOY_FILES) but is untracked; commit it together with the code that imports it, or installs from a ref without it fail.
  - `Fixer/Create/MakeLayout.swift:383` — `macroModelKept` (added for finding 59) is cleared only on 18+ switch-on or the next macro load; clear it in `explicitSwitchChanged` for both on and off.
- **Run 2 (`desktop/fixer_desktop.py`): interrupted.** Three fixers run one after another: py-core (findings 1, 4, 5, 6, 9, 10-16 and the `_start` stop-before-ensure note), then py-macros (18, 19, 20, 21, 23, 24, 25/79, 26, 27), then py-recipes-http (28, 29, 30, 32, 34, 35, 36, 37, 38, plus sending an optional `recipe` on inbox picture frames for 56). Only py-core had started. See the "Run 2" section at the bottom for where it stopped.
- **Circle-back list, not started:** 8 (keys.json writers), 31 (library read-modify-write), 39 (Civitai key storage), the `Keys.get` json.loads note — all overlap the other session's sealing work, read its handoff first. And **22** (macro AI must use `_lora_is_explicit` in `_lora_catalog_for_ai` and in `_clean_patch` when safe): approved by Jim 2026-11-22, no filter setting changes.
- Not to be fixed: 17 and 78 (refuted).

## Rules Jim set for this work
- Stay out of the LoRA store (`C:/FixerDesktop/.fixer-private`) and `C:/FixerDesktop`.
- No commits until Jim says. No Fable for agents (sonnet fixers/reviewer).
- Records: only this file and the review file, both written at Jim's request.

## How to resume
1. `git status` / `git diff` in `C:/Users/prosn/fixer` to see what is on disk; check whether the other session has committed.
2. Review the run 1 diff (everything except `fixer_desktop.py`, `fixer_secure.py`, `pair.py`), one fix round for blockers/majors.
3. Do the "left for another file" items below.
4. Run the rest of run 2, then 22, then 8/31/39 with the sealing session's handoff in hand.
5. The workflow script used is saved at `.claude/fixer-fix-workflow.js` (args `{"onlyPy": true}` runs only the three server fixers; `{"skipPy": true}` the rest). Workflow resume is same-session only, so after a restart it starts fresh: trim the finding lists to what is still open first.
6. Raw agent results: `C:/Users/prosn/.claude/projects/C--Users-prosn-phone-start/d320cee3-02f2-4ad8-ac2f-a1dfe17b457b/subagents/workflows/wf_0d5cd0a3-aa5/journal.jsonl` (run 1) and `.../wf_db9a6a22-199/journal.jsonl` (run 2).

## Left for another file (reported by fixers, NOT done)

- **69** (swift-chat-ui): Optional: Fixer/Chat/ClearEverythingView.swift could reset SongStore.shared.draft when Keep my songs is on.
- **64** (swift-make): Fixer/Viewer/MediaViewer.swift:69 still calls MakeMedia.shared.image(rid), so save/share can still use a thumbnail. Switch it to fullImage(rid) and show a message when nil. Also MakeLayout.swift:35 (videoPhoto = r.image) is owned by me but left as is.
- **41** (desktop-misc): fixer_secure.py is an untracked file from another agent's work. If that work is dropped, remove it from $Files in install.ps1.
- **48** (swift-core): Optional: fixer_desktop.py handle() could return a distinct status/body for skew and replay; the phone does not need it now.
- **50** (swift-core): Fixer/Imaging/ContentGate.swift line 19: change `data.write(to: url)` to `data.write(to: url, options: .completeFileProtection)` (or .completeFileProtectionUnlessOpen).
- **68** (swift-core): Fixer/Settings/RolesMacros.swift line ~91: replace `desktop.macrosSet(roles: roles, macros: macros)` with `desktop.saveRoles(roles)` (same return tuple). fixer_desktop.py job_macros_set (~7002) should validate only changed macros and keep unknown add-on files in other macros.
- **56** (swift-core): CreateScreen.swift adopt(): pass `recipeID: (fr["recipe"] as? String) ?? ""` to CreateResult. Only works if the server's queue watch replay of the image frame includes "recipe"; otherwise use the revise() fallback to the form's recipe.

## Run 1 results by fixer

### swift-chat-ui
Checks: No compiler available (Swift on Windows). After each edit I re-read the edited functions and grepped the call sites. Existing signatures (apply, cover, paintArt, deleteAll, load, search) are unchanged. Nothing was run, and git, *.md files and the LoRA store were left alone.

| # | Status | Files | What |
|---|---|---|---|
| 65 | fixed | Fixer/Chat/Chat.swift | Added try Task.checkCancellation() after every think() and before startJob/Agent.run, so a stopped send no longer parses the partial reply or starts a job. Added a sendGen token so a stopped send's tail does not clear a newer send's busy/progress. Cancel path also drops an empty bubble. |
| 66 | fixed | Fixer/Chat/Chat.swift, Fixer/Chat/ChatScreen.swift | New Chat.deleteConversation(id): if it is the open chat it stops its jobs and resets the in-memory conversation/photo/mask without saving, then History.delete. HistorySheet's onDelete now calls it. |
| 69 | partly | Fixer/Create/SongMaker.swift | paintArt tasks are tracked (artJobs) and deleteAll cancels them and their slots, clears painting, drops late cover frames, resets draft to fresh, and bumps a new 'erased' counter that makes SongMakerView clear its loaded recording and artist search. Not done: the draft/recording are only cleared when songs are erased, not in the Keep-my-songs path. |
| 70 | fixed | Fixer/Create/SongMaker.swift | MusicBrainz.search now throws URLError(.badServerResponse) on a non-200 status (UI already shows 'Couldn't reach MusicBrainz.') and backslash-escapes Lucene special characters in the query. |
| 71 | fixed | Fixer/Create/SongMaker.swift | Recording cap lowered from 30 to 28 MiB raw (about 37.3 MiB as base64, under the 40 MiB server limit; body is binary AES-GCM, not re-base64'd), message updated. |
| 72 | fixed | Fixer/Create/LoraBrowser.swift | A reset search now sets cursor = nil at the start (no stale paging), and on failure of a reset search clears results so the old list is not shown under the error. |
| 73 | fixed | Fixer/Chat/ChatScreen.swift | ChatMediaViewer passes busy: chat.busy ?? (chat.phoneWork ? "Drawing on this iPhone…" : nil), so the viewer disables actions and keeps paint/words while the phone is drawing. |
| 74 | fixed | Fixer/Settings/ModelPicker.swift | Added a loadRun counter in load(); stale responses (and an early loading=false from them) are dropped after both awaits. |
| 75 | partly | Fixer/Create/SongMaker.swift | SongStore.cover() now uses an NSCache keyed by key/artVersion, cleared on delete/deleteAlbum/deleteAll. Not done: moving the progress bar into its own subview and LazyVStack (LazyVStack would unload the form's text fields while typing; too risky without a compiler). |
| 76 | skipped |  | Adding .completeFileProtectionUnlessOpen is not harmless here: playback auto-advance and lock-screen artwork open mp3/cover files while the phone is locked and would fail, and a locked background wake (JobInbox adopt) reading songs.json in SongStore.init would find nothing, then save() would overwrite the index with only the new song. Left at the default protection class. |
| 77 | fixed | Fixer/Create/SongMaker.swift | Added separate @State photoTarget set when 'Choose artwork from Photos' is tapped; onChange(of: photoItem) reads photoTarget instead of photoKey (which the picker binding clears), and clears it afterwards. |

### swift-make
Checks: Swift cannot be compiled on this PC, so there was no compile check or test run. Each edited function was re-read against git diff. I checked the call sites of revise, composeStack, composeSections, loraFamily, loraModelName, WeightedRow and TileRow. The files already used CRLF or LF consistently and kept that. No *.md, git write, FixerDesktop, or server action.

| # | Status | Files | What |
|---|---|---|---|
| 55 | fixed | Fixer/Create/MakeDock.swift | changeTiles now passes [1.6,1,1,1] when redraw is on (3 weights otherwise). WeightedRow.widths also pads missing weights with 1 so any child count gets placed. |
| 56 | fixed | Fixer/Create/CreateScreen.swift | Phone side only. CreateStore has a new fallbackRecipeID, kept in step by the screen's onChange(of: recipeID). revise() uses base.recipeID, else that, else the newest result's recipe, for the job, the Library meta and the new result. |
| 57 | fixed | Fixer/Create/CreateScreen.swift | After recipeStore.clear() in the clearedCount handler, it now starts recipeStore.refresh() when the computer is paired, so styles and quick picks come back. |
| 58 | fixed | Fixer/Create/MakeCompose.swift | Added a small Identifiable MakeSection (string id, AnyView). composeStack and composeSections now return it, with a steady id per section, and ForEach uses it instead of the array offset. |
| 59 | fixed | Fixer/Create/MakeLayout.swift, Fixer/Create/CreateScreen.swift | New @State macroModelKept. applyPendingMacro sets it when the macro itself switched 18+ on and its model was applied. explicitSwitchChanged(true) skips the Chroma swap once if that model is still current, so the settings are kept. Other 18+ behaviour is unchanged. |
| 60 | fixed | Fixer/Create/MakeDrawer.swift | Added editsWith21 (editor is qwen21, or Auto on the qwen21 recipe). loraFamily and loraModelName use it for the photo-edit case. |
| 61 | fixed | Fixer/Create/CreateScreen.swift | Added restoreLoras(_:), which restores loras and loraExtra. fill(from: CreateResult) now calls it, and fill(from: LibraryMeta) uses the same helper with the same logic. |
| 62 | fixed | Fixer/Create/CreateScreen.swift | Still applied to the current code. The .status case in revise() now only sets reviseStatus when myEpoch == epoch and reviseToken == mine. |
| 63 | partly | Fixer/Create/MakeMedia.swift | Still applies. Playback needs the plaintext mp4 in tmp, and sweeping on background would break playback, so I added no sweep. I corrected the MakeMedia header claim so it says the no-plaintext guarantee is for pictures and videos wait in tmp until Clear everything or the next launch. |
| 64 | partly | Fixer/Create/MakeMedia.swift, Fixer/Create/CreateScreen.swift | Added MakeMedia.fullImage(id) -> UIImage?, which returns nil when neither the cache nor the scratch has the full copy. image() keeps its signature and falls back to the thumbnail. writeSealed recreates the scratch dir before each write, and ingest falls back to PNG if the JPEG encode fails. revise() and the viewer's Animate now use fullImage and show 'no longer available' instead of sending a thumbnail. |

### desktop-misc
Checks: py_compile passed for fixerctl.py, tray.py, tray_test.py and asc_setup.py. 'bash -n' passed for toolchain.sh. desktop/tray_test.py ran twice with FIXER_HOME in a fresh temp dir: 89 checks, 0 failed, including my 2 new cases. It does not import fixer_desktop. I deleted the stray desktop/server.log the test created. The cmd_deploy rollback and install.ps1 were not run, because they need the live install.

| # | Status | Files | What |
|---|---|---|---|
| 2 | fixed | desktop/fixerctl.py, desktop/tray_test.py | process_rows now returns None on a failed or timed-out listing. install_owned returns None for 'unknown'. stop_everything then touches nothing, reports the pid in remaining, sets port_closed from port_open() and leaves ok False, so stop and deploy no longer claim success. find_leftovers/find_trays treat None as empty. cmd_status warns. The unknown port-owner case is treated as foreign. Added a test case. |
| 3 | fixed | desktop/fixerctl.py, desktop/tray_test.py | is_leftover now also matches a venv python under root whose command line has multiprocessing.spawn and spawn_main. Its base-python child is still unmatched, but kill_tree and the job object cover it. Added a test case. |
| 7 | fixed | desktop/fixerctl.py | cmd_deploy keeps the old file as name.bak and swaps each file in through name.new and os.replace. After the restart it polls /local/state for 90 s (only if the server was up before and tray.json autostart is on). If it never answers, it restores the .bak files, restarts, and returns 1. Not exercised, because it needs the live install. |
| 33 | fixed | desktop/tray.py | watch() treats s['loaded'] or s['comfy'] or s['llama'] as loaded, so the 'Free graphics memory' item (visible when state == 'loaded') shows whenever ComfyUI or the chat model is running. |
| 40 | fixed | desktop/requirements.txt | Added av==16.0.1, the version requirements-lock.txt pins. |
| 41 | fixed | desktop/install.ps1 | The check now runs inside Push-Location $HomeDir with FIXER_HOME set. It imports fixer_desktop plus av, diffusers, transformers and pystray, and throws on a non-zero exit code. ErrorActionPreference is set to Continue around the call so a library's stderr warning is not read as a failure on PowerShell 5.1. Not run, because it needs a real install. I also added fixer_secure.py to $Files: fixer_desktop.py and pair.py now import it unconditionally, so a fresh install would fail the new check without it. |
| 42 | skipped |  | No SHA-256 for the llama.cpp zips, the cudart zip or the ComfyUI v0.45.5 source zip appears anywhere in the repo, and comfyui-lock.txt has no hashes. I will not invent one. Needed: the published SHA-256 of llama-b12443-bin-win-cuda-13.5-x64.zip, cudart-llama-bin-win-cuda-13.5-x64.zip and the ComfyUI v0.45.5 tag zip, from the owner. Then Get-File can compare Get-FileHash and fail on a mismatch. |
| 43 | fixed | ci/toolchain.sh | Appended '// true' inside the x=$(ls ... / sort -V / tail -1) substitution, so the existing '::error::No Xcode' check runs. bash -n passes. |
| 44 | fixed | ci/asc_setup.py | The add-tester warning now prints only the part before the first colon ('POST /betaTesters -> HTTP 409'), not Apple's detail. Line 155's longer message is left alone: it covers group and user calls, whose text carries no email. |

### swift-core
Checks: No compile available (Swift on Windows). Manually re-read every edited function and region (parse, Remover/Upscaler, jobStream ack, exchange 401/413 and httpDate, image(), Macro init/raw/merge, saveRoles, LibraryStore unlock/didStore/lock/delete, sweepOrphans, Downloader run/Handle, Agent made/track/run cases, RemoveEverywhere.run). Grepped call sites of Generator.Settings, Desktop.image, made(), removeTempVideos, Downloader.fetch: all compile unchanged because new params default.

| # | Status | Files | What |
|---|---|---|---|
| 45 | fixed | Fixer/Brain/Brain.swift | Plan.parse now returns the whole trimmed reply when the parsed JSON object has none of say/actions/tool, so a prose answer with a sample JSON block is no longer shown as '…'. |
| 46 | fixed | Fixer/Imaging/Tools.swift | Upscaler and Remover keep the detached Task in a local and wrap `work.value` in withTaskCancellationHandler { } onCancel: { work.cancel() }, so the tile loop's checkCancellation fires. Remover also checks before its single prediction. |
| 47 | fixed | Fixer/Desktop/Desktop.swift | In jobStream, single-result ack now runs as Task.detached { await self.ackNow(...) } after markCollected, so the consumer returning (cancelling the stream task) can't cut it off. Non-single branch unchanged. |
| 48 | partly | Fixer/Desktop/Desktop.swift | Swift-only: on a 401, compare the reply's HTTP Date header with the phone clock; if more than 100 s apart throw PCError.server('time differs by more than 2 minutes...') instead of .refused, so forgetOwed stays set and the message names the clock. Plain 401 (unknown phone) still means refused. |
| 49 | fixed | Fixer/Library/LibraryStore.swift | Added arrivedWhileUnlocking: didStore queues items that finish while state == .unlocking; unlock() merges them (deks plus insert, which dedupes by id) just before state = .unlocked. Cleared at unlock start, in lock() and in delete(). |
| 50 | partly | Fixer/Library/LibraryVault.swift | removeTempVideos(includingChecks:) now optionally removes check-* too; sweepOrphans(), which FixerApp.init already calls at launch, now calls it with true. lock() keeps lib- only so a live content check is not deleted. |
| 51 | fixed | Fixer/Models/Downloader.swift | run() wraps the continuation in withTaskCancellationHandler with a small lock-guarded Handle that keeps the URLSession task and cancels it; if Stop came first the task never starts and CancellationError is thrown. didCompleteWithError maps URLError.cancelled to CancellationError. |
| 52 | fixed | Fixer/Editor/Agent.swift, Fixer/Desktop/Desktop.swift, Fixer/Imaging/Tools.swift | Desktop.image gets an optional `produced:` callback (new Sendable struct PCImageInfo with seed/recipe/enhanced) fired only when the PC drew the picture; Generator.Settings.produced carries it. Agent tracks it per action (remove/edit/make) and calls made() with pc: got.info != nil plus the info, so phone-fallback results are no longer recorded as the PC model and shared lastImage* is not read. All new params default, old call sites compile. |
| 53 | fixed | Fixer/Desktop/Desktop.swift | image() keeps PNG, but if its base64 exceeds 20 MB it sends a 0.95-quality full-size JPEG instead. exchange() maps HTTP 413 to 'That photo is too large to send to your computer. Try a smaller one.' |
| 54 | fixed | Fixer/App/RemoveEverywhere.swift | run() now awaits LibraryStore.shared.flush() before AppWipe.everything(), and after the 400 ms pause flushes again and wipes once more. |
| 67 | fixed | Fixer/Desktop/Desktop.swift | Macro keeps the whole settings dict in a private extraSettings (read in init); raw starts from it and overlays/removes cfg and steps; merge() also copies other numeric settings keys such as shift. |
| 68 | partly | Fixer/Desktop/Desktop.swift | Added Desktop.saveRoles(_:) which re-reads macros from the computer and sets roles with that fresh copy, so saving roles can't overwrite newer macros with a stale copy. The server-side dropping of uninstalled add-ons on set cannot be avoided from the phone since the wire format sends the whole document. |
| 56 | skipped | none | No Desktop.swift type carries an adopted inbox picture: JobInbox hands raw frame dictionaries to CreateStore.adopt, and the image frame already includes the optional "recipe" (Desktop.image reads f["recipe"]). So no property was added. |

## Run 2 (desktop/fixer_desktop.py)
Stopped by hand at 15:25, right after py-core reported and seconds after py-macros started. py-recipes-http never started. No review of the fixer_desktop.py changes has been done.

Edit-call counts per agent at stop: [('py-core', 78), ('py-macros', 6)]

### py-core (finished)
Checks: py_compile OK on fixer_desktop.py, lookup_test.py, qwen21_test.py, session_test.py. All runs used FIXER_HOME set to a temp dir. session_test: 206 checks, 0 failed (includes my 2 new cases and the pause/resume leave tests). queue_test: 93 checks, 0 failed. qwen21_test enhance cases: 33 checks, 0 failed. lookup_test: 60 checks, 2 failed, both from the sealing session's _lora_lib() returning None. guard_test: 1 failed, the stand-in server check, which also fails on HEAD. Not run: video_long_test (no av module) and the huggingface_hub cap accounting (not installed).

| # | Status | Files | What |
|---|---|---|---|
| 1 | fixed | desktop/fixer_desktop.py, desktop/session_test.py | LlamaBrain: new start_lock serialises starts; lock now held only for process-state changes. ensure_files runs unlocked, old model stopped only after it succeeds (also fixes the _start-kills-working-model note). Health wait unlocked. A gen counter, bumped by stop/pause/stop_for_good, makes a start in flight give up and start nothing. resume path takes an epoch. local_unload runs LLAMA.stop in the executor. _RemoteLlama.stop drains stale acks and raises UserFacing on timeout. |
| 4 | fixed | desktop/fixer_desktop.py | ensure_files subtracts only the on-disk size of the requested files (deduped by blob) from used, so the repo's other files stay counted. Written against the huggingface_hub API but not run: huggingface_hub is not installed here. |
| 5 | fixed | desktop/fixer_desktop.py, desktop/lookup_test.py | _complete now also needs _part_has_weights for each diffusers part that has a config.json: a weights file, or every shard an index json names. Tokenizer and scheduler parts are exempt. Test cases added. |
| 6 | fixed | desktop/fixer_desktop.py, desktop/session_test.py | Cancel now ends a chat read or request that is waiting for the model's first line: a watcher thread closes the socket (_llama_request gets an optional hold list). A cancel-caused OSError is not reported as an error. An error: line or an error object in the stream raises UserFacing. A stream that ends with no text and no [DONE] (Think off) raises UserFacing. Test with a local stub added. |
| 8 | skipped |  | skipped: deferred to the sealing session |
| 9 | fixed | desktop/fixer_desktop.py | GetTickCount64 restype set to c_ulonglong before the call. |
| 10 | skipped |  | skipped: the fix needs a reviewed commit hash for BiRefNet_HR and BiRefNet_HR-matting, which only the owner can choose. Guessing one could break the first cut-out, and plumbing a revision with no value changes nothing. |
| 11 | partly | desktop/fixer_desktop.py | The fast-decode call now catches torch.OutOfMemoryError, frees memory, and retries once with decode_video(parallel=False) via a new parallel parameter on _tiny_decode. No chunked writer feeding, and not run (needs GPU and taehv). |
| 12 | fixed | desktop/fixer_desktop.py, desktop/lookup_test.py | _video_run uses _asked_seconds(p) clamped to 1..10 s. Test added for _asked_seconds. |
| 13 | fixed | desktop/fixer_desktop.py, desktop/lookup_test.py | _parse_describe turns a quoted false/no/off/0/none/null/empty explicit value into False. Every other input behaves as before, and the safe-mode forcing is untouched. |
| 14 | fixed | desktop/fixer_desktop.py, desktop/lookup_test.py | _LookupGate waits out a leading code-fence line, then classifies what follows. A fenced look-up is held, run, and its fence stripped. Anything else is released whole, as before. Test cases added. |
| 15 | fixed | desktop/fixer_desktop.py, desktop/lookup_test.py | _snapshot resolves refs/main when that snapshot exists (guarded against odd ref text), otherwise takes the newest snapshot folder by mtime. Test cases added. |
| 16 | partly | desktop/fixer_desktop.py, desktop/qwen21_test.py | A failed or empty fetch of the enhance prompt is remembered for 10 minutes (_ENHANCE_RETRY_AT), so enhances use the built-in text with no repeated network wait. The revision pin was not done (no hash to pin). Test updated. |
| 0 | skipped |  | Note: Keys.get uncaught json.loads. Skipped: deferred to the sealing session. |

Left for another file: 

### Still to do in fixer_desktop.py
- py-macros: 18, 19, 20, 21, 23, 24, 25/79, 26, 27. Verified after the stop: it changed nothing.
- py-recipes-http: 28, 29, 30, 32, 34, 35, 36, 37, 38, and the optional `recipe` field on inbox picture frames for 56.
- Then 22, then 8 / 31 / 39 and the Keys.get note with the sealing session.
- Then one review of the whole fixer_desktop.py diff.
