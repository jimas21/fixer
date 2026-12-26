import Combine
import Foundation
import SwiftUI

/// One thing Fixer remembers about its owner.
struct Memo: Identifiable, Codable, Equatable {
    var id = UUID()
    var text: String
    var added = Date()
    var changed = Date()
    var byFixer = false           // noted by Fixer in a chat; false = written here by the owner
    var mode: String? = nil       // the key of the mode it belongs to; nil = older than that: Default's
}

/// The long-term memory (12-23, the owner: "stored only on my phone… fully reviewable and editable by me, conveniently").
///
/// Every memory is a sealed file of its own (`SealedFiles`: AES-256-GCM, its key sealed to this iPhone's Secure Enclave), left
/// out of backups. So a new one can be saved while everything is locked, and nothing can overwrite the rest. They are read
/// after Face ID or the passcode, once per run of the app; from then on they stay readable until Fixer is closed, like the
/// open chat. With a message they go, encrypted, to the owner's computer, which uses them for that answer and keeps nothing.
@MainActor
final class MemoryStore: ObservableObject {
    static let shared = MemoryStore()

    /// The current mode's notes, newest first. No other mode's note leaves this class.
    @Published private(set) var memos: [Memo] = []
    private var every: [Memo] = [] { didSet { show() } }        // all that can be read
    private var watches: [AnyCancellable] = []
    @Published private(set) var locked = false            // some can't be read until the owner unlocks
    /// Use the memory in chats.
    @Published var use = (UserDefaults.standard.object(forKey: "memory.use") as? Bool) ?? true {
        didSet { UserDefaults.standard.set(use, forKey: "memory.use") } }
    /// Fixer may save something without being asked. The chat shows it each time.
    @Published var auto = (UserDefaults.standard.object(forKey: "memory.auto") as? Bool) ?? true {
        didSet { UserDefaults.standard.set(auto, forKey: "memory.auto") } }

    private init() {
        load()
        watches = [
            Modes.shared.moved.sink { [weak self] _ in self?.show() },
            LibraryStore.shared.$state.sink { [weak self] state in
                guard state == .unlocked else { return }
                Task { @MainActor in self?.load() }          // after the state has changed, with the keys in place
            },
        ]
    }

    private func show() { memos = every.filter { Modes.belongs($0.mode, to: Modes.shared.room) } }

    nonisolated static var folder: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Memory", isDirectory: true)
    }
    private func file(_ id: UUID) -> URL { Self.folder.appendingPathComponent(id.uuidString + ".memo") }
    private static func files() -> [URL] {
        ((try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [])
            .filter { $0.pathExtension == "memo" }
    }
    static var count: Int { files().count }

    /// Reads what can be read now, and keeps those keys for this run.
    func load() {
        var found: [Memo] = [], shut = false
        for url in Self.files() {
            if let data = SealedFiles.read(url), let m = try? JSONDecoder().decode(Memo.self, from: data) {
                SealedFiles.keep(url)
                found.append(m)
            } else {
                shut = shut || SealedFiles.isLocked(url)
            }
        }
        every = found.sorted { $0.changed > $1.changed }
        locked = shut
    }

    /// Before a message: opens the memory if it is still locked. Asks for Face ID at most once; saying no is fine, the chat
    /// then goes on without it.
    func ready() async {
        guard use, locked else { return }
        load()                                            // the Library may have been opened meanwhile
        guard locked else { return }
        await LibraryStore.shared.unlock(automatic: true)
        load()
    }

    /// The owner tapped Unlock.
    func unlock() async {
        await LibraryStore.shared.unlock()
        load()
    }

    @discardableResult
    func save(_ memo: Memo) -> Bool {
        guard let data = try? JSONEncoder().encode(memo) else { return false }
        let url = file(memo.id)
        guard SealedFiles.write(data, to: url) else { return false }
        var dir = Self.folder
        var values = URLResourceValues()
        values.isExcludedFromBackup = true                // also useless elsewhere: the key never leaves this iPhone
        try? dir.setResourceValues(values)
        if AppLock.shared.sessionHidden {      // saved while Fixer is locked: read after Face ID, like the rest
            SealedFiles.forget(url)
            locked = true
            return true
        }
        every = ([memo] + every.filter { $0.id != memo.id }).sorted { $0.changed > $1.changed }
        return true
    }

    @discardableResult
    func add(_ text: String, byFixer: Bool, mode: String) -> Memo? {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return nil }
        let memo = Memo(text: clean, byFixer: byFixer, mode: mode)
        return save(memo) ? memo : nil
    }

    /// An empty text deletes it. A note of another mode than `room` is left alone.
    func edit(_ id: UUID, text: String, in room: String) {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { delete(id, in: room); return }
        // A correction that arrives while the memories are locked (a reply finished while Fixer was closed): writing needs no
        // unlock, so the note is written anew under its own name. Only the day it was first added is lost.
        guard var m = every.first(where: { $0.id == id })
                ?? (FileManager.default.fileExists(atPath: file(id).path) ? Memo(id: id, text: "", byFixer: true, mode: room) : nil),
              Modes.belongs(m.mode, to: room), m.text != clean else { return }
        m.text = clean
        m.changed = Date()
        save(m)
    }

    func delete(_ id: UUID, in room: String? = nil) {
        if let room, let m = every.first(where: { $0.id == id }), !Modes.belongs(m.mode, to: room) { return }   // another mode's note
        let url = file(id)
        try? FileManager.default.removeItem(at: url)
        SealedFiles.forget(url)
        every.removeAll { $0.id == id }
    }

    /// He moved a note to another mode.
    func move(_ id: UUID, to room: String) {
        guard var m = every.first(where: { $0.id == id }) else { return }
        m.mode = room
        save(m)
    }

    /// The notes on screen: the current mode's.
    func deleteShown() { for m in memos { delete(m.id) } }

    /// Fixer locked: the words and their keys leave memory; Face ID brings them back.
    func lock() {
        every = []
        SealedFiles.forgetKept(under: Self.folder)
        locked = Self.count > 0
    }

    /// Every memory, also those that can't be read right now. Returns how many there were.
    @discardableResult
    func deleteAll() -> Int {
        let all = Self.files()
        for url in all { try? FileManager.default.removeItem(at: url); SealedFiles.forget(url) }
        try? FileManager.default.removeItem(at: Self.folder)
        every = []
        locked = false
        return all.count
    }

    /// What goes with a message of a chat: its own mode's notes, nothing else. nil = the memory is off (the computer isn't
    /// told it exists), or the computer is too old to keep a sealed mode's notes apart.
    func payload(for room: String) -> [String: Any]? {
        guard use, room == Modes.defaultRoom || Desktop.knowsModes else { return nil }
        let mine = every.filter { Modes.belongs($0.mode, to: room) }
        return ["notes": mine.map { ["id": $0.id.uuidString, "text": $0.text, "mode": room] }, "auto": auto, "locked": locked]
    }
}
