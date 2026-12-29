import CoreGraphics
import Foundation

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
    /// A saved workflow of mine the computer says to run. `run` is the computer's own: it goes back as it came.
    struct Workflow {
        var title: String
        var photo: Bool
        var video: Bool
        var prompt: String
        var run: [String: Any]
    }
    /// 12-28: an add-on stack and settings the chat chose for a make_image, carried beside the .make action (a single
    /// make per plan, so a Plan field is simpler than threading it through every switch over Action). `loras` is
    /// [{file, strength}]; `model` is a model family (moss/krea2/qwen21/qwen-edit/wan22) so the add-ons are drawn with.
    struct MakeStack {
        var model: String?
        var loras: [[String: Any]]
        var cfg: Double?
        var steps: Int?
        var shift: Double?
        var doll: String?       // 12-29: draw the make as this saved person (a doll id from the dolls tool)
    }
    enum Action {
        case remove([Target]), cutout([Target]), redraw(String, [Target]), upscale, make(String), search(String)
        case video(String, fromPhoto: Bool)
        case workflow(Workflow)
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
    /// The computer goes back to my own photo first; the actions then work on that.
    var original = false
    /// 12-23: for each edit in order, which of the photos added beside the first it takes something from (2, 3…); empty =
    /// it didn't say.
    var photos: [[Int]] = []
    /// The photos a character sends with this answer.
    var sends: [RolePhoto] = []
    /// "explicit": the brain's own call on whether the request is nude or sexual (the first action that says), which
    /// switches the explicit add-on on the computer. nil = it didn't say (old behaviour).
    var explicit: Bool? = nil
    /// 12-20: {"url", "find", "event", "labels", "question", "videos", "avoid"} when the brain asked to watch videos.
    var videoScan: [String: Any]? = nil
    /// 12-20: {"action": "update" | "finish" | "stop", "change": {...}} when the brain asked to steer the running scan.
    var scanControl: [String: Any]? = nil
    /// 12-24: the computer is waiting to see what this plan makes; sent back with the finished picture (`Chat.carryOn`).
    var back: String? = nil
    /// 12-28: the add-on stack / settings / model family for the make_image in this plan, when the chat chose any.
    var makeStack: MakeStack? = nil

    /// "Use my words for pictures" for an older computer, which can't follow the switch itself. The computer's agent is
    /// told about the switch ("exact_words") and builds the description from the whole conversation, so its prompts stand.
    func withPrompts(userText: String, useMyWords: Bool, agent: Bool) -> Plan {
        let mine = userText.trimmingCharacters(in: .whitespacesAndNewlines)
        // It is for a description of mine, not for "again" or "one more".
        guard !agent, useMyWords, mine.split(separator: " ").count >= 4 else { return self }
        var out = self
        out.actions = actions.map { a in
            switch a {
            case .make: return .make(mine)
            case .redraw(let p, let t): return Plan.moreStrength(p) != nil ? a : .redraw(mine, t)
            case .video(_, let photo): return .video(mine, fromPhoto: photo)
            default: return a
            }
        }
        return out
    }

    /// True when the user's words ask for a picture to be made. Used to catch a brain that answers a plain
    /// question ("list the state capitals") by drawing it.
    static func asksForPicture(_ text: String) -> Bool {
        // Requests without a "picture word" came back as text: the tools weren't offered, or the question guard below
        // forced text. Request words count too (11-16).
        let pattern = RemoteConfig.string("picture_pattern") ?? #"\b(images?|pictures?|pics?|photos?|drawings?|paintings?|sketch(es)?|illustrations?|artwork|wallpapers?|logos?|icons?|posters?|renders?|selfies?|portraits?|cartoons?|memes?|stickers?|videos?|clips?|animations?|gifs?|draw|paint|illustrate|animate|visuali[sz]e)\b"#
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
        var stack: MakeStack? = nil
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
            case "make", "generate":
                if !prompt.isEmpty {
                    actions.append(.make(prompt))
                    if stack == nil { stack = parseMakeStack(a) }       // 12-28: the add-ons / settings / model it chose
                }
            case "video", "animate", "make_video":
                let fromPhoto = a["from_photo"] as? Bool ?? (a["tool"] as? String == "animate")
                if !prompt.isEmpty || fromPhoto { actions.append(.video(prompt, fromPhoto: fromPhoto)) }
            case "workflow":
                guard let run = a["run"] as? [String: Any] else { break }
                actions.append(.workflow(Workflow(title: a["title"] as? String ?? "Workflow",
                                                  photo: a["photo"] as? Bool ?? false,
                                                  video: a["video"] as? Bool ?? false, prompt: prompt, run: run)))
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
        plan.makeStack = stack
        plan.back = obj["back"] as? String
        plan.sends = Array(list.compactMap { RolePhoto($0) }.prefix(3))
        plan.original = list.contains { $0["tool"] as? String == "original" }
        plan.lineUp = list.contains { $0["line_up"] as? Bool == true }
        plan.explicit = list.compactMap { $0["explicit"] as? Bool }.first
        // one entry per .redraw above, "more like this" included, so the order matches
        plan.photos = list.filter { ["redraw", "edit", "inpaint", "more", "more_like_this", "variation", "variations"].contains(($0["tool"] as? String ?? "").lowercased()) }
            .map { ($0["photos"] as? [Any] ?? []).compactMap { ($0 as? NSNumber)?.intValue } }
        return plan
    }

    /// 12-28: the add-on stack / settings / model family from a make_image action, or nil when it chose none. A strength
    /// is kept as given (the computer clamps and balances); a file with no id is skipped.
    private static func parseMakeStack(_ a: [String: Any]) -> MakeStack? {
        var loras: [[String: Any]] = []
        for it in (a["add_ons"] as? [[String: Any]] ?? []) {
            guard let file = (it["file"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !file.isEmpty else { continue }
            var d: [String: Any] = ["file": file]
            if let s = (it["strength"] as? NSNumber)?.doubleValue { d["strength"] = s }
            loras.append(d)
        }
        let model = (a["model"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        let doll = (a["doll"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        let s = a["settings"] as? [String: Any] ?? [:]
        let cfg = (s["cfg"] as? NSNumber)?.doubleValue
        let steps = (s["steps"] as? NSNumber)?.intValue
        let shift = (s["shift"] as? NSNumber)?.doubleValue
        if loras.isEmpty, (model ?? "").isEmpty, (doll ?? "").isEmpty, cfg == nil, steps == nil, shift == nil { return nil }
        return MakeStack(model: (model ?? "").isEmpty ? nil : model, loras: loras, cfg: cfg, steps: steps, shift: shift,
                         doll: (doll ?? "").isEmpty ? nil : doll)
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
