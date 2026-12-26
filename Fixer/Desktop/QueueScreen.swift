import SwiftUI

/// Everything the computer is doing or holding for the phone (11-17, "it keeps getting backed up and I can't do
/// anything"): what's being made now with its progress, what waits in line (stop, move up, run next), finished work
/// waiting to be collected, how full the graphics card and memory are, Stop Everything and Free Up Computer.
struct QueueScreen: View {
    var inSheet = false
    var chat: Chat?                              // handed to the free-up flow; nil where the screen has none
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var lock = AppLock.shared
    @State private var queue: PCQueue?
    @State private var failed: String?
    @State private var oldComputer = false
    @State private var confirmStop = false
    @State private var note: String?
    @State private var working = false
    @State private var ask: TidyAsk?

    private var running: [PCJob] { (queue?.jobs ?? []).filter { $0.state == "running" } }
    private var waiting: [PCJob] {
        (queue?.jobs ?? []).filter { $0.state == "waiting" }.sorted { ($0.position ?? 0) < ($1.position ?? 0) }
    }
    private var held: [PCJob] { (queue?.jobs ?? []).filter { $0.state == "ready" || $0.state == "failed" } }

    var body: some View {
        FxPage("Queue", leading: inSheet ? .close : .back) {
            page
        }
        .task {
            while !Task.isCancelled {
                await refresh()
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
        .refreshable { await refresh() }
        .confirmationDialog("Stop Everything?", isPresented: $confirmStop, titleVisibility: .visible) {
            Button("Stop Everything", role: .destructive) { stopAll() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Finished work the computer was holding is dropped.")
        }
        .tidyFlow($ask, chat: chat, onDone: { words in
            note = words
            Task { await refresh() }
        })
    }

    // MARK: sections

    @ViewBuilder private var page: some View {
        if !desktop.isOn {
            FxEmpty("Not Connected", icon: "desktopcomputer")
        } else if oldComputer {
            FxGroup {
                FxRow("Update Fixer Desktop")
                FxButtonRow("Stop Everything", icon: "stop.fill", tint: Fx.danger) { desktop.stopAll() }
            }
        } else {
            message
            nowSection
            if !waiting.isEmpty { lineSection }
            if !held.isEmpty { heldSection }
            computerSection
            recentSection
            actionsSection
        }
    }

    @ViewBuilder private var message: some View {
        if let note {
            Text(note).font(FxFont.sub).foregroundStyle(Fx.text2)
        } else if let failed, queue == nil {
            Text(failed).font(FxFont.sub).foregroundStyle(Fx.text2)
        }
    }

    private var nowSection: some View {
        FxGroup("Now") {
            if running.isEmpty { FxRow("Nothing Running", tint: Fx.text3) }
            ForEach(running) { job in runningRow(job) }
        }
    }

    private func runningRow(_ job: PCJob) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            Text(title(job)).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(2)
            if let p = job.progress { FxProgressBar(p) }
            HStack(spacing: Space.tight) {
                Text(progressLine(job)).font(FxFont.sub).foregroundStyle(Fx.text3).lineLimit(2)
                Spacer(minLength: 0)
                FxButton("Stop", kind: .quiet) { stop(job) }
                    .disabled(working)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, Space.compact)
    }

    private func progressLine(_ job: PCJob) -> String {
        let line = sealed(job) ? "" : job.status
        guard let eta = job.etaSeconds, eta > 0 else { return line }
        return [line, "\(max(1, Int((Double(eta) / 60).rounded()))) min left"].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var lineSection: some View {
        FxGroup("Waiting") {
            ForEach(waiting) { job in waitingRow(job) }
        }
    }

    private func waitingRow(_ job: PCJob) -> some View {
        HStack(spacing: Space.compact) {
            FxCount(job.position ?? 0)
                .accessibilityLabel(Self.ordinal(job.position ?? 0))
            Text(title(job)).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(2)
            Spacer(minLength: 0)
        }
        .frame(minHeight: Size.row)
        .contentShape(Rectangle())
        .contextMenu {
            Button("Run Next", systemImage: "arrow.up.to.line") { move(job, to: 1) }
            Button("Move Up", systemImage: "arrow.up") { move(job, to: max(1, (job.position ?? 1) - 1)) }
            Button("Move Down", systemImage: "arrow.down") { move(job, to: (job.position ?? 1) + 1) }
            Button("Stop", systemImage: "xmark", role: .destructive) { stop(job) }
        }
        .swipeToDelete(title(job)) { stop(job) }
        .accessibilityElement(children: .combine)
        .accessibilityAction(named: "Run Next") { move(job, to: 1) }
    }

    private var heldSection: some View {
        FxGroup("Finished") {
            ForEach(held) { job in heldRow(job) }
        }
    }

    private func heldRow(_ job: PCJob) -> some View {
        VStack(alignment: .leading, spacing: Space.half) {
            HStack(spacing: Space.tight) {
                Text(title(job)).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(2)
                Spacer(minLength: 0)
                if job.state != "failed", let keep = job.keepSeconds {
                    Text("\(max(1, Int((Double(keep) / 60).rounded()))) min")
                        .font(FxFont.body).foregroundStyle(Fx.text3).lineLimit(1)
                        .accessibilityLabel("Kept for \(max(1, Int((Double(keep) / 60).rounded()))) more minutes")
                }
                if job.state == "ready", job.mine {
                    FxButton("Collect", kind: .small) { Task { await JobInbox.shared.sweep() } }
                }
            }
            if job.state == "failed" {
                Text(sealed(job) || (job.error ?? "").isEmpty ? "It didn’t work." : job.error ?? "")
                    .font(FxFont.small).foregroundStyle(Fx.errorText)
            }
        }
        .frame(maxWidth: .infinity, minHeight: Size.row, alignment: .leading)
        .contentShape(Rectangle())
        .contextMenu {
            Button("Remove", systemImage: "trash", role: .destructive) { stop(job) }
        }
        .swipeToDelete(title(job)) { stop(job) }
    }

    @ViewBuilder private var computerSection: some View {
        if let q = queue {
            FxGroup("Computer") {
                meter("Graphics Memory", used: q.cardUsed, total: q.cardTotal)
                meter("Memory", used: q.memUsed, total: q.memTotal)
                FxRow("Chat", value: brainText(q))
            }
        }
    }

    private func meter(_ name: String, used: Double, total: Double) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            HStack(spacing: Space.tight) {
                Text(name).font(FxFont.body).foregroundStyle(Fx.text)
                Spacer(minLength: 0)
                Text("\(Self.fmt(used)) of \(Self.fmt(total)) GB").font(FxFont.body).foregroundStyle(Fx.text3)
                    .lineLimit(1)
            }
            FxProgressBar(used / max(total, 0.1))
        }
        .padding(.vertical, Space.compact)
        .accessibilityElement(children: .combine)
    }

    /// How long things really took on this computer since it started (11-17), so models can be compared on speed.
    @ViewBuilder private var recentSection: some View {
        if let q = queue, !q.averages.isEmpty || !q.recent.isEmpty {
            FxGroup("Recent") {
                ForEach(q.averages) { a in
                    FxRow(averageTitle(a), value: Self.secs(a.totalS))
                        .accessibilityHint(averageLine(a))
                        .contextMenu { Text(averageLine(a)) }
                }
                if !q.recent.isEmpty {
                    FxLinkRow("Last \(q.recent.count) Jobs") { QueueJobsPage(jobs: q.recent) }
                }
            }
        }
    }

    private func averageTitle(_ a: PCTimingAverage) -> String {
        a.model + " · " + a.kind + (a.explicit ? " · 18+" : "")
    }

    private func averageLine(_ a: PCTimingAverage) -> String {
        var line = "\(Self.secs(a.totalS)) usually (\(a.n) made)"
        if let warm = a.warmTotalS, a.coldTotalS != nil { line += " · \(Self.secs(warm)) when ready" }
        if let cold = a.coldTotalS { line += " · \(Self.secs(cold)) when it had to load" }
        return line
    }

    private var actionsSection: some View {
        FxGroup {
            FxButtonRow("Stop Everything", icon: "stop.fill", tint: Fx.danger) {
                if running.isEmpty && waiting.isEmpty && held.isEmpty { stopAll() } else { confirmStop = true }
            }
            .disabled(working)
            FxButtonRow("Free Up Computer", icon: "memorychip") { ask = .free }
        }
    }

    // MARK: work

    private func brainText(_ q: PCQueue) -> String {
        switch q.brainState {
        case "ready": return "Ready"
        case "loading": return "Starting…"
        case "paused": return "Paused"
        default: return "Off"
        }
    }

    private func refresh() async {
        guard desktop.isOn else { return }
        do {
            let q = try await desktop.queueList()
            queue = q
            failed = nil
            oldComputer = false
            // Finished work for this iPhone is collected where it was asked for; the row goes on the next refresh.
            if q.jobs.contains(where: { $0.mine && $0.state == "ready" }) { Task { await JobInbox.shared.sweep() } }
        } catch {
            if Desktop.isOldComputer(error) { oldComputer = true } else { failed = error.localizedDescription }
        }
    }

    private func stop(_ job: PCJob) { act { _ = try await desktop.cancelJobs([job.id]) } }

    private func move(_ job: PCJob, to position: Int) { act { _ = try await desktop.moveJob(job.id, to: position) } }

    private func stopAll() { act { _ = try await desktop.stopAllNow() } }

    /// Runs one action, shows its error if it failed, and refreshes.
    private func act(_ work: @escaping () async throws -> Void) {
        Task {
            working = true
            note = nil
            do { try await work() } catch { note = error.localizedDescription }
            working = false
            await refresh()
        }
    }

    // MARK: words

    /// Another mode's work, another phone's, or everything while Fixer is locked: what kind it is, never its words.
    private func sealed(_ job: PCJob) -> Bool {
        lock.sessionHidden || !job.mine || !Modes.belongs(job.room, to: modes.room)
    }

    private func title(_ job: PCJob) -> String {
        sealed(job) || job.label.isEmpty ? Self.kindWord(job.kind) : Self.kindWord(job.kind) + ": " + job.label
    }

    static func kindWord(_ kind: String) -> String {
        switch kind {
        case "picture": return "Picture"
        case "pictures": return "Pictures"
        case "edit": return "Photo Edit"
        case "change": return "Change"
        case "video": return "Video"
        case "song": return "Song"
        case "video_scan": return "Video Scan"
        case "hunt": return "Picture Hunt"
        case "voice": return "Voice"
        case "chat": return "Reply"
        case "album": return "Album"
        case "artwork": return "Artwork"
        case "cutout": return "Cut-out"
        case "upscale": return "Sharpen and Enlarge"
        case "remove": return "Removing a Model"
        default: return "Work"
        }
    }

    static func ordinal(_ n: Int) -> String {
        let tens = n % 100
        if (11...13).contains(tens) { return "\(n)th" }
        switch n % 10 {
        case 1: return "\(n)st"
        case 2: return "\(n)nd"
        case 3: return "\(n)rd"
        default: return "\(n)th"
        }
    }

    static func fmt(_ x: Double) -> String { String(format: "%.1f", x) }

    /// "9.4 s" for short times, "41 s" once it is past a hundred.
    static func secs(_ x: Double) -> String { x >= 100 ? "\(Int(x.rounded())) s" : "\(fmt(x)) s" }
}

/// The last jobs one by one: what each was and where its time went.
private struct QueueJobsPage: View {
    let jobs: [PCTiming]

    var body: some View {
        FxPage("Last \(jobs.count) Jobs") {
            FxGroup {
                ForEach(jobs) { t in row(t) }
            }
        }
    }

    private func row(_ t: PCTiming) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: Space.tight) {
                Text(heading(t)).font(FxFont.sub).foregroundStyle(Fx.text).lineLimit(2)
                Spacer(minLength: 0)
                Text(QueueScreen.secs(t.totalS)).font(FxFont.sub).foregroundStyle(Fx.text3).lineLimit(1)
            }
            Text(parts(t)).font(FxFont.tiny).foregroundStyle(Fx.text3)
        }
        .frame(maxWidth: .infinity, minHeight: Size.row, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private func heading(_ t: PCTiming) -> String {
        var words = [t.model.isEmpty ? QueueScreen.kindWord(t.kind) : t.model, QueueScreen.kindWord(t.kind).lowercased()]
        if let mp = t.mp { words.append("\(QueueScreen.fmt(mp)) MP") }
        if let steps = t.steps { words.append("\(steps) steps") }
        if t.explicit { words.append("18+") }
        return words.joined(separator: " · ")
    }

    private func parts(_ t: PCTiming) -> String {
        var words: [String] = []
        if t.loadS >= 0.5 { words.append("loading \(QueueScreen.secs(t.loadS))") }
        if t.drawS >= 0.5 { words.append("drawing \(QueueScreen.secs(t.drawS))") }
        if t.enhance, t.enhanceS >= 0.5 { words.append("enhancing \(QueueScreen.secs(t.enhanceS))") }
        if t.loaded { words.append("had to load a model") }
        if !t.ok { words.append("didn’t finish") }
        return words.joined(separator: " · ")
    }
}
