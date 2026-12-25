# Hermes and Fixer: keep our app, take what is worth taking (2026-12-24)

Read-only study: four web researchers, one reader of Fixer's own code, a checker that re-opened every source (39 claims confirmed, 5 partly, none refuted), and a designer who compared the routes. Nobody has run Hermes here.

## Direct answer

**Keep our app: yes. Get all the benefits: no.** Copying gets you most of the useful ones. Nobody has run Hermes with Basalt, so everything below comes from reading its docs and our code.

You were half right that Hermes is a front end. Hermes Mobile is only a screen. Behind it is a [whole agent](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/developer-guide/architecture.md) on the PC, with its own tools, memory, skills and schedule. It does the same job Fixer's agent does now.

**My pick: route A.** Keep Fixer's app and agent, and copy the best ideas. The [licence](https://github.com/NousResearch/hermes-agent/blob/main/LICENSE) allows copying code if we keep its notice.

## The options

| Route | You get | It costs | Verdict |
|---|---|---|---|
| **A. Copy ideas into Fixer** | Skills, routines, past-chat search, tap-to-answer cards, a model that checks its own pictures | We build each piece. Nothing new sees your data | **Do** |
| **B. Hermes runs the chat on the PC** | Its whole agent, including updates | Weeks of joining work. Several Fixer protections must be rebuilt | **Skip** |
| **B-small. Hermes as one helper Fixer can call** | A real trial. Phone app stays the same | A locked-down install, plus a safe way to share Basalt | **Later** |
| **C. Hermes Mobile for chat, Fixer for photos** | Live voice, Siri, Live Activity, polished chat | Two apps, two memories, Nous sign-in and tracking | **Skip** |

## What comes with each route

**A brings** the features listed under "features to copy".
**A does not bring** Hermes Mobile's live voice, Siri or Live Activity, its 20+ messaging apps, or its future updates. Any of those would be separate work.

**B brings** ready-made skills, memory, routines, helper agents and outside tool connections.
**B does not bring** Hermes Mobile's features, because those live in their app. It also causes these problems:
- **Models:** Hermes refuses any model with [less than 64,000 tokens of context](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/integrations/providers.md). Fixer starts only the qwen4 family that large. Mistral 5, MuseGlimmer and others start at about half that, so swapping models freely breaks.
- **Basalt access:** its address and key change at every start, so Hermes would need a go-between. Basalt also handles only one or two requests at once.
- **Your files:** Hermes normally runs commands with your Windows account's reach. Its makers say [only the operating system can contain it](https://github.com/NousResearch/hermes-agent/blob/main/SECURITY.md). Fixer's "nothing leaves the folder" guard does not cover other programs.
- **Videos and songs:** its connection for other apps [sends back only images up to 5 MB](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/api-server.md) and accepts no file uploads. Fixer would still have to deliver the rest.
- **Rebuilding:** notes, the rules after reading a web page, file delivery, picture hand-off and cancel would all need redoing.

**C brings** the finished phone experience for chat.
**C does not bring** your Fixer notes, chats or picture jobs. Those would need connecting separately. On privacy:
- Chat goes [straight from phone to PC](https://hermesagent.com/docs/user-guide/mobile), through Tailscale or a Cloudflare tunnel.
- The only sign-in documented for the phone app is a Nous account.
- Its [App Store label](https://apps.apple.com/us/app/hermes-agent-by-nous-research/id6807440627) says identifiers and usage data are used to track you.
- Notifications go through a [relay](https://github.com/NousResearch/hermes-official-plugins/tree/main/hermes-mobile-app-connector). Previews are encrypted, but times and counts are sent. Who runs it is not stated.

That does not fit "nothing private leaves the PC".

## What "the ecosystem" can mean for us

[Skills](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/skills.md) are folders with a plain instruction file. If Fixer reads the same format, instruction-only skills should carry over. Skills that need Hermes's own tools or scripts would need adapting. I would add ones you pick rather than connect Fixer to the whole public library.

## The order I would do it in

1. **Skills you can drop in.** Fixer sees a short list and opens one when it fits. This is PC work only, with no app update.
2. **Fixer writes its own skills** after you correct it or it works out something hard, with an undo. Anything it learned from a web page still waits for your yes, as self-changes do now.
3. **Let it look at what it made.** Today the model hears only "Started." and its turn ends. It should see the finished picture, judge it, and fix it if needed. For a photo app this is the biggest gain, and also the biggest job.
4. **One app update with two things:** tap-to-answer cards, and a clear line showing what it is doing. Your typed yes becomes one tap.
5. **Routines,** such as "every morning, do this". Switch each one on once and it stays on.
6. **Search past chats,** and pull up only the notes that matter instead of sending them all.
7. **Then decide on B-small.** By then you will know if anything is still missing. If so, try Hermes in its own Windows account or container, with no access to Fixer's folder, on version 0.23.2 or later because [earlier ones had security holes](https://github.com/NousResearch/hermes-agent/security/advisories).

Step 1 is useful by itself, and nothing in it is wasted if you later try Hermes.

**Not found:** a Hermes feature called "interactive UI" or "surgery on itself". The closest are question cards, web previews on the desktop app, and the agent editing its own skills. Fixer can already change its own code, with tests and automatic undo. I found no documented match for that in Hermes.

## Features worth copying, best first

| Feature | Size | How Hermes does it | Where it lands in Fixer |
|---|---|---|---|
| Skills: instruction folders the model opens when they fit | small | Each skill is a folder with SKILL.md plus optional references, templates and scripts. The prompt holds only names and short descriptions; the model calls skill_view to open one, then single files inside it. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/skills.md | New desktop/brain_skills.py (list and open tools), a registry entry in desktop/capabilities.py, switched on in _chat_agent in desktop/fixer_desktop.py (around line 3358). Handlers there always receive the BROWSER object, so that needs a small generalisation. Folder stays inside C:/FixerDesktop. |
| Fixer writes and improves its own skills, with undo and tidy-up | medium | skill_manage creates and patches skills after multi-step work, dead ends or corrections. A curator marks unused ones stale and archives them, never deletes. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/curator.md | desktop/brain_skills.py for writing, versions and archive; reuse the 'after outside content, wait for his yes' rule in desktop/fixer_self.py (lines 12-18, 228-240), so a web page cannot plant a lasting instruction. |
| The model sees what it made and carries on in the same turn | large | Tools run on the Hermes host and return results to the model. Images from connected tools are saved and attached for models that can see. https://hermesagent.com/docs/user-guide/features/mcp | The PLAN branch in run() in desktop/brain_agent.py (187-190, 436-441), _chat_agent in desktop/fixer_desktop.py, and the plan handling in Fixer/Chat/Chat.swift (768-769, 1181-1190). Start with pictures, then video. |
| Tap-to-answer question and approval cards | medium | A clarify tool shows a question card; approvals are separate events a client can answer. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/reference/tools-reference.md and https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/api-server.md | A new card frame emitted from run() in desktop/brain_agent.py, handled in Fixer/Desktop/Desktop.swift (369-387) and Fixer/Chat/Chat.swift. A tap goes to the same yes/no check at the start of job_chat (desktop/fixer_desktop.py:3064). Typed yes keeps working. |
| Clear live line showing which tool is running | small | The event stream sends tool.started and tool.completed. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/api-server.md | Emit before and after each tool in run() in desktop/brain_agent.py. The phone has a status handler (Desktop.swift:369-387) but no general tool-activity frame, so a fuller version ships in the same app update as the cards. |
| Routines: scheduled jobs in plain words | medium | Jobs are kept in a file, checked every 60 seconds, and each runs in a fresh session, optionally with skills. Script-only jobs use no model. Routines cannot create more routines by default. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/cron.md | New desktop/brain_routines.py with a timer in Fixer Desktop that calls _chat_agent with a fresh history. It needs a place for finished results until the phone collects them, plus a list with switches in the app. |
| Search past chats | medium | All sessions sit in a local database with full-text search; the model calls session_search. https://hermesagent.com/docs/user-guide/features/memory | The phone sends the current chat's history (Chat.swift:605-627) and the PC has no past-chat search. Either the phone searches and answers a new frame, or the PC keeps a sealed copy. The tool belongs beside remember/forget in desktop/brain_memory.py. |
| Small always-on profile, with other notes fetched only when relevant | small | Two short files, about the user (1,375 characters) and general memory (2,200), are always in the prompt. An optional memory provider recalls more before each turn. https://hermesagent.com/docs/user-guide/features/memory and https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/memory-providers.md | The prompt-building part of desktop/brain_memory.py (111-127), which now sends every enabled note up to 24,000 characters. Notes stay sealed on the iPhone in MemoryStore.swift. |
| Connect outside tools without new code (MCP) | medium | A few lines in the config add a tool server by command or address, and its tools appear to the model. https://hermesagent.com/docs/user-guide/features/mcp | A general MCP entry in desktop/capabilities.py, using the approval and service rules in desktop/fixer_self.py (405-445). Those programs run outside Fixer's write guard, so each needs his yes once. |
| Helper agents for side work | medium | delegate_task starts a helper with a fresh context and returns only a summary. Helpers cannot question the user or change memory. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/delegation.md | A tool in desktop/brain_agent.py that calls run() again with a clean history and fewer tools. Basalt has only one or two slots, so the gain is shorter, cleaner chats and not speed. Do this last. |

## Still unknown

- Does Hermes work well with Basalt? Nobody has tested it.
- Can Mistral 5, MuseGlimmer and the other models started at 32,768 run at 64,000 or more on this PC with acceptable speed and memory? Route B depends on it.
- Can Hermes be kept to one folder on Windows? The install location can be moved, but whether that covers every write was not found.
- Does the Hermes phone app accept a sign-in other than a Nous account? The gateway supports others, but only the Nous one is documented for the phone.
- Who runs the Hermes notification relay, and how long does it keep data? Not found.
- Does Hermes Mobile show generated videos, files or web previews? Not found.
- For past-chat search, does he want chats to stay only on the phone, or is a sealed copy on the PC acceptable? The PC copy would also let routines use them.
- How should Fixer tell him a routine has finished? The material does not say whether the Fixer app has notifications, and iPhone push normally passes through Apple.

## What the checker added

- Basalt context: desktop/fixer_desktop.py starts only the qwen4 family at 65,536; mistral5, museglimmer and others start at 32,768, below Hermes's 64,000 minimum.
- Fixer picks Basalt's port and API key anew each start (fixer_desktop.py ~590, 1261), so Hermes config.yaml likely cannot point at it directly without a Fixer-side relay or change (inference).
- An app on the API does not get Hermes Mobile's push relay or phone tools; those come with Hermes's own app and connector plugin. Keeping Fixer's app therefore does not bring 'all the benefits' (inference).
- The API takes no client-supplied tools and runs everything server-side, so Fixer's own tools would need to be MCP servers or Hermes plugins. https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/api-server.md
- The API key grants full control of the agent, terminal included, which matters if exposed to the phone. Same api-server.md page.
- Any install should be at least 0.23.2 (advisory fixes in 0.21.1, 1.0.1, 0.23.2). https://github.com/NousResearch/hermes-agent/security/advisories
