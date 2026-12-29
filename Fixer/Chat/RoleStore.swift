import Combine
import Foundation
import UIKit

/// The characters of the mode on screen, as the computer keeps them. The list goes
/// from memory when the mode changes and when Fixer locks.
@MainActor
final class RoleStore: ObservableObject {
    static let shared = RoleStore()

    /// asking: nothing read yet. shut: Fixer is locked. locked: the computer can't open them. away: it wasn't reached.
    enum Phase { case asking, shut, locked, open, away }

    @Published private(set) var phase = Phase.asking
    @Published private(set) var rows: [RoleRow] = []
    @Published private(set) var failed: String?

    /// The faces of this mode, by id and mark. In memory only.
    @Published private(set) var faces: [String: UIImage] = [:]
    private var facesAsked: Set<String> = []

    private var visit = 0                                       // counts up when the mode changes or Fixer locks
    private var turn = 0                                        // only the latest answer fills the list
    private var watches: [AnyCancellable] = []

    private init() {
        watches = [
            Modes.shared.moved.sink { [weak self] _ in self?.changedMode() },
            AppLock.shared.$sessionHidden.sink { [weak self] hidden in self?.hid(hidden) },
            LibraryStore.shared.$state.dropFirst().sink { [weak self] state in self?.library(state) },
        ]
    }

    private func changedMode() { clear(); load() }
    private func hid(_ hidden: Bool) { if hidden { clear(); phase = .shut } }
    private func library(_ state: LibraryStore.State) { if state == .unlocked { load() } }      // read after the state has changed

    func clear() {
        visit += 1
        turn += 1
        phase = .asking
        rows = []
        failed = nil
        faces = [:]
        facesAsked = []
    }

    func load() {
        guard Desktop.keepsRoles else { return }
        Task { await refresh() }
    }

    func refresh() async {
        guard Desktop.keepsRoles else { return }
        let now = visit
        do {
            _ = try await run("list")
        } catch {
            guard now == visit, !(error is CancellationError) else { return }
            if phase == .shut { return }
            if (error as? PCError)?.isUnreachable == true || !Desktop.shared.isOn { phase = .away }
            else { failed = error.localizedDescription }
        }
    }

    // MARK: one request

    private static func name(_ room: String) -> String { room.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }

    /// One action; the list it answers with is shown. An answer for a mode that has been left is dropped.
    private func run(_ action: String, _ more: [String: Any] = [:], making: Bool = false,
                     status: @escaping (String) -> Void = { _ in }) async throws -> [String: Any] {
        let mode = Modes.shared.current
        let room = Modes.shared.room
        guard let vault = RoomKeys.vault(for: [room], making: making) else {
            // Locked, or no chat has made a key yet: then there are no characters either.
            if action == "list" {
                rows = []
                phase = RoomKeys.exists ? .shut : .open
                return [:]
            }
            throw PCError.server("Unlock Fixer and try again.")
        }
        turn += 1
        let mine = turn, now = visit
        var payload: [String: Any] = ["action": action, "mode": room, "mode_level": mode.level, "safe": !mode.adult,
                                      "vault": vault]
        for (key, value) in more { payload[key] = value }
        do {
            let f = try await Desktop.shared.skillOp("characters", payload, status: status)
            guard now == visit else { throw CancellationError() }
            guard let d = f["characters"] as? [String: Any], let said = d["mode"] as? String,
                  Self.name(said) == Self.name(room) else { throw PCError.bad }
            if mine == turn {
                rows = (d["list"] as? [[String: Any]] ?? []).compactMap { RoleRow($0) }
                phase = d["state"] as? String == "open" ? .open : .locked
                failed = nil
            }
            return d
        } catch {
            if Desktop.isOldComputer(error) {
                Desktop.keepsRoles = false
                if now == visit { clear() }
            }
            throw error
        }
    }

    private func one(_ d: [String: Any]) throws -> RoleCharacter {
        guard let c = (d["one"] as? [String: Any]).flatMap({ RoleCharacter($0) }) else { throw PCError.bad }
        return c
    }

    func get(_ id: String) async throws -> RoleCharacter { try one(try await run("get", ["id": id])) }

    /// The same id again after a lost line never makes a second one.
    func make(_ id: String, fields: [String: Any], status: @escaping (String) -> Void) async throws -> RoleCharacter {
        try one(try await run("make", ["id": id, "fields": fields], making: true, status: status))
    }

    /// Make a library "doll": a chatless person pinned to a base model that every mode sees. Make uses this so a person
    /// can be drawn and, later, roleplayed as. The details beyond a name are filled in later in Roleplay.
    func makeDoll(_ id: String, name: String, age: Int = 25, maker: String = "moss",
                  status: @escaping (String) -> Void = { _ in }) async throws -> RoleCharacter {
        try one(try await run("make", ["id": id, "fields": ["name": name, "age": age, "who": "a made person"],
                                       "maker": maker], making: true, status: status))
    }

    /// Pin a chosen picture as this person's one reference face, at once (the deliberate version of the first-photo lock).
    func setFace(_ id: String, image: UIImage) async throws {
        guard let jpeg = image.jpegData(compressionQuality: 0.92) else { throw PCError.bad }
        _ = try await run("set_face", ["id": id, "image": jpeg.base64EncodedString()], making: true)
    }

    /// Start training this person's full-body lock — a long run on the computer. Returns where it now stands.
    func train(_ id: String) async throws -> TrainInfo { TrainInfo(try await trainOp("train", id)) }

    /// Where this person's full-body-lock training stands. Once the lock is ready, this is also the step that points
    /// the person at it (it carries the mode key), so the lock is live on the next draw.
    func trainStatus(_ id: String) async throws -> TrainInfo { TrainInfo(try await trainOp("train_status", id)) }

    /// The train actions answer with a "train" payload, not "characters", so they don't go through `run`.
    private func trainOp(_ action: String, _ id: String) async throws -> [String: Any] {
        let mode = Modes.shared.current, room = Modes.shared.room
        guard let vault = RoomKeys.vault(for: [room], making: true) else { throw PCError.server("Unlock Fixer and try again.") }
        let payload: [String: Any] = ["action": action, "mode": room, "mode_level": mode.level, "safe": !mode.adult,
                                      "vault": vault, "doll": id]
        let f = try await Desktop.shared.skillOp("characters", payload, status: { _ in })
        return (f["train"] as? [String: Any]) ?? [:]
    }

    func save(_ id: String, fields: [String: Any] = [:], forget: [Int] = [],
              status: @escaping (String) -> Void = { _ in }) async throws -> RoleCharacter {
        var more: [String: Any] = ["id": id, "fields": fields]
        if !forget.isEmpty { more["forget"] = forget }
        return try one(try await run("save", more, status: status))
    }

    func open(_ id: String, chat: UUID) async throws -> RoleCharacter {
        try one(try await run("open", ["id": id, "chat": chat.uuidString]))
    }

    /// `needs`: the card has no age, so nothing is kept yet. Its name comes back.
    enum Imported { case made(RoleCharacter), needsAge(String) }

    func importCard(_ id: String, file: Data, name: String, age: Int?,
                    status: @escaping (String) -> Void) async throws -> Imported {
        var more: [String: Any] = ["id": id, "file": file.base64EncodedString(), "file_name": name]
        if let age { more["age"] = age }
        let d = try await run("import", more, making: true, status: status)
        if d["one"] == nil, let needs = d["needs"] as? [String: Any] {
            return .needsAge(needs["name"] as? String ?? "")
        }
        return .made(try one(d))
    }

    func newFace(_ id: String) async throws -> RoleCharacter { try one(try await run("new_face", ["id": id])) }

    /// What characters wrote first in these chats.
    func texts(_ chats: [UUID]) async throws -> [RoleWritten] {
        let d = try await run("texts", ["chats": chats.map { $0.uuidString }])
        return (d["texts"] as? [[String: Any]] ?? []).compactMap { RoleWritten($0) }
    }

    static func faceKey(_ tag: RoleTag) -> String { tag.id.lowercased() + ":" + tag.face }

    /// The kept face, asked for once for each mark.
    func loadFace(_ tag: RoleTag) async {
        let key = Self.faceKey(tag)
        guard !tag.face.isEmpty, Desktop.keepsRoles, facesAsked.insert(key).inserted else { return }
        let now = visit
        do {
            let d = try await run("face", ["id": tag.id, "have": ""])
            guard let p = d["picture"] as? [String: Any], let v = p["v"] as? String, let mark = p["mark"] as? String,
                  let data = Data(base64Encoded: v), let picture = UIImage(data: data) else { return }
            faces[Self.faceKey(RoleTag(id: tag.id, name: tag.name, face: mark))] = picture
        } catch {
            if now == visit { facesAsked.remove(key) }          // asked again the next time it is drawn
        }
    }

    func delete(_ id: String) async throws {
        let d = try await run("delete", ["ids": [id]])
        let gone = (d["deleted"] as? [String] ?? []).map { $0.lowercased() }
        guard gone.contains(id.lowercased()) else { throw PCError.bad }
    }
}
