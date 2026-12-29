import Foundation

// Roleplay: a character is kept on the computer, one sealed list for each mode. The phone keeps with a chat only whose
// chat it is, and shows what the computer says.

/// Whose chat it is, as the computer last said it. Kept with the conversation.
struct RoleTag: Codable, Equatable, Hashable, Identifiable, Sendable {
    var id: String
    var name: String
    var face: String                // the mark of the kept face, "" when there is none

    init(id: String, name: String, face: String) {
        self.id = id
        self.name = name
        self.face = face
    }

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, !id.isEmpty, let name = d["name"] as? String else { return nil }
        self.init(id: id, name: name, face: d["face"] as? String ?? "")
    }
}

/// A photo the character sends: drawn by the computer under this id.
struct RolePhoto: Equatable {
    let id: String
    let prompt: String
    let explicit: Bool?

    init?(_ a: [String: Any]) {
        guard (a["tool"] as? String ?? "").lowercased() == "make", let id = a["photo"] as? String, !id.isEmpty,
              let prompt = a["prompt"] as? String, !prompt.isEmpty else { return nil }
        self.id = id
        self.prompt = prompt
        explicit = a["explicit"] as? Bool
    }
}

/// A character in a list.
struct RoleRow: Identifiable, Equatable {
    let id: String
    let name: String
    let age: Int
    let face: String
    let chat: UUID?
    let writesFirst: Bool
    let lock: Bool                          // 12-29: a trained full-body lock (LoRA) is set for this person

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let name = d["name"] as? String else { return nil }
        self.id = id
        self.name = name
        age = (d["age"] as? NSNumber)?.intValue ?? 0
        face = d["face"] as? String ?? ""
        chat = (d["chat"] as? String).flatMap { UUID(uuidString: $0) }
        writesFirst = d["writes_first"] as? Bool ?? true
        lock = d["lock"] as? Bool ?? false
    }

    var tag: RoleTag { RoleTag(id: id, name: name, face: face) }
}

/// Where a person's full-body-lock training stands, as the computer reports it (12-29).
struct TrainInfo {
    let state: String          // none, dataset, training, installing, ready, done, error
    let step: Int
    let total: Int
    let error: String?
    let slow: Bool

    init(_ d: [String: Any]) {
        state = d["state"] as? String ?? "none"
        step = (d["step"] as? NSNumber)?.intValue ?? 0
        total = (d["total"] as? NSNumber)?.intValue ?? 0
        error = d["error"] as? String
        slow = d["slow"] as? Bool ?? false
    }

    var training: Bool { state == "dataset" || state == "training" || state == "installing" }
    var done: Bool { state == "done" || state == "ready" }
    var percent: Int { total > 0 ? max(1, min(99, step * 100 / total)) : 0 }
}

/// One thing a character remembers of its chat.
struct RoleNote: Identifiable, Equatable {
    let id: Int
    let text: String

    init?(_ d: [String: Any]) {
        guard let n = d["l"] as? NSNumber, let text = d["text"] as? String else { return nil }
        id = n.intValue
        self.text = text
    }
}

/// The whole character.
struct RoleCharacter: Identifiable, Equatable {
    let row: RoleRow
    let texts: [String: String]         // by the computer's name for the field
    let remembers: [RoleNote]

    var id: String { row.id }
    var opening: String { texts["opening"] ?? "" }

    init?(_ d: [String: Any]) {
        guard let row = RoleRow(d) else { return nil }
        self.row = row
        var found: [String: String] = [:]
        for field in RoleField.allCases { found[field.rawValue] = d[field.rawValue] as? String ?? "" }
        texts = found
        remembers = (d["remembers"] as? [[String: Any]] ?? []).compactMap { RoleNote($0) }
    }
}

/// The texts of a character, by the computer's names, in the order they are shown.
enum RoleField: String, CaseIterable, Identifiable {
    case who, textsLike = "texts_like", look, knows, opening, examples

    var id: String { rawValue }

    var title: String {
        switch self {
        case .who: return "Who They Are"
        case .textsLike: return "How They Text"
        case .look: return "Look"
        case .knows: return "What They Know"
        case .opening: return "First Message"
        case .examples: return "Examples"
        }
    }
}

/// A character's answer is one message; a blank line in it separates what is sent one after the other.
enum RoleText {
    static func parts(_ text: String) -> [String] {
        var out: [String] = []
        var lines: [Substring] = []
        func close() {
            let part = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !part.isEmpty { out.append(part) }
            lines = []
        }
        for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.allSatisfy({ $0.isWhitespace }) { close() } else { lines.append(line) }
        }
        close()
        return out
    }

    /// How long this part takes to write.
    static func seconds(_ part: String) -> Double { min(2.5, 0.6 + 0.025 * Double(part.count)) }
}
