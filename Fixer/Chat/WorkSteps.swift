import SwiftUI

/// One thing a turn did, kept with its answer: read from the status lines the computer sends.
struct WorkStep: Codable, Equatable, Identifiable {
    enum Kind: String, Codable { case web, page, picture, video, file, skill, check, other }
    var id = UUID()
    var kind: Kind
    var title: String
    var detail = ""
    var seconds: Double? = nil

    /// The step a status line stands for; nil for lines that are not kept ("Thinking…", "Loading model…").
    static func from(status line: String) -> WorkStep? {
        if line.hasPrefix("Searching: ") {
            let rest = String(line.dropFirst("Searching: ".count)).trimmingCharacters(in: CharacterSet(charactersIn: "… "))
            return WorkStep(kind: .web, title: "Searched the Web", detail: rest)
        }
        if line.hasPrefix("Reading the file") { return WorkStep(kind: .file, title: "Read a File") }
        if line.hasPrefix("Writing the file") { return WorkStep(kind: .file, title: "Wrote a File") }
        if line.hasPrefix("Reading ") {
            let host = String(line.dropFirst("Reading ".count)).trimmingCharacters(in: CharacterSet(charactersIn: "… "))
            guard host.contains("."), !host.contains(" ") else { return nil }
            return WorkStep(kind: .page, title: "Read a Page", detail: host)
        }
        if line.hasPrefix("Looking for pictures") || line.hasPrefix("Hunting for pictures") {
            return WorkStep(kind: .picture, title: "Found Pictures")
        }
        if line.hasPrefix("Opening the video") { return WorkStep(kind: .video, title: "Opened the Video") }
        if line.hasPrefix("Looking at it") { return WorkStep(kind: .check, title: "Checked the Picture") }
        return nil
    }

    /// The title while the step is still going on.
    var runningTitle: String {
        switch title {
        case "Searched the Web": return "Searching the Web"
        case "Read a Page": return "Reading a Page"
        case "Read a File": return "Reading a File"
        case "Wrote a File": return "Writing a File"
        case "Found Pictures": return "Finding Pictures"
        case "Opened the Video": return "Opening the Video"
        case "Checked the Picture": return "Checking the Picture"
        default: return title
        }
    }

    var icon: String {
        switch kind {
        case .web, .page: return "globe"
        case .picture: return "photo"
        case .video: return "film"
        case .file: return "doc"
        case .skill: return "book"
        case .check: return "eye"
        case .other: return "checkmark.circle"
        }
    }

    /// "9 sec", "1 min 5 sec".
    static func duration(_ seconds: Double) -> String {
        let n = seconds.isFinite ? Int(max(0, min(seconds, 1e7)).rounded()) : 0
        if n < 60 { return "\(n) sec" }
        return n % 60 == 0 ? "\(n / 60) min" : "\(n / 60) min \(n % 60) sec"
    }
}

/// The turn being worked on now.
struct LiveWork: Equatable {
    let message: UUID
    let started: Date
    var step: WorkStep? = nil
    var stepStarted = Date()
}

/// What is going on this moment: its words and when it began.
struct RunningWork: Equatable {
    var title: String
    var detail = ""
    var since: Date
}

/// "Worked for 42 sec · 4 steps" over an answer, and the steps under it. While work goes on it counts, and the steps
/// are open until the answer's first words arrive (unless he opened or closed them himself).
struct WorkLine: View {
    var steps: [WorkStep] = []
    var thought: String? = nil
    var seconds: Double? = nil              // finished: how long it took
    var stopped = false
    var since: Date? = nil                  // working: counted from here
    var before: Double = 0                  // working: seconds already counted
    var running: RunningWork? = nil
    var answered = false                    // the answer's words have begun
    var progress: Double? = nil
    var showQueue: (() -> Void)? = nil

    @State private var userOpen: Bool? = nil
    @State private var thinkingOpen = false

    private var working: Bool { since != nil }
    private var hasMore: Bool { !steps.isEmpty || !(thought ?? "").isEmpty || running != nil }
    private var open: Bool { hasMore && (userOpen ?? (working && !answered)) }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            HStack(spacing: Space.tight) {
                header
                if let showQueue {
                    Button(action: showQueue) {
                        FxIcon("list.bullet").foregroundStyle(Fx.text3).iconButton()
                    }
                    .buttonStyle(FxPressStyle())
                    .accessibilityLabel("Queue")
                }
            }
            if let progress { FxProgressBar(progress).frame(width: 160) }
            if open { tree.transition(.opacity) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .fxAnimation(Motion.base, value: open)
    }

    private var header: some View {
        Button {
            if hasMore { userOpen = !open }
        } label: {
            HStack(spacing: 6) {
                headerWords
                if hasMore { FxIcon(open ? "chevron.down" : "chevron.right", .xs) }
            }
            .font(FxFont.sub)
            .foregroundStyle(Fx.text3)
            .frame(minHeight: 28)
            .contentShape(FxTallShape(by: 8))
        }
        .buttonStyle(FxPressStyle())
        .accessibilityValue(hasMore ? (open ? "Open" : "Closed") : "")
    }

    @ViewBuilder private var headerWords: some View {
        if let since {
            TimelineView(.periodic(from: since, by: 1)) { context in
                Text("Working for \(WorkStep.duration(before + context.date.timeIntervalSince(since)))")
                    .monospacedDigit()
            }
        } else {
            Text(finished)
        }
    }

    private var finished: String {
        let took = WorkStep.duration(seconds ?? 0)
        if stopped { return "Stopped after \(took)" }
        if steps.isEmpty { return "Worked for \(took)" }
        return "Worked for \(took) · \(steps.count) \(steps.count == 1 ? "step" : "steps")"
    }

    private var tree: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(steps) { step in branch(done(step)) }
            if let thought, !thought.isEmpty { branch(thinking(thought)) }
            if let running { branch(runningRow(running)) }
        }
        .padding(.leading, Space.compact)
        .overlay(alignment: .leading) { Rectangle().fill(Fx.hairline).frame(width: 2) }
    }

    private func branch<Row: View>(_ row: Row) -> some View {
        row.overlay(alignment: .topLeading) {
            Rectangle().fill(Fx.hairline)
                .frame(width: Space.compact, height: 1)
                .offset(x: -Space.compact, y: Size.step / 2)
        }
    }

    private func capsule(_ icon: String?, _ title: String, _ detail: String) -> some View {
        HStack(spacing: Space.tight) {
            if let icon { FxIcon(icon, .s).foregroundStyle(Fx.online) } else { FxSpinner() }
            Text(title).font(FxFont.subBold).foregroundStyle(Fx.text).lineLimit(1).layoutPriority(1)
            if !detail.isEmpty { Text(detail).font(FxFont.sub).foregroundStyle(Fx.text3).lineLimit(1) }
        }
        .padding(.leading, 10)
        .padding(.trailing, Space.compact)
        .frame(minHeight: Size.step)
        .background(Capsule().fill(icon == nil ? Fx.card : Fx.workRow))
        .overlay(Capsule().strokeBorder(icon == nil ? Fx.hairline : Fx.onlineEdge, lineWidth: 1))
    }

    private func done(_ step: WorkStep) -> some View {
        var detail = step.detail
        if detail.isEmpty, let took = step.seconds, step.kind == .picture || step.kind == .video {
            detail = WorkStep.duration(took)
        }
        return capsule(step.icon, step.title, detail).accessibilityElement(children: .combine)
    }

    private func runningRow(_ now: RunningWork) -> some View {
        TimelineView(.periodic(from: now.since, by: 1)) { context in
            let count = WorkStep.duration(context.date.timeIntervalSince(now.since))
            capsule(nil, now.title, now.detail.isEmpty ? count : "\(now.detail) · \(count)")
                .accessibilityElement(children: .combine)
        }
    }

    /// The model's reasoning: the last entry, its text behind a tap.
    private func thinking(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { thinkingOpen.toggle() } label: {
                capsule("brain", "Thinking", "").contentShape(FxTallShape(by: 4))
            }
            .buttonStyle(FxPressStyle())
            .accessibilityValue(thinkingOpen ? "Open" : "Closed")
            if thinkingOpen {
                ViewThatFits(in: .vertical) {
                    thoughtText(text)
                    ScrollView { thoughtText(text) }
                }
                .frame(maxHeight: 160)
                .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
            }
        }
    }

    private func thoughtText(_ text: String) -> some View {
        Text(text)
            .font(FxFont.small)
            .foregroundStyle(Fx.text2)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.compact)
    }
}
