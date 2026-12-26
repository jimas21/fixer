import Combine
import Foundation

/// One of the computer's named chat slots plus one flag kept on the phone: 18+ or not.
struct AppMode: Identifiable, Equatable {
    let name: String                 // the slot's name, as the computer knows it
    var modelID: String?
    var modelName: String            // "" when it has none or it isn't on the computer
    var adult: Bool
    let room: String                 // what belongs to it is kept under this key; a rename keeps it
    var id: String { name }
    var title: String { Modes.oldTitles[name.lowercased()] ?? name }
    /// How sensitive it is: 0 the ordinary mode, 1 any other, 2 one marked 18+.
    var level: Int { room == Modes.defaultRoom ? 0 : adult ? 2 : 1 }
}

/// The app's one mode. Chat, Make and Settings show the same one; no screen keeps its own.
///
/// 12-24: the mode never ping-pongs back to Default, which would load and unload models constantly:
///   * Fixer switches by itself in ONE direction only: into the 18+ mode, when something that needs it is tapped or
///     asked for. It never switches back: not after the picture, not on the next message, not when a screen closes, not
///     at app start. The mode stays until he picks another one, or taps Undo on the line that announced the switch.
///   * Changing the mode loads no model. It only decides which slot the next chat request names.
///   * No request carries another mode's slot than the current one.
/// `Rules.explicitNow` stays the flag every request and filter reads. Only this class writes it.
@MainActor
final class Modes: ObservableObject {
    static let shared = Modes()
    /// Names of an older computer.
    nonisolated static let oldTitles = ["sfw": "Default", "uncensored": "Open", "nsfw": "Private"]

    @Published private(set) var list: [AppMode] = []
    @Published private(set) var current: AppMode
    /// The current mode's key. What was made in a mode is kept under it and shown only there.
    @Published private(set) var room = Modes.defaultRoom
    /// Told after everything here has changed: the stores and the open chat follow.
    let moved = PassthroughSubject<String, Never>()
    /// The ordinary mode, whatever he calls it. Things without a key (made before 12-25) belong to it.
    nonisolated static let defaultRoom = "default"
    nonisolated static func belongs(_ mark: String?, to room: String) -> Bool { (mark ?? defaultRoom) == room }
    nonisolated private static func firstRoom(_ name: String) -> String {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return ["sfw": defaultRoom, "uncensored": "open", "nsfw": "private"][n] ?? n
    }
    private var rooms: [String: String]          // a mode's name, lower case -> its key
    private var usedRooms: Set<String>           // every key ever given: a new mode never gets an old one's
    /// The computer has told no slots (never connected, or an older one): two modes of the phone's own.
    @Published private(set) var isLocal = true
    /// Fixer switched by itself: the line to show ("Switched to Private", Undo). nil when gone, undone, or after a pick
    /// by hand.
    @Published var switched: Switched?
    struct Switched: Equatable { let from: String; let to: String }      // slot names

    /// Minutes away after which 18+ goes off. 0 = Never, the default. Only the row "Turn Off 18+" changes it.
    @Published var offAfter: Int { didSet { Self.d.set(offAfter, forKey: "modes.offAfter") } }
    static let offChoices = [0, 5, 15, 60]
    static func offTitle(_ minutes: Int) -> String {
        switch minutes {
        case ..<1: return "Never"
        case 1: return "After 1 minute"
        case 60: return "After 1 hour"
        default: return "After \(minutes) minutes"
        }
    }

    private static let d = UserDefaults.standard
    private var adultNames: Set<String>          // lower case
    private var watch: AnyCancellable?
    private var leftAt: Date?
    private var carry: String?                   // an 18+ mode the computer's list has just been entered with (`rebuild`)
    /// A mode is being picked, by him or by Fixer for something 18+: the open chat may go up with it. False when only the
    /// computer's list changed.
    private(set) var picking = false

    private init() {
        let kept = SecretPrefs.strings("modes.adult")
        adultNames = Set(kept ?? ["private", "nsfw"])
        rooms = SecretPrefs.value("modes.rooms") as? [String: String] ?? [:]
        usedRooms = Set(SecretPrefs.strings("modes.roomsUsed") ?? [])
        offAfter = Self.d.integer(forKey: "modes.offAfter")
        current = AppMode(name: "Default", modelID: nil, modelName: "", adult: false, room: Modes.defaultRoom)
        if kept == nil { keepAdultNames() }
        // The old "Always explicit" and the flame are gone. A stored one needs nothing more: 18+ no longer goes off by
        // itself, and the first launch opens in the mode the computer last reported (ChatModels).
        Self.d.set(true, forKey: "modes.v1")
        let models = ChatModels.shared
        // The values handed over are the new ones; the properties still hold the old ones at that moment.
        watch = models.$slots.combineLatest(models.$active, models.$models).sink { [weak self] slots, active, installed in
            self?.rebuild(slots, active, installed)
        }
    }

    var isAdult: Bool { current.adult }
    /// Whether Settings may name anything 18+: an 18+ mode, and never the ordinary one, even when that is marked 18+.
    var settingsShowAdult: Bool { current.level == 2 }
    var canAdd: Bool { !isLocal && list.count < ChatModels.shared.max }

    // MARK: Choosing

    /// He picked a mode. Shows at once; a computer that can't be reached hears of it later.
    func choose(_ name: String) {
        switched = nil
        go(name)
    }

    /// Something that needs 18+ was tapped. True: the current mode is 18+ now (switching if needed). False: there is no
    /// 18+ mode.
    @discardableResult
    func needAdult() -> Bool {
        if current.adult { return true }
        let last = SecretPrefs.string("modes.lastAdult")
        guard let to = list.first(where: { $0.adult && $0.name == last }) ?? list.first(where: { $0.adult }) else { return false }
        let from = current.name
        go(to.name)
        switched = Switched(from: from, to: to.name)
        return current.adult
    }

    func undoSwitch() {
        guard let s = switched else { return }
        switched = nil
        go(s.from)
    }

    func setAdult(_ on: Bool, for name: String) {
        if on { adultNames.insert(name.lowercased()) } else { adultNames.remove(name.lowercased()) }
        keepAdultNames()
        list = list.map { mode in
            var m = mode
            m.adult = adultNames.contains(m.name.lowercased())
            return m
        }
        if let mine = list.first(where: { $0.name == current.name }) { settle(on: mine) }
    }

    private func go(_ name: String) {
        guard let to = list.first(where: { $0.name == name }) else { return }
        picking = true
        defer { picking = false }
        carry = nil
        if isLocal {
            Self.d.set(name, forKey: "modes.local")
        } else {
            ChatModels.shared.pick(name)             // the sink below hears of it at once
        }
        settle(on: to)
    }

    // MARK: Changes to the list. Each carries the 18+ flag and the effort chosen in Options along.

    /// Adds a mode with the current mode's model; returns its name.
    func add() async throws -> String {
        let slots = try known()
        let taken = Set(slots.map { $0.name.lowercased() })
        var name = "Mode"
        var n = 2
        while taken.contains(name.lowercased()) { name = "Mode \(n)"; n += 1 }
        adultNames.remove(name.lowercased())
        keepAdultNames()
        try await ChatModels.shared.save(slots + [ChatSlot(name: name, model: current.modelID)], active: ChatModels.shared.active)
        return name
    }

    func rename(_ name: String, to new: String) async throws {
        var slots = try known()
        let title = new.trimmingCharacters(in: .whitespacesAndNewlines)
        if let problem = Self.nameProblem(title, renaming: name, in: list) { throw PCError.server(problem) }
        guard title != name, let i = slots.firstIndex(where: { $0.name == name }) else { return }
        slots[i].name = title
        let old = name.lowercased(), now = title.lowercased()
        let adult = adultNames.contains(old)
        let before = rooms[now]
        if old != now {
            rooms[now] = rooms[old]                  // the same room, before the list changes
            keepRooms()
            // Under the new name before the list changes, so an 18+ mode is never without its flag for a moment.
            if adult { adultNames.insert(now) } else { adultNames.remove(now) }
            keepAdultNames()
        }
        do {
            let active = ChatModels.shared.active
            try await ChatModels.shared.save(slots, active: active == name ? title : active)
        } catch {
            if old != now { adultNames.remove(now); keepAdultNames(); rooms[now] = before; keepRooms() }
            throw error
        }
        if old != now { adultNames.remove(old); keepAdultNames(); rooms[old] = nil; keepRooms() }
        ChatModels.shared.moveEffortNow(from: name, to: title)
        if SecretPrefs.string("modes.lastAdult") == name { SecretPrefs.set(title, forKey: "modes.lastAdult") }
        if Self.d.string(forKey: "modes.lastPlain") == name { Self.d.set(title, forKey: "modes.lastPlain") }
        if let s = switched, s.from == name || s.to == name {
            switched = Switched(from: s.from == name ? title : s.from, to: s.to == name ? title : s.to)
        }
    }

    func setModel(_ id: String, for name: String) async throws {
        var slots = try known()
        guard let i = slots.firstIndex(where: { $0.name == name }) else { return }
        slots[i].model = id
        try await ChatModels.shared.save(slots, active: ChatModels.shared.active)
    }

    func move(_ name: String, by step: Int) async throws {
        var slots = try known()
        guard let i = slots.firstIndex(where: { $0.name == name }), slots.indices.contains(i + step) else { return }
        slots.swapAt(i, i + step)
        try await ChatModels.shared.save(slots, active: ChatModels.shared.active)
    }

    /// Never the last one. Removing the current one picks the first.
    func remove(_ name: String) async throws {
        var slots = try known()
        guard slots.count > 1, let i = slots.firstIndex(where: { $0.name == name }) else { return }
        slots.remove(at: i)
        let active = ChatModels.shared.active
        try await ChatModels.shared.save(slots, active: active == name ? slots[0].name : active)
        adultNames.remove(name.lowercased())
        keepAdultNames()
        rooms[name.lowercased()] = nil               // made again under this name, it is another room
        keepRooms()
        ChatModels.shared.dropEffortNow(name)
        if let s = switched, s.from == name || s.to == name { switched = nil }
    }

    /// What is wrong with a new name, or nil: 1 to 24 characters, not taken.
    static func nameProblem(_ new: String, renaming old: String, in list: [AppMode]) -> String? {
        let name = new.trimmingCharacters(in: .whitespacesAndNewlines)
        if name.isEmpty || name.count > 24 { return "1 to 24 Characters" }
        if list.contains(where: { $0.name != old && $0.name.lowercased() == name.lowercased() }) { return "Name Already Used" }
        return nil
    }

    private func known() throws -> [ChatSlot] {
        let slots = ChatModels.shared.slots
        guard !slots.isEmpty else { throw PCError.notPaired }
        return slots
    }

    // MARK: Away and back

    /// The app went to the background.
    func noteLeft() { leftAt = Date() }

    /// The app is back. Only with "Turn Off 18+" set, and that long away, does this change anything.
    func noteBack() {
        defer { leftAt = nil }
        guard offAfter > 0, current.adult, let leftAt,
              Date().timeIntervalSince(leftAt) >= Double(offAfter * 60) else { return }
        let last = Self.d.string(forKey: "modes.lastPlain")
        guard let to = list.first(where: { !$0.adult && $0.name == last }) ?? list.first(where: { !$0.adult }) else { return }
        choose(to.name)
    }

    // MARK: Keeping up with the computer

    /// The key of one of the computer's modes; a name seen for the first time gets one.
    private func key(for name: String) -> String {
        let n = name.lowercased()
        if let mine = rooms[n] { return mine }
        let plain = Self.firstRoom(name)
        let mine = usedRooms.contains(plain) ? plain + "-" + UUID().uuidString.prefix(8).lowercased() : plain
        rooms[n] = mine
        usedRooms.insert(mine)
        keepRooms()
        return mine
    }

    private func keepRooms() {
        SecretPrefs.set(rooms, forKey: "modes.rooms")
        SecretPrefs.set(usedRooms.sorted(), forKey: "modes.roomsUsed")
    }

    /// The computer's first list. The ordinary mode may have another name by now: the first one that isn't 18+ is it.
    private func findDefault(_ slots: [ChatSlot]) {
        guard usedRooms.isEmpty, !slots.contains(where: { Self.firstRoom($0.name) == Self.defaultRoom }) else { return }
        let plain = slots.filter { !adultNames.contains($0.name.lowercased()) }
        guard let it = plain.first(where: { !["open", "private"].contains(Self.firstRoom($0.name)) }) ?? plain.first
                ?? slots.first else { return }
        rooms[it.name.lowercased()] = Self.defaultRoom
        usedRooms.insert(Self.defaultRoom)
        keepRooms()
    }

    /// The mode a key stands for; one that is gone from the list counts as not 18+.
    func mode(in room: String) -> AppMode {
        list.first { $0.room == room } ?? (current.room == room ? current
            : AppMode(name: "", modelID: nil, modelName: "", adult: false, room: room))
    }

    private func rebuild(_ slots: [ChatSlot], _ active: String, _ installed: [InstalledModel]) {
        if slots.isEmpty { rebuildLocal(); return }
        findDefault(slots)
        let all = slots.map { slot -> AppMode in
            AppMode(name: slot.name, modelID: slot.model,
                    modelName: installed.first(where: { $0.id == slot.model })?.name ?? "",
                    adult: adultNames.contains(slot.name.lowercased()), room: key(for: slot.name))
        }
        // The slots arrive a moment before the active one: a name that isn't there yet is on its way.
        guard let mine = all.first(where: { $0.name == carry }) ?? all.first(where: { $0.name == active }) else { return }
        let arrived = isLocal && !list.isEmpty       // the first slots of this run: the phone's own two modes go
        list = all
        isLocal = false
        // 18+ never goes off by itself, so it carries over from the phone's own mode to the computer's.
        if arrived, current.adult, !mine.adult, let adult = all.first(where: { $0.adult }) {
            carry = adult.name                        // until ChatModels has it too (it is still taking the list in)
            settle(on: adult)
            Task { @MainActor [weak self] in
                guard let self, let name = self.carry else { return }
                ChatModels.shared.pick(name)
                self.carry = nil
            }
            return
        }
        settle(on: mine)
    }

    private func rebuildLocal() {
        let was = list.isEmpty || isLocal ? nil : current
        list = ["Default", "Private"].map { name in
            AppMode(name: name, modelID: nil, modelName: "", adult: adultNames.contains(name.lowercased()),
                    room: Self.firstRoom(name))
        }
        isLocal = true
        var name = Self.d.string(forKey: "modes.local") ?? "Default"
        // From the computer's modes to the phone's own: 18+ stays as it was.
        if let was, let same = list.first(where: { $0.adult == was.adult }) { name = same.name }
        Self.d.set(name, forKey: "modes.local")
        settle(on: list.first(where: { $0.name == name }) ?? list[0])
    }

    /// The current mode, and everything that follows from it.
    private func settle(on mode: AppMode) {
        if current != mode { current = mode }
        if mode.adult {
            if SecretPrefs.string("modes.lastAdult") != mode.name { SecretPrefs.set(mode.name, forKey: "modes.lastAdult") }
        } else {
            Self.d.set(mode.name, forKey: "modes.lastPlain")
        }
        if Rules.shared.explicitNow != mode.adult { Rules.shared.explicitNow = mode.adult }
        if room != mode.room {
            room = mode.room
            moved.send(room)
        }
    }

    private func keepAdultNames() { SecretPrefs.set(adultNames.sorted(), forKey: "modes.adult") }
}
