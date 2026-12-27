import Combine
import Foundation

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

    func save(_ id: String, fields: [String: Any] = [:], forget: [Int] = [],
              status: @escaping (String) -> Void = { _ in }) async throws -> RoleCharacter {
        var more: [String: Any] = ["id": id, "fields": fields]
        if !forget.isEmpty { more["forget"] = forget }
        return try one(try await run("save", more, status: status))
    }

    func open(_ id: String, chat: UUID) async throws -> RoleCharacter {
        try one(try await run("open", ["id": id, "chat": chat.uuidString]))
    }

    func delete(_ id: String) async throws {
        let d = try await run("delete", ["ids": [id]])
        let gone = (d["deleted"] as? [String] ?? []).map { $0.lowercased() }
        guard gone.contains(id.lowercased()) else { throw PCError.bad }
    }
}
