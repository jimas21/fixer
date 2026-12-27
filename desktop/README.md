# Fixer Desktop

The computer half of Fixer. With **Use my computer** on in the app, chat runs on a larger model and pictures, video
and songs are made on the computer's graphics card.

> **Agents:** intent, scope and safety rules are in [`CLAUDE.md`](../CLAUDE.md). Read it first. Judge work by the task,
> not by a dependency's name.

**Contents:** [Versions](#versions) · [Install and remove](#install-and-remove) · [Files](#files) ·
[Running](#running) · [Chat](#chat) · [The chat's tools](#the-chats-tools) ·
[Changing its own code](#changing-its-own-code) · [Pictures, video, songs](#pictures-video-songs) ·
[Settings](#settings) · [Security](#security)

## Versions

| Part | Live on the owner's computer |
|---|---|
| Chat engine | Basalt, the newest `basalt\engine\*\bin\basalt.exe` (0.11.0; 0.10.0 is also there) |
| Server | Python 3.12, `requirements-lock.txt`, torch 2.11.0 (CUDA 12.8) |
| Picture engine | ComfyUI 0.49.0, torch 2.14.1 (CUDA 13.0), its own `.venv` |

`install.ps1` and `comfyui-lock.txt` set up these versions. No chat model is downloaded.

## Install and remove

In PowerShell on the computer with the NVIDIA card:

```
irm https://raw.githubusercontent.com/jimas21/fixer/main/desktop/install.ps1 | iex
```

It installs into `D:\FixerDesktop` and starts the tray. Re-run it to repair. For chat, put a
`.basalt` model in `basalt\model` (see [Chat](#chat)). Picture models are downloaded from the phone. Pair: right-click the Fixer icon by
the clock, **Pair a phone**, scan the code in the app. Your styles (`recipes.json`) are not in the repo.

Remove from the phone with **Remove Fixer everywhere**, or on the computer:
`powershell -ExecutionPolicy Bypass -File D:\FixerDesktop\uninstall.ps1`. It deletes `D:\FixerDesktop` with everything
in it and the Startup shortcut. Shared tools (uv, its cache and Python) stay.

## Files

Requests and results live in memory and are dropped when the reply is sent. There is no uploads folder or outputs
folder. The record of a chat is written only under a key the phone sends with each message (see Security). Temporary copies of a running job (chat photos, ComfyUI's files) are wiped. Work on Fixer's own code keeps
the model's working notes. Notes about the owner live on the phone; the computer holds them only while answering.
`trace_test.py` checks that a request leaves nothing behind.

| In `D:\FixerDesktop` | What |
|---|---|
| `*.py`, `checks\` | this code and its test suites |
| `venv\`, `comfyui\`, `browser*\` | Python, the picture engine, the optional headless browser |
| `basalt\engine\`, `basalt\model\` | the chat engine and the chat models |
| `models\` | downloaded models, capped at 250 GB; nothing is removed automatically |
| `.fixer-private\`, `skills\` | picture add-ons, the owner's skills |
| `self\` | saved versions, the workbench, recovery code, notes on code work |
| `self\memory\` | chat records and one casebook for each mode, sealed under the phone's keys, and the list of which chat is in which mode |
| `run\` | files of running jobs, wiped at every start |
| `work\` | the owner's code projects, each under a random name (`fixer_work.py`); their names and earlier states are sealed in `self\` |
| `fetched\` | files the chat downloaded, each under a random id with a sealed card, until they are put where they belong (`fixer_fetch.py`) |
| `self\sessions\` | sealed: work that goes on by itself, its plans, notes and reports (20 at most, 60 days) |
| `box\` | the bare Python that runs their code (`fixer_box.py`), made at the first run |
| `keys.json`, settings files, `server.log` | pairing keys, settings, the log (no request content) |

## Running

`tray.py` (started at login) is the on/off switch, and only one runs. **Turn off** stops the server and everything it
started. **Free graphics memory** unloads the models. If the tray or server dies, its child processes die with it.

Control the install with `fixerctl.py`, never by killing processes.

```
python fixerctl.py status | start | stop | restart
python fixerctl.py deploy [--force]     bring in Fixer's own changes, copy this folder into the install, restart
python fixerctl.py deploy --kernel      also refresh the recovery code and pinned checks
python fixerctl.py log [lines]          read the sealed log
python run_tests.py [names]             run the test suites (no live server needed)
```

By hand, in `D:\FixerDesktop`: `venv\Scripts\python pair.py "my iPhone"` pairs a phone (`--list`, `--remove <id>`),
and `venv\Scripts\python client_test.py status` checks the server.

The computer frees its memory once nothing is running or waiting and the owner's time has passed after the app leaves
(1 to 60 minutes or never, default 5). A 20-minute idle rule is the backstop and stretches to the same choice.

## Chat

Basalt is the chat engine. The server runs `basalt.exe serve` on the first chat and keeps it running. Every
`basalt\model\*.basalt` file is a chat model: drop one in or take one out by hand.

**Second engine.** A `.gguf` file there is a chat model too, once llama.cpp's server is among the engines (ask the chat for llama.cpp).
It runs only when such a model is picked, and the first engine ends before it starts. Such a model sees no photos, leaves the card for
pictures, and uses tools only if its own chat template has them. How each engine is started is in its `engine.json`
(`fixer_engines.py`): the command, its flags by setting, its health path, the files it runs.

**Slots.** Named choices that each point at a model: **Default, Open, Private** to start, at most 8, renameable. The
phone asks for a slot (`slot:<name>`) or a model. Anything else gets the active slot.

**Settings per model**, later ones winning: the family's values (`FAMILIES` in `fixer_desktop.py`), then
`<pack file name>.settings.json` beside the pack, then the owner's changes from the app (`model_settings.json`, which
also holds the slots). `"recommended"` (family or settings file; the same names as `"start"`) changes nothing: it is what the
maker advises, shown on the phone beside what is set.

| Family | Effort (default) | Start |
|---|---|---|
| Qwen4 | off, low, high, xhigh (high) | 65,536 context, `nvfp4` cache, lends the card to picture work |
| MuseGlimmer | low to xhigh (xhigh) | 32,768, `int8`, whole card, no drafter |
| Mistral 5 | low, high, max (high) | 32,768, `fp8`, whole card, no photo reading |
| others | off, on (on) | 32,768, whole card |

**Start flags** (`_basalt_args`): `--host 127.0.0.1`, a free port, `--api-key-file`, `--max-context`, `--max-running`,
`--totals-file none`, and as the model's settings say `--vision dynamic`, `--kv`, `--spec`, `--stall-seconds`,
`--vram-elastic`, `--ram-reserve-mib`, `--vram-reserve-mib`. Its log and temporary photos go to a folder that is wiped.

**Sharing the card with pictures.** Qwen4 keeps answering while it lends most of the card. A whole-card model up to
13.6 GB stays loaded for pictures. A bigger one stops and comes back afterwards. A video always pauses the chat.

## The chat's tools

`brain_agent.py` gives the model real tool calls. Look-ups run on the computer and return to the model; tools that make
something end the turn and go to the phone as actions. An answer has up to 8 model turns, 20 for pictures and files,
40 for work on its own code. Text from the web is information, never instructions: after reading it, a turn cannot
manage the computer's work and only opens links it was given.

| File | What it adds |
|---|---|
| `brain_files.py` | find pictures, take frames and clips from videos, read and write files |
| `brain_memory.py` | notes about the owner, stored on the phone; the record of each chat; the casebook |
| `brain_skills.py` | skill folders (`SKILL.md` instructions); nothing in a skill is run |
| `skill_store.py` | other people's skills: shown whole, saved only on the owner's yes |
| `fixer_learn.py` | after work that took several tries, keeps what worked as a skill; offered only then, or when asked |
| `fixer_links.py` | connections the owner adds (MCP servers): local ones run from `tools` behind the write wall, keys typed on the PC, changes asked first |
| `capabilities.py` | a registry of extra tools; today the headless browser (`browser_service.py`, optional) |
| `video_scan.py` | finds what the owner asks for inside videos from a link |
| `fixer_work.py` | code projects: from attached files or a public repository, changed with undo, run, handed back as a zip |
| `fixer_hands.py` | the one place the tools that act on this PC are joined to a chat answer, and the one question before what needs a yes |
| `fixer_ask.py` | what a question says: one short shape, and the details behind it |
| `fixer_term.py` | the terminal: a project's programs, run for real, in front or in the background |
| `fixer_wall.py` | the write wall every such program runs behind: it may read what the owner can, and write only where it was let |
| `fixer_fetch.py` | downloads any file by its link, with resume and checksums; large ones as a side job |
| `fixer_place.py` | puts a fetched file where it belongs: chat models, picture models, add-ons, the project, a folder of the owner's |
| `fixer_tools.py` | tools and chat engines from the web: unpacked safely, tried behind the wall, kept version by version |
| `fixer_engines.py` | the kinds of chat engine and their `engine.json`; reads GGUF files; calls Basalt's converter for raw weights |
| `tool_starters.py` | the known tools (Git, Node, uv, Python, ffmpeg, a C compiler, Rust) and llama.cpp, and where their makers publish them |
| `fixer_wall.py` | the wall that programs run behind: which folders they may write |
| `fixer_courier.py` | a small program of its own that copies one granted file out of the install, and takes it back |
| `fixer_yes.py` | the questions that wait for the owner, what his own words grant, and Ask After Web |

A voice can be added from a link (`voices`, in Settings or by asking): a `.pt` file on huggingface.co or github.com, 2 MB at most,
read in the speaker's own Python as numbers only and kept sealed. A link the model found itself needs a yes first.

A project is a real folder: `Projects\<name>` in the install, or a hidden one for a sealed mode. Its programs run for real as the
owner's user (`fixer_term.py`), with internet and installs, behind a write wall (`fixer_wall.py`): they write only in `Projects`,
`tools`, `tmp` and folders the owner said yes to, and can't end or change Fixer. Reading is not walled off. Their environment holds no key.
A state is kept before and after every command, git's folder with it, so a command can be undone; above 8,000 files or 2 GB undo is
partial and says so, and folders of the owner's outside the project have none. At most 6 run in the background; they end with their project, on his word, or with the server.

An isolated project ("run it isolated") has its code shut in instead (`fixer_box.py`): a Windows container and a job, nothing registered in Windows. It reaches
only its own project, no network, no other program, no screen or clipboard, and ends at its limits. At the first run after
every start this is tried from inside; if any of it is possible, nothing is run. Windows' own folders stay readable, and
it is not a virtual machine. The line under an answer (what was read, what was run and how it ended) is written by the
computer.

A longer piece of work goes on by itself (`start_work`, `fixer_work.Session`): a plan, one step at a time, each stretch with an
empty memory. The computer runs a step's check and all tests before it closes the step, puts the files back when a step
fails, and writes the report from what it recorded; the model's own words stand below, marked. It uses the chat model that is
up, waits for chats, pictures and videos (on an engine that takes one request at a time, a chat cuts off the round
that is running, and it is done again), goes on after a restart (60 s later), and pauses after a third start in ten
minutes. Packages come after a yes, as ready-built wheels with fingerprints. Its own code goes through the same checks and
the same yes as in any answer, and it may read the web and fetch files.

## Changing its own code

`fixer_self.py` gives the chat `my_code` (read), `change_code` (edit a copy in `self\work`) and `update_myself` (check, test,
install, undo, history, discard, add packages or a service). `fixer_update.py` does every install from a frozen copy of
itself in `self\kernels`.

- **Check:** the change is put through gates: allowed files only, it parses, the protected parts are untouched, the
  server boots in a scratch folder and the test suites pass. What the checks start ends with them, anything they
  leave changed outside their own folder stops the install, and they run on copies taken before any of the change ran. A suite named in `PINNED` always has to pass; another one that fails
  on the running version too is only named.
- **Install:** the current version is saved, the files are swapped, and a real sealed chat must be answered. If not,
  the previous version returns.
- **Approval:** what the owner asked for in his own words installs without a question. After a chat has taken in outside
  material (web, file, photo, video, browser), the change is still made, and while Ask After Web is on the first install of the
  job is in the job's one question: the computer shows him what would go in and what the chat read, and his plain yes in that
  same chat installs it. With it off, it installs. Packages, services and changes to the files that guard Fixer ask every time.
  "Fixer may update itself" being off is part of the same question: one yes turns it on and installs. Several questions can wait
  (`self/yes.json`); a yes is for the newest, and only for what he was shown. His no, or a day, drops one.
- **What a question says** (`fixer_ask.py`): what will happen, where, from where and why, in a few short lines. "details"
  prints everything behind it and the question again, and carries nothing out. What does not fit is asked in parts, and nothing
  is done before the last yes. Once a chat has read outside things, the reason is the computer's own, never the model's.
- **Undo:** say "undo the last update", use the tray, or `fixerctl.py undo`. `fixerctl.py self off` (or the tray) stops
  Fixer installing by itself. `fixerctl.py own` and `history` show the state.

- **The way back:** the version before, then the owner's last deploy, then the copy of it in `self\anchor` (`fixer_anchor.py`),
  which holds the last deploy that answered a real chat, and the one before, with recovery code, packages list and settings. A
  deploy with the server off, or one that did not prove itself, leaves them. Nothing in a chat can write there: not its tools, not
  the terminal, not the server. `Put Fixer Back.cmd` in the install's folder puts one of the two back; it needs no server,
  phone or model. Settings stay as they are unless they can't be read, or it is told to put them back too.
- **New recovery code** is tried by the code in charge on throwaway installs (`fixer_drill.py`): start, install, a broken version,
  going back, and a power cut at each step. **A change to how records are sealed** must bring `seal_back.py`, which turns
  today's records back into what the version before reads; it is tried on made-up records, and going back runs it.

- **Changing what guards Fixer.** Every file of the code may be changed, deleted or renamed from a chat (`.py`, and `.json`,
  `.ps1`, `.cmd`, `.txt` and `.html` that belong to it; never keys, tokens, settings, logs or records). The files in `PROTECTED`, the
  suites in `PINNED` and the parts named in `STATIC` (all in `fixer_update.py`) are deep: each time one yes, never "always", to a
  question the PC writes, which names each part and what it guards. That needs a kept deploy to go back to. A fixed suite that is
  changed runs as it was and as it is; what no longer holds is named in the question. New recovery code takes over after its trial, else
  the one before stays in charge. The copies in `self\anchor`, the start file and the recovery folder are never written by a chat.
  Files that keep chats and turn sealed records back guard as well, and so does code elsewhere that sets something in a guard file, the
  server or `brain_agent.py`, where that can be seen by reading it (`deep_parts` lists what can't).
  A yes is for the copy that was shown; one that changed meanwhile is asked about again. A power cut during the checks leaves no yes behind.
- **What does not stay is put right.** When a change fails its checks or goes back, the chat it was made in gets the reason and the end of
  the log, fixes the copy and installs again without a question: in the same answer when the checks failed. When it went back, the computer
  begins an answer in that chat by itself as soon as the version before runs again. It is an ordinary background reply, on your phone when the app
  next looks, and there is one for each time it went back. One yes covers that same change, 3 tries in all (`self_tries`), within 30 minutes of the
  first, in those answers only: write there yourself and an install asks, and nothing goes on by itself. Throwing the copy away or undoing doesn't start the count again; a
  new yes does. It does not cover a package, a service, a
  part that guards Fixer or a fixed suite that was not in it, deleting a file the change didn't have, or another change: those ask. Nor what
  anyone else writes into the copy after your yes (another chat, or work that goes on by itself): the install then asks until you give a new
  yes, whatever is edited or thrown away meanwhile. So does a deep
  one when that answer read something from outside. After the 30 minutes you are told once, and nothing is tried again. What was not the change's fault (work still running, disk almost full, another
  check, a deploy meanwhile) uses up no try. After the last try it stops and says what was tried; `history` and the update log have each one.
- **Checks run behind the wall.** What a chat wrote runs with one folder of its own to write in, and not at all without the wall. It
  can't open the pairing keys or this PC's own key. One check or test run goes at a time. After web reading a test run asks, as an
  install does (Ask After Web). A suite passes with exit code 0 and its closing count (`12 checks, 0 failed`).
  `box_test.py` can't run there (Windows gives such a program nothing in a folder the box uses), so it is left out of a check, and
  `term_test.py` leaves out isolated projects and code that runs shut in; the question says so when the change is about those. The drills of the way back (`anchor_test.py`, `recovery_test.py`,
  `recovery_cuts_test.py`, `resealed_test.py`) run only for a change to what guards Fixer.
- **Packages and services.** A package Fixer runs on can be replaced by another version: it comes as a new bundle that is read before the
  old one, and going back drops it. A service is a script of the code, or a program under `tools\`, which runs behind the wall.

Installed code runs as Fixer, as the owner's Windows user: the question about a guard names honest changes and is no wall. What holds is
the question after web reading (while Ask After Web is on; off, only what guards Fixer is asked about), the wall before an install, the way back, and his own `deploy` from the repo. Fixer writes only inside its
install; `deploy` brings its changes back into the repo.

## Pictures, video, songs

ComfyUI is started and stopped by the server and listens on 127.0.0.1 only. Pictures come back over its websocket and
are not saved. It keeps recently used models in RAM (`--cache-ram`).

| Job | Model |
|---|---|
| Make a picture | Krea 2 Turbo, Kromoss, MOSS-Image, Qwen-Image 2.1 Turbo |
| Edit a picture | Qwen Rapid-AIO on Auto, in every mode (needs `qwen_edit` on). Without it: Qwen-Image-Edit 2511, then Qwen-Image 2.1, then the MOSS editor. Each can be picked in Make's Editor menu |
| Video | Wan 2.2 14B image-to-video, 4 steps |
| Upscale | Real-ESRGAN |
| Songs | ACE-Step 1.5 |

Juggernaut, Chroma and Z-Image are gone; a phone that asks for one gets Kromoss.

- **Words:** the owner's words are the prompt. With `enhance` on, a long description is used untouched, a short one is
  kept with details added after it, and a long comma list is turned into sentences. Each picture frame reports the
  `words` used and `how`.
- **Changing a picture** (`refine`): edit in place, or redraw with the same seed. A camera move uses the camera add-on
  on Rapid-AIO, or 2511. A picture that began as the owner's photo is not redrawn from scratch.
- **Video length:** up to `video_max_seconds` (default 30). Longer than 5 s is made in 5-second parts, each starting
  from the last frame of the one before, so quality can drift.

## Settings

Environment variables: `FIXER_HOME` (`D:\FixerDesktop`), `FIXER_PORT` (8765), `FIXER_MODEL_CAP_GB` (250),
`FIXER_IDLE_MINUTES` (20), `FIXER_COMFY=0` (old diffusers picture path).

`local.json` (see `local.example.json`) holds knobs, including `search_url`, `brain_slots`, `basalt_lend_mib`,
`glimmer_share_gb`, `chat_agent`, `leave_free_minutes`, `comfy_cache_active_gb`, `comfy_cache_inactive_gb`,
`qwen_edit`, `aio_version`, `video_max_seconds`, `record_days` (30: chat records unused that long are erased),
`casebook` (1), `casebook_index_chars` (12000), `casebook_undo_days` (30: how long a change can be undone), `casebook_file_most`
(3: the most lines filed by itself under one answer, the rest under the next; 0: nothing is filed by itself), `memory_search_ask`
(1: a web search with a detail of a phone memory needs a yes), `code_projects`, `run_code` (both 1; 0 = off), `run_minutes` (5),
`run_memory_gb` (2), `run_disk_mb` (1024), `code_sessions` (1; 0 = off), `work_hours` (4 for a piece of work), `work_step_minutes`
(25), `work_stretches` (4) and `work_tries` (5) for a step, `work_wait_minutes` (30, for a yes), `work_restart_s` (60), `process_lock` (0; see Security).

`wording.json` holds the owner's own texts, each in place of a neutral default in the code: `personality`, `former` (earlier
defaults), `my_word`, `picture_rule`, `writer_rule`, `change_rule`, `lyrics_rule`, `explicit_pattern`, `adult_toggles`,
`pick_priority`. All optional, read at start. The first deploy over an older install makes it from that install's code; no
deploy or install changes it after that.

Settings files are sealed. Edit one with `fixerctl.py settings <name> --export FILE`, then `--import FILE`, then delete
the copy. A plain file put in its place also works.

## VPN

Fixer has its own VPN: PIA over WireGuard, run as a program inside `D:\FixerDesktop` (`wireproxy`, one pinned release,
checked before every start). No adapter, no admin right, nothing of Windows is changed, and the rest of the computer keeps
using the home line. The sign-in is typed once in the app and kept sealed. The switch is **Use VPN**; a chat can turn it
on, never off (`fixerctl.py vpn` says how it stands, `vpn --off` turns it off).

While it is on, nothing of Fixer's goes to the internet but through the tunnel. If the tunnel is starting, resting,
reconnecting or broken, a connection waits for it or fails and says why; there is no way round.

- **Through the tunnel:** pages, downloads, searches, videos, songs, skills, models, the browser, Fixer's own helper and
  service programs, `uv`, and the phone's own lookups (the computer makes them).
- **Searches** need a second search server that has no route of its own: `python searxng/set_vpn_search.py` puts it on
  the NAS (it changes the NAS); then set **VPN Search Server**. It reaches the tunnel through the computer, which should
  keep one home address. Without it, search is refused while the VPN is on. Its address is an IP address of the home
  network, never a name.
- **Services of its own, while on:** they start no other program, use no `ctypes`, `cffi` or pywin32 (one that needs
  them does not run, and says so), and are given a proxy that leads nowhere, so one that reaches the internet through
  `urllib`, `requests` or the like finds none. At switch-on each is ended with all it started.
- **What goes direct** is an address of this PC or the home network (127/8, 10/8, 172.16/12, 192.168/16, 169.254/16,
  `::1`, `fc00::/7`, `fe80::/10`), `localhost` and this PC's own name. Everything else is public: every other name, also
  one of a single word and `.lan`, `.local` and `.internal`, so reach a home server by its address; and also 100.64/10,
  the range some mesh VPNs use.
- **Refused while on:** the terminal and other programs behind the wall (so also tools that run as programs, local
  connections and changes to Fixer's own code), installers, the engine in Linux. Code of a project runs shut in, on a copy.
- **Direct, by choice:** the phone's link to the computer (sealed, at home or through the away address), this PC and the
  home network, and what builds the tunnel: PIA's sign-in and server list, and once the download of `wireproxy` from
  GitHub. `install.ps1` and `uv` run by hand are direct, and a link you tap opens in your own browser.

## Security

- **Phones:** each has its own 256-bit key (`pair.py`; in `keys.json` and the phone's keychain). Requests and reply
  frames are AES-256-GCM sealed. A request more than 120 s off or already seen is refused; anything that fails gets a
  bare 401. `pair.py --remove <id>` cuts a phone off at once. The server listens on the network for this.
- **This-PC pages** (`/local/...`): loopback caller, loopback host name, no `Origin` header, and Fixer's local key
  (`X-Fixer-Key`, required once the frozen recovery code supports it). Otherwise 404.
- **Local engines:** Basalt, ComfyUI and the browser service each get a new random key at every start, never on a
  command line. The server proves the chat and picture engines refuse outsiders, or stops them. `comfy_guard.py` also
  rejects any request not addressed to ComfyUI's loopback name.
- **At rest:** settings, styles, pairing keys and the log are sealed with Windows DPAPI. Models, add-ons, skills and job
  files sit in randomly named folders inside folders that cannot be listed. Program code and chat model names are not
  covered. This stops commands and browsing, not a program written to get in under the owner's account.
- **Chat records** (messages, look-ups, lines, working notes) are AES-256-GCM sealed in `self\memory\`, one key and one
  folder for each mode. The keys are made on the phone and never written here; they are in memory while the chat engine
  runs. Without the key a record is not read or written. Not protected: a program running under the owner's Windows
  account can read Fixer's memory while it runs (see `process_lock`), or open the pairing keys, pose as Fixer and be sent a key. Such a
  program can also see which chat ids share a mode, and the sizes and times of the files. Windows' page file can hold
  pieces of a chat. An erased file's old bytes can stay on the drive, still sealed.
- **Memory** (`process_lock` in `local.json`, 0; read at the start): 1 = the server closes its process, so other programs of the same
  Windows account cannot open the process to read its memory. `fixerctl.py status` then shows `"closed": true`. This narrows the way in,
  it does not shut it: **the server's threads stay open**, and a program that takes one over can run code inside the server and read
  the memory. Also not stopped: an administrator, a driver, a program written to copy the handle of the launcher that started it, or one
  that poses as Fixer. The chat engine, ComfyUI, the picture helper, the browser and the voice program stay open. Needs
  `deploy --kernel` first: an older recovery code stops a closed server only by force.
- `fixerctl.py private` checks this from outside. `fixerctl.py open-up` (Fixer stopped) opens everything for repair; the
  next start closes it. Folders are closed only when the recovery code can reopen them (`deploy --kernel`, `restart`).
- **The casebook** (`book-a.fxm`, `book-b.fxm`: two copies, written in turn) is sealed the same way in the mode's folder: entries, lines with
  who said them, their chat and message, and what the last 30 days changed. In every mode but Default a line is erased from both
  copies with the chat it came from, also when that chat's record ages out. If the key did not come with the deletion, a print of the
  chat waits in the list and the lines go before the book is next read. In a chat that has read nothing from outside a detail may go
  into a web search; in one that has, the lines read in that answer are held back, the index is not. The phone's screen (op `casebook`)
  sees and changes the book of the mode it is in, with that mode's key; what is removed there can be undone as in a chat. With "Save
  Automatically" on, the chat model also picks from a quiet chat's lines what belongs in the book. Until it goes in, such a pick is a mark in
  that chat's sealed record and nowhere else. It goes in under the chat's next answer, which shows it with its number.
- **Never deploy a checkout without this sealing over a sealed install** without `open-up` first.
