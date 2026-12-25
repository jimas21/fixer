# Fixer chat brain: how it is wired, what is wrong, what to fix (2026-12-24)

Read-only analysis: 6 investigators, 3 checkers that tried to disprove them, then spot-checks against the code.
"Confirmed" means a second reader saw it in the code. "Inferred" means the mechanism is real but nobody watched it cause the problem.

## The short version

1. **Pictures made from your last words: confirmed in the phone's code.** Settings > Responses > "Use my words for pictures". When it is on, the phone throws away the prompt the model wrote and sends your last message instead, if it has 4 or more words. "Let's see what the prompt is" has 6. Turn that switch off and this stops today, with no build. (The switch is stored on the phone, so I can't see whether it is on.)
2. **It never shows the prompt: confirmed.** The model has a tool to make a picture and no way to show a prompt. Its instructions say "when I'm describing something to be made, make it". Any make call ends the turn.
3. **The repeat loop: no code resends an old answer.** The model is generating the repeat. Three confirmed things push it there (below). Which one bites hardest is inferred: Fixer logs nothing per chat turn, so it cannot be proven from today's logs.
4. **Settings: you were right.** Nothing is set per model. Qwen with Think on runs at temperature 0.6 with a repeat penalty of 1.5; its developer says 1.0 and 0. Glimmer is sent effort "medium"; its developer's default is "xhigh". Any other model, Mistral included, would get Qwen's settings.
5. **Effort: there are no levels.** The app has a Think on/off switch only. The engine supports levels for every one of these models.
6. **Mistral 5 Nano would not start today.** Fixer starts every non-Glimmer model with Qwen's flags, and the engine refuses two of them for Mistral. It is also a 59 GB file; 10.4 GB of it is on disk.
7. **Stock Glimmer 1.5 is ready to use** once it is moved out of `incoming`. It is the same size as the Unbound one you tried, so it stays loaded while pictures are made.

## 1. Models

| | Mistral 5 Nano | Muse Glimmer 1.5 | Qwen4 35B (what runs now) |
|---|---|---|---|
| Maker, kind | Mistral; 95B total, 6.7B active at a time | Meta; 30B, all active | Qwen; 35B total, 3B active |
| File for this PC | 59 GB (most of it sits in system RAM) | 13.3 GB (2.50 bits) | 35.9 GB |
| Developer settings | temp 1.0, top_p 1.0, min_p 0.005 | temp 1.0, top_p 0.95, top_k 64 | thinking: 1.0 / 0.95 / 20, penalty 0. Not thinking: 0.7 / 0.8 / 20, penalty 1.5 |
| Effort levels | low, high (default), max. Always thinks | low, medium, high, xhigh (default). Always thinks | off, low, high (default), xhigh |
| What Fixer sends | would get Qwen's values | sampling right; effort medium or low | thinking: 0.6 and penalty 1.5 (wrong); not thinking: right |
| Stock on disk? | 10.4 of 59 GB, source unknown | yes, in `incoming` | **no: the usual brain is an Unbound build** |

- **What runs today is not stock.** The usual brain is "Qwen4 35B Unbound v1.2" (sandpies). The handoff notes call it Heretic; its card does not.
- **Uncensored versions worth trying** (sourced, scores are the publishers' own):
  - Glimmer: nokeep "Unbound", same sizes as stock. Fewer reasoning loops than OpenUncensored (17 against 72).
  - Mistral: nokeep "Unbound", 59 GB. Fewer loops than OpenUncensored (199 against 266), but tool calling drops from 99 to 86 against stock.
- **Mistral on this PC:** 64 GB RAM, 16 GB card, one SATA SSD. The engine keeps at most about 29 GB of the model locked in RAM on Windows and reads the rest from the file, so expect well under the 150 tokens a second others report on 16 GB cards. Not measured here.
- **Glimmer quality:** the 2.50-bit file is measurably weaker than the 3.00-bit one (89.6% against 92.4% agreement with the original). The 3.00-bit file is 14.9 GB, over the 13.6 GB limit for staying loaded during pictures. That is the same trade you made on 12-23.

## 2. The repeat loop

Ruled out by reading the code: the newest message being dropped, the agent returning an old answer, the phone replaying a held reply, the prompt cache.

What remains, most likely first:

1. **The model is shown that it never thinks (confirmed mechanism, inferred effect).** The phone sends only the text of earlier answers, and the agent drops its own thinking between tool rounds. Qwen4's format then writes every earlier answer with an empty thinking block. A long chat becomes a long list of examples of not thinking. This also fits "short-sighted".
2. **The repeat penalty cannot see an earlier answer (confirmed).** Fixer sends the penalty without its window, so the engine looks back 64 tokens. A whole answer said again is outside it. Glimmer gets no penalty at all.
3. **Thinking runs too cold on Qwen (confirmed).** 0.6 instead of 1.0 favours the same wording again.
4. **Its own repeats go back in as examples (confirmed mechanism).** Up to 36,000 characters of history, nothing removed. "Still waiting for your yes" is added to every answer for up to 30 minutes and stored as the model's own words. So is "On it."
5. **History is rebuilt wrongly around pictures (confirmed).** A picture that finishes after your next message gets attached to the wrong reply, and a video with no stored prompt is recorded as made from your latest message. The model then sees itself answering questions with pictures.
6. **Sometimes the iPhone's small model answers (confirmed path).** If the PC model was not confirmed up in the last 15 minutes, the phone answers with ten messages cut to 400 characters each and no repeat penalty, and gets your current message twice. The PC engine failed to load four times today at 15:44-15:46.
7. **Retry sends your message twice (confirmed)** when a partly written answer was left behind.

## 3. Prompt work turning into a picture

1. **The phone overwrites the model's prompt** when "Use my words for pictures" is on. Covers new pictures, redraws and videos. "Ok go ahead and make it" would be drawn literally too, even after a perfect draft.
2. **No way to show a prompt.** The prompt-writing skill exists only inside the make-picture tool, so using it means drawing.
3. **One bad picture teaches the next.** The words a picture was drawn from are replayed to the model as its own earlier tool call.
4. **Pictures start with no preview.** Only videos ask first. The prompt shows afterwards in a collapsed line.
5. **The iPhone's own model still runs the old word rules**, which demand prompts "in the user's own words, complete and unchanged".

If the switch turns out to be off, cause 1 is not it and causes 2 and 3 carry the fault. That is why the check matters.

## 4. Settings and who can change them

| Setting | Now | Who can change it |
|---|---|---|
| Temperature | Think on: 0.6. Off: the app's slider (0.7). Glimmer: always 1.0 | The slider works only with Think off, and never for Glimmer |
| top_p, top_k, repeat penalty | fixed in code, by "is the name Glimmer?" | nobody |
| Effort | Qwen: on or off. Glimmer: medium or low | nobody |
| Reply length | the app's picker | has no effect in normal chat (the server raises it to 8,000) |
| History | 36,000 characters of a 65,536-token window | nobody |
| Context, memory format, speed-up drafter | fixed per family in code | a JSON file, partly |
| Usual brain | first file in `basalt/model`, "Heretic" names first | by moving files |

Both files on disk carry their developer's sampling values inside the file. Fixer overrides them.

## 5. Wiring faults and leftovers, by how much trouble they cause

1. The app lists a built-in "Glimmer 30B Unbound" that is not on disk. Picking it silently answers with Qwen4.
2. "Remove from computer" deletes a drop-in model for good, while saying it can be downloaded again.
3. `install.ps1` still installs llama.cpp and no Basalt. A reinstall leaves no chat.
4. Any model that is not Glimmer gets Qwen's start flags, Qwen's settings, and is told its maker is "Qwen (Alibaba)".
5. The model picker still offers Hugging Face search and "use a model by ID". Any such pick silently becomes Qwen4.
6. No "normal model and its uncensored twin" idea exists. Swapping means Settings > Chat model, among unrelated entries.
7. Dead llama.cpp code is still in the server (about 120 lines plus a test that exercises it), and the README and example config still describe llama.cpp.
8. The handoff notes are stale in several places (a 12.4 GB Unbound Glimmer that is not there, functions that no longer exist).
9. Scan findings still go through the old text protocol instead of the agent.

Also found:
- **Today's four failed loads (15:44-15:46)** were the usual Qwen4 file, and the engine printed no error before it ended. Cause not confirmed. One investigator suspects Fixer's own self-update check killed it (the code at the time force-stopped every engine process); I could not confirm that from the log.
- **Nobody knows what started the Mistral download.** No code in the repo uses `incoming`, and no downloader is running.
- **The trial model folder was emptied at 00:23 today.** By what is not confirmed.

## 6. Fix order

**A. On the PC, works with the app you have now**
1. Each model gets its own settings file next to it, starting from its developer's values, with the right start flags per family (this is what lets Mistral start).
2. Effort and settings become readable and changeable through the server, ready for the app.
3. A "show the prompt" tool, and the instruction changed to state the choice: draw when you want the picture, show the words when you want to see or change them.
4. Thinking kept between tool rounds; the repeat penalty given a real window; "Still waiting" and "On it." kept out of the model's history; the picture-history rebuild fixed.
5. One line logged per chat turn with no chat text (model, effort, lengths, tools, how similar to the last answer), so the loop can be proven gone.
6. Stock Glimmer moved into place; the usual brain becomes a saved choice, not "first file in the folder".

**B. One iPhone build**
1. The phone stops replacing the model's prompt.
2. Effort menu in place of the Think switch; a settings page per model.
3. A one-tap swap between a model and its uncensored twin.
4. A saved switch: "Show me the prompt before making a picture".
5. Retry no longer doubles your message; each answer says which model wrote it; the phantom Glimmer entry and the "Remove" wording fixed.

**C. Clean-up**
Dead llama.cpp code, `install.ps1`, README, handoff notes.

## Needs you

- Look at Settings > Responses > "Use my words for pictures" and say whether it is on.
- Mistral: finishing it means downloading about 49 GB more. The stock file is `jesdga/Mistral-5-Nano-Basalt` on Hugging Face (59 GB). The partial file on disk has a different name and I can't tell where it came from, so it would start over.
