import SwiftUI

/// A named place for one of the computer's chat models ("SFW", "NSFW", ...). The chat asks for the active one.
struct ChatSlot: Identifiable, Hashable {
    var name: String
    var model: String?
    var id: String { name }
}

/// One set of a chat model's settings: the developer's, or the ones in use.
struct ModelValues {
    let effort: String
    let thinking: [String: Double]
    let notThinking: [String: Double]?    // only for a model whose thinking can be off
    let context: Double

    init(_ d: [String: Any]) {
        func numbers(_ v: Any?) -> [String: Double]? {
            (v as? [String: Any]).map { $0.compactMapValues { ($0 as? NSNumber)?.doubleValue } }
        }
        effort = d["effort"] as? String ?? ""
        thinking = numbers(d["thinking"]) ?? [:]
        notThinking = numbers(d["not_thinking"])
        context = numbers(d["start"])?["context"] ?? 0
    }
}

/// One entry of the `model_settings` reply.
struct ChatModelSettings {
    let id: String
    let name: String
    let efforts: [String]
    let developer: ModelValues
    let current: ModelValues
    let changed: Set<String>                        // "effort", "thinking.top_k", "start.context"
    let ranges: [String: ClosedRange<Double>]

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let developer = d["developer"] as? [String: Any],
              let current = d["current"] as? [String: Any] else { return nil }
        self.id = id
        name = d["name"] as? String ?? id
        efforts = d["efforts"] as? [String] ?? []
        self.developer = ModelValues(developer)
        self.current = ModelValues(current)
        changed = Set(d["changed"] as? [String] ?? [])
        var found: [String: ClosedRange<Double>] = [:]
        for (key, value) in d["keys"] as? [String: Any] ?? [:] {
            guard let r = value as? [String: Any], let lo = (r["min"] as? NSNumber)?.doubleValue,
                  let hi = (r["max"] as? NSNumber)?.doubleValue, lo < hi else { continue }
            found[key] = lo...hi
        }
        ranges = found
    }
}

/// The computer's chat models and the slots they sit in, as the computer last reported them. Kept on the phone so the
/// composer has them at once when Fixer opens.
@MainActor
final class ChatModels: ObservableObject {
    static let shared = ChatModels()

    @Published private(set) var slots: [ChatSlot] = []
    @Published private(set) var active = ""
    @Published private(set) var models: [InstalledModel] = []
    @Published private(set) var usable: [String] = []
    @Published private(set) var max = 8
    @Published private(set) var old = false          // the computer's Fixer Desktop doesn't know slots yet
    @Published private(set) var failed: String?      // the last refresh didn't reach the computer

    private var changes = 0                          // an answer asked for before the latest change is dropped
    private var rawSlots: [String: Any] = [:]
    private var rawModels: [[String: Any]] = []
    private static let key = "chat.models"

    private init() {
        guard let data = UserDefaults.standard.data(forKey: Self.key),
              let kept = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
        rawModels = kept["installed"] as? [[String: Any]] ?? []
        apply(kept["chat_slots"] as? [String: Any] ?? [:])
    }

    var activeSlot: ChatSlot? { slots.first { $0.name == active } }
    func model(_ id: String?) -> InstalledModel? { models.first { $0.id == id } }
    var answering: InstalledModel? { model(activeSlot?.model) }
    /// What a chat job asks for.
    var jobModel: String { slots.isEmpty ? Rules.shared.pcBrainID : "slot:" + active }

    func effort(_ m: InstalledModel) -> String? {
        if let mine = Rules.shared.efforts[m.id], m.efforts.contains(mine) { return mine }
        return Rules.shared.thinkMode ? (m.effort ?? m.efforts.last) : m.efforts.first
    }

    func setEffort(_ level: String, for id: String) {
        objectWillChange.send()
        Rules.shared.efforts[id] = level
    }

    static func effortLabel(_ level: String) -> String {
        switch level {
        case "off": return "Off"
        case "on": return "On"
        case "low": return "Low"
        case "medium": return "Medium"
        case "high": return "High"
        case "xhigh": return "Extra high"
        case "max": return "Max"
        default: return level.capitalized
        }
    }

    func refresh() async {
        let mark = changes
        do {
            let said = try await Desktop.shared.chatSlots(["action": "get"])
            let installed = try await Desktop.shared.installedEntries()
            guard mark == changes else { return }
            old = false
            failed = nil
            rawModels = installed.filter { $0["kind"] as? String == "chat" }
            apply(said)
            keep()
        } catch {
            if Desktop.isOldComputer(error) {
                old = true
                apply([:])                           // an older computer must not be asked for a slot
                keep()
            } else {
                failed = "Couldn't reach your computer. Pull down to try again."
            }
        }
    }

    /// The whole new list of slots, and which one is active.
    func save(_ next: [ChatSlot], active name: String) async throws {
        changes += 1
        let list = next.map { s -> [String: Any] in
            var d: [String: Any] = ["name": s.name]
            if let m = s.model { d["model"] = m }
            return d
        }
        apply(try await Desktop.shared.chatSlots(["action": "set", "slots": list, "active": name]))
        keep()
    }

    /// Switches the chat to another slot. It shows at once; the computer loads the model with the next message.
    func use(_ name: String) async throws {
        let before = active
        guard name != before else { return }
        changes += 1
        let mark = changes
        active = name
        do {
            let said = try await Desktop.shared.chatSlots(["action": "set", "active": name])
            guard mark == changes else { return }
            apply(said)
            keep()
        } catch {
            if mark == changes { active = before }
            throw error
        }
    }

    private func apply(_ d: [String: Any]) {
        rawSlots = d
        slots = (d["slots"] as? [[String: Any]] ?? []).compactMap { s in
            (s["name"] as? String).map { ChatSlot(name: $0, model: s["model"] as? String) }
        }
        active = d["active"] as? String ?? ""
        usable = d["models"] as? [String] ?? []
        max = (d["max"] as? NSNumber)?.intValue ?? 8
        models = rawModels.compactMap { entry -> InstalledModel? in
            var e = entry
            let id = entry["id"] as? String
            e["slots"] = slots.filter { $0.model == id }.map(\.name)     // as the slots are now
            return InstalledModel(e)
        }.filter { usable.contains($0.id) }
    }

    private func keep() {
        var chosen = rawSlots
        chosen["active"] = active
        let all: [String: Any] = ["chat_slots": chosen, "installed": rawModels]
        guard let data = try? JSONSerialization.data(withJSONObject: all) else { return }
        UserDefaults.standard.set(data, forKey: Self.key)
    }
}
