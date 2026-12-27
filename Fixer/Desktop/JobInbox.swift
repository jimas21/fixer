import Foundation

/// Finished work the computer is holding for this iPhone with no screen waiting for it any more (Fixer was closed
/// or ended while it ran). Collected when the app opens and when the Queue screen refreshes, and filed where it was
/// started: a chat's result into that chat, Make's into Make. 11-17.
@MainActor
final class JobInbox {
    static let shared = JobInbox()
    /// Set by Chat and CreateStore at start-up.
    var toChat: ((_ conversation: UUID, _ job: String, _ kind: String, _ words: String, _ said: String?,
                  _ frames: [[String: Any]]) -> Void)?
    var toMake: ((_ kind: String, _ words: String, _ said: String?, _ frames: [[String: Any]]) -> Void)?
    /// 12-23: a chat reply or a picture hunt that runs, or finished, with nobody on this phone following it.
    var follow: ((_ conversation: UUID, _ kind: String, _ id: String, _ label: String, _ said: String?) -> Void)?
    private var sweeping = false
    private static let followed: Set<String> = ["chat", "hunt", "voice", "work"]

    private init() {}

    private nonisolated static let placesKey = "jobs.reply"          // a reply's job -> the bubble it is written into
    /// Some reply was not heard to its end.
    nonisolated static var owed: Bool { !places.isEmpty || StoppedReplies.any }
    /// Each value is the bubble's id and its chat's (an older build kept the bubble's alone).
    private nonisolated static var places: [String: String] {
        UserDefaults.standard.dictionary(forKey: placesKey) as? [String: String] ?? [:]
    }

    nonisolated static func place(_ id: String) -> UUID? {
        places[id]?.split(separator: " ").first.flatMap { UUID(uuidString: String($0)) }
    }

    /// The job whose reply is written into that bubble.
    nonisolated static func reply(into message: UUID) -> String? { places.keys.first { place($0) == message } }

    nonisolated static func setPlace(_ id: String, _ message: UUID?, in conv: UUID?) {
        var all = places
        if all.count > 20 { all = [:] }
        all[id] = message == nil ? nil : [message, conv].compactMap { $0?.uuidString }.joined(separator: " ")
        UserDefaults.standard.set(all, forKey: placesKey)
    }

    /// Replies the computer no longer has: asked for once more, it says so, and that ends the bubble that waits.
    private func endPlaces(but listed: Set<String>) async {
        for (id, value) in Self.places where !listed.contains(id) {
            if await Desktop.live.contains(id) { continue }
            let ids = value.split(separator: " ").compactMap { UUID(uuidString: String($0)) }
            if let follow, ids.count == 2, !StoppedReplies.has(id) { follow(ids[1], "chat", id, "", JobRooms.room(id)) }
            else { Self.setPlace(id, nil, in: nil) }
        }
    }

    func sweep() async {
        guard !sweeping, Desktop.shared.isOn, let link = Desktop.shared.link else { return }
        sweeping = true
        defer { sweeping = false }
        guard let q = try? await Desktop.shared.queueList() else { return }
        let listed = Set(q.jobs.map(\.id))
        await endPlaces(but: listed)
        StoppedReplies.keep(listed)
        let stopped = q.jobs.filter { $0.mine && StoppedReplies.has($0.id) }
        for job in stopped where job.state == "ready" || job.state == "failed" { Desktop.shared.ack(job.id, link: link) }
        let going = stopped.filter { $0.state == "running" || $0.state == "waiting" }.map(\.id)
        if !going.isEmpty { _ = try? await Desktop.shared.cancelJobs(going) }      // the computer may not have heard it
        for job in q.jobs where job.mine && Self.followed.contains(job.kind) {
            guard let follow, !StoppedReplies.has(job.id), !(await Desktop.live.contains(job.id)), let slot = job.slot, slot.hasPrefix("chat:"),
                  let conv = UUID(uuidString: String(slot.dropFirst(5).prefix(36))) else { continue }
            follow(conv, job.kind, job.id, job.label, job.mode ?? JobRooms.room(job.id))
        }
        for job in q.jobs where job.mine && job.state == "ready" && !Self.followed.contains(job.kind) {
            if job.kind == "cutout" { continue }                          // its mask frame is not filed here: let it expire
            if await Desktop.live.contains(job.id) { continue }       // a screen on this phone is still following it
            // Only take it when the screen that asked for it can file it; otherwise it waits for the next sweep.
            let slot0 = job.slot ?? ""
            if slot0.hasPrefix("chat:"), toChat == nil { continue }
            if slot0.hasPrefix("make:"), toMake == nil { continue }
            var frames: [[String: Any]] = []
            var words = "", slot = slot0
            var said = job.mode ?? JobRooms.room(job.id)      // the mode it belongs to
            do {
                for try await f in Desktop.shared.watch(job.id, link: link) {
                    let t = f["t"] as? String ?? ""
                    if t == "queued" {
                        words = f["words"] as? String ?? ""
                        slot = f["slot"] as? String ?? slot
                        if let m = f["mode"] as? String { said = m }
                    } else if t == "image" || t == "video" || t == "audio" || t == "cover"
                                || t == "scan_video" || t == "file" || t == "info" {      // 12-20: a video scan's results
                        frames.append(f)
                    }
                }
            } catch { continue }
            await Desktop.live.markCollected(job.id)
            Desktop.shared.ack(job.id, link: link)
            if slot.hasPrefix("chat:"), let conv = UUID(uuidString: String(slot.dropFirst(5).prefix(36))) {
                toChat?(conv, job.id, job.kind, words, said, frames)
            } else if slot.hasPrefix("make:") {
                toMake?(job.kind, words, said, frames)
            }
        }
    }
}

/// Replies he stopped, for as long as the computer still lists them: none is shown or collected again. Ids only.
enum StoppedReplies {
    private static let key = "jobs.stopped"
    private static let lock = NSLock()
    private static var ids: [String] { UserDefaults.standard.stringArray(forKey: key) ?? [] }
    static var any: Bool { !ids.isEmpty }
    static func has(_ id: String) -> Bool { ids.contains(id) }
    static func add(_ id: String) {
        lock.withLock { () -> Void in
            UserDefaults.standard.set(Array((ids.filter { $0 != id } + [id]).suffix(40)), forKey: key)
        }
        JobInbox.setPlace(id, nil, in: nil)
    }
    static func keep(_ listed: Set<String>) {
        lock.withLock { () -> Void in UserDefaults.standard.set(ids.filter { listed.contains($0) }, forKey: key) }
    }
}

/// Workflow jobs sent without a photo, by id. A workflow's clip collected later doesn't say whether a photo went in: one
/// not listed here is checked as an edit of a photo. Ids only.
enum WordsJobs {
    private static let key = "jobs.words"
    private static let lock = NSLock()
    static func add(_ id: String) {
        lock.withLock { () -> Void in
            let old = (UserDefaults.standard.stringArray(forKey: key) ?? []).filter { $0 != id }
            UserDefaults.standard.set(Array((old + [id]).suffix(80)), forKey: key)
        }
    }
    static func has(_ id: String) -> Bool { (UserDefaults.standard.stringArray(forKey: key) ?? []).contains(id) }
}

/// Which mode a job on the computer belongs to, by its id, for a computer that doesn't say. Ids and keys only.
enum JobRooms {
    private static let key = "jobs.rooms"
    private static let lock = NSLock()
    static func set(_ id: String, _ room: String) {
        lock.withLock { () -> Void in
            let old = (UserDefaults.standard.stringArray(forKey: key) ?? []).filter { !$0.hasPrefix(id + "|") }
            UserDefaults.standard.set(Array((old + [id + "|" + room]).suffix(80)), forKey: key)
        }
    }
    static func room(_ id: String) -> String? {
        (UserDefaults.standard.stringArray(forKey: key) ?? []).last { $0.hasPrefix(id + "|") }
            .map { String($0.dropFirst(id.count + 1)) }
    }
}

/// Chats that went up into a higher mode, and its key: their pictures in the Library and their jobs go by it. Ids and keys
/// only. An entry outlives its chat, as the chat's Library pictures do.
enum RaisedChats {
    private static let key = "chats.raised"
    static var all: [String: String] { SecretPrefs.value(key) as? [String: String] ?? [:] }
    static func room(_ chat: UUID) -> String? { all[chat.uuidString] }
    static func set(_ chat: UUID, _ room: String) {
        var now = all
        now[chat.uuidString] = room
        SecretPrefs.set(now, forKey: key)
    }
}
