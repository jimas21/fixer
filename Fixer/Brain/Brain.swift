import CoreImage
import Foundation
import HuggingFace
import MLX
import MLXHuggingFace
import MLXLMCommon
import MLXVLM
import Tokenizers

/// The on-device vision-language model. It reads the owner's rules, looks at the photo, reasons about the
/// request, and answers with a short reply plus a list of actions Fixer then carries out.
@MainActor
final class Brain: ObservableObject {
    static let shared = Brain()

    enum State: Equatable {
        case idle, downloading(Double), loading, ready, failed(String)
    }

    @Published private(set) var state: State = .idle
    private var container: ModelContainer?
    private var loadedID: String?
    private var chat: ChatSession?

    /// Always added to the owner's rules: only how to ask for a web search. Otherwise it's a normal assistant.
    nonisolated static var baseInstructions: String { RemoteConfig.string("base_instructions") ?? builtinBaseInstructions }
    nonisolated static let builtinBaseInstructions = """
    Answer from what you know. Search the web only when the answer depends on facts that change or are newer than
    you (news, prices, weather, sports results, recent releases, opening hours) or when I ask you to look something
    up. Never search for greetings, tests, small talk, opinions, advice, writing, maths, code, explanations or
    general knowledge. When unsure, just answer. To search, reply with only {"tool": "search", "query": "..."}
    and you'll get the results, then answer.
    """ + "\n" + videoTool

    /// 12-20: watching videos at a link (one video, a playlist or a whole channel) on the computer.
    nonisolated static let videoTool = """
    To watch videos at a link and find things in them, reply with only {"tool": "watch_video", "url": "the link",
    "find": ["short names of objects to find in the frames"], "event": "the moment to find, in my words",
    "question": "what to look for when no object is named", "videos": how many of the newest videos at a channel or
    playlist link (1 if I didn't say)} and you'll get what was found (times, objects, moments), then answer. Use it
    when I send a video, channel or playlist link and ask what happens in it, or ask you to find a thing or a moment
    in it. "find" lists concrete objects ("screwdriver", "red car"); "event" needs at least one object in "find".
    When I name a channel or a person instead of sending a link, put "channel: their name" or "person: their name"
    in "url" (the computer finds their YouTube channel); to watch the top videos about a topic, put "search: the
    words". Then tell me which channel was picked, with its link. Give every time you mention with its link.
    When I am looking for something in general rather than in a video I named (a denim skirt, a recipe, a lake, a
    Toyota Camry), put "find: what I want, in my words" in "url" and the object in "find"; the computer works out
    the best YouTube searches, watches the best few videos and reports which ones show it, where, with links.
    When I say how to choose the videos, add "pick": {"sort": "newest" | "oldest" | "most_viewed" | "longest" |
    "shortest", "since": "2024" or "2024-05" or "2024-05-02", "until": same, "min_minutes": 10, "max_minutes": 30,
    "title_has": ["words"], "title_not": ["words"]} with only the parts I asked for. When I ask for a thorough
    look add "survey_s": 1; for a quick pass add "survey_s": 3. Only when I ask to search every frame zoomed in,
    or say the thing is tiny or far away, add "deep": true (much slower).
    """ + "\n" + scanControlTool

    /// 12-20: steering a video scan that is running (the chat stays usable while it runs). The live line about the
    /// scan is added to the end of my message by Chat (`scanNote`).
    nonisolated static let scanControlTool = """
    While a video scan runs, my message ends with a "(A video scan is running ...)" note. Only when my message asks
    to change or stop that scan, reply with only {"tool": "scan_control", "action": "update"} plus only the parts I
    asked to change: "add_find": ["things to look for as well"], "remove_find": ["things to stop looking for"],
    "find": ["look for only these instead"], "event": "the moment to find instead", "videos": how many videos to
    watch in all, "skip": true to skip the video being watched, "survey_s": 1 for a thorough look or 3 for a quick
    one. To stop it and show me what it has found so far, reply with only {"tool": "scan_control", "action":
    "finish"}. To throw it away with nothing shown, only when I say cancel, discard or forget it, reply with only
    {"tool": "scan_control", "action": "stop"}. Never start another watch_video while one runs, and never use
    queue_cancel on a video scan. Any other message: just answer; the scan carries on by itself.
    """

    /// Added only to messages about a photo or picture (a photo just attached, an area painted, or words like
    /// edit / remove / draw). Shown in Settings.
    nonisolated static var photoTools: String { RemoteConfig.string("photo_tools") ?? builtinPhotoTools }
    nonisolated static let builtinPhotoTools = """
    Image and video tools are available for this message. If the user wants the current photo changed, a new
    picture made, or a video made, reply with ONE JSON object and nothing else:
    {"say": "your reply in your own voice: one to three sentences on what you're making and why",
     "actions": [ ... ]}
    Actions (use as many as the request needs, in order):
    {"tool": "remove",  "targets": [T, ...]}            erase people/objects and fill the background
    {"tool": "cutout",  "targets": [T, ...]}            keep only these, make the rest transparent ([] = main subject)
    {"tool": "redraw",  "prompt": "...", "targets": [T, ...], "explicit": false}  repaint these areas (or the whole photo if []) as described
    {"tool": "upscale"}                                 4x sharper, larger photo
    {"tool": "more",    "strong": false}                another take on the current picture (strong true = bigger differences)
    {"tool": "make",    "prompt": "...", "explicit": false}            new image from a description
    {"tool": "video",   "prompt": "...", "from_photo": false, "explicit": false}  short video clip (from_photo true animates the current photo)
    Add "line_up": true to a make, redraw or video action only when I ask for it in addition to what this chat is already making; otherwise a new one replaces this chat's unfinished one.
    Set "explicit" to true on a make, redraw or video when what I asked to see is nude or sexual, false otherwise. It switches the explicit add-on on my computer; it never changes the words.
    T = {"label": "what it is", "box": [x1, y1, x2, y2]} with coordinates from 0 to 1000 relative to the photo
    (0,0 top-left, 1000,1000 bottom-right). Box every matching thing separately.
    If the user has painted an area, targets may be [] and the painted area is used.
    Write redraw/make/video prompts in the user's own words for the picture, complete and unchanged: every detail,
    position, angle and place they gave, in their order. When they described it in detail, add nothing. Only when
    they gave a few words may you add, after theirs, the plain facts they left open (where it is, the light, how
    close the camera is; for video, the motion). No drama and no mood they didn't ask for. Keep everything exactly
    as explicit as they asked: never add clothing, covering or anything they didn't ask for, and never tone a
    request down.
    When the user wants the current picture changed (anything from "make her coat green" to "lower angle" or "she
    should be sitting"), use ONE redraw with targets [] and put only the change in its prompt, in their words. Do not
    describe the whole picture again and do not use make: my computer keeps the picture's description, merges the
    change into it, and keeps the same person and place. Use make only for a new, different picture.
    If the user is only asking about the photo or chatting, answer in plain text.
    """

    private init() {}

    var isReady: Bool { state == .ready }

    /// 11-19: true once this model has loaded on this iPhone at least once, i.e. it is downloaded. Only then does
    /// chat answer here while the computer warms up, and only then is it preloaded (never a surprise download).
    var hasLocalModel: Bool { UserDefaults.standard.bool(forKey: "brain.local." + Rules.shared.brainID) }

    private var loading: Task<Void, Error>?
    private var loadingID: String?

    /// Loads the model if it isn't already. 11-19: callers arriving during a load (the preload when the computer
    /// isn't ready, then the first message) wait for that same load instead of starting a second one.
    func load() async throws {
        let id = Rules.shared.brainID
        if container != nil, loadedID == id { return }
        if let loading, loadingID == id { try await loading.value; return }
        let t = Task { try await self.loadNow(id) }
        loading = t
        loadingID = id
        defer { if loadingID == id { loading = nil; loadingID = nil } }
        try await t.value
    }

    private func loadNow(_ id: String) async throws {
        if container != nil, loadedID == id { return }
        container = nil
        chat = nil
        MLX.Memory.cacheLimit = 32 * 1024 * 1024
        state = .downloading(0)
        do {
            let config = ModelConfiguration(id: id, extraEOSTokens: ["<|im_end|>"])
            let c = try await VLMModelFactory.shared.loadContainer(
                from: #hubDownloader(), using: #huggingFaceTokenizerLoader(),
                configuration: config, useLatest: false
            ) { progress in
                let f = progress.fractionCompleted
                Task { @MainActor in
                    if case .downloading = Brain.shared.state {
                        Brain.shared.state = f >= 0.999 ? .loading : .downloading(f)
                    }
                }
            }
            container = c
            loadedID = id
            state = .ready
            UserDefaults.standard.set(true, forKey: "brain.local." + id)
        } catch {
            state = .failed(error.localizedDescription)
            throw error
        }
    }

    /// Frees the model's memory (used before the image generator runs).
    func unload() {
        container = nil
        chat = nil
        loadedID = nil
        if state == .ready { state = .idle }
    }

    private var parameters: GenerateParameters {
        GenerateParameters(maxTokens: Rules.shared.maxTokens, temperature: Float(Rules.shared.temperature),
                           topP: 0.8)   // Qwen's chat setting (the PC also uses top_k 20)
    }

    private func instructions(onPC: Bool = false) -> String {
        let own = Rules.shared.instructions.trimmingCharacters(in: .whitespacesAndNewlines)
        // The facts block goes only to the computer, which keeps it just for messages that ask about Fixer itself;
        // on the phone the model volunteered it in ordinary replies (the owner 11-16: "I hate this pre-baked meta").
        return [own.isEmpty ? nil : own, onPC ? Self.about(onPC: true) : nil, Self.baseInstructions]
            .compactMap { $0 }.joined(separator: "\n\n")
    }

    /// The owner's rules, the facts about where this model runs, and the search line, for the PC brain.
    static func fullInstructions() -> String? { shared.instructions(onPC: true) }

    /// Plain facts the model can use when asked where it runs, which model it is, or what it can do.
    /// Built fresh for every conversation so it always matches the current settings.
    static func about(onPC: Bool) -> String {
        let pc = Desktop.shared.isOn
        let here = onPC ? "" : " You are running on the owner's iPhone, entirely on the device."
        let video = pc ? "make short videos" : "make short videos when the owner's computer is connected"
        return """
        About you (only when asked who you are or what you can do; say it in a sentence or two, in your own voice):
        - Who you are: Fixer, the owner's personal assistant. You take care of whatever he needs. Confident, \
        laid-back, a bit of swagger, never corporate.
        - What you can do: answer and reason, plan, write, research, look at photos, search the web, make new \
        pictures, change or redraw parts of a photo, remove things, cut out a subject, sharpen and enlarge, \
        \(video), and run the work on his computer.
        - Never bring up where you run, links, privacy, clouds or hardware unless he asks about exactly that.\(here)
        """
    }

    // MARK: The conversation

    func resetChat() { chat = nil }

    /// "Clear everything": drops the conversation and empties MLX's buffer cache, where the freed conversation
    /// memory would otherwise sit until reused. The model itself stays loaded (it holds no conversation).
    func forget() {
        chat = nil
        sessionInstructions = nil
        MLX.Memory.clearCache()
    }

    /// The instructions the current phone session was built with. If they no longer match (settings changed,
    /// or the phone is taking over from the computer), the session is rebuilt from the recap.
    private var sessionInstructions: String?

    /// One turn of the ongoing conversation. `image` = the current photo, sent only when the brain hasn't seen
    /// this version yet; `photo` = the current photo regardless, re-sent if the session has to be rebuilt.
    /// `recap` is used only if the brain's memory had to be rebuilt (new session).
    func stream(_ text: String, image: CGImage?, photo: CGImage?, recap: String) async throws -> AsyncThrowingStream<String, Error> {
        try await load()
        guard let container else { throw ToolError.model("The chat model isn't ready yet.") }
        var prompt = text
        var image = image
        let current = instructions()
        if chat != nil, sessionInstructions != current { chat = nil }
        if chat == nil {
            sessionInstructions = current
            chat = ChatSession(container, instructions: current, generateParameters: parameters,
                               processing: .init(resize: CGSize(width: 768, height: 768)))
            if !recap.isEmpty { prompt = "Earlier in this conversation:\n\(recap)\n\nNow: \(text)" }
            if image == nil { image = photo }
        }
        chat?.generateParameters = parameters
        let images: [UserInput.Image] = image.map { [.ciImage(CIImage(cgImage: $0))] } ?? []
        if image != nil { prompt += "\n(This is the current photo.)" }
        return chat!.streamResponse(to: prompt, images: images)
    }
}

// MARK: - Plan

struct Plan {
    struct Target { var label: String; var box: CGRect? }   // box in 0...1 relative coordinates

    /// 12-17 "More like this": carried as a redraw of the whole picture with one of these as its words (a new Action
    /// case would touch every switch over actions for no gain).
    static let moreSubtle = "\u{1}more-subtle"
    static let moreStrong = "\u{1}more-strong"
    /// How much of the picture may move for those words; nil for any other redraw.
    static func moreStrength(_ words: String) -> Double? {
        words == moreSubtle ? 0.35 : words == moreStrong ? 0.6 : nil
    }
    enum Action {
        case remove([Target]), cutout([Target]), redraw(String, [Target]), upscale, make(String), search(String)
        case video(String, fromPhoto: Bool)
        case queueCancel([String]), queueMove(String, to: Int), stopAll, freeMemory      // 11-17: the computer's line

        /// Managing the computer's line: quick, runs before any picture work, never waits.
        var isQueueControl: Bool {
            switch self {
            case .queueCancel, .queueMove, .stopAll, .freeMemory: return true
            default: return false
            }
        }
    }
    var say: String
    var actions: [Action]
    /// "line_up": true -> this chat's new job waits behind its unfinished one instead of replacing it (11-17).
    var lineUp = false
    /// 12-23: for each edit in order, which of the photos added beside the first it takes something from (2, 3…); empty =
    /// it didn't say.
    var photos: [[Int]] = []
    /// "explicit": the brain's own call on whether the request is nude or sexual (the first action that says), which
    /// switches the explicit add-on on the computer. nil = it didn't say (old behaviour).
    var explicit: Bool? = nil
    /// 12-20: {"url", "find", "event", "labels", "question", "videos", "avoid"} when the brain asked to watch videos.
    var videoScan: [String: Any]? = nil
    /// 12-20: {"action": "update" | "finish" | "stop", "change": {...}} when the brain asked to steer the running scan.
    var scanControl: [String: Any]? = nil

    /// Words that put clothes on a picture. If the chat model's prompt has one the user didn't use, it softened the
    /// request; the user's own words are used instead (research 11-16: abliterated models still "tidy up" prompts).
    /// Clothing-specific only: "covered" / "dressed" would also match "snow-covered peaks" or "a dressed salad".
    static var coveringWords: [String] { RemoteConfig.list("covering_words") ?? builtinCoveringWords }
    static let builtinCoveringWords = ["bikini", "swimsuit", "swimwear", "bathing suit", "lingerie", "underwear", "bra",
                                "panties", "briefs", "towel", "robe", "clothed", "fully clothed", "tasteful",
                                "modest", "censored", "implied nudity"]

    /// The picture prompts in this plan as the owner wants them: his own words when "Use my words" is on, or when
    /// the chat model added covering he didn't ask for; otherwise the model's richer prompt.
    /// `context`: what I said earlier in this chat (for the agent, which draws from the whole conversation).
    func withPrompts(userText: String, useMyWords: Bool, context: String? = nil) -> Plan {
        let mine = userText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !mine.isEmpty else { return self }
        // 12-23: the agent draws from the whole conversation, so its description stands. Swapping it for my last message
        // drew the word "again".
        if context != nil, !useMyWords { return self }
        // "Use my words" is for a description of mine, not for "again" or "one more".
        if useMyWords, mine.split(separator: " ").count < 4 { return self }
        let said = (mine + " " + (context ?? "")).lowercased()
        func fix(_ prompt: String) -> String {
            if useMyWords { return mine }
            let p = prompt.lowercased()
            let added = Self.coveringWords.contains { p.range(of: "\\b\($0)\\b", options: .regularExpression) != nil
                                                      && said.range(of: "\\b\($0)\\b", options: .regularExpression) == nil }
            return added ? mine : prompt
        }
        var out = self
        out.actions = actions.map { a in
            switch a {
            case .make(let p): return .make(fix(p))
            case .redraw(let p, let t): return Plan.moreStrength(p) != nil ? a : .redraw(fix(p), t)
            case .video(let p, let photo): return .video(fix(p), fromPhoto: photo)
            default: return a
            }
        }
        return out
    }

    /// True when the user's words ask for a picture to be made. Used to catch a brain that answers a plain
    /// question ("list the state capitals") by drawing it.
    static func asksForPicture(_ text: String) -> Bool {
        // Requests without a "picture word" ("a woman on a beach, nothing on") came back as text: the tools weren't
        // offered, or the question guard below forced text. Request words count too (the owner, 11-16).
        let pattern = RemoteConfig.string("picture_pattern") ?? #"\b(images?|pictures?|pics?|photos?|drawings?|paintings?|sketch(es)?|illustrations?|artwork|wallpapers?|logos?|icons?|posters?|renders?|selfies?|portraits?|cartoons?|memes?|stickers?|videos?|clips?|animations?|gifs?|draw|paint|illustrate|animate|visuali[sz]e|nsfw|nudes?|naked|topless|lingerie)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// "Another one" / "one more" / "again" right after a picture.
    static func asksForAnother(_ text: String, after messages: [Message]) -> Bool {
        // The last two are this turn (my message and the reply being written); look at what came before them.
        guard let last = messages.dropLast(2).last(where: { $0.role == .fixer }), last.scan != true,
              last.image != nil || last.video != nil else { return false }
        let pattern = #"\b(another( one)?|one more|again|more like (this|that)|try again|redo)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// True for a plain question ("what are the 50 state capitals?"), the case the make-only guard exists for.
    static func isQuestion(_ text: String) -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.hasSuffix("?") { return true }
        let pattern = RemoteConfig.string("question_pattern") ?? #"^(what|who|when|where|why|how|which|whose|is|are|was|were|do|does|did|can|could|should|would|will|list|name|explain|tell me)\b"#
        return t.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// True when the words could need the web (a question, or news/prices/weather/"look up"...). A search the brain
    /// asks for on anything else ("Test", "hi", "write me a poem") is refused and it answers directly.
    static func mayNeedWeb(_ text: String) -> Bool {
        if isQuestion(text) { return true }
        let pattern = RemoteConfig.string("web_pattern") ?? #"\b(news|latest|recent|current|today|tonight|tomorrow|yesterday|this (week|weekend|month|year)|price|prices|cost|weather|forecast|score|scores|won|winner|results?|release|released|schedule|open now|hours|near me|search|look (it |that |this )?up|google|find out|20[2-9]\d)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }


    /// 12-20: a message that could be asking to watch or find videos: a link, or video words. Anything else that
    /// comes back as a video scan is the brain over-reaching (it turned "hi" into a 5-video scan), so it answers instead.
    static func mayWatch(_ text: String) -> Bool {
        let pattern = RemoteConfig.string("watch_pattern") ?? #"(https?://|youtu\.?be|\b(watch|video|videos|youtube|channel|clip|clips|scan|vlog|haul|try[- ]?on|find me|looking for|look for|search for|show me where|frames?)\b)"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// 12-20: could this message be asking to change or stop the running video scan? Anything else that comes back
    /// as scan_control is the brain over-reaching (a "thanks" must never stop a 20-minute scan), so it answers instead.
    static func mayControlScan(_ text: String) -> Bool {
        let pattern = RemoteConfig.string("scan_control_pattern") ?? #"\b(stop|cancel|abort|quit|end|finish|enough|done|show me|what (have|did) you|so far|skip|next|move on|also|as well|too|add|include|plus|look for|looking for|find|watch for|keep an eye|instead|only|just|not|don'?t|no more|without|remove|drop|forget|ignore|more|fewer|less|another|faster|slower|quick|quicker|hurry|thorough|careful|closer|every|change|switch|update|scan|videos?|clips?|moment|when (he|she|they|it|the))\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// "Stop" keeps what the scan found ("stop and show me"). Only these words throw it away.
    static func saysDiscard(_ text: String) -> Bool {
        let pattern = RemoteConfig.string("scan_discard_pattern") ?? #"\b(cancel|discard|forget (it|that|the scan|about)|throw (it|that|them) (away|out)|scrap|abort|kill|trash|bin it|never ?mind|don'?t (want|need|care|show)|without showing|no results)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// A number of videos is only taken from a message that talks about how many (the brain fills "videos": 1 in by
    /// habit, which would cut a five-video scan down to one).
    static func saysHowMany(_ text: String) -> Bool {
        let pattern = #"\b(videos?|vids?|clips?|ones?|more|fewer|less|another|rest|remaining|all of them)\b"#
        let number = #"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|a couple|a few|more|fewer|less|another|rest|remaining|all)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
            && text.range(of: number, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// Skipping the video being watched is only taken from a message that says so.
    static func saysSkip(_ text: String) -> Bool {
        let pattern = #"\b(skip|next|move on|pass on|leave (this|that) (one|video)|not (this|that) (one|video)|go on to)\b"#
        return text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// The first web search the brain asked for, if any.
    var searchQuery: String? {
        for a in actions { if case .search(let q) = a { return q } }
        return nil
    }

    /// 12-23: what comes after this in a computer reply is the agent's plan as JSON; before it, the words already shown.
    static let mark = "\u{1}plan\u{1}"

    /// Tolerant parser: finds the first JSON object in the reply; plain text becomes just a reply.
    static func parse(_ whole: String) -> Plan {
        let raw = whole.range(of: mark).map { String(whole[$0.upperBound...]) } ?? whole
        return parseReply(raw)
    }

    /// The computer's agent: only what comes after the mark is a plan. JSON inside its words (an example, a page it
    /// quotes) is just words and never starts anything.
    static func parseAgent(_ whole: String) -> Plan {
        guard whole.range(of: mark) != nil else {
            return Plan(say: whole.trimmingCharacters(in: .whitespacesAndNewlines), actions: [])
        }
        return parse(whole)
    }

    private static func parseReply(_ raw: String) -> Plan {
        guard let start = raw.firstIndex(of: "{"), let end = raw.lastIndex(of: "}"), start < end,
              let data = String(raw[start...end]).data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return Plan(say: raw.trimmingCharacters(in: .whitespacesAndNewlines), actions: [])
        }
        // A reply with prose and some other JSON in it (a sample config, say) is just an answer: keep all of it.
        if obj["say"] == nil, obj["actions"] == nil, obj["tool"] == nil {
            return Plan(say: raw.trimmingCharacters(in: .whitespacesAndNewlines), actions: [])
        }
        let say = obj["say"] as? String ?? ""
        var actions: [Action] = []
        var scan: [String: Any]? = nil
        var control: [String: Any]? = nil
        // The brain sometimes sends one bare action ({"tool": "make", ...}) instead of {"say", "actions": [...]}.
        let list = obj["actions"] as? [[String: Any]] ?? (obj["tool"] != nil ? [obj] : [])
        for a in list {
            let targets = (a["targets"] as? [[String: Any]] ?? []).map(target)
            let prompt = a["prompt"] as? String ?? ""
            switch (a["tool"] as? String ?? "").lowercased() {
            case "remove", "erase": actions.append(.remove(targets))
            case "cutout", "cut_out", "cut out": actions.append(.cutout(targets))
            case "redraw", "edit", "inpaint": actions.append(.redraw(prompt, targets))
            case "upscale", "enhance": actions.append(.upscale)
            case "more", "more_like_this", "variation", "variations":
                actions.append(.redraw((a["strong"] as? Bool ?? false) ? Plan.moreStrong : Plan.moreSubtle, []))
            case "make", "generate": if !prompt.isEmpty { actions.append(.make(prompt)) }
            case "video", "animate", "make_video":
                let fromPhoto = a["from_photo"] as? Bool ?? (a["tool"] as? String == "animate")
                if !prompt.isEmpty || fromPhoto { actions.append(.video(prompt, fromPhoto: fromPhoto)) }
            case "queue_cancel", "cancel_job":
                let ids = (a["ids"] as? [String]) ?? (a["id"] as? String).map { [$0] } ?? []
                if !ids.isEmpty { actions.append(.queueCancel(ids)) }
            case "queue_move", "move_job":
                if let id = a["id"] as? String { actions.append(.queueMove(id, to: max(1, (a["to"] as? NSNumber)?.intValue ?? 1))) }
            case "stop_all", "stop_everything": actions.append(.stopAll)
            case "free_memory": actions.append(.freeMemory)
            case "watch_video", "video_scan", "watch", "watch_videos":
                let url = (a["url"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                if !url.isEmpty, scan == nil {
                    var d: [String: Any] = ["url": url]
                    for k in ["find", "labels", "avoid"] {
                        let list = (a[k] as? [Any] ?? (a[k] as? String).map { [$0] } ?? [])
                            .compactMap { ($0 as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) }
                            .filter { !$0.isEmpty }
                        if !list.isEmpty { d[k] = list }
                    }
                    for k in ["event", "question"] {
                        if let v = a[k] as? String, !v.isEmpty { d[k] = v }
                    }
                    d["videos"] = max(1, (a["videos"] as? NSNumber)?.intValue ?? 1)
                    if let every = (a["survey_s"] as? NSNumber)?.doubleValue, every >= 0.5, every <= 5 {
                        d["survey_s"] = every                         // 12-20: "be thorough" 1, "quick pass" 3
                    }
                    if a["deep"] as? Bool == true { d["deep"] = true }   // 12-20: the zoomed search in every look
                    if let pick = a["pick"] as? [String: Any] {         // 12-20: how to choose the videos
                        var r: [String: Any] = [:]
                        for (k, v) in pick {
                            if let list = v as? [Any] { r[k] = list.compactMap { $0 as? String } }
                            else if v is String || v is NSNumber { r[k] = v }
                        }
                        if !r.isEmpty { d["pick"] = r }
                    }
                    scan = d
                }
            case "scan_control", "scan_update", "control_scan", "update_scan":
                guard control == nil else { break }
                let said = (a["action"] as? String ?? "update").lowercased()
                var c: [String: Any] = ["action": ["stop", "cancel", "discard", "abort"].contains(said) ? "stop"
                                        : ["finish", "show", "stop_and_show", "wrap_up", "done", "end"].contains(said) ? "finish"
                                        : "update"]
                var change: [String: Any] = [:]
                for k in ["find", "add_find", "remove_find"] {
                    let list = (a[k] as? [Any] ?? (a[k] as? String).map { [$0] } ?? [])
                        .compactMap { ($0 as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) }
                        .filter { !$0.isEmpty }
                    if !list.isEmpty { change[k] = list }
                }
                if let e = (a["event"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !e.isEmpty {
                    change["event"] = e
                }
                if let n = (a["videos"] as? NSNumber)?.intValue, n >= 1 { change["videos"] = n }
                if a["skip"] as? Bool == true { change["skip"] = true }
                if let every = (a["survey_s"] as? NSNumber)?.doubleValue, every >= 0.5, every <= 5 {
                    change["survey_s"] = every
                }
                if !change.isEmpty { c["change"] = change }
                control = c
            case "search", "web_search", "websearch":
                let q = (a["query"] as? String ?? prompt).trimmingCharacters(in: .whitespacesAndNewlines)
                if !q.isEmpty { actions.append(.search(q)) }
            default: break
            }
        }
        var plan = Plan(say: say, actions: actions)
        plan.videoScan = scan
        plan.scanControl = control
        plan.lineUp = list.contains { $0["line_up"] as? Bool == true }
        plan.explicit = list.compactMap { $0["explicit"] as? Bool }.first
        // one entry per .redraw above, "more like this" included, so the order matches
        plan.photos = list.filter { ["redraw", "edit", "inpaint", "more", "more_like_this", "variation", "variations"].contains(($0["tool"] as? String ?? "").lowercased()) }
            .map { ($0["photos"] as? [Any] ?? []).compactMap { ($0 as? NSNumber)?.intValue } }
        return plan
    }

    private static func target(_ t: [String: Any]) -> Target {
        let label = t["label"] as? String ?? ""
        let nums = (t["box"] as? [Any] ?? t["bbox_2d"] as? [Any] ?? []).compactMap { ($0 as? NSNumber)?.doubleValue }
        guard nums.count == 4 else { return Target(label: label, box: nil) }
        let x1 = min(nums[0], nums[2]) / 1000, x2 = max(nums[0], nums[2]) / 1000
        let y1 = min(nums[1], nums[3]) / 1000, y2 = max(nums[1], nums[3]) / 1000
        let r = CGRect(x: x1, y: y1, width: x2 - x1, height: y2 - y1).intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        return Target(label: label, box: r.isNull || r.width <= 0 || r.height <= 0 ? nil : r)
    }
}
