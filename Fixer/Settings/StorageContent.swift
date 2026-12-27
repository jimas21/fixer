import SwiftUI

/// Storage: each kind of content of the current mode, how much there is, and Delete All of one kind. The computer
/// counts and deletes its own.
struct StorageContent: View {
    let chat: Chat
    @ObservedObject private var library = LibraryStore.shared
    @ObservedObject private var songs = SongStore.shared
    @ObservedObject private var memory = MemoryStore.shared
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var desktop = Desktop.shared

    private enum Kind: String {
        case chats, pictures, videos, songs, memories, casebook, projects, downloads, queue, compare, voices

        var title: String {
            switch self {
            case .chats: return "Chats"
            case .pictures: return "Pictures"
            case .videos: return "Videos"
            case .songs: return "Songs"
            case .memories: return "Memories"
            case .casebook: return "Casebook"
            case .projects: return "Projects"
            case .downloads: return "Downloads"
            case .queue: return "Queue History"
            case .compare: return "Compare"
            case .voices: return "Voices"
            }
        }

        func word(_ n: Int) -> String {
            let one = n == 1
            switch self {
            case .chats: return one ? "Chat" : "Chats"
            case .pictures: return one ? "Picture" : "Pictures"
            case .videos: return one ? "Video" : "Videos"
            case .songs: return one ? "Song" : "Songs"
            case .memories: return one ? "Memory" : "Memories"
            case .casebook: return one ? "Casebook Note" : "Casebook Notes"
            case .projects: return one ? "Project" : "Projects"
            case .downloads: return one ? "Download" : "Downloads"
            case .queue: return "Queue History"
            case .compare: return "Compare Test"
            case .voices: return one ? "Voice" : "Voices"
            }
        }
    }

    private struct Amount {
        var count = 0                  // -1: there, but it can't be read
        var size: Int64 = 0
    }

    @State private var chats: [UUID] = []           // this mode's, here and the computer's own
    @State private var chatsWorking = 0
    @State private var chatsRead = false
    @State private var computer: [String: Amount] = [:]
    @State private var computerChats: [String] = []
    @State private var computerBusy: Set<String> = []
    @State private var away = false
    @State private var shownRoom = ""
    @State private var asking: Kind?
    @State private var busy: Kind?
    @State private var toast: FxToast?

    private var unlocked: Bool { library.state == .unlocked }
    private var asksComputer: Bool { desktop.isOn && Desktop.keepsStorage }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Color.clear.frame(height: 0).fxToast($toast).padding(.horizontal, -Space.page)
            phoneGroup
            if asksComputer { computerGroup }
        }
        .task(id: "\(modes.room)|\(unlocked)|\(asksComputer)") {
            if shownRoom != modes.room { forget() }
            await read()
        }
        .onChange(of: modes.room) { _, _ in forget() }
        .onChange(of: unlocked) { _, now in if !now { forget() } }
        .confirmationDialog(question, isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
                            titleVisibility: .visible, presenting: asking) { kind in
            Button("Delete All", role: .destructive) { delete(kind) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("This can’t be undone.")
        }
    }

    // MARK: what is shown

    private var mine: [LibraryEntry] { library.entries.filter { !$0.isProtected } }
    private var pictures: [UUID] { mine.filter { $0.meta.kind == .picture }.map(\.id) }
    private var videos: [UUID] { mine.filter { $0.meta.kind == .video }.map(\.id) }
    private var protectedCount: Int { library.entries.filter { $0.isProtected }.count }

    private var songSize: Int64 {
        songs.songs.reduce(Int64(0)) { total, s in
            total + Int64((try? songs.url(of: s).resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
    }

    private func amount(_ kind: Kind) -> Amount {
        switch kind {
        case .chats: return Amount(count: chats.count)
        case .pictures: return Amount(count: pictures.count, size: LibraryVault.bytes(pictures))
        case .videos: return Amount(count: videos.count, size: LibraryVault.bytes(videos))
        case .songs: return Amount(count: songs.songs.count, size: songSize)
        case .memories: return Amount(count: memory.memos.count)
        default: return computer[kind.rawValue] ?? Amount()
        }
    }

    private var phoneGroup: some View {
        FxGroup("Content") {
            if unlocked {
                if chatsRead { row(.chats) }
                waitingRow
                row(.pictures)
                row(.videos)
                if protectedCount > 0 { FxRow("Protected", value: "\(protectedCount)") }
                row(.songs)
                row(.memories)
            } else {
                FxButtonRow("Unlock", working: library.state == .unlocking) { Task { await library.unlock() } }
            }
        }
    }

    /// Chats deleted here that the computer hasn't confirmed.
    @ViewBuilder private var waitingRow: some View {
        let n = desktop.isPaired ? desktop.owedDeletes(in: modes.room).count : 0
        if n > 0 { FxRow("Waiting for Computer", value: "\(n)") }
    }

    private var computerGroup: some View {
        FxGroup("On the Computer") {
            if away {
                FxButtonRow("Computer", value: "Not Connected") { Task { await read() } }
            } else {
                row(.casebook)
                row(.projects)
                row(.downloads)
                row(.queue)
                if amount(.compare).count != 0 { row(.compare) }
                row(.voices)
            }
        }
    }

    private func value(_ kind: Kind, _ a: Amount) -> String {
        if a.count < 0 { return RoomKeys.vault(for: [modes.room]) == nil ? "Locked" : "Damaged" }
        if a.count == 0 || a.size <= 0 { return "\(a.count)" }
        return "\(a.count) · " + ByteCountFormatter.string(fromByteCount: a.size, countStyle: .file)
    }

    private func row(_ kind: Kind) -> some View {
        let a = amount(kind)
        let shown = value(kind, a)
        let can = a.count != 0 && shown != "Locked"
        return Button { asking = kind } label: {
            FxRow(kind.title, value: shown) {
                if busy == kind {
                    FxSpinner()
                } else if can {
                    FxIcon("trash", .s).foregroundStyle(Fx.danger)
                }
            }
        }
        .buttonStyle(FxPressStyle())
        .disabled(!can || busy != nil)
        .accessibilityElement(children: .combine)
        .accessibilityHint(can ? "Delete All" : "")
    }

    private var question: String {
        guard let kind = asking else { return "" }
        let n = amount(kind).count
        switch kind {
        case .queue: return "Delete Queue History?"
        case .compare: return "Delete Compare Test?"
        default:
            if n == 1 { return "Delete 1 \(kind.word(1))?" }
            return n < 0 ? "Delete All \(kind.word(n))?" : "Delete All \(n) \(kind.word(n))?"
        }
    }

    // MARK: reading

    /// Nothing of another mode, or from before a lock, stays on the screen.
    private func forget() {
        chats = []
        chatsWorking = 0
        chatsRead = false
        computer = [:]
        computerChats = []
        computerBusy = []
        away = false
        asking = nil
        toast = nil
    }

    private func read() async {
        let room = modes.room
        shownRoom = room
        if unlocked { await readChats(room) }
        guard asksComputer, room == modes.room else { return }
        await askComputer(room)
        if unlocked, room == modes.room { await readChats(room) }          // with the computer's own
    }

    private func readChats(_ room: String) async {
        let rows = await Task.detached(priority: .userInitiated) { History.summaries().rows }.value
        guard room == modes.room, unlocked else { return }
        let here = rows.filter { Modes.belongs($0.mode, to: room) }.map(\.id)
        let owed = Set(desktop.owedDeletes())
        // chats the computer still holds that are no longer on this iPhone
        let theirs = computerChats.compactMap { UUID(uuidString: $0) }.filter { id in
            !owed.contains(id) && id != chat.conversation.id
                && !computerBusy.contains(id.uuidString.lowercased())
                && !FileManager.default.fileExists(atPath: History.folder(id).path)
        }
        let free = here.filter { !chat.isWorking($0) && !computerBusy.contains($0.uuidString.lowercased()) }
        chats = free + theirs
        chatsWorking = here.count - free.count
        chatsRead = true
    }

    private func payload(_ action: String, _ room: String) -> [String: Any] {
        var p: [String: Any] = ["action": action, "mode": room, "mode_level": modes.current.level]
        if let vault = RoomKeys.vault(for: [room]) { p["vault"] = vault }
        return p
    }

    private static func number(_ d: [String: Any], _ key: String) -> Int { (d[key] as? NSNumber)?.intValue ?? 0 }

    private static func amount(_ d: [String: Any]) -> Amount {
        Amount(count: number(d, "count"), size: (d["size"] as? NSNumber)?.int64Value ?? 0)
    }

    private func askComputer(_ room: String) async {
        do {
            let f = try await desktop.skillOp("storage", payload("count", room))
            guard room == modes.room else { return }
            guard let d = f["storage"] as? [String: Any], let kinds = d["kinds"] as? [[String: Any]] else { throw PCError.bad }
            var got: [String: Amount] = [:]
            for k in kinds {
                if let name = k["kind"] as? String { got[name] = Self.amount(k) }
            }
            computer = got
            computerChats = d["chats"] as? [String] ?? []
            computerBusy = Set(d["working_chats"] as? [String] ?? [])
            away = false
        } catch {
            guard room == modes.room else { return }
            computer = [:]
            computerChats = []
            if Desktop.isOldComputer(error) { Desktop.keepsStorage = false }
            away = true
        }
    }

    // MARK: deleting

    private static func done(_ deleted: Int, _ kind: Kind, working: Int, left: Int) -> String {
        if left > 0 { return "\(deleted) Deleted, \(left) Left" }
        if working > 0 { return "\(deleted) Deleted, \(working) Working" }
        if kind == .queue || kind == .compare { return "\(kind.word(deleted)) Deleted" }
        return "\(deleted) \(kind.word(deleted)) Deleted"
    }

    private func delete(_ kind: Kind) {
        let room = modes.room
        guard busy == nil else { return }
        busy = kind
        Task {
            defer { busy = nil }
            var words = ""
            switch kind {
            case .chats:
                await readChats(room)                     // as they stand now
                guard room == modes.room, unlocked else { return }
                let ids = chats, working = chatsWorking
                chat.deleteConversations(ids, in: room)
                let gone = Set(ids)
                computerChats.removeAll { UUID(uuidString: $0).map { gone.contains($0) } ?? false }
                words = Self.done(ids.count, kind, working: working, left: 0)
            case .pictures, .videos:
                let ids = kind == .pictures ? pictures : videos
                await library.delete(ids)
                words = Self.done(ids.count, kind, working: 0, left: 0)
            case .songs:
                words = Self.done(songs.delete(Set(songs.songs.map(\.id))), kind, working: 0, left: 0)
            case .memories:
                let n = memory.memos.count
                memory.deleteShown()
                words = Self.done(n, kind, working: 0, left: 0)
            default:
                var p = payload("delete", room)
                p["kind"] = kind.rawValue
                do {
                    let f = try await desktop.skillOp("storage", p)
                    guard let d = f["storage"] as? [String: Any] else { throw PCError.bad }
                    words = Self.done(Self.number(d, "deleted"), kind, working: Self.number(d, "working"),
                                      left: Self.number(d, "left"))
                    if room == modes.room, let now = d["now"] as? [String: Any] {
                        computer[kind.rawValue] = Self.amount(now)
                    }
                } catch {
                    words = error.localizedDescription
                }
            }
            guard room == modes.room else { return }
            if kind == .chats { await readChats(room) }
            toast = FxToast(words)
        }
    }
}
