import SwiftUI

/// One thing a turn did, kept with its answer: sent by the computer, or read from an older one's status lines.
struct WorkStep: Codable, Equatable, Identifiable {
    enum Kind: String, Codable { case web, page, picture, video, file, skill, check, other, think, code, note, wait }
    var id = UUID()
    var kind: Kind
    var title: String
    var detail = ""
    var seconds: Double? = nil
    // From the computer's step frames: all Optional, so chats saved by older builds still load.
    var key: String? = nil          // the computer's name for it: its second frame closes the same step
    var link: String? = nil         // the page it read
    var text: String? = nil         // what opens under it: the thinking itself, the pages a search found
    var failed: Bool? = nil
    var began: Date? = nil          // only while it goes on

    /// Sent as begun, and not yet as over.
    var isOpen: Bool { key != nil && seconds == nil }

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

    /// A step frame's value: a new step, or the end of one that is there. The step as it stands now, nil when unreadable.
    @discardableResult
    static func take(_ value: Any?, into steps: inout [WorkStep]) -> WorkStep? {
        guard let v = value as? [String: Any], let key = v["id"] as? String, let title = v["title"] as? String else { return nil }
        var step = WorkStep(kind: Kind(rawValue: v["kind"] as? String ?? "") ?? .other, title: title)
        step.key = key
        step.detail = v["what"] as? String ?? ""
        step.link = v["link"] as? String
        step.text = v["text"] as? String
        step.failed = v["failed"] as? Bool
        step.seconds = (v["seconds"] as? NSNumber)?.doubleValue
        guard let i = steps.lastIndex(where: { $0.key == key }) else {
            if step.isOpen { step.began = Date() }
            steps.append(step)
            return step
        }
        // the last row of a long answer is used again for each later step: that one begins now
        if step.isOpen {
            let same = steps[i].isOpen && steps[i].title == step.title && steps[i].detail == step.detail
            step.began = same ? steps[i].began ?? Date() : Date()
        }
        step.id = steps[i].id
        step.text = step.text ?? steps[i].text
        steps[i] = step
        return step
    }

    /// A status line without the time the computer may put at its end ("… · 1 min 5 sec"), and that time.
    static func timed(_ line: String) -> (words: String, seconds: Double?) {
        guard let cut = line.range(of: " · ", options: .backwards) else { return (line, nil) }
        let parts = line[cut.upperBound...].split(separator: " ")
        guard parts.count == 2 || parts.count == 4 else { return (line, nil) }
        var total = 0.0
        for i in stride(from: 0, to: parts.count, by: 2) {
            guard let n = Double(parts[i]) else { return (line, nil) }
            switch parts[i + 1] {
            case "min": total += n * 60
            case "sec": total += n
            default: return (line, nil)
            }
        }
        return (String(line[..<cut.lowerBound]), total)
    }

    /// A step met while it was already going on: the computer's line says since when.
    static func hear(_ line: String, in steps: inout [WorkStep]) {
        guard let ran = timed(line).seconds, let i = steps.lastIndex(where: \.isOpen) else { return }
        let began = Date().addingTimeInterval(-ran)
        if let now = steps[i].began, now.timeIntervalSince(began) < 2 { return }
        steps[i].began = began
    }

    /// The answer is over: what never heard its end counts as ended now.
    static func close(_ steps: inout [WorkStep]) {
        for i in steps.indices where steps[i].isOpen {
            steps[i].seconds = steps[i].began.map { Date().timeIntervalSince($0) } ?? 0
            steps[i].began = nil
        }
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
        case .think: return "brain"
        case .code: return "chevron.left.forwardslash.chevron.right"
        case .note: return "note.text"
        case .wait: return "clock"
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
    var line = ""                   // the status line shown now, without its time
    var told = false                // the computer sends the steps itself
}

/// What is going on this moment: its words and when it began.
struct RunningWork: Equatable {
    var title: String
    var detail = ""
    var since: Date
}

/// "Worked for 42 sec · 4 steps" over an answer, and the steps under it. While work goes on it counts, and the steps
/// are open until the answer's first words arrive (unless he opened or closed them himself). Folded, the one going on now
/// still shows until the answer is finished.
struct WorkLine: View {
    var steps: [WorkStep] = []
    var thought: String? = nil
    var seconds: Double? = nil              // finished: how long it took
    var stopped = false
    var since: Date? = nil                  // working: counted from here
    var before: Double = 0                  // working: seconds already counted
    var running: RunningWork? = nil
    var status: String? = nil               // working: what the computer says it is doing, for the newest open step
    var answered = false                    // the answer's words have begun
    var progress: Double? = nil
    var showQueue: (() -> Void)? = nil

    @State private var userOpen: Bool? = nil
    @State private var thinkingOpen = false
    @State private var openRows: Set<UUID> = []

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
            if open {
                tree.transition(.opacity)
            } else if let now = goingOn {
                runningRow(now).padding(.leading, Space.compact)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .fxAnimation(Motion.base, value: open)
    }

    /// What runs this moment, for the folded list.
    private var goingOn: RunningWork? {
        guard working else { return nil }
        if let running { return running }
        return steps.last(where: \.isOpen).map { going($0) }
    }

    /// A step going on. The newest one has the computer's own line; what the step is about goes beside it unless the line
    /// says more itself.
    private func going(_ step: WorkStep) -> RunningWork {
        let since = step.began ?? Date()
        guard let status, !status.isEmpty, status != "Working…", steps.last(where: \.isOpen)?.id == step.id else {
            return RunningWork(title: step.title, detail: step.detail, since: since)
        }
        return RunningWork(title: status, detail: status.hasPrefix(step.title) ? step.detail : "", since: since)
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
            ForEach(steps) { step in branch(row(step)) }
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

    /// A step: a tap opens its text, or the page it read.
    @ViewBuilder private func row(_ step: WorkStep) -> some View {
        if let text = step.text, !text.isEmpty {
            let isOpen = openRows.contains(step.id)
            VStack(alignment: .leading, spacing: 6) {
                Button { openRows.formSymmetricDifference([step.id]) } label: {
                    state(step).contentShape(FxTallShape(by: 4))
                }
                .buttonStyle(FxPressStyle())
                .accessibilityValue(isOpen ? "Open" : "Closed")
                if isOpen { textBox(text) }
            }
        } else if let link = step.link, let url = URL(string: link) {
            Link(destination: url) { state(step).contentShape(FxTallShape(by: 4)) }
                .buttonStyle(FxPressStyle())
        } else {
            state(step)
        }
    }

    @ViewBuilder private func state(_ step: WorkStep) -> some View {
        if working, step.isOpen {
            runningRow(going(step))
        } else {
            done(step)
        }
    }

    private func capsule(_ icon: String?, _ title: String, _ detail: String, time: String = "") -> some View {
        HStack(spacing: Space.tight) {
            if let icon { FxIcon(icon, .s).foregroundStyle(Fx.online) } else { FxSpinner() }
            Text(title).font(FxFont.subBold).foregroundStyle(Fx.text).lineLimit(1).layoutPriority(1)
            if !detail.isEmpty { Text(verbatim: detail).font(FxFont.sub).foregroundStyle(Fx.text3).lineLimit(1) }
            if !time.isEmpty { Text(verbatim: time).font(FxFont.small).foregroundStyle(Fx.text4).fixedSize() }
        }
        .padding(.leading, 10)
        .padding(.trailing, Space.compact)
        .frame(minHeight: Size.step)
        .background(Capsule().fill(icon == nil ? Fx.card : Fx.workRow))
        .overlay(Capsule().strokeBorder(icon == nil ? Fx.hairline : Fx.onlineEdge, lineWidth: 1))
    }

    private func done(_ step: WorkStep) -> some View {
        let took = step.seconds ?? 0
        return capsule(step.failed == true ? "xmark.circle" : step.icon, step.title, step.detail,
                       time: step.failed == true ? "Failed" : took >= 0.5 ? WorkStep.duration(took) : "")
            .accessibilityElement(children: .combine)
    }

    private func runningRow(_ now: RunningWork) -> some View {
        TimelineView(.periodic(from: now.since, by: 1)) { context in
            let count = WorkStep.duration(context.date.timeIntervalSince(now.since))
            capsule(nil, now.title, now.detail, time: count)
                .accessibilityElement(children: .combine)
        }
    }

    /// The model's reasoning in one piece, as an older computer sends it: the last entry, its text behind a tap.
    private func thinking(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { thinkingOpen.toggle() } label: {
                capsule("brain", "Thinking", "").contentShape(FxTallShape(by: 4))
            }
            .buttonStyle(FxPressStyle())
            .accessibilityValue(thinkingOpen ? "Open" : "Closed")
            if thinkingOpen { textBox(text) }
        }
    }

    private func textBox(_ text: String) -> some View {
        ViewThatFits(in: .vertical) {
            thoughtText(text)
            ScrollView { thoughtText(text) }
        }
        .frame(maxHeight: 240)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
    }

    private func thoughtText(_ text: String) -> some View {
        Text(verbatim: text)
            .font(FxFont.small)
            .foregroundStyle(Fx.text2)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.compact)
    }
}
