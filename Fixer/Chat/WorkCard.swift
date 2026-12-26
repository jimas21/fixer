import SwiftUI

/// Work that goes on by itself on the computer, as the computer describes it: its steps, a question, what it changed.
struct WorkCard: Codable, Equatable {
    struct Step: Codable, Equatable {
        var title: String
        var state: String               // open, now, done, failed, left
        var proven: Bool?               // with "done": false = nothing tested it
        var note: String
    }

    struct Ask: Codable, Equatable {
        var yes: String?                // the exact words that answer it; nil = answered in the chat
        var no: String?
    }

    struct Change: Codable, Equatable {
        var path: String
        var kind: String                // new, changed, deleted
        var plus: Int
        var minus: Int

        var value: String { kind == "deleted" ? "Deleted" : "+\(plus) −\(minus)" }
    }

    var id: String
    var kind: String                    // why it was sent: plan, ask, step, state, report, now
    var state: String                   // running, paused, waiting, finished, stopped, failed
    var minutes: Int
    var steps: [Step]
    var ask: Ask?
    var changes: [Change]
    var cut: Int                        // characters of the changes the computer left out
    var diff: String?                   // the sealed file in the chat's folder that holds the changed lines

    /// From a frame's value. The changed lines themselves are stored by whoever keeps the card.
    init?(_ value: Any?) {
        guard let d = value as? [String: Any], let id = d["id"] as? String else { return nil }
        self.id = id
        kind = d["kind"] as? String ?? ""
        state = d["state"] as? String ?? ""
        minutes = (d["minutes"] as? NSNumber)?.intValue ?? 0
        steps = (d["steps"] as? [[String: Any]] ?? []).map { s in
            Step(title: s["title"] as? String ?? "", state: s["state"] as? String ?? "", proven: s["proven"] as? Bool,
                 note: s["note"] as? String ?? "")
        }
        if let a = d["ask"] as? [String: Any] { ask = Ask(yes: a["yes"] as? String, no: a["no"] as? String) }
        changes = (d["changes"] as? [[String: Any]] ?? []).map { c in
            Change(path: c["path"] as? String ?? "", kind: c["kind"] as? String ?? "",
                   plus: (c["plus"] as? NSNumber)?.intValue ?? 0, minus: (c["minus"] as? NSNumber)?.intValue ?? 0)
        }
        cut = (d["cut"] as? NSNumber)?.intValue ?? 0
    }

    /// A unified diff, by file. A file starts at its two heading lines, and only when it is one of `paths`.
    static func split(_ diff: String, paths: Set<String>) -> [String: [String]] {
        func path(_ line: String) -> String? {
            let name = String(line.dropFirst(4).prefix { $0 != "\t" }).trimmingCharacters(in: .whitespaces)
            if paths.contains(name) { return name }
            let bare = String(name.dropFirst(2))                    // a/… and b/…
            return paths.contains(bare) ? bare : nil
        }
        let lines = diff.components(separatedBy: "\n")
        var out: [String: [String]] = [:]
        var current: String?
        var i = 0
        while i < lines.count {
            let line = lines[i]
            if line.hasPrefix("--- "), i + 1 < lines.count, lines[i + 1].hasPrefix("+++ "),
               let next = path(lines[i + 1]) ?? path(line) {
                current = next
                i += 2
                continue
            }
            if line.hasPrefix("diff --git ") { current = nil }
            if let current { out[current, default: []].append(line) }
            i += 1
        }
        return out
    }
}

/// The work of this chat that goes on by itself: what it is doing, its steps, Pause and Stop.
struct WorkJobCard: View {
    let job: Chat.Job
    let pause: (Bool) -> Void
    let stop: () -> Void
    let showLine: () -> Void

    private var paused: Bool { job.work?.state == "paused" }
    private var canPause: Bool { ["running", "waiting", "paused"].contains(job.work?.state ?? "") }

    var body: some View {
        FxCard {
            VStack(alignment: .leading, spacing: Space.compact) {
                head
                if let steps = job.work?.steps, !steps.isEmpty { list(steps) }
                buttons
            }
        }
        .transition(.opacity)
        .accessibilityElement(children: .contain)
    }

    private var head: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: Space.tight) {
                Text(verbatim: job.title).font(FxFont.subBold).foregroundStyle(Fx.text).lineLimit(1)
                Spacer(minLength: 0)
                if let minutes = job.work?.minutes, minutes > 0 {
                    Text(WorkStep.duration(Double(minutes) * 60)).font(FxFont.small).foregroundStyle(Fx.text3)
                }
            }
            Text(verbatim: job.status).font(FxFont.small).foregroundStyle(Fx.text2).lineLimit(2)
        }
    }

    private func list(_ steps: [WorkCard.Step]) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                WorkStepLine(step: step, paused: paused)
            }
        }
    }

    private var buttons: some View {
        HStack(spacing: Space.tight) {
            Button(action: showLine) {
                FxIcon("list.bullet").foregroundStyle(Fx.text2).iconButton()
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Queue")
            Spacer(minLength: 0)
            if canPause {
                FxButton(paused ? "Resume" : "Pause", icon: paused ? "play.fill" : "pause.fill", kind: .small) { pause(!paused) }
            }
            FxButton("Stop", icon: "stop.fill", kind: .small, action: stop)
        }
    }
}

private struct WorkStepLine: View {
    let step: WorkCard.Step
    let paused: Bool

    private var unproven: Bool { step.state == "done" && step.proven == false }

    private var word: String {
        switch step.state {
        case "now": return "Now"
        case "done": return unproven ? "Not Proven" : "Done"
        case "failed": return "Failed"
        case "left": return "Left"
        default: return "Open"
        }
    }

    /// At the right: what the computer noted, else a state the mark alone doesn't say.
    private var value: String {
        if unproven { return word }
        if !step.note.isEmpty { return step.note }
        return step.state == "failed" || step.state == "left" ? word : ""
    }

    var body: some View {
        HStack(alignment: .top, spacing: Space.tight) {
            mark.frame(width: 18, height: 18)
            Text(verbatim: step.title).font(FxFont.small).foregroundStyle(step.state == "open" ? Fx.text3 : Fx.text)
            Spacer(minLength: 0)
            if !value.isEmpty {
                Text(verbatim: value).font(FxFont.tiny).foregroundStyle(Fx.text3).multilineTextAlignment(.trailing).lineLimit(2)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(step.title)
        .accessibilityValue([word, unproven ? "" : step.note].filter { !$0.isEmpty }.joined(separator: ", "))
    }

    @ViewBuilder private var mark: some View {
        switch step.state {
        case "now":
            if paused { FxIcon("pause.circle", .s).foregroundStyle(Fx.text2) } else { FxSpinner() }
        case "done":
            FxIcon(unproven ? "eye" : "checkmark.circle.fill", .s).foregroundStyle(unproven ? Fx.pending : Fx.online)
        case "failed": FxIcon("xmark.circle.fill", .s).foregroundStyle(Fx.danger)
        case "left": FxIcon("minus.circle", .s).foregroundStyle(Fx.text3)
        default: FxIcon("circle", .s).foregroundStyle(Fx.offDot)
        }
    }
}

/// Under a message of that work: what it changed, and No / Approve while its question is open.
struct WorkAnswer: View {
    let card: WorkCard
    let conversation: UUID
    let open: Bool                  // still the question being asked
    let canAnswer: Bool
    let onAnswer: (Bool) -> Void
    @State private var showChanges = false

    var body: some View {
        if !card.changes.isEmpty {
            FxButton("Changes", kind: .small) { showChanges = true }
                .sheet(isPresented: $showChanges) {
                    FxSheetStack { WorkChangesPage(card: card, conversation: conversation) }
                }
        }
        if open, let ask = card.ask, ask.yes != nil {
            HStack(spacing: Space.tight) {
                if ask.no != nil { FxButton("No", kind: .text) { onAnswer(false) } }
                FxButton("Approve") { onAnswer(true) }
            }
            .disabled(!canAnswer)
            .frame(maxWidth: .infinity, alignment: .trailing)
        }
    }
}

private struct WorkChangesPage: View {
    let card: WorkCard
    let conversation: UUID
    @State private var parts: [String: [String]] = [:]

    var body: some View {
        FxPage("Changes", leading: .close) {
            FxGroup {
                ForEach(Array(card.changes.enumerated()), id: \.offset) { _, change in
                    row(change)
                }
                if card.cut > 0 { FxRow("Not Shown", value: "\(card.cut) characters") }
            }
        }
        .task { await load() }
    }

    @ViewBuilder private func row(_ change: WorkCard.Change) -> some View {
        if let lines = parts[change.path] {
            FxLinkRow(change.path, value: change.value) {
                WorkDiffPage(title: (change.path as NSString).lastPathComponent, lines: lines)
            }
        } else {
            FxRow(change.path, value: change.value)
        }
    }

    private func load() async {
        guard let file = card.diff else { return }
        let conv = conversation
        let paths = Set(card.changes.map(\.path))
        let found = await Task.detached(priority: .userInitiated) { () -> [String: [String]] in
            guard let text = History.words(file, in: conv) else { return [:] }
            return WorkCard.split(text, paths: paths)
        }.value
        parts = found
    }
}

private struct WorkDiffPage: View {
    let title: String
    let lines: [String]

    var body: some View {
        FxPage(title) {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(lines.indices, id: \.self) { i in
                    Text(verbatim: lines[i].isEmpty ? " " : lines[i])
                        .font(FxFont.code)
                        .foregroundStyle(tint(lines[i]))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .textSelection(.enabled)
            .padding(.top, Space.gap)
        }
    }

    private func tint(_ line: String) -> Color {
        if line.hasPrefix("+") { return Fx.online }
        if line.hasPrefix("-") { return Fx.danger }
        return line.hasPrefix("@@") ? Fx.text3 : Fx.text2
    }
}
