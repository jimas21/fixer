import SwiftUI

/// 12-20: what the computer reports while it watches videos ("scan_state" frames, about one a second, plus a
/// "scan_find" close-up whenever something new is found), drawn by ScanCard under the message that started it.
/// The scan runs beside the chat (its own task), so this also holds its own status line and which chat it is in.
struct ScanLive {
    struct Video: Identifiable {
        let id: Int
        let title: String
        let url: String
        let why: String
        let state: String          // waiting | working | done | skipped
        let note: String
        let seconds: Int?
        let duration: Double?
        let date: String?
    }

    struct Step: Identifiable {
        var id: String { key }
        let key: String
        let label: String
        let state: String          // working | done | stopped
        let done: Int
        let total: Int
        let seconds: Double?
        let why: String
        let detail: String
    }

    /// 12-21: a SUSPECT: one sighting the computer thinks is the thing, shown the moment it is found, before its own
    /// double-check. `key` is the computer's id for it; my yes / no (`verdict`) goes back to the running scan.
    struct Find: Identifiable {
        let id = UUID()
        let key: String
        let video: Int             // which video of the scan (0-based)
        let timestamp: String
        let link: String
        let phrase: String
        let score: Double
        let image: UIImage
        var verdict: Bool? = nil   // true: that's it; false: not it; nil: not judged
    }

    var conversation = UUID()      // the chat it was started in (its pictures and answer go there)
    var mode = Modes.defaultRoom   // that chat's mode
    var anchor: UUID?              // the message the card is drawn under
    var status = ""                // the computer's current line ("Listing the videos…")
    var changes: [String] = []     // what was changed from the chat while it ran, oldest first
    var elapsed = 0
    var left: Int?
    var frac = 0.0
    var looking = ""
    var videos: [Video] = []
    var notPicked: [(title: String, why: String)] = []
    var current = 0
    var steps: [Step] = []
    var finds = 0
    var kept = 0
    var rejected = 0
    var rejectedAs: [String] = []
    var line = ""
    var live: [Find] = []
    var finishing = false

    private static func int(_ v: Any?) -> Int? { (v as? NSNumber)?.intValue }
    private static func dbl(_ v: Any?) -> Double? { (v as? NSNumber)?.doubleValue }
    private static func str(_ v: Any?) -> String { v as? String ?? "" }

    mutating func update(_ f: [String: Any]) {
        elapsed = Self.int(f["elapsed"]) ?? elapsed
        left = Self.int(f["left"])
        frac = Self.dbl(f["frac"]) ?? frac
        current = Self.int(f["current"]) ?? current
        line = Self.str(f["line"])
        if let head = f["head"] as? [String: Any] {
            let find = (head["find"] as? [Any] ?? []).compactMap { $0 as? String }
            let event = Self.str(head["event"])
            let question = Self.str(head["question"])
            var parts: [String] = []
            if !find.isEmpty { parts.append(find.joined(separator: ", ")) }
            if !event.isEmpty { parts.append("the moment: \(event)") }
            if parts.isEmpty, !question.isEmpty { parts.append(question) }
            looking = parts.joined(separator: " · ")
        }
        videos = (f["videos"] as? [[String: Any]] ?? []).enumerated().map { i, v in
            Video(id: i, title: Self.str(v["title"]), url: Self.str(v["url"]), why: Self.str(v["why"]),
                  state: Self.str(v["state"]), note: Self.str(v["note"]), seconds: Self.int(v["seconds"]),
                  duration: Self.dbl(v["duration"]), date: v["date"] as? String)
        }
        notPicked = (f["not_picked"] as? [[String: Any]] ?? []).map { (Self.str($0["title"]), Self.str($0["why"])) }
        steps = (f["steps"] as? [[String: Any]] ?? []).map { s in
            Step(key: Self.str(s["key"]), label: Self.str(s["label"]), state: Self.str(s["state"]),
                 done: Self.int(s["done"]) ?? 0, total: Self.int(s["total"]) ?? 0, seconds: Self.dbl(s["seconds"]),
                 why: Self.str(s["why"]), detail: Self.str(s["detail"]))
        }
        if let c = f["counts"] as? [String: Any] {
            finds = Self.int(c["finds"]) ?? finds
            kept = Self.int(c["kept"]) ?? kept
            rejected = Self.int(c["rejected"]) ?? rejected
            rejectedAs = (c["rejected_as"] as? [Any] ?? []).compactMap { $0 as? String }
            // The computer starts its counts afresh with every video: the changes are kept here for the whole scan.
            for done in (c["changed"] as? [Any] ?? []).compactMap({ $0 as? String }) where !changes.contains(done) {
                changes.append(done)
            }
            if changes.count > 12 { changes.removeFirst(changes.count - 12) }
        }
    }

    mutating func addFind(_ f: [String: Any], image: UIImage) {
        let key = (f["id"] as? String) ?? UUID().uuidString        // an older computer sends no id
        guard !live.contains(where: { $0.key == key }) else { return }
        live.insert(Find(key: key, video: Self.int(f["video"]) ?? current, timestamp: Self.str(f["timestamp"]),
                         link: Self.str(f["link"]), phrase: Self.str(f["phrase"]), score: Self.dbl(f["score"]) ?? 0,
                         image: image), at: 0)
        if live.count > 40 { live.removeLast(live.count - 40) }
    }

    static func clock(_ d: Double) -> String { clock(d.isFinite ? Int(max(0, min(d, 1e7))) : 0) }

    static func clock(_ s: Int) -> String {
        s < 60 ? "\(s) s" : s < 3600 ? "\(s / 60) min \(String(format: "%02d", s % 60)) s"
            : "\(s / 3600) h \(String(format: "%02d", (s % 3600) / 60)) min"
    }
}

/// 12-20: the live view of a video scan: what it looks for, the bar and times, every video (why it was picked and
/// how it went), every step of the current one (a checkmark, its own time, a counter, why it does what it does),
/// the double-check's counts, what was changed from the chat, and the suspects found so far. "Show Results"
/// keeps what was found; Stop throws the scan away. Both act on the scan only, never on a chat reply.
/// 12-21 (the owner: "I'd sure like to see the suspected results as it identifies them ... I can even be of
/// assistance"): each sighting is a tile with its close-up and two buttons, "that's it" and "not it"; the answer
/// goes to the running scan, which then doesn't have its brain check that sighting. Skip leaves the video being
/// watched and goes on to the next.
struct ScanCard: View {
    let live: ScanLive
    var onFinish: () -> Void
    var onStop: () -> Void
    var onOpenLink: (String) -> Void
    var onJudge: (String, Bool) -> Void = { _, _ in }
    var onSkip: () -> Void = {}
    @State private var showWhyNot = false
    @State private var showVideos = false

    var body: some View {
        FxCard {
            VStack(alignment: .leading, spacing: 10) {
                head
                videosPart
                notPickedPart
                stepsPart
                countsPart
                suspects
                buttons
            }
        }
    }

    private var head: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {                // what the computer is doing right now, from the first second
                FxSpinner()
                Text(live.status.isEmpty ? "Asking your computer to watch…" : live.status)
                    .font(FxFont.sub).foregroundStyle(Fx.text).lineLimit(2, reservesSpace: true)
            }
            if !live.looking.isEmpty {
                HStack(spacing: 6) {
                    FxIcon("eye", .s).foregroundStyle(Fx.text2)
                    Text("Looking for \(live.looking)").font(FxFont.subBold).foregroundStyle(Fx.text)
                }
            }
            VStack(alignment: .leading, spacing: 4) {
                FxProgressBar(live.frac)
                HStack {
                    Text("\(ScanLive.clock(live.elapsed)) so far")
                    Spacer()
                    Text(live.left.map { "about \(ScanLive.clock($0)) left" } ?? "working out the time left…")
                }
                .font(FxFont.tiny).foregroundStyle(Fx.text3)
            }
        }
    }

    // 12-20: the card keeps its height while it works (a card that grew and shrank every second made the
    // chat jump): one line for the video being watched, the whole list folded away.
    @ViewBuilder private var videosPart: some View {
        if !live.videos.isEmpty {
            let cur = live.videos.indices.contains(live.current) ? live.videos[live.current] : live.videos[0]
            HStack(spacing: 8) {
                Text(live.videos.count > 1 ? "Video \(cur.id + 1) of \(live.videos.count): \(cur.title)" : cur.title)
                    .font(FxFont.smallBold).foregroundStyle(Fx.text).lineLimit(1)
                Spacer(minLength: 0)
                if live.videos.count > 1 {
                    FxButton("Skip", kind: .quiet, action: onSkip)
                        .accessibilityHint("Skips this video")
                }
            }
            Text(cur.why.isEmpty ? " " : "why: \(cur.why)")
                .font(FxFont.micro).foregroundStyle(Fx.text3).lineLimit(1)
            DisclosureGroup(isExpanded: $showVideos) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(live.videos) { v in videoRow(v) }
                }
            } label: {
                Text("Videos (\(live.videos.filter { $0.state == "done" }.count) done"
                     + "\(live.videos.contains { $0.state == "skipped" } ? ", some skipped" : ""))").font(FxFont.tiny)
            }
            .tint(Fx.text2)
        }
    }

    @ViewBuilder private var notPickedPart: some View {
        if !live.notPicked.isEmpty {
            DisclosureGroup(isExpanded: $showWhyNot) {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(live.notPicked.enumerated()), id: \.offset) { _, n in
                        Text("“\(n.title)”: \(n.why)").font(FxFont.tiny).foregroundStyle(Fx.text3)
                    }
                }
            } label: {
                Text("Not Picked (\(live.notPicked.count))").font(FxFont.tiny)
            }
            .tint(Fx.text2)
        }
    }

    @ViewBuilder private var stepsPart: some View {
        if !live.steps.isEmpty {
            Rectangle().fill(Fx.hairline).frame(height: 1)
            VStack(alignment: .leading, spacing: 8) {
                ForEach(live.steps) { s in stepRow(s) }
            }
        }
    }

    private var countsPart: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(counts.isEmpty ? "Nothing found yet" : counts)
                .font(FxFont.tiny).foregroundStyle(Fx.text3).lineLimit(2, reservesSpace: true)
            if let last = live.changes.last {       // what the chat changed while it ran (the newest)
                Text(live.changes.count > 1 ? "Changed \(live.changes.count) times. Last: \(last)" : "Changed: \(last)")
                    .font(FxFont.tiny).foregroundStyle(Fx.text3).lineLimit(3)
            }
        }
    }

    private var suspects: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(live.live.isEmpty ? "Suspects" : "Suspects (\(live.live.count))")
                .font(FxFont.tinyBold).foregroundStyle(Fx.text3)
            Group {
                if live.live.isEmpty {
                    Text("None yet")
                        .font(FxFont.tiny).foregroundStyle(Fx.text3)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                } else {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(alignment: .top, spacing: 10) {
                            ForEach(live.live) { f in suspectTile(f) }
                        }
                    }
                }
            }
            .frame(height: 204)
        }
    }

    private var buttons: some View {
        HStack(spacing: Space.tight) {
            FxButton(live.finishing ? "Wrapping up…" : "Show Results", icon: "checkmark.circle", action: onFinish)
                .disabled(live.finishing)
            FxButton("Stop", kind: .dangerText, action: onStop)
        }
        .frame(minHeight: 44)
    }

    private var counts: String {
        var parts: [String] = []
        if live.finds > 0 { parts.append("\(live.finds) frames with a find") }
        if live.kept + live.rejected > 0 {
            parts.append("double-check: \(live.kept) kept, \(live.rejected) dropped"
                         + (live.rejectedAs.isEmpty ? "" : " (they were: \(live.rejectedAs.joined(separator: ", ")))"))
        }
        return parts.joined(separator: " · ")
    }

    /// One sighting: its close-up (tap: the video at that second), when, and my answer.
    private func suspectTile(_ f: ScanLive.Find) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Button { onOpenLink(f.link) } label: {
                Image(uiImage: f.image).resizable().scaledToFill()
                    .frame(width: 140, height: 140).clipped()
                    .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                    .contentShape(Rectangle())              // taps stay inside the tile (the filled image overflows it)
                    .opacity(f.verdict == false ? 0.4 : 1)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(f.phrase) at \(f.timestamp)")
            .accessibilityHint("Opens the video at that second")
            Text(live.videos.count > 1 ? "Video \(f.video + 1) · \(f.timestamp)" : f.timestamp)
                .font(FxFont.micro.monospacedDigit()).foregroundStyle(Fx.text3).lineLimit(1)
            HStack(spacing: 10) {
                Button { onJudge(f.key, true) } label: {
                    FxIcon(f.verdict == true ? "checkmark.circle.fill" : "checkmark.circle", .l)
                        .foregroundStyle(f.verdict == true ? Fx.online : Fx.text3)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("That's it")
                Button { onJudge(f.key, false) } label: {
                    FxIcon(f.verdict == false ? "xmark.circle.fill" : "xmark.circle", .l)
                        .foregroundStyle(f.verdict == false ? Fx.danger : Fx.text3)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Not it")
            }
        }
        .frame(width: 140)
    }

    @ViewBuilder private func videoRow(_ v: ScanLive.Video) -> some View {
        HStack(alignment: .top, spacing: 8) {
            FxIcon(icon(v.state), .s)
                .foregroundStyle(v.state == "skipped" ? Fx.pending : v.state == "done" ? Fx.online : Fx.text3)
                .frame(width: 18)
            VStack(alignment: .leading, spacing: 2) {
                Text(v.title).font(v.id == live.current ? FxFont.smallBold : FxFont.small).foregroundStyle(Fx.text).lineLimit(2)
                let meta = [v.date, v.duration.map { ScanLive.clock($0) }, v.why.isEmpty ? nil : "why: \(v.why)"]
                    .compactMap { $0 }.joined(separator: " · ")
                if !meta.isEmpty { Text(meta).font(FxFont.micro).foregroundStyle(Fx.text3) }
                if !v.note.isEmpty || v.seconds != nil {
                    Text([v.note, v.seconds.map { "took \(ScanLive.clock($0))" }].compactMap { $0 }
                        .filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(FxFont.micro).foregroundStyle(v.state == "skipped" ? Fx.pending : Fx.text3)
                }
            }
        }
    }

    @ViewBuilder private func stepRow(_ s: ScanLive.Step) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Group {
                if s.state == "working" { FxSpinner() }
                else { FxIcon(s.state == "done" ? "checkmark.circle.fill" : "stop.circle", .s) }
            }
            .foregroundStyle(s.state == "done" ? Fx.online : Fx.text3)
            .frame(width: 18)
            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    Text(s.label).font(FxFont.small).foregroundStyle(Fx.text).lineLimit(1)
                    Spacer()
                    if let sec = s.seconds {
                        Text(ScanLive.clock(sec)).font(FxFont.micro.monospacedDigit()).foregroundStyle(Fx.text3)
                    }
                }
                Text(s.total > 0 ? (s.detail.isEmpty ? "\(s.done) of \(s.total)" : "\(s.done) of \(s.total) · \(s.detail)")
                                 : (s.detail.isEmpty ? " " : s.detail))
                    .font(FxFont.micro.monospacedDigit()).foregroundStyle(Fx.text3).lineLimit(1)
                Text(s.why.isEmpty ? " " : s.why)
                    .font(FxFont.micro).foregroundStyle(Fx.text3).lineLimit(2, reservesSpace: true)
            }
        }
    }

    private func icon(_ state: String) -> String {
        switch state {
        case "done": return "checkmark.circle.fill"
        case "working": return "play.circle"
        case "skipped": return "exclamationmark.triangle"
        default: return "circle"
        }
    }
}

/// 12-20: "Let me pick the videos" (Settings): the candidates the computer listed for a channel, person or search,
/// each with its picture, date, length and why it is suggested (or not); the suggested ones start ticked.
struct ScanChoice: Identifiable {
    struct Candidate: Identifiable {
        var id: String { url }
        let url: String
        let title: String
        let date: String?
        let duration: Double?
        let why: String
        let suggested: Bool
        let thumb: UIImage?
    }
    let id = UUID()
    let source: String
    let candidates: [Candidate]
    let request: [String: Any]
    var asked = ""                 // my message that asked for the scan (the answer is written for it)
    var conversation: UUID?        // the chat that asked

    init(_ f: [String: Any], request: [String: Any]) {
        let found = f["found"] as? [String: Any]
        source = (found?["channel"] as? String) ?? (f["source"] as? String ?? "")
        var seen = Set<String>()
        candidates = (f["candidates"] as? [[String: Any]] ?? []).compactMap { c in
            guard let url = c["url"] as? String, !url.isEmpty, seen.insert(url).inserted else { return nil }
            let thumb = (c["thumb"] as? String).flatMap { Data(base64Encoded: $0) }.flatMap { UIImage(data: $0) }
            return Candidate(url: url, title: c["title"] as? String ?? "", date: c["date"] as? String,
                             duration: (c["duration"] as? NSNumber)?.doubleValue,
                             why: (c["why"] as? String) ?? (c["why_not"] as? String) ?? "",
                             suggested: c["suggested"] as? Bool ?? false, thumb: thumb)
        }
        self.request = request
    }
}

struct ScanPicker: View {
    let choice: ScanChoice
    var onWatch: ([String]) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var picked: Set<String> = []

    var body: some View {
        FxSheetStack {
            FxPage(choice.source.isEmpty ? "Videos" : choice.source, leading: .close) {
                LazyVStack(spacing: 0) {
                    ForEach(choice.candidates) { c in row(c) }
                }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                FxDock {
                    FxButton("Watch \(picked.count)", wide: true) {
                        let urls = choice.candidates.map(\.url).filter { picked.contains($0) }
                        dismiss()
                        onWatch(urls)
                    }
                    .disabled(picked.isEmpty)
                }
            }
            .onAppear { picked = Set(choice.candidates.filter(\.suggested).map(\.url)) }
        }
    }

    private func row(_ c: ScanChoice.Candidate) -> some View {
        let on = picked.contains(c.url)
        return Button {
            if picked.contains(c.url) { picked.remove(c.url) } else { picked.insert(c.url) }
        } label: {
            HStack(spacing: 10) {
                FxIcon(on ? "checkmark.circle.fill" : "circle", .l)
                    .foregroundStyle(on ? Fx.accent : Fx.text3)
                if let t = c.thumb {
                    Image(uiImage: t).resizable().scaledToFill().frame(width: 96, height: 54).clipped()
                        .clipShape(RoundedRectangle(cornerRadius: Radius.badge, style: .continuous))
                }
                about(c)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 8)
            .frame(minHeight: Size.plainRow)
            .overlay(alignment: .bottom) { Rectangle().fill(Fx.hairline).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func about(_ c: ScanChoice.Candidate) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(c.title).font(FxFont.sub).foregroundStyle(Fx.text).lineLimit(2)
            Text([c.date, c.duration.map { ScanLive.clock($0) }].compactMap { $0 }.joined(separator: " · "))
                .font(FxFont.micro).foregroundStyle(Fx.text3)
            if !c.why.isEmpty {
                Text(c.why).font(FxFont.micro).foregroundStyle(c.suggested ? Fx.accentText : Fx.text3)
            }
        }
        .multilineTextAlignment(.leading)
    }
}
