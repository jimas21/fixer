import Foundation
import SwiftUI

/// One thing Fixer remembers about its owner.
struct Memo: Identifiable, Codable, Equatable {
    var id = UUID()
    var text: String
    var added = Date()
    var changed = Date()
    var byFixer = false           // noted by Fixer in a chat; false = written here by the owner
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

    @Published private(set) var memos: [Memo] = []        // newest first
    @Published private(set) var locked = false            // some can't be read until the owner unlocks
    /// Use the memory in chats.
    @Published var use = (UserDefaults.standard.object(forKey: "memory.use") as? Bool) ?? true {
        didSet { UserDefaults.standard.set(use, forKey: "memory.use") } }
    /// Fixer may save something without being asked. The chat shows it each time.
    @Published var auto = (UserDefaults.standard.object(forKey: "memory.auto") as? Bool) ?? true {
        didSet { UserDefaults.standard.set(auto, forKey: "memory.auto") } }

    private init() { load() }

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
        memos = found.sorted { $0.changed > $1.changed }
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
        memos.removeAll { $0.id == memo.id }
        memos.insert(memo, at: 0)
        memos.sort { $0.changed > $1.changed }
        return true
    }

    @discardableResult
    func add(_ text: String, byFixer: Bool) -> Memo? {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return nil }
        let memo = Memo(text: clean, byFixer: byFixer)
        return save(memo) ? memo : nil
    }

    /// An empty text deletes it.
    func edit(_ id: UUID, text: String) {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { delete(id); return }
        // A correction that arrives while the memories are locked (a reply finished while Fixer was closed): writing needs no
        // unlock, so the note is written anew under its own name. Only the day it was first added is lost.
        guard var m = memos.first(where: { $0.id == id })
                ?? (FileManager.default.fileExists(atPath: file(id).path) ? Memo(id: id, text: "", byFixer: true) : nil),
              m.text != clean else { return }
        m.text = clean
        m.changed = Date()
        save(m)
    }

    func delete(_ id: UUID) {
        let url = file(id)
        try? FileManager.default.removeItem(at: url)
        SealedFiles.forget(url)
        memos.removeAll { $0.id == id }
    }

    /// Every memory, also those that can't be read right now. Returns how many there were.
    @discardableResult
    func deleteAll() -> Int {
        let all = Self.files()
        for url in all { try? FileManager.default.removeItem(at: url); SealedFiles.forget(url) }
        try? FileManager.default.removeItem(at: Self.folder)
        memos = []
        locked = false
        return all.count
    }

    /// What goes with a chat message. nil = the memory is off: the computer isn't told it exists.
    var payload: [String: Any]? {
        guard use else { return nil }
        return ["notes": memos.map { ["id": $0.id.uuidString, "text": $0.text] }, "auto": auto, "locked": locked]
    }
}
