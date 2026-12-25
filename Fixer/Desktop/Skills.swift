import SwiftUI

/// One skill he has, as the computer's `skills` list says.
struct SkillRow: Identifiable, Equatable {
    let name: String            // its folder on the computer: what switching and removing go by
    let title: String
    let description: String
    var on: Bool
    let origin: String          // community, fixer or owner
    let source: String
    let state: String           // ok, update, edited or withdrawn
    let ref: String             // its id in the catalogue ("" for one of his own)
    let problem: String?
    var id: String { name }

    init?(_ d: [String: Any]) {
        guard let name = d["name"] as? String else { return nil }
        self.name = name
        let t = d["title"] as? String ?? ""
        title = t.isEmpty ? name : t
        description = d["description"] as? String ?? ""
        on = d["on"] as? Bool ?? false
        origin = d["origin"] as? String ?? "owner"
        source = d["source"] as? String ?? ""
        state = d["state"] as? String ?? "ok"
        ref = d["id"] as? String ?? ""
        problem = d["problem"] as? String
    }

    var mark: String? {
        switch state {
        case "update": return "Update"
        case "edited": return "Changed by you"
        case "withdrawn": return "Withdrawn"
        default: return nil
        }
    }
}

/// One row of the catalogue.
struct FoundSkill: Identifiable, Equatable {
    let id: String
    let name: String
    let description: String
    let source: String
    let trust: String
    let installed: Bool
    let lacks: Bool             // needs something Fixer doesn't have; only known once its card has been checked

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let name = d["name"] as? String else { return nil }
        self.id = id
        self.name = name
        description = d["description"] as? String ?? ""
        source = d["source"] as? String ?? ""
        trust = d["trust"] as? String ?? "community"
        installed = d["installed"] as? Bool ?? false
        lacks = d["lacks"] as? Bool ?? false
    }

    static func trustLabel(_ trust: String) -> String {
        switch trust {
        case "official": return "Official"
        case "trusted": return "Trusted publisher"
        case "owner": return "Yours"
        default: return "Community"
        }
    }
}

struct SkillFinding: Identifiable, Equatable {
    let id = UUID()
    let level: String
    let kind: String
    let file: String
    let line: Int
    let text: String
    var serious: Bool { level == "critical" || level == "high" }

    init(_ d: [String: Any]) {
        level = d["level"] as? String ?? ""
        kind = d["kind"] as? String ?? ""
        file = d["file"] as? String ?? ""
        line = (d["line"] as? NSNumber)?.intValue ?? 0
        text = d["text"] as? String ?? ""
    }
}

/// A skill's whole card: what it is, what the computer's check found, and the text itself.
struct SkillDetail {
    let ref: String
    let name: String
    let description: String
    let author: String
    let source: String
    let trust: String
    let url: String
    let licence: String
    let commit: String
    let digest: String
    let text: String
    let fileCount: Int
    let bytes: Int
    let unsaved: [String]
    let says: String
    let findings: [SkillFinding]
    let needs: [String]
    let sites: [String]
    let canGet: Bool
    let whyNot: String
    var installed: Bool

    init(_ d: [String: Any]) {
        func s(_ k: String) -> String { d[k] as? String ?? "" }
        ref = s("id"); name = s("name"); description = s("description"); author = s("author")
        source = s("source"); trust = s("trust"); url = s("url"); licence = s("licence")
        commit = s("commit"); digest = s("digest"); text = s("text"); says = s("says"); whyNot = s("why_not")
        let files = d["files"] as? [[String: Any]] ?? []
        fileCount = files.count
        bytes = files.reduce(0) { $0 + (($1["bytes"] as? NSNumber)?.intValue ?? 0) }
        unsaved = files.filter { $0["saved"] as? Bool == false }.compactMap { $0["path"] as? String }
        findings = (d["findings"] as? [[String: Any]] ?? []).map { SkillFinding($0) }
        needs = d["needs"] as? [String] ?? []
        sites = d["sites"] as? [String] ?? []
        canGet = d["can_get"] as? Bool ?? false
        installed = d["installed"] as? Bool ?? false
    }
}

/// The skills on the computer, as it last listed them. Nothing is kept on the phone.
@MainActor
final class Skills: ObservableObject {
    static let shared = Skills()

    @Published private(set) var rows: [SkillRow] = []
    @Published private(set) var notListed: [String] = []
    @Published private(set) var loaded = false
    @Published private(set) var failed: String?

    private var changes = 0                  // a list asked for before the latest change is dropped

    static func words(_ error: Error) -> String {
        Desktop.isOldComputer(error) ? "Update Fixer on your computer to use skills." : error.localizedDescription
    }

    func refresh() async {
        let mark = changes
        do {
            let said = try await Desktop.shared.skillOp("skills", ["action": "list"])
            guard mark == changes else { return }
            apply(said)
        } catch {
            failed = Self.words(error)
        }
    }

    func set(_ name: String, on: Bool) async throws {
        changes += 1
        if let i = rows.firstIndex(where: { $0.name == name }) { rows[i].on = on }      // the switch moves at once
        do {
            apply(try await Desktop.shared.skillOp("skills", ["action": "set", "name": name, "on": on]))
        } catch {
            await refresh()
            throw error
        }
    }

    func remove(_ name: String) async throws {
        changes += 1
        apply(try await Desktop.shared.skillOp("skills", ["action": "remove", "name": name]))
    }

    private func apply(_ d: [String: Any]) {
        rows = (d["skills"] as? [[String: Any]] ?? []).compactMap { SkillRow($0) }
        notListed = d["not_listed"] as? [String] ?? []
        loaded = true
        failed = nil
    }
}
