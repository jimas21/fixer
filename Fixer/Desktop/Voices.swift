import SwiftUI

/// One voice the computer can speak with.
struct Voice: Identifiable, Equatable {
    let id: String
    let name: String
    let made: Bool              // not one that comes with the speaker: it can be renamed and removed
    let group: String           // the heading the computer files it under ("American Female"); "": none said

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        name = d["name"] as? String ?? id
        made = d["from"] as? String != "stock"
        group = d["group"] as? String ?? ""
    }
}

/// A voice file the computer found at a link.
struct VoiceFound: Identifiable, Equatable {
    let link: String            // what the computer wants to be sent to add it
    let name: String
    let from: String
    let size: Int64             // 0: not said
    var id: String { link }

    init?(_ d: [String: Any]) {
        guard let link = d["link"] as? String, !link.isEmpty, let name = d["name"] as? String else { return nil }
        self.link = link
        self.name = name
        from = d["from"] as? String ?? ""
        size = (d["size"] as? NSNumber)?.int64Value ?? 0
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
    @Published private(set) var links = false           // it can add a voice from a link
    @Published private(set) var maker = false           // it can make one from a description
    @Published private(set) var makerWhy = ""           // why it can't, in its words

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
            links = false
            maker = false
            makerWhy = ""
            return
        }
        here = true
        on = d["on"] as? Bool ?? false
        current = d["voice"] as? String ?? ""
        links = d["voice_links"] as? Bool ?? false
        maker = d["voice_maker"] as? Bool ?? false
        makerWhy = d["voice_maker_why"] as? String ?? ""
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

    /// What is at a link: one voice file, or several to pick from.
    func find(_ link: String) async throws -> [VoiceFound] {
        let said = try await ask(["action": "find", "link": link])
        if let one = said["found"] as? [String: Any], let found = VoiceFound(one) { return [found] }
        let several = (said["choices"] as? [[String: Any]] ?? []).compactMap { VoiceFound($0) }
        guard !several.isEmpty else { throw PCError.bad }
        return several
    }

    func add(_ found: VoiceFound, status: @escaping (String) -> Void) async throws {
        try await ask(["action": "add", "link": found.link], status: status)
    }

    /// `place`: the slot its takes were made under.
    func save(take: Int, of place: String, as name: String) async throws {
        try await ask(["action": "save", "of": place, "take": take, "name": name])
    }

    @discardableResult
    private func ask(_ payload: [String: Any], status: @escaping (String) -> Void = { _ in }) async throws -> [String: Any] {
        changes += 1
        let mark = changes
        let said = try await Desktop.shared.skillOp("voices", payload, status: status)
        guard mark == changes else { return said }
        list = (said["voices"] as? [[String: Any]] ?? []).compactMap { Voice($0) }
        loaded = true
        if let speech = said["speech"] { heard(speech) }
        return said
    }
}

/// Settings > Voices > Make Voice. The job and its takes are held here, so leaving the page ends nothing. The takes stay
/// in memory only, and go when the mode or the computer changes.
@MainActor
final class VoiceMaker: ObservableObject {
    static let shared = VoiceMaker()

    struct Take: Identifiable {
        let id = UUID()
        let number: Int
        let rate: Double
        let seconds: Double
        let sound: Data
    }

    @Published var words = ""
    @Published private(set) var takes: [Take] = []
    @Published private(set) var working = false
    @Published private(set) var status = ""
    @Published private(set) var progress = 0.0
    @Published private(set) var failed: String?

    private var task: Task<Void, Never>?
    private var run = 0                                 // one per job followed: an earlier one changes nothing any more
    private var job = ""                                // its id on the computer
    private var last = 0                                // the number of its newest frame here
    private var home = ""                               // the computer and mode all this belongs to

    private init() {}

    /// Not a chat's place, so it never touches the takes of one.
    private static func slot(_ link: PCLink) -> String { "voices:" + link.id }
    private static func home(_ link: PCLink) -> String { link.id + "|" + Modes.shared.room }

    /// The page is on screen: a job this phone lost sight of is followed again, after the last take it has.
    func open() async {
        guard let link = Desktop.shared.link else { forget(); return }
        let here = Self.home(link)
        if here != home {
            forget()
            home = here
        }
        guard !working, Desktop.shared.isOn, let queue = try? await Desktop.shared.queueList() else { return }
        let room = Modes.shared.room
        guard let found = queue.jobs.last(where: {
            $0.mine && $0.kind == "voice" && $0.slot == Self.slot(link) && Modes.belongs($0.room, to: room)
        }) else { return }
        let taken = await Desktop.live.contains(found.id)
        guard !taken, !working, home == here, Self.home(link) == here else { return }
        if found.id != job {
            takes = []
            job = found.id
            last = 0
        }
        follow(Desktop.shared.jobStream("voice", [:], slot: nil, link: link, resume: (id: found.id, after: last)), link)
    }

    func make() {
        let text = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !working else { return }
        guard let link = Desktop.shared.link else { failed = PCError.notPaired.localizedDescription; return }
        home = Self.home(link)
        takes = []
        job = ""
        last = 0
        let mine = run + 1                              // the number `follow` gives it
        follow(Desktop.shared.jobStream("voice", ["description": text, "mode": Modes.shared.room], slot: Self.slot(link),
                                        link: link, queued: { id in
            Task { @MainActor in VoiceMaker.shared.queued(id, mine) }
        }), link)
    }

    /// The takes that came stay.
    func stop() {
        guard working else { return }
        if let link = Desktop.shared.link { Desktop.shared.cancel(slot: Self.slot(link)) }
        leave()
    }

    func save(_ take: Take, as name: String) async throws {
        guard let link = Desktop.shared.link else { throw PCError.notPaired }
        try await Voices.shared.save(take: take.number, of: Self.slot(link), as: name)
    }

    private func queued(_ id: String, _ mine: Int) {
        if mine == run { job = id }
    }

    /// No longer listened to; the computer goes on.
    private func leave() {
        run += 1
        task?.cancel()
        task = nil
        working = false
        status = ""
        progress = 0
    }

    private func forget() {
        if !takes.isEmpty { Speaker.shared.stop() }
        leave()
        takes = []
        words = ""
        failed = nil
        job = ""
        last = 0
        home = ""
    }

    private func follow(_ frames: AsyncThrowingStream<[String: Any], Error>, _ link: PCLink) {
        leave()
        let mine = run
        working = true
        failed = nil
        status = "Starting…"
        task = Task {
            var failure: Error?
            do {
                for try await f in frames {
                    guard mine == run else { return }
                    switch f["t"] as? String {
                    case "status": status = f["v"] as? String ?? status
                    case "progress": progress = (f["v"] as? NSNumber)?.doubleValue ?? progress
                    case "voice_take": receive(f)
                    default: break
                    }
                    if let n = (f["n"] as? NSNumber)?.intValue { last = max(last, n) }
                }
            } catch {
                failure = error
            }
            guard mine == run else { return }
            let id = job
            task = nil                                  // `leave` must not cancel this very task: `collect` still asks
            leave()
            guard let failure else { return }
            if case PCError.stopped(_) = failure { return }
            failed = failure.localizedDescription
            await collect(id, link)
        }
    }

    private func receive(_ f: [String: Any]) {
        guard f["format"] as? String == "pcm16", (f["channels"] as? NSNumber)?.intValue == 1,
              let rate = (f["rate"] as? NSNumber)?.doubleValue, rate > 0,
              let v = f["v"] as? String, let sound = Data(base64Encoded: v) else { return }
        let number = (f["take"] as? NSNumber)?.intValue ?? takes.count + 1
        takes.append(Take(number: number, rate: rate, seconds: Double(sound.count) / 2 / rate, sound: sound))
    }

    /// A job that failed has said why: the computer drops it, so the page does not show it again. One that still runs
    /// (only the line was lost) is left alone.
    private func collect(_ id: String, _ link: PCLink) async {
        guard !id.isEmpty, let queue = try? await Desktop.shared.queueList(),
              queue.jobs.contains(where: { $0.id == id && $0.state == "failed" }) else { return }
        await Desktop.live.markCollected(id)
        Desktop.shared.ack(id, link: link)
    }
}
