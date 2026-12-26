import SwiftUI

/// Clear everything, in three stages: what will be erased (counts, on this iPhone and on the computer, and what
/// stays), then each part ticked off as it goes, then a check that nothing is left and a summary.
struct ClearEverythingView: View {
    @ObservedObject var chat: Chat
    var onClear: () -> Void                    // the chat screen drops its draft, attachment and viewers
    var onFinished: () -> Void                 // closes History
    var startNow = false                       // already confirmed by the caller, go straight to erasing
    @AppStorage(TidyText.keepSongsKey) private var keepSongs = true    // 11-20: the saved "Keep my songs" setting
    @ObservedObject private var desktop = Desktop.shared
    @Environment(\.fxInSheet) private var inSheet

    @State private var inventory = History.inventory()
    @State private var created = CreateStore.shared.count            // every mode's
    @State private var library = LibraryVault.inventory()
    @State private var stage = Stage.review
    @State private var steps: [Step] = []
    @State private var confirm = false
    @State private var summary: [String] = []
    @State private var computerNotes: [String] = []      // what the computer says it erased, and what it couldn't
    private var takeSongs: Bool { !keepSongs }
    private var songCount: Int { SongStore.count }                  // every mode's

    enum Stage { case review, erasing, finished }
    enum Mark { case waiting, working, done, warning, failed }
    struct Step: Identifiable {
        let id: String
        let title: String
        var value: String?
        var mark = Mark.waiting
    }

    var body: some View {
        FxPage("Erase Everything", leading: startNow || stage == .erasing ? .none : .back) {
            if stage == .review && !startNow { review } else { progress }
        }
        .environment(\.fxInSheet, startNow || inSheet)
        .task { if startNow, stage == .review { await run() } }
        .interactiveDismissDisabled(stage == .erasing)
        .confirmationDialog("Erase Everything?", isPresented: $confirm, titleVisibility: .visible) {
            Button("Erase Everything", role: .destructive) { Task { await run() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can’t be undone.")
        }
    }

    // MARK: before

    @ViewBuilder private var review: some View {
        phoneReview
        if desktop.isPaired { computerReview }
        staysReview
        FxButton("Erase Everything", icon: "trash", kind: .dangerText, wide: true) { confirm = true }
            .padding(.top, Space.group)
    }

    private var phoneReview: some View {
        FxGroup("On This iPhone") {
            count("Conversations", inventory.conversations, "bubble.left")
            count("Photos and Pictures", inventory.pictures, "photo")
            count("Videos", inventory.videos, "film")
            count("Make Pictures", created, "wand.and.stars")
            if songCount > 0 {
                FxToggleRow("Keep Songs", icon: "music.note", isOn: $keepSongs)
                count("Songs", songCount, "music.note")
            }
            if library.unprotected > 0 {
                count("Library Items", library.unprotected, "photo.stack")
            }
            FxRow("Temporary Files", icon: "doc")
            if MemoryStore.count > 0 { count("Memories", MemoryStore.count, "bookmark") }
            FxRow("On-Phone AI Memory", icon: "brain")
            FxRow("Total Size", value: sizeText(inventory.bytes + library.bytes))
        }
    }

    private var computerReview: some View {
        FxGroup("On the Computer") {
            FxRow("Conversation Memory", icon: "bubble.left")
            FxRow("Picture and Video Engine", icon: "memorychip")
            FxRow("Temporary Folder", icon: "folder")
        }
    }

    private var staysReview: some View {
        FxGroup("Stays") {
            FxRow("Settings and Instructions", icon: "slider.horizontal.3")
            if songCount > 0 && !takeSongs {
                FxRow("Songs and Albums", icon: "music.note", value: "\(songCount)")
            }
            if library.protected > 0 {
                FxRow("Protected Library Items", icon: "lock", value: "\(library.protected)")
            }
            FxRow("Downloaded Models", icon: "square.and.arrow.down")
            FxRow("Saved to Photos", icon: "photo")
        }
    }

    private func count(_ title: String, _ n: Int, _ icon: String) -> some View {
        FxRow(title, icon: icon, value: "\(n)")
    }

    // MARK: during and after

    @ViewBuilder private var progress: some View {
        FxGroup(stage == .finished ? "Done" : "Erasing…") {
            ForEach(steps) { s in
                FxRow(s.title, value: s.value) { icon(s.mark) }
            }
        }
        if stage == .finished {
            FxCard {
                VStack(alignment: .leading, spacing: Space.half) {
                    ForEach(summary, id: \.self) { line in
                        Text(line).font(FxFont.body).foregroundStyle(Fx.text)
                    }
                    ForEach(computerNotes, id: \.self) { line in
                        Text(line).font(FxFont.small).foregroundStyle(Fx.text3)
                    }
                }
            }
            .padding(.top, Space.gap)
            FxButton("Done", wide: true) { onFinished() }
                .padding(.top, Space.gap)
        }
    }

    @ViewBuilder private func icon(_ m: Mark) -> some View {
        switch m {
        case .waiting: FxIcon("circle").foregroundStyle(Fx.offDot)
        case .working: FxSpinner()
        case .done: FxIcon("checkmark.circle.fill").foregroundStyle(Fx.online)
        case .warning: FxIcon("exclamationmark.circle.fill").foregroundStyle(Fx.pending)
        case .failed: FxIcon("xmark.circle.fill").foregroundStyle(Fx.danger)
        }
    }

    private func set(_ id: String, _ mark: Mark, _ value: String? = nil) {
        guard let i = steps.firstIndex(where: { $0.id == id }) else { return }
        steps[i].mark = mark
        if let value { steps[i].value = value }
    }

    /// Runs one step with a visible tick (at least a third of a second, so the list reads as it goes).
    private func step(_ id: String, _ work: () -> String?) async {
        set(id, .working)
        let started = Date()
        let value = work()
        let left = 0.35 - Date().timeIntervalSince(started)
        if left > 0 { try? await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000)) }
        set(id, .done, value)
    }

    private func plural(_ n: Int, _ one: String, _ many: String) -> String { "\(n) \(n == 1 ? one : many)" }

    private func sizeText(_ bytes: Int64) -> String {
        ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    /// Beside the temporary folder: the cached Make recipe and add-on list (Desktop's make-recipes.json, in Caches),
    /// every cookie, and decrypted temporary copies of sealed files.
    private func wipeLeftovers() {
        let fm = FileManager.default
        for caches in fm.urls(for: .cachesDirectory, in: .userDomainMask) {
            try? fm.removeItem(at: caches.appendingPathComponent("make-recipes.json"))
        }
        let jar = HTTPCookieStorage.shared
        for cookie in jar.cookies ?? [] { jar.deleteCookie(cookie) }
        SealedFiles.removeTempCopies()
    }

    private func run() async {
        let before = inventory
        let createdBefore = created
        let libraryBefore = LibraryVault.inventory()
        steps = [
            Step(id: "stop", title: "Stop Running Work"),
            Step(id: "library", title: "Library"),
            Step(id: "videos", title: "Videos"),
            Step(id: "pictures", title: "Photos and Pictures"),
            Step(id: "conversations", title: "Conversations"),
            Step(id: "create", title: "Make Pictures"),
            Step(id: "songs", title: "Songs"),
            Step(id: "scratch", title: "Temporary Files"),
            Step(id: "memory", title: "Memories"),
            Step(id: "brain", title: "On-Phone AI Memory"),
            Step(id: "check", title: "Check"),
        ]
        if desktop.isPaired {
            steps.append(Step(id: "pc", title: "Computer"))
            Desktop.shared.forgetOwed = true           // owed first, before anything is deleted: survives a crash
        }
        stage = .erasing
        onClear()

        await step("stop") {
            chat.wipeSession()
            CreateStore.shared.clear()      // bumps the epoch and cancels Make work before the Library is touched
            return nil
        }
        // The Library: wait for saves still being written, erase every item that isn't protected, then lock it.
        set("library", .working)
        let erasedFromLibrary = await LibraryStore.shared.eraseUnprotected()
        LibraryStore.shared.lock()
        set("library", .done, "\(erasedFromLibrary)")
        await step("videos") { "\(History.deleteFiles(History.videoTypes))" }
        await step("pictures") { "\(History.deleteFiles(History.pictureTypes))" }
        await step("conversations") {
            History.deleteAll()
            return "\(before.conversations)"
        }
        await step("create") {
            CreateStore.shared.clear()
            return "\(createdBefore)"
        }
        let songsBefore = songCount
        await step("songs") {
            if takeSongs {
                let n = SongStore.shared.deleteAll()
                SealedFiles.forgetAll()                    // the songs are gone: their keys go from memory too
                return "\(n)"
            }
            SongStore.shared.cancelAll()
            SongStore.shared.clearForms()                  // the typed idea, lyrics and link are not a song: they go
            return songsBefore == 0 ? "0" : "Kept"
        }
        await step("scratch") {
            let n = History.scratchLeft
            History.wipeScratch()
            wipeLeftovers()
            return "\(n)"
        }
        await step("memory") {
            RoomKeys.forget()                              // what the computer still has can't be opened after this
            return "\(MemoryStore.shared.deleteAll())"
        }
        await step("brain") { Brain.shared.forget(); return nil }

        set("check", .working)
        try? await Task.sleep(nanoseconds: 350_000_000)
        await LibraryStore.shared.flush()
        let after = History.inventory()
        let scratch = History.scratchLeft
        let libraryAfter = LibraryVault.inventory()
        let phoneClean = after.isEmpty && scratch == 0 && MemoryStore.count == 0 && libraryAfter.unprotected == 0
        let stuck = after.pictures + after.videos + after.other + scratch + libraryAfter.unprotected
        set("check", phoneClean ? .done : .failed, phoneClean ? "Clean" : "\(stuck) Left")

        var pcLine: String?
        if desktop.isPaired {
            set("pc", .working, "Erasing…")
            if let report = await Desktop.shared.forget() {
                let erased = report.erased.joined(separator: "; ")
                computerNotes = ["Erased: \(erased)"]
                if report.left.isEmpty {
                    set("pc", .done, "Clean")
                    pcLine = "Computer Erased"
                } else {
                    computerNotes.append("Still There: \(report.left.joined(separator: "; "))")
                    set("pc", .warning, "\(report.left.count) Left")
                    pcLine = "Computer Not Clean"
                }
            } else {
                set("pc", .warning, "Waiting")
                computerNotes = ["Erases When Next Reached"]
                pcLine = "Computer Not Erased Yet"
            }
        }

        let total = before.pictures + before.videos
        var lines: [String]
        if phoneClean {
            let gone = plural(before.conversations, "conversation", "conversations")
            let media = plural(total + erasedFromLibrary, "photo or video", "photos and videos")
            lines = ["Erased \(gone) and \(media) (\(sizeText(before.bytes + libraryBefore.bytes)))"]
        } else {
            lines = ["Some Files Couldn’t Be Deleted. Try Again."]
        }
        if libraryAfter.protected > 0 {
            lines.append("Kept \(plural(libraryAfter.protected, "protected Library item", "protected Library items"))")
        }
        if let pcLine { lines.append(pcLine) }
        summary = lines
        stage = .finished
    }
}
