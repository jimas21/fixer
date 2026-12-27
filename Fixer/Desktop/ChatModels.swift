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
    let roleplay: [String: Double]?       // only from a computer that has roleplay
    let context: Double

    init(_ d: [String: Any]) {
        func numbers(_ v: Any?) -> [String: Double]? {
            (v as? [String: Any]).map { $0.compactMapValues { ($0 as? NSNumber)?.doubleValue } }
        }
        effort = d["effort"] as? String ?? ""
        thinking = numbers(d["thinking"]) ?? [:]
        notThinking = numbers(d["not_thinking"])
        roleplay = numbers(d["roleplay"])
        context = numbers(d["start"])?["context"] ?? 0
    }
}

/// A start value the phone shows and can't change, in the computer's own words.
struct ModelStartRow: Identifiable {
    let id: String
    let label: String
    let set: String
    let recommended: String?                        // nil: the maker states nothing

    init?(_ d: [String: Any]) {
        guard let key = d["key"] as? String, let label = d["label"] as? String, let set = d["set"] as? String else { return nil }
        id = key
        self.label = label
        self.set = set
        recommended = d["recommended"] as? String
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
    let recommendedContext: Double?                 // the maker's; `developer.context` is what Reset gives here
    let startRows: [ModelStartRow]                  // none from an older computer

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
        recommendedContext = (d["recommended_context"] as? NSNumber)?.doubleValue
        startRows = (d["start_rows"] as? [[String: Any]] ?? []).compactMap { ModelStartRow($0) }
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
    private var telling: Task<Void, Never>?
    private static let key = "chat.models"
    private static let modeKey = "chat.mode"         // the phone's choice, by slot name: it wins over the computer's
    /// The effort chosen in Options, by mode name. A mode without one goes by its model's normal level.
    @Published private(set) var effortNow = UserDefaults.standard.dictionary(forKey: "chat.effortNow") as? [String: String] ?? [:] {
        didSet { UserDefaults.standard.set(effortNow, forKey: "chat.effortNow") }
    }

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

    /// The level to send now: the current mode's own one from Options, else the model's normal one.
    func effort(_ m: InstalledModel) -> String? {
        if m.id == answering?.id, let now = effortNow[active], m.efforts.contains(now) { return now }
        return normalEffort(m)
    }

    /// The model's normal level (Settings > Modes).
    func normalEffort(_ m: InstalledModel) -> String? {
        if let mine = Rules.shared.efforts[m.id], m.efforts.contains(mine) { return mine }
        return Rules.shared.thinkMode ? (m.effort ?? m.efforts.last) : m.efforts.first
    }

    func setEffort(_ level: String, for id: String) {
        objectWillChange.send()
        Rules.shared.efforts[id] = level
    }

    /// For the current mode only. nil, or the model's normal level, takes the change away.
    func setEffortNow(_ level: String?) {
        guard !active.isEmpty else { return }
        let normal = answering.flatMap { normalEffort($0) }
        effortNow[active] = level == normal ? nil : level
    }

    func moveEffortNow(from: String, to: String) {
        guard from != to, let level = effortNow[from] else { return }
        var next = effortNow
        next[from] = nil
        next[to] = level
        effortNow = next
    }

    func dropEffortNow(_ name: String) {
        if effortNow[name] != nil { effortNow[name] = nil }
    }

    static func effortLabel(_ level: String) -> String {
        switch level {
        case "off": return "Off"
        case "on": return "On"
        case "low": return "Low"
        case "medium": return "Medium"
        case "high": return "High"
        case "xhigh": return "Extra High"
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
            if !slots.isEmpty, said["active"] as? String != active { tell() }
        } catch {
            if Desktop.isOldComputer(error) {
                old = true
                apply([:])                           // an older computer must not be asked for a slot
                keep()
            } else {
                failed = "Can’t reach the computer."
            }
        }
    }

    /// The whole new list of slots, and which one is active.
    func save(_ next: [ChatSlot], active name: String) async throws {
        changes += 1
        let mark = changes
        let list = next.map { s -> [String: Any] in
            var d: [String: Any] = ["name": s.name]
            if let m = s.model { d["model"] = m }
            return d
        }
        let said = try await Desktop.shared.chatSlots(["action": "set", "slots": list, "active": name])
        if mark == changes { UserDefaults.standard.set(name, forKey: Self.modeKey) }     // else: another one picked since
        apply(said)
        keep()
    }

    /// The chat goes on in another slot. It shows at once and is kept here; the computer hears of it when it can be
    /// reached, and never takes the choice back. Nothing is loaded: the next message names the slot, and that loads it.
    func pick(_ name: String) {
        guard name != active, slots.contains(where: { $0.name == name }) else { return }
        changes += 1
        UserDefaults.standard.set(name, forKey: Self.modeKey)
        active = name
        keep()
        tell()
    }

    /// The older callers' way in.
    func use(_ name: String) async throws { pick(name) }

    /// Tells the computer which slot is the active one, one message after another, so the last choice is the last heard.
    private func tell() {
        guard Desktop.shared.isOn else { return }
        let name = active, before = telling
        telling = Task { @MainActor [weak self] in
            await before?.value
            guard let self, name == self.active else { return }
            _ = try? await Desktop.shared.chatSlots(["action": "set", "active": name])
        }
    }

    private func apply(_ d: [String: Any]) {
        rawSlots = d
        slots = (d["slots"] as? [[String: Any]] ?? []).compactMap { s in
            (s["name"] as? String).map { ChatSlot(name: $0, model: s["model"] as? String) }
        }
        let said = d["active"] as? String ?? ""
        if let mine = UserDefaults.standard.string(forKey: Self.modeKey), slots.contains(where: { $0.name == mine }) {
            active = mine                                 // the phone's own choice wins
        } else {
            active = slots.contains { $0.name == said } ? said : slots.first?.name ?? ""
            if !active.isEmpty { UserDefaults.standard.set(active, forKey: Self.modeKey) }
        }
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
