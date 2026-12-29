"""The settings of this install, for the chat to read and change (12-25): a hand (fixer_hands.py) with one tool, `settings`.

One table, `ROWS`: every number, switch and choice the server reads from local.json, under the name the app shows or one like
it. To these come, at the time of asking, the settings of the chat model, which model answers in this mode, the voice, the
skills' options and the tray's two switches: their own places hold them, this module only calls those.

An ordinary setting changes at once on the owner's words. A deep one always asks: what can lock him out, open something that
is closed, erase what can't be brought back, or change the model of a sealed mode. The switches of the yes book are read here
and never written: only what he types himself turns them (fixer_yes.owner_said). Whether Fixer may update itself goes along in
the question of an install when it is off (updating).

Every change is kept, sealed, in self/knobs.json: who, when, the value before and after. A mode sees its own changes and
those of the ordinary one. A change the chat model reads as it starts stays "untried" until an answer came from an engine
that started after it; when the engine doesn't start, those go back (on_start_failed).

What is left out, and why, is in LEFT_OUT; knobs_test.py compares both lists with the code.

Standard library only."""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import time
import urllib.parse

import brain_agent
import fixer_secure as sec
import fixer_self as fs
import fixer_update as fu
import fixer_yes

NAMES, DOES = ("settings",), ("set",)
OUTSIDE = False                                          # his yes here brings no words from outside into the chat
SERVER = None                                            # fixer_desktop._HandsEnv, for what happens outside an answer
IMPORTED = "a settings file"                              # who, when fixerctl.py took one in
KEEP = 200                                               # changes in the history
DEFAULT = "default"                                      # the ordinary mode (brain_memory.DEFAULT)


class Trouble(RuntimeError):
    """Said to the chat model as it is."""


OFF_IS_HIS = "Only you can turn the VPN off, in Settings."             # 12-27: said to the owner as it is


# ---------------------------------------------------------------- the table

class Row:
    """`kind`: switch, int, num, text (`lo` is then the pattern it has to match) or choice (`lo`: {value: shown}).
    `when`: "" at once, "model" the chat model's next start, "pictures" the picture engine's, "restart" Fixer's.
    `deep`: why it always asks ("" = it doesn't)."""

    def __init__(self, key, label, default, kind="switch", lo=None, hi=None, what="", when="", deep="", adult=False, group="", where="local"):
        self.key, self.label, self.default, self.kind, self.lo, self.hi = key, label, default, kind, lo, hi
        self.what, self.when, self.deep, self.adult, self.group, self.where = what, when, deep, adult, group, where


S, I, N, T = "switch", "int", "num", "text"
_LIST = r"[a-z0-9 .,_-]{2,300}"
_TABLE = {
    "Loading and Memory of the Computer": (
        Row("load_on_pick", "Load When Picked", 0, S, what="a mode's model loads as soon as the mode is picked in the app"),
        Row("leave_free_minutes", "Free After Leaving", 5, N, 0, 1440, "minutes until the computer frees itself; 0 is never. The app's own choice goes before it"),
        Row("leave_chat_minutes", "Keep Chat Model After Leaving", 0, N, 0, 1440, "minutes the chat model stays loaded after that"),
        Row("engine_sleep", "Sleep Instead of Unload", 1, S, what="the chat model waits in memory while a picture is made"),
        Row("engine_sleep_keep_ram", "Keep Memory While Asleep", 0, S, what="faster back from sleep, about 14 GB of memory stay taken", when="model"),
        Row("local_engine", "Use Local Engine Build", 1, S, what="an engine built on this computer goes before the official one", when="model"),
        Row("brain_slots", "Conversations Held by the Engine", 2, I, 1, 2, "2 keeps the chat's place while a picture prompt is written", "model"),
        Row("glimmer_spec", "Drafting (Glimmer)", 16, I, 0, 64, "words drafted ahead, for speed; 0 is off", "model"),
        Row("glimmer_spare_mib", "Card Kept Free (Glimmer)", 300, I, 0, 8192, "MB of the graphics card", "model"),
        Row("glimmer_share_gb", "Largest Model Beside Pictures", 13.6, N, 4, 16, "GB; a larger model leaves the card while a picture is made"),
        Row("basalt_hold", "Hold the Pictures' Share", 0, S, what="the chat model leaves room for pictures from its start on", when="model"),
        Row("basalt_lend_mib", "Card Lent to Pictures", 8192, I, 1024, 15000, "MB"),
        Row("basalt_lend_video_mib", "Card Lent to Videos", 9216, I, 1024, 15000, "MB"),
        Row("basalt_back_s", "Wait Before Coming Back", 120, I, 1, 1800, "seconds the chat model waits for the card after a job"),
        Row("glimmer_wait_s", "Wait for the Card", 90, I, 0, 1800, "seconds a chat waits for a picture that has the card"),
        Row("full_card_free_mib", "Free Card for Drafting", 14880, I, 8000, 16384, "MB that must be free for drafting to be used"),
        Row("memory_spare_gb", "Memory Left Over", 4, N, 0, 32, "GB kept free when a model is copied into memory"),
        Row("memory_fill_s", "Time to Copy into Memory", 180, I, 10, 1800, "seconds at most"),
        Row("memory_start_s", "Time to Start from Memory", 60, I, 10, 600, "seconds at most"),
        Row("memory_back_s", "Pause Before Coming Back from Memory", 1, N, 1, 600, "seconds"),
        Row("ubuntu", "Ubuntu Name", "Ubuntu", T, r"[A-Za-z0-9._-]{1,60}", what="the Linux a model runs from memory in", when="model"),
        Row("model_load_gb_s", "Disk Speed", 0.45, N, 0.05, 20, "GB a second, for the time shown while a model loads"),
        Row("memory_fill_gb_s", "Copy Speed", 0.52, N, 0.05, 40, "GB a second, for the time shown"),
    ),
    "Long Chats": (
        Row("chat_record", "Keep the Whole Chat", 1, S, what="this computer keeps each chat, so nothing the app leaves out is lost"),
        Row("roleplay", "Roleplay", 1, S, what="a chat can be with a character"),
        Row("chat_lines", "Summaries of Long Chats", 1, S, what="old parts of a long chat are kept as short lines"),
        Row("keep_long_chats_whole", "Never Shorten Early", 0, S, what="a long chat is only shortened when it is full"),
        Row("record_days", "Days Chats Are Kept", 30, N, 1, 3650, "a chat not used that long loses its record on this computer", deep="shorter erases records for good"),
        Row("record_chats", "Chats Held in Memory", 40, I, 1, 1000),
        Row("record_mb", "Longest Chat Held", 4, N, 0.5, 100, "million characters"),
        Row("record_total_mb", "All Chats Held", 60, N, 1, 1000, "million characters together"),
        Row("chat_most_tokens", "Most Tokens Sent", 0, I, 0, 1000000, "0 is as many as fit"),
        Row("chat_history_chars", "Characters the App Sends", 0, I, 0, 10000000, "0 is automatic"),
        Row("chat_step_tokens", "Room Made When Full", 12000, I, 500, 200000, "tokens"),
        Row("trim_spare_tokens", "Shorten Before Full", 24000, I, 0, 200000, "tokens"),
        Row("trim_keep_tokens", "Kept Word for Word", 20000, I, 1000, 200000, "tokens of the newest messages"),
        Row("trim_cold_tokens", "Shorten When Read Again", 80000, I, 1000, 1000000, "tokens a chat must have"),
        Row("summary_chars", "Length of the Summary", 24000, I, 1000, 200000, "characters"),
        Row("rules_chars", "Length of Standing Requests", 4000, I, 200, 50000, "characters"),
        Row("effort_keep_from", "Keep Effort From", 16000, I, 0, 1000000, "tokens from which a chat isn't read again for another effort"),
        Row("think_most_off", "Thinking Limit, Off", 1, I, 1, 100000, "tokens, inside a chat that began at a higher effort"),
        Row("think_most_low", "Thinking Limit, Low", 2048, I, 1, 100000, "tokens, the same"),
        Row("think_most_medium", "Thinking Limit, Medium", 8192, I, 1, 100000, "tokens, the same"),
        Row("think_most_high", "Thinking Limit, High", 10240, I, 1, 100000, "tokens, the same"),
        Row("opening_chars", "Held Before Showing", 200, I, 0, 5000, "characters of an answer held back first; 0 is none"),
        Row("opening_s", "Held at Most", 1.5, N, 0, 30, "seconds"),
    ),
    "Notes and Memory": (
        Row("casebook", "Notes on This Computer", 1, S, what="notes made from chats, read back when they matter"),
        Row("casebook_file_most", "Notes Filed per Chat", 3, I, 0, 50, "0 files none by itself"),
        Row("casebook_undo_days", "Days Old Notes Are Kept", 30, N, 1, 3650, deep="shorter erases what undo needs"),
        Row("casebook_index_chars", "Length of the Notes' List", 12000, I, 500, 100000, "characters"),
        Row("memory_search_ask", "Ask Before Searching with Memories", 1, S, what="a web search that would carry something from memory asks first", deep="it keeps memories off the web"),
        Row("file_quiet_minutes", "Quiet Before Filing", 3, N, 0, 600, "minutes"),
        Row("file_piece_tokens", "Read at Once for Filing", 6000, I, 500, 50000, "tokens"),
        Row("file_wait_s", "Wait for Filing", 90, I, 0, 1800, "seconds"),
        Row("file_hold_s", "Filing After Leaving", 120, I, 0, 1800, "seconds"),
    ),
    "Pictures": (
        Row("workflows", "Saved Workflows", 0, S, what="workflow files of mine can be run from a chat"),
        Row("face_strength", "Sharpen Faces Strength", 0.4, N, 0, 1),
        Row("face_max", "Faces Sharpened", 3, I, 0, 20, "at most, in one picture"),
        Row("edit_face_swap", "Keep Faces When People Move", 1, I, 0, 1, "1 puts the face from the photo back after a new pose"),
        Row("keep_threshold", "Small Edits: Change Needed", 24, N, 4, 120, "how different a spot must be to be taken from the edit"),
        Row("keep_max_share", "Small Edits: Largest Area", 0.45, N, 0, 1, "of the picture; above this the whole edit is used"),
        Row("keep_longest", "Small Edits: Longest Side", 3072, I, 1024, 8192, "pixels"),
        Row("face_small", "Small Face", 0.16, N, 0.02, 1, "of the picture's height; larger ones are left as they are"),
        Row("look_legs", "Auto-Fix Tries", 3, I, 0, 10, "looks at a finished picture for one message"),
        Row("angle_strength", "Camera Angle Strength", 1.0, N, 0, 1.5),
        Row("auto_order_picks", "Order Picked Words", 1, S, what="picked styles are put in the order the model reads best"),
        Row("lora_cap", "Add-Ons per Picture", 10, I, 0, 12, "at most"),
        Row("macro_strength_budget", "Add-On Strength Together", 1.6, N, 0, 10, "0 is no limit"),
        Row("qwen21_edit_resolution", "Edit Size", 1024, I, 512, 2048, "Qwen-Image 2.1, in pixels"),
        Row("qwen21_explicit_strength", "18+ Add-On Strength", 1.0, N, 0, 2, adult=True),
        Row("qwen21_te", "Text Reader File", "", T, r"[A-Za-z0-9._-]{0,150}", what="Qwen-Image 2.1; empty is the usual one"),
        Row("qwen_edit", "Qwen Photo Edits", 0, S, what="Qwen-Image-Edit for changes to a photo", when="restart"),
        Row("aio_version", "Edit Model Version", "v23", "choice", {"v23": "v23", "v19": "v19"}),
        Row("krea2_precision", "Krea 2 Format", "int8", "choice", {"int8": "int8", "nvfp4": "nvfp4", "fp8": "fp8"}),
        Row("paint_whole", "Whole Photo When Painting", 0, S, what="the editor also sees the whole photo"),
        Row("upscale_longest", "Upscale Size", 8192, I, 256, 32768, "pixels, the longest side"),
        Row("upscale_input_mp", "Upscale Reads", 50, I, 1, 200, "megapixels of the photo at most"),
        Row("pictures_keep_ram", "Keep Picture Models", 1, S, what="they stay in memory between pictures"),
        Row("pictures_keep_after_leave", "Keep Picture Models After Leaving", 0, S),
        Row("pictures_spare_gb", "Memory Left Beside Pictures", 4, N, 0, 32, "GB"),
        Row("picture_ram_gb", "Memory a Picture Needs", 0, N, 0, 64, "GB; with less free the chat model makes room; 0 is off"),
        Row("warm_pictures", "Warm Up Pictures", 0, S, what="the last picture model is loaded after the chat model"),
        Row("comfy_reserve_gb", "Card Kept Free by Pictures", 1.5, N, 0, 14, "GB", "pictures"),
        Row("comfy_cache_active_gb", "Memory Free While Drawing", 3.0, N, 0, 48, "GB", "pictures"),
        Row("comfy_cache_inactive_gb", "Memory Free Between Pictures", 6.0, N, 0, 48, "GB", "pictures"),
        Row("queue_max", "Longest Queue", 30, I, 1, 500, "jobs waiting"),
        Row("keep_minutes", "Finished Jobs Kept", 30, N, 1, 10080, "minutes the computer keeps one for the app"),
        Row("carry_minutes", "Auto-Fix Waits", 30, N, 1, 1440, "minutes for the app to bring a picture back"),
        Row("carry_wait_s", "Auto-Fix Waits for the Model", 300, I, 10, 3600, "seconds"),
    ),
    "Picture Prompts": (
        Row("enhance_wait_s", "Wait for Enhance Prompt", 240, I, 5, 1800, "seconds"),
        Row("enhance_detailed_words", "Already Detailed From", 40, I, 1, 1000, "words"),
        Row("enhance_list_words", "Word List From", 25, I, 1, 1000, "words"),
        Row("sdxl_prompt_words", "Longest SDXL Prompt", 55, I, 5, 500, "words"),
        Row("describe_temp", "Describe Photo Creativity", 0.3, N, 0, 2),
        Row("describe_max_tokens", "Describe Photo Length", 1100, I, 50, 8000, "tokens"),
        Row("describe_image_px", "Describe Photo Size", 1280, I, 256, 2048, "pixels the model sees"),
        Row("look_image_px", "Checked Picture Size", 1024, I, 256, 2048, "pixels the model sees"),
        Row("macro_temp", "Macro Creativity", 0.4, N, 0, 2, "0.6 for suggested ones unless set"),
        Row("macro_max_tokens", "Macro Length", 1200, I, 100, 8000, "tokens"),
        Row("macro_rec_max_tokens", "Suggested Macros Length", 1600, I, 100, 8000, "tokens"),
        Row("macro_lora_catalog", "Macros Know the Add-Ons", 1, S),
        Row("macro_lora_cap", "Add-Ons Shown to Macros", 64, I, 0, 500),
    ),
    "Videos": (
        Row("video_max_seconds", "Longest Video", 30, I, 5, 120, "seconds"),
        Row("video_ram_gb", "Memory a Video Needs", 42, N, 0, 64, "GB; with less free the chat model leaves"),
        Row("video_raw_frames", "Plain Video Frames", 1, S, what="frames come back without packing, which is faster"),
        Row("gpu_video", "Videos on the Graphics Card", 1, S, what="reading and packing videos; off uses the processor"),
    ),
    "Speaking": (
        Row("voice_card_gb", "Card for Making a Voice", 8, N, 1, 16, "GB"),
        Row("voice_threads", "Processor Threads for Speaking", 8, I, 1, 32, "at the speaker's next start"),
    ),
    "Web": (
        Row("vpn", "Use VPN", 0, S, what="Fixer's own internet use goes through the VPN"),        # 12-27: the chat can only turn it on
        Row("vpn_region", "VPN Region", "auto", T, r"[a-z0-9_-]{2,40}", what="auto or a region's name"),
        Row("vpn_idle_minutes", "VPN Rests After", 5, N, 1, 240, "minutes without use"),
        Row("search_url_vpn", "VPN Search Server", "", T, r"(?:https?://[A-Za-z0-9.\-\[\]:]{1,200}(?:/[A-Za-z0-9._~/-]{0,200})?)?", what="where searches go while the VPN is on: a home IP address", deep="every search is sent there"),
        Row("search_door_port", "VPN Search Port", 8767, I, 1024, 65535),
        Row("search_engines", "Search Engines", "google cse,yahoo,yandex", T, _LIST, what="names with commas between"),
        Row("image_engines", "Picture Search Engines", "bing images,yandex images,pinterest,flickr,openverse,wikicommons.images,naver images,brave.images", T, _LIST, what="names with commas between"),
        Row("hunt_s", "Picture Search Time", 240, I, 10, 3600, "seconds inside an answer"),
        Row("hunt_long_s", "Long Picture Search Time", 7200, I, 60, 86400, "seconds, beside the chat"),
        Row("fetch_ask_bytes", "Download Asks From", 5000000000, I, 1000000, 10 ** 13, "bytes", deep="it is what asks before a large download"),
        Row("fetch_inline_bytes", "Download Inside an Answer", 52428800, I, 0, 10 ** 10, "bytes; a larger one goes on beside the chat"),
        Row("fetch_tries", "Download Tries", 30, I, 0, 1000),
        Row("fetch_wait", "Download Pause", 1, N, 0, 60, "times the usual pause between tries"),
        Row("fetch_media_hours", "Hours Fetched Media Is Kept", 24, N, 1, 8760, "a picture, video or sound file that was put nowhere", deep="shorter erases downloads sooner"),
        Row("fetch_keep_days", "Days Downloads Are Kept", 30, N, 1, 3650, "any other file that was put nowhere", deep="shorter erases downloads sooner"),
        Row("page_idle_min", "Keep a Page Open", 15, N, 1, 240, "minutes a page a chat works on stays open unused"),
        Row("page_open_most", "Open Pages", 3, I, 1, 10, "chats that may have a page open at once"),
        Row("page_step_s", "Time for a Step on a Page", 15, N, 2, 60, "seconds at most"),
        Row("search_url", "Search Server", "", T, r"(?:https?://[A-Za-z0-9.\-\[\]:]{1,200}(?:/[A-Za-z0-9._~/-]{0,200})?)?", what="where searches go", when="restart", deep="every search is sent there"),
        Row("away_url", "Away Address", "", T, r"(?:https://[A-Za-z0-9.\-]{1,200}(?::[0-9]{1,5})?/?)?", what="where a phone paired from now on finds this computer away from home", deep="a wrong one locks new phones out"),
    ),
    "Coding and Work": (
        Row("hands", "Downloads and Settings in Chat", 1, S, what="fetching, putting in place and this very tool", deep="off, the chat can't turn it on again"),
        Row("chat_agent", "Tools in Chat", 1, S, what="off, the chat has no tools at all", deep="off, the chat can't turn it on again"),
        Row("code_projects", "Code Projects", 1, S),
        Row("run_code", "Run Code", 1, S),
        Row("code_sessions", "Work That Goes On by Itself", 1, S),
        Row("look_before_edit", "Look Before Editing a Photo", 1, S),
        Row("run_minutes", "Longest Run", 5, N, 0.1, 240, "minutes"),
        Row("run_memory_gb", "Memory for a Run", 2, N, 0.25, 32, "GB"),
        Row("run_disk_mb", "Disk for a Run", 1024, I, 16, 100000, "MB"),
        Row("code_parts", "Parts of a Change to Itself", 16, I, 1, 200, "in one answer"),
        Row("code_minutes", "Time for a Change to Itself", 45, N, 1, 600, "minutes"),
        Row("self_tries", "Tries at a Change to Itself", 3, I, 1, 10, "in all, when one does not stay; one yes covers them", deep="one yes then covers more installs"),
        Row("work_hours", "Longest Work", 4, N, 0.1, 72, "hours"),
        Row("work_tries", "Tries per Step", 5, I, 1, 50),
        Row("work_stretches", "Rounds per Step", 4, I, 1, 50),
        Row("work_step_minutes", "Time per Step", 25, N, 1, 600, "minutes"),
        Row("work_wait_minutes", "Wait for the Model", 30, N, 1, 600, "minutes"),
        Row("work_restart_s", "Pause Before Trying Again", 60, I, 1, 3600, "seconds"),
        Row("work_after_chat_s", "Pause After a Chat", 3, N, 0, 600, "seconds"),
    ),
    "Video Scans": (
        Row("scan_max_videos", "Videos per Scan", 25, I, 1, 100, "at most"),
        Row("scan_max_seconds", "Longest Video Scanned", 10800, I, 60, 86400, "seconds"),
        Row("scan_max_mb", "Largest Video Scanned", 4000, I, 50, 100000, "MB"),
        Row("scan_height", "Scan Quality", 720, "choice", {720: "720", 1080: "1080", 1440: "1440", 2160: "2160"}),
        Row("scan_height_find", "Scan Quality When Searching", 1080, "choice", {720: "720", 1080: "1080", 1440: "1440", 2160: "2160"}),
        Row("scan_keep_minutes", "Finished Scans Kept", 360, N, 1, 10080, "minutes"),
        Row("scan_remember", "Scans Learn", 0, S, what="what was found is used for the next scan; it made results worse when measured"),
        Row("scan_verify", "Check Finds", 1, S, what="the chat model looks at each find"),
        Row("scan_lookalikes", "Look for Look-Alikes", 1, S, what="things easily mistaken for it are told apart"),
        Row("scan_thumbs_per_video", "Pictures per Video", 80, I, 1, 1000, "in the report"),
        Row("scan_thumb_px", "Report Picture Size", 360, I, 64, 1080, "pixels"),
        Row("scan_choose_cap", "Videos to Choose From", 30, I, 1, 200),
    ),
}
_FINE = (                                                # (key, label, default, kind, lowest, highest, what)
    ("scan_box_threshold", "Find Score", 0.30, N, 0, 1, "lower finds more and is wrong more often"),
    ("scan_text_threshold", "Word Score", 0.25, N, 0, 1, "how well a find must fit the word"),
    ("scan_maybe_threshold", "Closer Look From", 0.2, N, 0, 1, "score of a faint find; 0 is off"),
    ("scan_maybes_per_frame", "Closer Looks per Frame", 3, I, 0, 20, ""),
    ("scan_sure_score", "Sure From", 0.4, N, 0, 1, "score from which no finer look is taken; 0 always looks"),
    ("scan_survey_s", "First Look Every", 1.0, N, 0.1, 60, "seconds"),
    ("scan_survey_max_s", "First Look Every, at Most", 4, N, 0.1, 60, "seconds, in a long video"),
    ("scan_looks_budget", "Looks per Video", 600, I, 50, 10000, ""),
    ("scan_looks_total", "Looks per Scan", 2400, I, 50, 100000, ""),
    ("scan_whole_px", "Frame Size", 640, I, 256, 2160, "pixels, for the first look"),
    ("scan_tiles", "Tiles per Side", 2, I, 1, 6, "for the zoomed look"),
    ("scan_tiles_always", "Tiles Always", 1, S, None, None, "zoom in also where the thing sits on something larger"),
    ("scan_follow", "Follow a Find", 1, S, None, None, "close looks begin where it was last seen"),
    ("scan_deep", "Zoomed Search", -1, "choice", {-1: "When Needed", 0: "Never", 1: "Always"}, None, ""),
    ("scan_deep_under", "Zoomed Search Under", 3, I, 0, 100, "finds"),
    ("scan_deep_auto", "Zoomed Search Without Limit", 0, S, None, None, ""),
    ("scan_deep_share", "Zoomed Search Time", 0.06, N, 0, 2, "of the video's length"),
    ("scan_focus_on", "Close Looks", -1, "choice", {-1: "For a Moment", 0: "Never", 1: "Always"}, None, ""),
    ("scan_focus_all", "Close Looks Everywhere", 0, S, None, None, "around every find, not only where something changes"),
    ("scan_focus_s", "Close Look Span", 2.0, N, 0.1, 30, "seconds either side"),
    ("scan_focus_change_s", "Close Look Span at a Change", 1.0, N, 0.1, 30, "seconds either side"),
    ("scan_focus_cap", "Close Looks at Most", 600, I, 10, 10000, ""),
    ("scan_move", "Counts as Moved", 0.12, N, 0, 1, "of the picture"),
    ("scan_gap_s", "One Stretch Across", 2.0, N, 0, 60, "seconds between finds"),
    ("scan_scene_threshold", "New Scene From", 27, N, 1, 100, "difference between two frames"),
    ("scan_motion_medium", "Some Motion", 0.006, N, 0, 1, ""),
    ("scan_motion_high", "Much Motion", 0.02, N, 0, 1, ""),
    ("scan_motion_spike", "Sudden Motion", 3.0, N, 1, 50, "times the usual"),
    ("scan_medium_pct", "Some Motion, Share", 50, N, 0, 100, "percent of the frames below it"),
    ("scan_high_pct", "Much Motion, Share", 90, N, 0, 100, "percent of the frames below it"),
    ("scan_brain_share", "Time for the Chat Model", 0.05, N, 0, 2, "of the video's length"),
    ("scan_moments_min_s", "Time for Moments", 30, N, 0, 3600, "seconds at least"),
    ("scan_verify_min_s", "Time for Checking", 15, N, 0, 3600, "seconds at least"),
    ("scan_verify_per_stretch", "Checks per Stretch", 3, I, 1, 20, ""),
    ("scan_verify_cap", "Checks per Video", 16, I, 0, 500, ""),
    ("scan_verify_strict", "Strict Check", 1, S, None, None, "a doubtful find is left out"),
    ("scan_event_checks", "Checks for a Moment", 10, I, 1, 200, ""),
    ("scan_strip_cell", "Strip Picture Size", 384, I, 128, 1024, "pixels of each frame the chat model sees"),
    ("scan_label_frames", "Frames Labelled", 40, I, 1, 500, ""),
    ("scan_list_cap", "Videos Listed", 500, I, 1, 5000, "of a channel"),
    ("scan_date_cap", "Dates Looked Up", 60, I, 0, 500, ""),
    ("scan_discover_videos", "Videos When Discovering", 3, I, 1, 100, ""),
    ("scan_discover_per_search", "Results per Search", 8, I, 4, 50, "when discovering"),
    ("scan_discover_survey_s", "First Look When Discovering", 2.0, N, 0.1, 60, "seconds"),
    ("scan_discover_focus", "Close Looks When Discovering", 0, "choice", {-1: "For a Moment", 0: "Never", 1: "Always"}, None, ""),
)
_TABLE["Video Scans, Fine Tuning"] = (
    Row("scan_detector_repo", "Object Finder", "IDEA-Research/grounding-dino-base", T, r"[A-Za-z0-9._-]{1,96}/[A-Za-z0-9._-]{1,96}",
        what="the Hugging Face model that finds things", deep="another maker's model is downloaded and run"),
    *(Row(*r) for r in _FINE))
_TABLE["Protection and Starting"] = (
    Row("process_lock", "Process Lock", 0, S, what="other programs can't open Fixer while it runs", when="restart", deep="off, it is open to other programs"),)
ROWS = {}
for _g, _rows in _TABLE.items():
    for _r in _rows:
        _r.group, ROWS[_r.key] = _g, _r

# Read from local.json by some code and not in the table.
LEFT_OUT = {
    "brain_moe_budget_gb": "the engine before this one", "brain_moe_cache_mib": "the engine before this one", "brain_projector_on_card": "the engine before this one",
    "brain_threads": "the engine before this one", "brain_ubatch": "the engine before this one", "brain_ncmoe": "the engine before this one",
    "brain_mtp": "the engine before this one", "brain_opts": "the engine before this one", "brain_pins": "the engine before this one",
    "glimmer_ctx": "Conversation Memory of the model is this", "describe_system_extra": "a text of his",
    "qwen21_explicit_lora": "the name of an add-on", "qwen21_explicit_repo": "the name of an add-on",
    "trial_makers": "a test's switch", "blind_test": "a test's switch", "blind_idle_s": "a test's timing",
}
IN_APP = ("Think", "Enhance Prompt", "Match Prompt", "Sharpen Faces", "Picture Model", "Auto-Fix Pictures", "Exact Wording", "Ask Before Making",
          "Choose Videos", "Use in Chats", "Save Automatically", "18+", "Keep Songs When Erasing", "Free Up Computer")
IN_TRAY = ("Start with Windows",)
GROUPS = ("Chat Model", "Added Picture Models", "Modes", "Voice and Skills", *[g for g in _TABLE if g != "Protection and Starting"], "Protection and Starting", "Questions")
BRIEF = {"Added Picture Models", "Video Scans, Fine Tuning", "Long Chats", "Picture Prompts", "Loading and Memory of the Computer"}      # in the whole list: how many, not which


# ---------------------------------------------------------------- the settings kept elsewhere

INSTALL = Row("install", "Fixer May Update Itself", 0, S, what="changes to its own code can be installed from the chat", deep="it lets the chat change Fixer",
              group="Protection and Starting", where="install")


def updating() -> dict:
    """The part of a question that turns that switch on (fixer_self.py)."""
    return {"do": "set", "path": INSTALL.key, "label": INSTALL.label, "value": 1, "undo": "", "shown": "Off → On"}


def _of_model(env, ident: str = "") -> list[Row]:
    """Effort, Conversation Memory and the sampling of one chat model, as its page in the app names them."""
    m = env.model(ident)
    if not m:
        return []
    out = [Row("effort", "Effort", None, "choice", dict(m["efforts"]), what="the model's usual level; the app sends its own with each message"),
           Row("start.context", "Conversation Memory", None, I, *m["ranges"]["context"][:2], "tokens", "model")]
    for block, tail in (("thinking", ""), ("not_thinking", ", Not Thinking"), ("roleplay", ", Roleplay")):
        if block != "not_thinking" or m["not_thinking"]:
            for k, label in m["sampling"].items():
                lo, hi, kind = m["ranges"][k]
                out.append(Row(f"{block}.{k}", label + tail, None, I if kind is int else N, lo, hi))
    for r in out:
        r.where, r.group, r.key = "model", "Chat Model", f"model:{m['id']}:{r.key}"
        if ident:
            r.label = f"{m['name']}: {r.label}"
    return out


def _of_pictures(env) -> list[Row]:
    """Steps, guidance, sampler and schedule of each picture model he added. Unset is its family's."""
    out = []
    for m in env.picture_models():
        for key, label, kind, lo, hi in (("steps", "Steps", I, *m["numbers"]["steps"]), ("cfg", "Guidance", N, *m["numbers"]["cfg"]),
                                         ("sampler", "Sampler", "choice", {x: x for x in m["samplers"]}, None),
                                         ("scheduler", "Schedule", "choice", {x: x for x in m["schedules"]}, None)):
            out.append(Row(f"picture:{m['id']}:{key}", f"{m['name']}: {label}", m["family"][key], kind, lo, hi,
                           group="Added Picture Models", where="picture"))
    return out


def _picture(r: Row, env) -> tuple[dict, str]:
    """The added model a row is about, and which of its settings."""
    ident, key = r.key[8:].rsplit(":", 1)
    m = next((m for m in env.picture_models() if m["id"] == ident), None)
    if m is None:
        raise Trouble("that setting isn't there any more")
    return m, key


def _rows(env, mode: str) -> list[Row]:
    """Everything a chat of this mode may see, in the order of the groups. What can't be reached just now is left out."""
    out = []

    def add(get):
        try:
            out.extend(get())
        except Exception as e:                           # noqa: BLE001 - one place that fails never hides the others
            fu._log("a part of the settings can't be read: " + type(e).__name__)
    add(lambda: _of_model(env))
    add(lambda: _of_pictures(env))
    add(lambda: [Row("slot:" + s["name"], f"{s['name']} Model", None, "choice", env.chat_models(), what="the chat model that answers in this mode",
                     deep="it is a sealed mode" if s["sealed"] else "", group="Modes", where="slot") for s in env.modes(mode)])
    add(lambda: [Row("voice", "Voice", None, "choice", v, what="the voice that reads aloud", group="Voice and Skills", where="voice")] if (v := env.voices()) else [])
    skills = (("suggest", "Suggest in Chat", 1, "a fitting skill is suggested", ""), ("auto_update", "Automatic Updates", 0, "added skills update themselves", ""),
              ("warnings", "Allow Skills with Warnings", 0, "skills the check had doubts about can be added", "it lets doubtful ones in"))
    add(lambda: [Row("skills." + k, label, d, S, what=w, deep=deep, group="Voice and Skills", where="skills") for k, label, d, w, deep in skills])
    out += [r for r in ROWS.values() if not r.adult or env.adult()]
    out += [INSTALL,
            Row("on_at_login", "Turn On Automatically", 1, S, what="Fixer turns on with its tray icon, from the next sign-in", deep="off, it isn't there after a restart",
                group="Protection and Starting", where="tray")]
    return out


def _own(r: Row, env):
    """What was set on purpose, None = nothing (the default counts)."""
    if r.where == "local":
        return env.local().get(r.key)
    if r.where == "model":
        ident, key = r.key[6:].rsplit(":", 1)
        return env.model(ident)["own"].get(key)
    if r.where == "picture":
        m, key = _picture(r, env)
        return m["own"].get(key)
    return _now(r, env)


def _now(r: Row, env):
    if r.key == "vpn":                                   # its mark counts too, whatever local.json says
        return 1.0 if env.vpn_is_on() else 0
    if r.where == "local":
        v = env.local().get(r.key, os.environ.get("FIXER_" + r.key.upper()))
        if v in (None, ""):
            return r.default
        try:
            return str(v) if r.kind == T or r.kind == "choice" and isinstance(r.default, str) else float(v)
        except (TypeError, ValueError):
            return r.default                             # as _tune does
    if r.where == "model":
        ident, key = r.key[6:].rsplit(":", 1)
        return env.model(ident)["now"].get(key)
    if r.where == "picture":
        m, key = _picture(r, env)
        return m["now"][key]
    if r.where == "slot":
        return env.slot_model(r.key[5:])
    if r.where == "voice":
        return env.voice()
    if r.where == "skills":
        return env.skill_options()[r.key[7:]]
    if r.where == "install":
        return fs.may_install()
    return _tray().get("on_at_login", True)


def _write(r: Row, v, env) -> None:
    """`v` None: the default again."""
    if r.where == "local":
        def how(d):
            d.pop(r.key, None) if v is None else d.update({r.key: v})
        env.change_local(how)
    elif r.where == "model":
        ident, key = r.key[6:].rsplit(":", 1)
        env.set_model(ident, key, v)
    elif r.where == "picture":
        m, key = _picture(r, env)
        env.set_picture(m["file"], key, v)
    elif r.where == "slot":
        env.point(r.key[5:], v)
    elif r.where == "voice":
        env.use_voice(v)
    elif r.where == "skills":
        env.set_skill_option(r.key[7:], bool(v))
    elif r.where == "install":
        fs.set_install(bool(v))
    else:
        p = fu.ROOT / "tray.json"
        new = p.with_name("tray.json.new")
        new.write_text(json.dumps({**_tray(), "on_at_login": bool(v)}, indent=2), encoding="utf-8")
        os.replace(new, p)


def _tray() -> dict:
    try:
        d = json.loads((fu.ROOT / "tray.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- values, in words and out of them

ON = {"on", "yes", "true", "1", "enable", "enabled"}
OFF = {"off", "no", "false", "0", "disable", "disabled"}


def _shown(r: Row, v) -> str:
    if v is None:
        return "Default"
    if r.kind == S:
        return "On" if float(v) >= 1 else "Off"
    if r.kind == "choice":
        return str(r.lo.get(v, v)).removeprefix("basalt/")
    if r.kind == T:
        if r.key in ("search_url", "search_url_vpn", "away_url") and "@" in str(v):       # one written by hand may carry a password
            u = urllib.parse.urlsplit(str(v))
            return f"{u.scheme}://{u.hostname or ''}"
        return str(v)[:300] or "None"
    return f"{int(v):,}" if float(v) == int(float(v)) else f"{float(v):g}"


def _range(r: Row) -> str:
    if r.kind == S:
        return "On or Off"
    if r.kind == "choice":
        return "one of " + ", ".join(str(x).removeprefix("basalt/") for x in list(r.lo.values())[:30])
    return "a name" if r.kind == T and "http" not in str(r.lo) else "an address" if r.kind == T else f"{_shown(r, r.lo)} to {_shown(r, r.hi)}"


def _flat(s) -> str:
    return " ".join(re.sub(r"[^a-z0-9+]+", " ", str(s).casefold()).split())


def _value(r: Row, said):
    """What is stored for his words; None = the default again. Raises when it isn't one this setting takes."""
    text = ("on" if said else "off") if isinstance(said, bool) else str(said if said is not None else "").strip()
    if text.casefold() in ("default", "automatic", "recommended") and _flat(text) not in [_flat(x) for x in (r.lo.values() if r.kind == "choice" else ())]:
        if r.where in ("local", "model", "picture"):
            return None
        if r.default is None:
            raise Trouble(f"{r.label} has no default")
        return r.default
    wrong = Trouble(f"{r.label} is {_range(r)}" + (f" ({r.what})" if r.what else ""))
    if r.kind == S:
        if text.casefold() not in ON | OFF:
            raise wrong
        return int(text.casefold() in ON)
    if r.kind == "choice":
        want = _flat(text)
        hits = [k for k, x in r.lo.items() if want in (_flat(k), _flat(x))]
        if not hits and r.where in ("slot", "voice") and want:
            hits = [k for k, x in r.lo.items() if set(want.split()) <= set(_flat(x).split())]
        if len(hits) != 1:
            raise wrong
        return hits[0]
    if r.kind == T:
        if not re.fullmatch(r.lo, text):
            raise wrong
        return text
    m = re.fullmatch(r"([-+]?[0-9][0-9,_ ]*(?:\.[0-9]+)?|[-+]?\.[0-9]+)\s*(%|[A-Za-z ]*)", text)
    v = float(re.sub(r"[,_ ]", "", m[1])) if m and m[2].strip().casefold() not in ("k", "m", "%") else math.nan
    if not r.lo <= v <= r.hi or (r.kind == I and v != int(v)):
        raise wrong
    return int(v) if v == int(v) else v


def _find(name: str, env, mode: str) -> Row:
    rows, want = _rows(env, mode), _flat(name)
    if ":" in str(name) and (ident := next((i for i, x in env.chat_models().items() if set(_flat(name.split(":", 1)[0]).split()) <= set(_flat(x).split())), None)):
        rows += _of_model(env, ident)                    # "Glimmer: Creativity"
        want = _flat(env.model(ident)["name"] + " " + name.split(":", 1)[1])
    if want in ("ask after web", "always") or want == "after web":
        raise Trouble("only what I type myself changes that: \"turn off ask after web\", \"turn on ask after web\", or \"ask again for\" and the site or folder")
    if x := next((x for x in (*IN_APP, *IN_TRAY) if _flat(x) == want and not any(_flat(r.label) == want for r in rows)), None):
        raise Trouble(f"{x} is changed in " + ("the tray menu on the computer" if x in IN_TRAY else "the app"))
    hits = [r for r in rows if want and want in (_flat(r.label), _flat(r.key))] or \
        [r for r in rows if want and set(want.split()) <= set(_flat(r.label).split())]
    if len(hits) == 1:
        return hits[0]
    near = [r.label for r in hits[:6]] or difflib.get_close_matches(str(name).title(), [r.label for r in rows], 3, 0.3)
    raise Trouble((f"\"{str(name)[:60]}\" is several settings" if hits else f"there is no setting called \"{str(name)[:60]}\"")
                  + (". Closest: " + ", ".join(near) if near else ""))


# ---------------------------------------------------------------- the history

def _file():
    return fu.SELF / "knobs.json"


def _entries() -> list[dict]:
    try:
        got = sec.load_json_object(_file()).get("changes")
    except Exception as e:                               # noqa: BLE001
        fu._log("the settings' history can't be opened: " + type(e).__name__)
        got = None
    return [x for x in got if isinstance(x, dict) and "key" in x] if isinstance(got, list) else []


def _change(how) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)

    def put(d):
        d["changes"] = how([x for x in d.get("changes") or [] if isinstance(x, dict)])[-KEEP:]
    sec.update_json(_file(), put, indent=None)


def note(key: str, label: str, old, new, shown: str, by: str, mode: str = DEFAULT, untried: str | None = None) -> None:
    """One change, kept. `untried`: the engine it was made under, for one the chat model reads as it starts."""
    global _UNTRIED
    x = {"id": os.urandom(3).hex(), "at": time.time(), "key": key, "label": label, "old": old, "new": new, "shown": shown, "by": by, "mode": mode}
    if untried is not None:
        x["untried"], _UNTRIED = untried, True
    _change(lambda all_: [*all_, x])


def imported(before: dict, after: dict) -> None:
    """fixerctl.py took in a whole local.json: what it changed, for the history. (The chat model may have to try it.)"""
    for k, r in ROWS.items():
        if r.where == "local" and before.get(k) != after.get(k):
            old, new = (r.default if d.get(k) in (None, "") else d[k] for d in (before, after))
            note(k, r.label, before.get(k), after.get(k), f"{_shown(r, old)} → {_shown(r, new)}", IMPORTED, untried="" if r.when == "model" else None)


def _visible(mode: str) -> list[dict]:
    return [x for x in _entries() if x.get("mode") in (DEFAULT, mode)]


_UNTRIED: bool | None = None                             # is any change waiting to be tried? None = not looked yet


def answered(ctx) -> None:
    """An answer has ended, so the engine runs: what it started with is tried."""
    global _UNTRIED
    if _UNTRIED is None:
        _UNTRIED = any(x.get("untried") is not None for x in _entries())
    if not _UNTRIED or not (mark := ctx.env.engine_mark()):
        return
    loaded = ctx.env.loaded()

    def tried(x):                                        # a model's own settings: only by that model
        return x.get("untried") not in (None, mark) and (not x["key"].startswith("model:") or x["key"].startswith(f"model:{loaded}:"))
    if any(tried(x) for x in _entries()):
        _change(lambda all_: [{k: v for k, v in x.items() if k != "untried"} if tried(x) else x for x in all_])
        _UNTRIED = None


def on_start_failed(settings=None) -> list[str]:
    """The chat model did not start: every setting it reads at its start that was changed and has not worked yet goes back.
    `settings`: what it was started with; its "model", when it has one, leaves the settings of other models alone. Returns a
    line for each ([] = nothing was changed, so the reason is another one)."""
    global _UNTRIED
    env = SERVER() if callable(SERVER) else SERVER
    model = settings.get("model") if isinstance(settings, dict) else None
    mine = [x for x in _entries() if x.get("untried") is not None and not (model and x["key"].startswith("model:") and not x["key"].startswith(f"model:{model}:"))]
    out, done = [], set()
    first: dict[str, dict] = {}
    for x in mine:
        first.setdefault(x["key"], x)                    # the value before the first untried change
    for key, x in first.items():
        try:
            r = ROWS.get(key) or next(r for r in _of_model(env, key[6:].rsplit(":", 1)[0]) if r.key == key)
            now = _own(r, env)
            _write(r, x["old"], env)
            shown = f"{_shown(r, now)} → {_shown(r, _now(r, env))}"
            note(key, x["label"], now, x["old"], shown, "the computer: the chat model did not start with it")
            out.append(f"{x['label']} is back: {shown}. The chat model did not start with the change.")
            done |= {y["id"] for y in mine if y["key"] == key}
        except Exception as e:                           # noqa: BLE001
            fu._log("a setting could not be put back: " + type(e).__name__)
    if done:
        _change(lambda all_: [{k: v for k, v in {**x, "undone": True}.items() if k != "untried"} if x["id"] in done else x for x in all_])
        _UNTRIED = None
    return out


# ---------------------------------------------------------------- the tool

def tools() -> list[dict]:
    _s = brain_agent._s
    return [brain_agent._fn("settings", "My settings on this computer: models, chat, memory, pictures, voice, limits, protection. list (name: a group or word), "
                            "read, set, undo (the last change, or name's last), history. Change only what I ask for. The computer asks me when a yes is "
                            "needed: never ask for it yourself.", {
                                "action": {"type": "string", "enum": ["list", "read", "set", "undo", "history"]},
                                "name": _s("as list shows it"), "value": _s("set: On, Off, a number or a name; default puts it back")}, ["action"])]


def _line(r: Row, env) -> str:
    own, now = _own(r, env) if r.where in ("local", "model", "picture") else None, _now(r, env)
    return f"- {r.label}: {_shown(r, now)}" + (" (changed)" if own is not None and (r.default is None or now != r.default) else "")


def _writer(key: str) -> str:
    """"a project in c:\\users\\sam\\documents\\comfy", for a kept "who|folder"."""
    who, _, folder = key.partition("|")
    return f"{'a project' if who.startswith('project:') else 'a chat'} in {folder}"


def _questions(mode: str) -> list[str]:
    s = fixer_yes.switches()
    out = [f"- {fixer_yes.AFTER_WEB}: {'On' if s['after_web'] else 'Off'}"]
    for kind, label in (("site", "Never Asks for Sites"), ("folder", "Never Asks for Folders"), ("run_folder", "Never Asks to Run in"),
                        ("copy_folder", "Never Asks to Copy"), ("kind", "Never Asks for")):
        mine = [w for w, m in s[kind].items() if m in (DEFAULT, mode)]
        more = len(s[kind]) - len(mine)
        if s[kind]:
            out.append(f"- {label}: " + ", ".join(mine[:20] + ([f"{more} said yes to in another place"] if more else [])))
    if mine := [w for w, m in s["writes"].items() if m in (DEFAULT, mode)]:            # "who|folder"
        more = len(s["writes"]) - len(mine)
        out.append("- Never Asks to Write in: " + ", ".join([_writer(w) for w in mine[:20]] + ([f"{more} said yes to in another place"] if more else [])))
    elif s["writes"]:
        out.append(f"- Never Asks to Write in: {len(s['writes'])} said yes to in another place")
    if mine := [w.partition("@")[0] for w, m in s["link"].items() if m == mode]:       # it counts only where it was said
        out.append("- Never Asks for Connections: " + ", ".join(mine[:20]))
    return out


def _list(want: str, env, mode: str) -> str:
    rows = _rows(env, mode)
    by = {g: [r for r in rows if r.group == g] for g in GROUPS}
    typed = "Questions (only what I type changes these)"
    if want:
        g = next((g for g in GROUPS if _flat(g) == _flat(want)), None)
        if g == "Questions":
            return "\n".join([typed, *_questions(mode)])
        hits = by[g] if g else [r for r in rows if _flat(want) in _flat(f"{r.label} {r.key} {r.group} {r.what}")]
        if not hits:
            raise Trouble("nothing with that name. The groups: " + ", ".join(g for g in GROUPS if by[g] or g == "Questions"))
        return "\n".join([g or f"With \"{want[:40]}\"", *[_line(r, env) + f", {_range(r)}" * (r.kind != "choice" or len(r.lo) < 6) + f"; {r.what}" * bool(r.what)
                                                        + "; asks first" * bool(r.deep) for r in hits[:80]]])
    L = ["SETTINGS (list with a group's name shows its ranges)"]
    for g in GROUPS:
        if g == "Questions":
            L += [typed, *_questions(mode)]
        elif by[g] and g in BRIEF:
            changed = [x for r in by[g] if (x := _line(r, env)).endswith("(changed)")]
            L += [f"{g}: {len(by[g])} settings" + ("; changed:" if changed else ""), *changed]
        elif by[g]:
            L += [g, *[_line(r, env) for r in by[g]]]
    return "\n".join([*L, "Changed in the app: " + ", ".join(x for x in IN_APP if x != "18+" or env.adult()) + ". In the tray menu: " + ", ".join(IN_TRAY) + "."])


def _read(r: Row, env) -> str:
    out = [_line(r, env)[2:] + ".", f"It can be {_range(r)}" + (f": {r.what}" if r.what else "") + "."]
    if r.where == "local" and r.default is not None:
        out.append(f"Default: {_shown(r, r.default)}.")
    out += [_when(r)] if r.when else []
    out += [f"A change always asks: {r.deep}."] if r.deep else []
    return " ".join(out)


def _when(r: Row) -> str:
    return {"": "", "model": "The chat model starts again with it for the next message.", "pictures": "The picture engine takes it at its next start.",
            "restart": "It counts from Fixer's next start (the tray icon: Turn off, Turn on)."}[r.when]


def _apply(r: Row, v, ctx_mode: str, env, by: str) -> str:
    old, before = _own(r, env), _shown(r, _now(r, env))
    if r.key == "vpn":
        if why := env.vpn_on_now():
            raise Trouble(f"{r.label} stays off: {why}")
    else:
        _write(r, v, env)
    if r.key == "vpn_region":
        env.vpn_changed()
    shown = f"{before} → {_shown(r, _now(r, env))}"
    note(r.key, r.label, old, v, shown, by, ctx_mode, env.engine_mark() if r.when == "model" else None)
    if r.when == "model":
        env.engine_again(r.key[6:].rsplit(":", 1)[0] if r.where == "model" else "")
    elif r.when == "pictures":
        env.pictures_changed()
    return f"{r.label}: {shown}. {_when(r) or 'It counts from the next message.' if r.where == 'slot' else _when(r) or 'It counts at once.'}"


def _his_word(r: Row, v, ctx) -> bool:
    """Did he name this chat model, or say to use one? Which model answers changes on his word only."""
    names = set(_flat(r.lo.get(v, "")).split()) - {"basalt", "model", "chat", "gptq", "instruct", "unbound"}
    return ctx.grant.get("use") or any(len(w) > 3 and not w[0].isdigit() and w in _flat(ctx.words).split() for w in names)


def _want(r: Row, v, ctx, undo: str = "") -> str:
    """Does it, or puts it in the question of this answer."""
    env = ctx.env
    if r.key == "vpn" and not (v and float(v) >= 1):
        return OFF_IS_HIS
    if v == _own(r, env) or not undo and v == _now(r, env):
        return f"{r.label} is {_shown(r, _now(r, env))} already."
    part = {"do": "set", "path": r.key, "label": r.label, "value": v, "undo": undo, "shown": f"{_shown(r, _now(r, env))} → "
            + (_shown(r, v) if v is not None else f"{_shown(r, r.default)} (default)" if r.default is not None else "the maker's value")}
    ctx.needs[:] = [n for n in ctx.needs if not (n["part"].get("do") == "set" and n["part"]["path"] == r.key)]       # the last word about it counts
    if r.deep:
        ctx.need(part, "deep")
    elif r.where == "slot" and not undo and not _his_word(r, v, ctx):
        ctx.need(part, "word")
    elif ctx.web():
        ctx.need(part, "web", saves=[["after_web", ""]])
    else:
        return _do(part, r, ctx)
    return ("Not changed yet, it waits for my yes: the computer shows me the question under your answer. Don't ask it yourself. Tell me in a "
            "sentence what it is for, and stop.")


def _do(part: dict, r: Row, ctx) -> str:
    if r.key == "vpn" and not (part["value"] and float(part["value"]) >= 1):     # also not by a stored question
        return OFF_IS_HIS
    said = _apply(r, part["value"], ctx.mode, ctx.env, "undo" if part.get("undo") else "a chat")
    if part.get("undo"):
        _change(lambda all_: [{**x, "undone": True} if x["id"] == part["undo"] else x for x in all_])
    return said


def _row(key: str, env, mode: str) -> Row:
    if key == INSTALL.key:                               # (asked for by its own code too, where there is no server to ask)
        return INSTALL
    got = next((r for r in _rows(env, mode) if r.key == key), None)
    if got is None and key.startswith("model:"):
        got = next((r for r in _of_model(env, key[6:].rsplit(":", 1)[0]) if r.key == key), None)
    if got is None:
        raise Trouble("that setting isn't there any more")
    return got


def _undo(name: str, ctx) -> str:
    key = _find(name, ctx.env, ctx.mode).key if name else ""
    # without a name: the last change made in a chat, not one that came with a settings file
    x = next((x for x in reversed(_visible(ctx.mode)) if not x.get("undone") and x["key"] == (key or x["key"]) and
              x["by"] in (("a chat", IMPORTED) if key else ("a chat",))), None)
    if x is None:
        return "There is no change to take back" + (f" for {name}." if name else ".")
    r = _row(x["key"], ctx.env, ctx.mode)
    if _own(r, ctx.env) != x["new"]:
        raise Trouble(f"{r.label} was changed again somewhere else and is {_shown(r, _now(r, ctx.env))} now: set it to what I want")
    return _want(r, x["old"], ctx, x["id"])


def _history(name: str, ctx) -> str:
    key = _find(name, ctx.env, ctx.mode).key if name else ""
    got = [x for x in reversed(_visible(ctx.mode)) if not key or x["key"] == key][:30]
    return "\n".join(["CHANGES, newest first", *[f"- {time.strftime('%m-%d %H:%M', time.localtime(x['at']))} {x['label']}: {x['shown']} (by {x['by']}"
                                                 + (", taken back" if x.get("undone") else "") + ")" for x in got]]) if got else "No changes are kept yet."


def call(name: str, args: dict, ctx) -> tuple[str, bool]:
    act, want = str(args.get("action") or "list").strip(), str(args.get("name") or "").strip()
    if act == "list":
        return _list(want, ctx.env, ctx.mode), False
    if act == "history":
        return _history(want, ctx), False
    if act == "undo":
        return _undo(want, ctx), False
    if act not in ("read", "get", "set"):
        raise Trouble("action is list, read, set, undo or history")
    if not want:
        raise Trouble("say which setting: list shows them")
    if act != "set" and (_flat(want) in ("ask after web", "questions", "always")):
        return _list("Questions", ctx.env, ctx.mode), False
    r = _find(want, ctx.env, ctx.mode)
    if act != "set":
        return _read(r, ctx.env), False
    if args.get("value") in (None, ""):
        if r.kind != T or args.get("value") is None or not re.fullmatch(r.lo, ""):
            raise Trouble(f"say the value: {r.label} is {_range(r)}")
    return _want(r, _value(r, args["value"]), ctx), False


def head(parts: list[dict]) -> str:
    return "Change this setting?" if len({p["path"] for p in parts}) == 1 else "Change these settings?"


def describe(part: dict, ctx) -> list[str]:
    out = [f"{part['label']}: {part['shown']}"]
    r = _row(part["path"], ctx.env, ctx.mode)
    if r.what:
        out.append(f"{r.what[:1].upper()}{r.what[1:]}.")
    if r.when == "restart":
        out.append("Counts from Fixer's next start.")
    return out


def approved(part: dict, ctx) -> str:
    return _do(part, _row(part["path"], ctx.env, ctx.mode), ctx)
