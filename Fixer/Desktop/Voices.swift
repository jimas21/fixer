import SwiftUI

/// One voice the computer can speak with.
struct Voice: Identifiable, Equatable {
    let id: String
    let name: String
    let made: Bool              // not one that comes with the speaker: it can be renamed and removed

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        name = d["name"] as? String ?? id
        made = d["from"] as? String != "stock"
    }
}

/// The computer's voices and its two speech settings, as it last said them. Nothing is kept on the phone.
@MainActor
final class Voices: ObservableObject {
    static let shared = Voices()

    @Published private(set) var here = false            // this computer can speak
    @Published private(set) var on = false              // Speak Replies
    @Published private(set) var current = ""
    @Published private(set) var list: [Voice] = []
    @Published private(set) var loaded = false
    @Published private(set) var failed: String?

    private var changes = 0                             // an answer to anything but the latest request is dropped

    private init() {}

    /// A new reply is to be read.
    var speaks: Bool { here && on && Desktop.shared.isOn }
    var name: String? { list.first { $0.id == current }?.name }

    /// `speech` in the computer's config. Not there: it can't speak, and nothing about speech is shown.
    func heard(_ speech: Any?) {
        guard let d = speech as? [String: Any] else {
            here = false
            on = false
            current = ""
            list = []
            loaded = false
            return
        }
        here = true
        on = d["on"] as? Bool ?? false
        current = d["voice"] as? String ?? ""
    }

    func refresh() async {
        do {
            try await ask(["action": "list"])
            failed = nil
        } catch {
            failed = error.localizedDescription
        }
    }

    func turn(on want: Bool) async throws {
        on = want                                       // the switch moves at once
        do {
            try await ask(["action": "on", "on": want])
        } catch {
            on = !want
            throw error
        }
    }

    func choose(_ id: String) async throws { try await ask(["action": "choose", "id": id]) }
    func rename(_ id: String, to name: String) async throws { try await ask(["action": "rename", "id": id, "name": name]) }
    func remove(_ id: String) async throws { try await ask(["action": "remove", "id": id]) }

    private func ask(_ payload: [String: Any]) async throws {
        changes += 1
        let mark = changes
        let said = try await Desktop.shared.skillOp("voices", payload)
        guard mark == changes else { return }
        list = (said["voices"] as? [[String: Any]] ?? []).compactMap { Voice($0) }
        loaded = true
        if let speech = said["speech"] { heard(speech) }
    }
}
