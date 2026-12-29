import Combine
import CryptoKit
import Foundation
import Security
import UIKit

/// The link to the owner's PC (Fixer Desktop): addresses, this phone's id and its own 256-bit key.
/// Kept in the keychain (this device only). Made by scanning the QR code `pair.py` shows on the PC.
struct PCLink: Codable, Equatable {
    var home: String            // e.g. http://192.0.2.10:8765
    var away: String?           // e.g. https://fixer.example.org (Cloudflare), optional
    var id: String
    var key: String             // base64url
    var name: String

    static func from(url: URL) -> PCLink? {
        guard url.scheme == "fixer", url.host == "pair",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems else { return nil }
        func q(_ k: String) -> String? { items.first { $0.name == k }?.value.flatMap { $0.isEmpty ? nil : $0 } }
        guard let home = q("u"), let id = q("id"), let key = q("k"), PCLink.decode(key)?.count == 32 else { return nil }
        return PCLink(home: home, away: q("r"), id: id, key: key, name: q("n") ?? "your computer")
    }

    static func decode(_ s: String) -> Data? {
        var b = s.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        b += String(repeating: "=", count: (4 - b.count % 4) % 4)
        return Data(base64Encoded: b)
    }

    var symmetricKey: SymmetricKey? { PCLink.decode(key).map { SymmetricKey(data: $0) } }

    // MARK: keychain

    private static let account = "pc-link"
    private static let service = "org.immortaldual.fixer"

    static func load() -> PCLink? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnData as String: true]
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return try? JSONDecoder().decode(PCLink.self, from: data)
    }

    func save() {
        PCLink.forget()
        guard let data = try? JSONEncoder().encode(self) else { return }
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: PCLink.service,
                                kSecAttrAccount as String: PCLink.account, kSecValueData as String: data,
                                kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        SecItemAdd(q as CFDictionary, nil)
    }

    static func forget() {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        SecItemDelete(q as CFDictionary)
    }
}

/// The computer's VPN, as the one frame of a `vpn` request says it.
struct VPNState: Sendable {
    struct Region: Sendable {
        let id: String
        let name: String
    }
    let on: Bool
    let offer: Bool
    let signedIn: Bool
    let state: String
    let why: String
    let region: String
    let regions: [Region]
    let searchReady: Bool
    let stopped: Int

    init?(_ frame: [String: Any]) {
        guard let v = frame["vpn"] as? [String: Any], let isOn = v["on"] as? Bool else { return nil }
        on = isOn
        offer = v["offer"] as? Bool ?? false
        signedIn = v["signed_in"] as? Bool ?? false
        state = v["state"] as? String ?? ""
        why = v["why"] as? String ?? ""
        region = v["region"] as? String ?? "auto"
        regions = (v["regions"] as? [[String: Any]] ?? []).compactMap { r -> Region? in
            guard let id = r["id"] as? String else { return nil }
            return Region(id: id, name: r["name"] as? String ?? id)
        }
        searchReady = (v["search"] as? String) == "ready"
        stopped = (v["stopped"] as? NSNumber)?.intValue ?? 0
    }
}

enum PCError: LocalizedError {
    case notPaired, unreachable(String), refused, server(String), bad
    case dropped                 // 11-17: the connection ended mid-reply (phone backgrounded, network change)
    case stopped(String)         // 11-17: the computer stopped this job (replaced, cancelled, stop all, cleared)
    case paused(String)          // 11-17: the computer paused the chat for a video
    case gone(String)            // 11-17: the computer no longer has this job
    var isUnreachable: Bool { if case .unreachable = self { return true } else { return false } }

    var errorDescription: String? {
        switch self {
        case .notPaired: "Computer not connected."
        case .unreachable: "Can’t reach \(PCLink.load()?.name ?? "the computer")."
        case .refused: "This iPhone isn’t paired. Pair it in Settings."
        case .server(let s): s
        case .bad: "Got an unreadable response from your computer. Try again."
        case .dropped: "Connection lost."
        case .stopped(let s): s
        case .paused(let s): s
        case .gone(let s): s
        }
    }
}

/// Runs one piece of work at a time; callers arriving while it runs wait for that same run.
actor ForgetGate {
    private var running: Task<Void, Error>?

    func run(_ work: @escaping @Sendable () async throws -> Void) async throws {
        if let running { try await running.value; return }
        let t = Task { try await work() }
        running = t
        defer { running = nil }
        try await t.value
    }
}

/// Talks to Fixer Desktop. Every request and every reply frame is AES-GCM sealed with this phone's key;
/// the request's timestamp and the frame number are part of what's authenticated, so nothing can be
/// replayed, reordered or swapped. Nothing is cached: the URL session keeps no cookies, cache or credentials.
@MainActor
final class Desktop: ObservableObject {
    static let shared = Desktop()

    @Published private(set) var link: PCLink? = PCLink.load()

    private nonisolated static let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.urlCache = nil
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.timeoutIntervalForRequest = 600
        c.timeoutIntervalForResource = 3600
        c.waitsForConnectivity = false
        return URLSession(configuration: c)
    }()

    private init() {}

    var isPaired: Bool { link != nil }
    var isOn: Bool { isPaired && Rules.shared.usePC }

    /// Set by "clear everything" until the PC confirms it dropped its memory; a yes/no flag, no content.
    /// UserDefaults is thread-safe, so the request code reads it off the main actor.
    nonisolated static var forgetOwed: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.forgetOwed") }
        set {
            UserDefaults.standard.set(newValue, forKey: "pc.forgetOwed")
            if newValue { UserDefaults.standard.removeObject(forKey: "pc.forgetTried") }
        }
    }
    var forgetOwed: Bool {
        get { Self.forgetOwed }
        set { Self.forgetOwed = newValue }
    }

    /// One owed "forget" at a time: requests that start together wait for the same one instead of each sending
    /// their own (a second one arriving late would stop the chat model mid-answer).
    nonisolated static let forgetGate = ForgetGate()

    /// The computer erased all but something: that waits ten minutes, or every message would start by erasing again (which
    /// stops its chat model).
    private nonisolated static var forgetDue: Bool {
        forgetOwed && abs(Date().timeIntervalSince1970 - UserDefaults.standard.double(forKey: "pc.forgetTried")) > 600
    }

    /// How long an erase may take before the computer counts as not finished with it.
    nonisolated static let forgetLimit = 20.0

    /// What `work` gives back, or nil once `seconds` have passed: by the clock on the wall, which also runs while the iPhone
    /// sleeps, and without waiting for the work to let go.
    private nonisolated static func within<T: Sendable>(_ seconds: Double,
                                                        _ work: @escaping @Sendable () async throws -> T) async throws -> T? {
        let (answers, sink) = AsyncThrowingStream<T, Error>.makeStream()
        let job = Task.detached(priority: .userInitiated) {
            do {
                sink.yield(try await work())
                sink.finish()
            } catch { sink.finish(throwing: error) }
        }
        let timer = Task.detached(priority: .userInitiated) {
            try? await Task.sleep(for: .seconds(seconds))
            sink.finish()
        }
        defer { job.cancel(); timer.cancel() }
        for try await answer in answers { return answer }
        return nil
    }

    /// Only the computer's own sealed word settles it, never a status code.
    private nonisolated static func noteForget(_ report: ForgetReport?) {
        if let report, report.left.isEmpty {
            forgetOwed = false
            UserDefaults.standard.removeObject(forKey: owedChatsKey)        // everything includes every deleted chat
            SecretPrefs.set(nil, forKey: owedRoomsKey)
        } else {
            UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: "pc.forgetTried")
        }
    }

    /// The computer keeps modes apart itself (info.config.modes, wire 4).
    nonisolated static var knowsModes: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.modes") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.modes") }
    }

    /// A chat may go on in a higher mode (info.config.mode_up). A computer that knows modes but not this would refuse the
    /// chat; one that knows no modes doesn't mind.
    nonisolated static var takesModeUp: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.modeUp") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.modeUp") }
    }
    /// The computer keeps the chats' record and takes a mode's key (info.config.record).
    nonisolated static var keepsRecords: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.record") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.record") }
    }
    /// The computer keeps a casebook for each mode and shows it here (info.config.casebook).
    nonisolated static var keepsCasebook: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.casebook") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.casebook") }
    }
    /// The computer has a blind comparison to judge (info.config.compare).
    nonisolated static var keepsCompare: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.compare") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.compare") }
    }
    /// The computer counts and deletes one kind of content at a time (info.config.storage).
    nonisolated static var keepsStorage: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.storage") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.storage") }
    }
    /// The computer has roleplay (info.config.role).
    nonisolated static var keepsRoles: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.role") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.role") }
    }
    /// The computer can run my saved workflows (info.config.workflows, there whether its switch is on or off).
    nonisolated static var keepsWorkflows: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.workflows") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.workflows") }
    }
    /// That switch, as the computer last said it.
    nonisolated static var workflowsOn: Bool {
        get { UserDefaults.standard.bool(forKey: "pc.workflowsOn") }
        set { UserDefaults.standard.set(newValue, forKey: "pc.workflowsOn") }
    }
    nonisolated static func noteModes(_ config: [String: Any]) {
        keepsWorkflows = config["workflows"] != nil
        workflowsOn = (config["workflows"] as? NSNumber)?.intValue == 1
        keepsRecords = (config["record"] as? NSNumber)?.intValue == 1
        keepsCasebook = (config["casebook"] as? NSNumber)?.intValue == 1
        keepsRoles = (config["role"] as? NSNumber)?.intValue == 1
        keepsCompare = (config["compare"] as? NSNumber)?.intValue == 1
        keepsStorage = (config["storage"] as? NSNumber)?.intValue == 1
        knowsModes = (config["modes"] as? NSNumber)?.intValue == 1
        takesModeUp = !knowsModes || (config["mode_up"] as? NSNumber)?.intValue == 1
    }

    /// 11-19: contacts the computer at once: a new pairing code works only if it is used within 60 s, and this first
    /// request is what confirms it (the computer then keeps the pairing for good).
    func pair(_ l: PCLink) {
        l.save(); link = l; Rules.shared.usePC = true
        RemoteConfig.forgetVPN()
        Self.knowsModes = false                                     // until this computer says so
        Self.takesModeUp = false
        Voices.shared.heard(nil)
        Self.keepsRecords = false
        Self.keepsCasebook = false
        Self.keepsCompare = false
        Self.keepsStorage = false
        Self.keepsRoles = false
        Self.keepsWorkflows = false
        Self.workflowsOn = false
        unreached = false
        Task {
            await Self.routeMemory.clear()             // the new addresses race fresh
            warmUp(force: true)
        }
    }
    func unpair() {
        PCLink.forget(); link = nil; Rules.shared.usePC = false
        RemoteConfig.forgetVPN()
        Self.knowsModes = false
        Self.takesModeUp = false
        Voices.shared.heard(nil)
        Self.keepsRecords = false
        Self.keepsCasebook = false
        Self.keepsCompare = false
        Self.keepsStorage = false
        Self.keepsRoles = false
        Self.keepsWorkflows = false
        Self.workflowsOn = false
        try? FileManager.default.removeItem(at: Self.recipeFile)      // 11-19: that computer's recipe list
    }

    /// 11-17: set once any reply frame reached the caller, so a drop after that is never re-sent to the other address
    /// (the computer already accepted the request; sending it again would replace itself and start over).
    final class Seen: @unchecked Sendable { var got = false }

    /// One call: yields the decrypted reply frames until "done" (errors throw).
    nonisolated func call(_ op: String, _ payload: [String: Any], link: PCLink) -> AsyncThrowingStream<[String: Any], Error> {
        let parcel = Parcel(values: payload)                     // made into JSON in the task: it can be 20 MB
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    guard let key = link.symmetricKey else { throw PCError.notPaired }
                    guard let body = try? JSONSerialization.data(withJSONObject: parcel.values) else { throw PCError.bad }
                    var lastError: Error = PCError.unreachable("no address")
                    let seen = Seen()
                    for base in await Self.routes(link) {
                        do {
                            // A "clear everything" the PC hasn't confirmed yet goes first: the PC must not hold
                            // the old conversation while it serves anything new.
                            if op != "forget", Self.forgetDue {
                                try await Self.forgetGate.run {
                                    guard Self.forgetDue else { return }        // another request just delivered it
                                    // Not reached (next address), or a 401 (this request fails with its message): the
                                    // clear stays owed. Not finished in time: owed too, and this request goes on.
                                    let report = try await Self.within(Self.forgetLimit) { () async throws -> ForgetReport? in
                                        let (frames, sink) = AsyncThrowingStream<[String: Any], Error>.makeStream()
                                        try await Self.exchange(base: base, op: "forget", body: Data("{}".utf8),
                                                                key: key, link: link, into: sink)
                                        sink.finish()
                                        var said: ForgetReport?
                                        for try await f in frames { said = ForgetReport(f) ?? said }
                                        return said
                                    }
                                    Self.noteForget(report ?? nil)
                                }
                            }
                            try await Self.exchange(base: base, op: op, body: body, key: key, link: link, into: continuation,
                                                    seen: seen)
                            continuation.finish()
                            return
                        } catch let e as URLError where e.code != .cancelled {
                            if seen.got { throw PCError.dropped }                   // 11-17: accepted already: never re-send
                            await Self.routeMemory.clear()                          // race again next time
                            lastError = PCError.unreachable(e.localizedDescription)   // try the next address
                        }
                    }
                    throw lastError
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// The order to try the addresses in. Both are knocked on at once and whichever answers first goes first, so
    /// away from home nothing waits on the home address timing out (11-17: replies from away started late). The
    /// winner is remembered for 30 s; a request that fails on it clears the memory and the next one races again.
    private nonisolated static let routeMemory = RouteMemory()

    /// 11-19: when NO address answers the knock, the computer is off or out of reach: return none, so the caller fails
    /// in seconds (and a chat waits, see `waitForLink`) instead of trying each address in turn with a 90 s timeout.
    nonisolated static func routes(_ link: PCLink) async -> [String] {
        let all = [link.home, link.away].compactMap { $0 }
        guard !all.isEmpty else { return all }
        if let best = await routeMemory.current(), all.contains(best) { return [best] + all.filter { $0 != best } }
        let winner: String? = await withTaskGroup(of: String?.self) { group in
            for base in all {
                group.addTask { await knock(base) ? base : nil }
            }
            for await r in group where r != nil { group.cancelAll(); return r }
            return nil
        }
        guard let winner else { return [] }
        await routeMemory.set(winner)
        return [winner] + all.filter { $0 != winner }
    }

    /// Any HTTP answer below 500 means the address is reachable (the content doesn't matter; nothing is sent).
    /// 11-19: a 5xx is Cloudflare saying the tunnel or the computer behind it is down, so it doesn't count.
    private nonisolated static func knock(_ base: String) async -> Bool {
        guard let url = URL(string: base.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/") else { return false }
        var req = URLRequest(url: url, timeoutInterval: 6)
        req.httpMethod = "HEAD"
        do {
            let (_, response) = try await session.data(for: req)
            return ((response as? HTTPURLResponse)?.statusCode ?? 0) < 500
        } catch { return false }
    }

    /// 11-19: HTTP codes that mean "the computer isn't there" (Cloudflare's own 52x pages, gateway errors), handled
    /// like a failed connection: try the other address, then the computer is unreachable. Fixer itself never sends these.
    private nonisolated static func meansUnreachable(_ code: Int) -> Bool { (502...504).contains(code) || (520...530).contains(code) }

    private nonisolated static func exchange(base: String, op: String, body: Data, key: SymmetricKey, link: PCLink,
                                             into out: AsyncThrowingStream<[String: Any], Error>.Continuation,
                                             seen: Seen? = nil) async throws {
        guard let url = URL(string: base.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/v1/" + op)
        else { throw PCError.unreachable("bad address") }
        let stamp = String(Int(Date().timeIntervalSince1970))
        let aad = "fixer1|\(op)|\(link.id)|\(stamp)"
        guard let sealed = try AES.GCM.seal(body, using: key, authenticating: Data(aad.utf8)).combined else { throw PCError.bad }
        var req = URLRequest(url: url, timeoutInterval: 90)
        req.httpMethod = "POST"
        req.httpBody = sealed
        req.setValue(link.id, forHTTPHeaderField: "X-Fixer-Phone")
        req.setValue(stamp, forHTTPHeaderField: "X-Fixer-Time")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        let (bytes, response) = try await session.bytes(for: req)
        guard let http = response as? HTTPURLResponse else { throw PCError.bad }
        if http.statusCode == 401 {
            // A computer that says why (wire 3): only a sealed frame ever counts as "done", never a status code.
            switch http.value(forHTTPHeaderField: "X-Why") {
            case "clock": throw PCError.server("The time on your iPhone and your computer differ by more than 2 minutes. Set both to automatic time, then try again.")
            case "sealed": throw PCError.bad
            case "unknown": throw PCError.refused
            default: break
            }
            // The computer answers 401 for a clock that is off too, not only for an unknown phone. Its own Date
            // header tells them apart; a clock problem is not "this phone is unknown", so nothing is forgotten.
            if let said = http.value(forHTTPHeaderField: "Date"), let theirs = httpDate(said), abs(theirs.timeIntervalSinceNow) > 100 {
                throw PCError.server("The time on your iPhone and your computer differ by more than 2 minutes. Set both to automatic time, then try again.")
            }
            throw PCError.refused
        }
        if meansUnreachable(http.statusCode) { throw URLError(.cannotConnectToHost) }
        if http.statusCode == 413 { throw PCError.server("That photo is too large to send to your computer. Try a smaller one.") }
        guard http.statusCode == 200 else { throw PCError.server("HTTP \(http.statusCode)") }

        var it = bytes.makeAsyncIterator()
        var seq = 0
        var stopped: String?, paused = false, gone = false
        while true {
            guard let head = try await read(4, from: &it) else { throw PCError.dropped }
            let n = head.reduce(0) { $0 << 8 | Int($1) }
            guard n > 28, n < 200_000_000, let frame = try await read(n, from: &it) else { throw PCError.bad }
            let box = try AES.GCM.SealedBox(combined: frame)
            let plain = try AES.GCM.open(box, using: key, authenticating: Data("\(aad)|\(seq)".utf8))
            seq += 1
            guard let obj = try JSONSerialization.jsonObject(with: plain) as? [String: Any],
                  let t = obj["t"] as? String else { throw PCError.bad }
            RemoteConfig.hear(obj)
            if t == "done" { return }
            if t == "info" {
                if let why = obj["stopped"] as? String { stopped = why }
                if obj["brain_paused"] != nil { paused = true }
                if obj["gone"] != nil { gone = true }
            }
            if t == "error" {
                let v = obj["v"] as? String ?? "failed"
                throw stopped != nil ? PCError.stopped(v) : paused ? PCError.paused(v) : gone ? PCError.gone(v) : PCError.server(v)
            }
            seen?.got = true
            out.yield(obj)
        }
    }

    /// A reply's HTTP "Date" header ("Sun, 22 Nov 2026 10:00:00 GMT") as a date.
    private nonisolated static func httpDate(_ s: String) -> Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "GMT")
        f.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
        return f.date(from: s)
    }

    private nonisolated static func read(_ n: Int, from it: inout URLSession.AsyncBytes.Iterator) async throws -> Data? {
        var d: [UInt8] = []                                 // cheaper per byte than Data
        d.reserveCapacity(n)
        while d.count < n {
            guard let b = try await it.next() else { return nil }
            d.append(b)
        }
        return Data(d)
    }

    // MARK: jobs

    /// The first letters of a text's SHA-256: the phone's own mark of what a message said, and of a run of messages.
    private nonisolated static func mark(_ text: String, _ count: Int) -> String {
        String(SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined().prefix(count))
    }

    /// A chat turn on the PC's brain. A computer that keeps the chat's record gets only the end of the conversation and a
    /// mark of the rest, and asks for all of it when the two don't agree; any other gets the conversation so far.
    /// `rooms`: the modes the chat was in before. `messageID`: the message `text` is, nil when it is none of his.
    /// `own`: the open picture is one of my photos, unchanged (nil = none is open). `original`: the file of my own photo.
    func chat(history: [PastMessage], text: String, image: CGImage?, mode home: () -> AppMode,
              rooms past: () -> [String] = { [] }, messageID: UUID? = nil, slot: String? = nil, plain: String? = nil, scanning: Bool = false, attached: Bool = false,
              files: [(name: String, data: Data)] = [], others: [CGImage] = [],
              own: Bool? = nil, original: (name: String, chat: UUID)? = nil,
              carry: [String: Any]? = nil,
              role: String? = nil,
              hold: ReplyHold? = nil,
              status: @escaping (String) -> Void,
              thought: @escaping (String) -> Void = { _ in },
              agent: @escaping () -> Void = {},
              step: @escaping (Any?) -> Void = { _ in },
              wrote: @escaping (String) -> Void = { _ in },
              proof: @escaping (String) -> Void = { _ in },
              job: @escaping @Sendable (String) -> Void = { _ in },
              started: @escaping (_ id: String, _ kind: String, _ label: String) -> Void = { _, _, _ in },
              memory: @escaping ([String: Any]) -> Void = { _ in },
              file: @escaping (Handed) -> Void = { _ in },
              skill: @escaping ([String: Any]) -> Void = { _ in },
              cast: @escaping ([String: Any]) -> Void = { _ in },
              later: @escaping ([String: Any]) -> Void = { _ in }) async throws -> AsyncThrowingStream<String, Error> {
        guard let link else { throw PCError.notPaired }
        let rules = Rules.shared
        let keeps = Self.keepsRecords
        var messages: [[String: Any]] = []
        for m in history {
            var one: [String: Any] = ["role": m.role, "text": m.text]
            if let did = m.did { one["did"] = did }
            if let change = m.change { one["change"] = change }
            if let origin = m.origin { one["origin"] = origin }
            if Self.keepsRoles, let photo = m.photo { one["photo"] = photo }
            messages.append(one)
        }
        var turn: [String: Any] = ["role": "user", "text": text]
        var lines: [String] = []                    // each earlier message's id and mark
        if keeps {
            let marks = await Self.away { history.map { Self.mark($0.text, 16) } }
            for i in history.indices {
                messages[i]["id"] = history[i].id.uuidString
                messages[i]["rev"] = marks[i]
                lines.append(history[i].id.uuidString + " " + marks[i])
            }
            if let messageID { turn["id"] = messageID.uuidString }
        }
        let side: CGFloat = others.isEmpty ? 1280 : 1024
        let extra: [CGImage] = Array(others.prefix(9))
        let extraSide: CGFloat = others.count > 2 ? 768 : 1024
        let datas: [Data] = files.map { $0.data }
        let packed = await Self.away { () -> (image: String?, more: [String], files: [String], original: String?) in
            var first: String?
            if let original, let ui = History.preview(original.name, in: original.chat, side: 1024),
               let cg = ImageKit.cgImage(ui) { first = Desktop.jpeg(cg, longest: 1024) }
            return (image.flatMap { Desktop.jpeg($0, longest: side) },
                    extra.compactMap { Desktop.jpeg($0, longest: extraSide) },
                    datas.map { $0.base64EncodedString() }, first)
        }
        try Task.checkCancellation()                // Stop was pressed meanwhile: nothing is sent
        let mode = home()                   // read now: the chat may have gone up while the pictures were packed
        // Never another mode's model. It ends like any failed send, so the chat says so and offers Retry.
        guard mode.room == Modes.shared.room else { throw PCError.server("Not started.") }
        if let jpeg = packed.image { turn["image"] = jpeg }
        if !others.isEmpty { turn["images"] = packed.more }
        if let first = packed.original { turn["original"] = first }
        if !files.isEmpty { turn["files"] = zip(files, packed.files).map { ["name": $0.0.name, "v": $0.1] } }
        messages.append(turn)
        if carry != nil { messages = [] }       // 12-24: not a message of mine: the computer goes on with the turn it kept
        var payload: [String: Any] = ["messages": messages, "temperature": rules.temperature, "max_tokens": rules.maxTokens,
                                      "model": ChatModels.shared.jobModel, "think": rules.thinkMode]
        // The answering model's own effort level. "think" still goes with it, so an older computer behaves as before.
        if let m = ChatModels.shared.answering, let level = ChatModels.shared.effort(m), m.efforts.contains(level) {
            payload["effort"] = level
            payload["think"] = level != m.efforts.first
        }
        // 12-23: "agent": the computer's model has real tools and decides for itself (desktop/brain_agent.py), so it gets
        // my personality alone, never the phone's tool rules. An older computer ignores the cap and reads "instructions".
        payload["instructions"] = ChatTexts.fullInstructions()
        payload["personality"] = rules.instructions
        if let plain { payload["agent_text"] = plain }   // absent (a scan's findings, say) = answer in words, no tools
        payload["scan"] = scanning
        payload["extra_photos"] = others.count
        payload["attached"] = attached          // added with this message; otherwise the picture is only still open
        if let own { payload["own_photo"] = own }
        payload["device"] = Self.deviceFacts()       // 11-17: what the computer says when asked about this phone
        // 11-17: this phone can run the line actions the brain may ask for; 12-23: and show pictures, clips and files it hands over
        // 12-23: "pick": the model named above is the one selected in my list, and the computer runs exactly that one.
        // 12-24: "carry": this phone can bring a finished picture back to the model.
        // 12-25: "voices": this phone can play the takes of a voice being made.
        // "original": this phone can go back to my own photo.
        // "work": this phone knows work that goes on by itself as its own kind.
        // "steps": this phone shows what an answer did from the computer's step frames.
        // "workflows": this phone can run a saved workflow of mine.
        payload["caps"] = ["queue", "agent", "files", "pick", "original", "work", "steps", "workflows"]
            + (rules.lookAtResults ? ["carry"] : [])
            + (Voices.shared.here ? ["voices"] : [])
            + (Self.keepsRoles ? ["role"] : [])
        if Self.keepsRoles, let role { payload["role"] = role }        // whose chat the phone believes this is
        if let carry { payload["carry"] = carry }
        payload["mode"] = mode.room
        payload["mode_level"] = mode.level
        payload["safe"] = !mode.adult                   // picture searches keep to the 18+ switch
        payload["exact_words"] = rules.useMyWords       // the computer's model builds the prompt from my own wording
        // 12-25: the chat's own picture choices, so the computer can say what they are set to when asked.
        let pictureOptions: [String: Any] = [
            "model_choice": rules.chatModelChoice,
            "enhance": UserDefaults.standard.object(forKey: "chat.enhance") as? Bool ?? true,
            "check": UserDefaults.standard.bool(forKey: "make.check"),
            "faces": UserDefaults.standard.bool(forKey: "make.faces")]
        payload["options"] = pictureOptions
        if plain != nil, let notes = MemoryStore.shared.payload(for: mode.room) { payload["memory"] = notes }
        // 12-23: the reply is a job of its own on the computer: it finishes without this phone, and the part that was missed
        // comes when the phone is back. An older computer ignores this and streams as before.
        payload["background"] = true
        let vault = keeps ? RoomKeys.vault(for: past() + [mode.room], making: true) : nil
        if let vault { payload["vault"] = vault }
        let turnNo = (turns[slot ?? ""] ?? 0) + 1
        turns[slot ?? ""] = turnNo
        let mine = JobIDBox()
        let queued: @Sendable (String) -> Void = { mine.id = $0; job($0) }
        var frames: AsyncThrowingStream<[String: Any], Error>
        let from = history.lastIndex { $0.role == "user" } ?? 0          // his message before this one
        if vault != nil, carry == nil, messageID != nil, from > 0 {
            let whole = Parcel(values: payload)
            let check: [String: Any] = ["count": from, "hash": Self.mark(lines[..<from].joined(separator: "\n"), 32)]
            payload["messages"] = Array(messages[from...])
            payload["check"] = check
            frames = jobStream("chat", payload, slot: slot, link: link, queued: queued)
            frames = checked(frames, stop: { await self.stopReply(mine.id, slot: slot, again: false) },
                             whole: { self.jobStream("chat", whole.values, slot: slot, link: link, queued: queued) })
        } else {
            frames = jobStream("chat", payload, slot: slot, link: link, queued: queued)
        }
        let answer = frames                                    // fixed from here on, for the task below
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    for try await f in answer {
                        if f["t"] as? String == "text", let v = f["v"] as? String { continuation.yield(v) }
                        if f["t"] as? String == "status", let v = f["v"] as? String { status(v) }
                        if f["t"] as? String == "thought", let v = f["v"] as? String { thought(v) }
                        if f["t"] as? String == "agent" {
                            agent()
                            if f["steps"] as? Bool == true { step(nil) }     // its steps come as frames of their own
                        }
                        if f["t"] as? String == "step" { step(f["v"]) }
                        if f["t"] as? String == "info", let v = f["model_name"] as? String { wrote(v) }
                        if f["t"] as? String == "read", let v = f["v"] as? String, !v.isEmpty { proof(v) }
                        if f["t"] as? String == "memory" { memory(f) }
                        if f["t"] as? String == "started", let id = f["id"] as? String {
                            started(id, f["kind"] as? String ?? "hunt", f["label"] as? String ?? "")
                        }
                        // 12-23: files it made for me (changes to its own code), as one zip
                        if f["t"] as? String == "file", let v = f["v"] as? String, let d = Data(base64Encoded: v) {
                            file(Handed(name: f["name"] as? String ?? "files.zip", data: d, kind: f["kind"] as? String ?? "file",
                                        place: f["place"] as? String ?? "none", title: f["title"] as? String ?? "",
                                        link: f["url"] as? String ?? "", n: (f["n"] as? NSNumber)?.intValue ?? 0))
                        }
                        if f["t"] as? String == "skill_request" { skill(f) }
                        // A character speaks from here on, or no longer does: what the answer showed so far goes.
                        if f["t"] as? String == "role", let v = f["v"] as? [String: Any] {
                            cast(v)
                            continuation.yield(Self.startOver)
                        }
                        if f["t"] as? String == "later", let v = f["v"] as? [String: Any] { later(v) }
                        // The plan it settled on, whole: `Plan.parse` reads it from the end of the reply.
                        if f["t"] as? String == "plan", let v = f["v"] as? [String: Any],
                           let d = try? JSONSerialization.data(withJSONObject: v), let s = String(data: d, encoding: .utf8) {
                            continuation.yield(Plan.mark + s)
                        }
                    }
                    continuation.finish()
                } catch { continuation.finish(throwing: error) }
            }
            continuation.onTermination = { reason in
                task.cancel()
                // Stop was pressed: losing the connection no longer ends the reply, so the computer is told.
                // A mode change is not Stop: the reply goes on and is collected later.
                guard case .cancelled = reason, hold?.left != true else { return }
                Task { @MainActor in await Desktop.shared.stopReply(mine.id, slot: slot, turn: turnNo) }
            }
        }
    }

    /// In an answer's stream: the words before it no longer count.
    nonisolated static let startOver = "\u{1}start-over"

    /// The frames of a request that carried only the end of the chat. When the computer asks for all of it, the whole
    /// request goes, once, and its frames follow on.
    private nonisolated func checked(_ first: AsyncThrowingStream<[String: Any], Error>,
                                     stop: @escaping @Sendable () async -> Void,
                                     whole: @escaping @Sendable () -> AsyncThrowingStream<[String: Any], Error>)
        -> AsyncThrowingStream<[String: Any], Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    var waiting = true           // the computer hasn't said yet whether it has the rest
                    var again = false
                    for try await f in first {
                        let t = f["t"] as? String ?? ""
                        if waiting, t == "info", let said = f["record"] as? [String: Any] {
                            waiting = false
                            again = said["need"] as? String == "all"
                        }
                        // It answers without a word about the record: an older version, which knows only this end of the chat.
                        if waiting, ["text", "thought", "agent", "plan"].contains(t) {
                            Self.keepsRecords = false
                            await stop()
                            again = true
                            break
                        }
                        continuation.yield(f)
                    }
                    if again {
                        try Task.checkCancellation()
                        for try await f in whole() { continuation.yield(f) }
                    }
                    continuation.finish()
                } catch { continuation.finish(throwing: error) }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// Ends a chat reply on the computer. Its id isn't known when Stop came at once: then it is found by its place.
    /// While the line is down it is asked for again, until a later message of that place (`turn`) takes the reply's place.
    /// `again` false: one try, for the reply that is sent again whole right after.
    private func stopReply(_ id: String?, slot: String?, turn: Int? = nil, again: Bool = true) async {
        var ids = id.map { [$0] } ?? []
        if ids.isEmpty, let slot {
            let waits = again ? Self.stopWaits : [0]
            for wait in waits {
                if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
                if let turn, turns[slot] != turn { return }
                guard let q = try? await queueList() else { continue }
                if let turn, turns[slot] != turn { return }
                for j in q.jobs where j.mine && j.kind == "chat" && j.slot == slot {
                    if !(await Self.live.contains(j.id)) { ids.append(j.id) }      // one being listened to is a later message
                }
                break
            }
        }
        await stopReplies(ids, again: again)
    }

    private static let stopWaits: [Double] = [0, 2, 5, 10, 20, 30, 60, 60]
    private var turns: [String: Int] = [:]          // a chat's place -> how many messages went from it

    /// Stop, for chat replies on the computer. It is noted here first, so none of them is shown as working again, and said
    /// again while the computer can't be reached. After that the inbox says it, when it next sees one of them running.
    func stopReplies(_ ids: [String], again: Bool = true) async {
        guard !ids.isEmpty else { return }
        for id in ids { StoppedReplies.add(id) }
        for id in ids { await Self.live.markCollected(id) }
        let waits = again ? Self.stopWaits : [0]
        for wait in waits {
            if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
            if (try? await cancelJobs(ids)) != nil { return }
        }
    }

    /// A few plain facts about this phone, sent with each chat so "what phone am I on" can be answered exactly.
    /// Read fresh every time, kept nowhere; the computer uses it only for that question.
    @MainActor static func deviceFacts() -> [String: Any] {
        let dev = UIDevice.current
        dev.isBatteryMonitoringEnabled = true
        var model = [UInt8](repeating: 0, count: 64)
        var size = model.count
        sysctlbyname("hw.machine", &model, &size, nil, 0)
        let identifier = String(decoding: model.prefix { $0 != 0 }, as: UTF8.self)
        var out: [String: Any] = ["model": identifier, "ios": dev.systemVersion,
                                  "low_power": ProcessInfo.processInfo.isLowPowerModeEnabled ? "on" : "off"]
        if let v = try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(
            forKeys: [.volumeAvailableCapacityForImportantUsageKey, .volumeTotalCapacityKey]) {
            if let free = v.volumeAvailableCapacityForImportantUsage { out["storage_free_gb"] = (Double(free) / 1e9 * 10).rounded() / 10 }
            if let total = v.volumeTotalCapacity { out["storage_total_gb"] = (Double(total) / 1e9 * 10).rounded() / 10 }
        }
        if dev.batteryLevel >= 0 { out["battery"] = Double(dev.batteryLevel) }
        switch dev.batteryState {
        case .charging: out["battery_state"] = "charging"
        case .full: out["battery_state"] = "full"
        case .unplugged: out["battery_state"] = "on battery"
        default: break
        }
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: out["thermal"] = "normal"
        case .fair: out["thermal"] = "slightly warm"
        case .serious: out["thermal"] = "hot"
        case .critical: out["thermal"] = "very hot"
        @unknown default: break
        }
        let info = Bundle.main.infoDictionary
        if let v = info?["CFBundleShortVersionString"] as? String { out["app_version"] = v }
        if let b = info?["CFBundleVersion"] as? String { out["app_build"] = b }
        return out
    }

    /// What the computer said about the last picture it made for the chat (the seed, and which recipe Auto picked).
    var lastImageSeed: Int?
    var lastImageRecipe: String?
    /// 11-17: the prompt the computer's chat model wrote from the owner's words ("Enhance my prompt"), when it did.
    var lastImageEnhanced: String?

    /// One image from the PC: a new one from `prompt`, or an edit of `start`. `explicit` is the chat model's call on
    /// whether the request is nude or sexual (nil = it didn't say); `enhance` asks the computer to enrich the prompt.
    func image(prompt: String, start: CGImage?, mode: AppMode, slot: String? = nil, explicit: Bool? = nil, enhance: Bool = false,
               change: PCChange? = nil, vary: Double? = nil, others: [CGImage] = [], mask: CGImage? = nil,
               photo: String? = nil,
               addOns: [Generator.AddOn] = [], modelFamily: String? = nil, doll: String? = nil,
               cfg: Double? = nil, steps: Int? = nil, shift: Double? = nil,
               queued: @escaping @Sendable (String) -> Void = { _ in },
               status: @escaping @Sendable (String) -> Void,
               progress: @escaping @Sendable (Double) -> Void,
               preview: @escaping @Sendable (Data) -> Void = { _ in },
               produced: @escaping @Sendable (PCImageInfo) -> Void = { _ in }) async throws -> CGImage {
        guard let link else { throw PCError.notPaired }
        let rules = Rules.shared
        lastImageSeed = nil
        lastImageRecipe = nil
        lastImageEnhanced = nil
        var enhancedHere: String?           // this request's own, so a job running beside it can't swap it
        let choice = rules.chatModelChoice
        // "model" stays for older computers: the chosen recipe's own model, otherwise the saved picture model.
        let legacyModel = choice == "auto" ? rules.pcImageID
            : (recipeCache?.first { $0.id == choice }?.model ?? rules.pcImageID)
        // No steps, guidance or strength: the computer draws at the model's own.
        var payload: [String: Any] = ["prompt": prompt, "model": legacyModel, "model_choice": choice,
                                      "longest": rules.pcSize, "width": rules.pcSize, "height": rules.pcSize]
        if let explicit { payload["explicit"] = explicit }
        // 11-19: Explicit off this session -> the computer uses no explicit model, editor or add-on, whatever the words.
        payload["mode"] = mode.room
        payload["mode_level"] = mode.level
        payload["safe"] = !mode.adult
        if enhance { payload["enhance"] = true }
        if let photo { payload["photo"] = photo }
        if start == nil {
            // 12-17: the same two saved switches as Make's tiles (the chat's + menu shows them too).
            if UserDefaults.standard.bool(forKey: "make.check") { payload["check"] = true }
            if UserDefaults.standard.bool(forKey: "make.faces") { payload["faces"] = true }
            // 12-28: the add-on stack / settings / model family the chat chose for this picture. The computer family-
            // filters, caps and balances the add-ons and 18+-gates them; a safe session can pass none.
            let stack = addOns.filter { !$0.file.isEmpty }
            if !stack.isEmpty { payload["loras"] = stack.map { ["file": $0.file, "strength": $0.strength] as [String: Any] } }
            if let modelFamily, !modelFamily.isEmpty { payload["model_family"] = modelFamily }
            // 12-29: draw this picture as a saved person (a doll). The computer locks it to their seed, pinned base and
            // reference face; an id the computer doesn't know is ignored, so a plain picture is never lost to it.
            if let doll, !doll.isEmpty { payload["doll"] = doll }
            if let cfg { payload["cfg"] = cfg }
            if let steps { payload["steps"] = steps }
            if let shift { payload["shift"] = shift }
        } else if let mask {
            // 12-24: a painted spot: the whole photo, the paint and the picture's description. Never merged or rewritten
            // on the way: the computer works out the spot's own instruction.
            guard let painted = await Self.away({ Desktop.png(mask) }) else { throw PCError.bad }
            payload["mask"] = painted
            payload["base_prompt"] = change?.words ?? ""
        } else if let vary {
            payload["vary"] = vary                      // "More like this"
            payload["base_prompt"] = change?.words ?? ""
        } else if let change {
            payload["refine"] = "auto"
            payload["base_prompt"] = change.words
        }
        if start != nil, let change {               // what is being changed: a photo of mine, or what a model drew
            payload["from_photo"] = change.fromPhoto
            if !change.fromPhoto, let maker = change.maker { payload["made_with"] = maker }
        }
        if let start {
            guard let packed = await Self.fullPhoto(start) else { throw PCError.bad }
            payload["image"] = packed
            let extra: [CGImage] = Array(others.prefix(2))
            let more: [String] = await Self.away { extra.compactMap { Desktop.jpeg($0, longest: 1536, quality: 0.92) } }
            if !more.isEmpty { payload["images"] = more }
        }
        try Task.checkCancellation()
        for try await f in jobStream("image", payload, slot: slot, link: link, queued: queued) {
            switch f["t"] as? String {
            case "progress": progress(f["v"] as? Double ?? 0)
            case "status": status(f["v"] as? String ?? "")
            case "enhanced": lastImageEnhanced = f["v"] as? String; enhancedHere = lastImageEnhanced
            case "preview":
                if let b = f["v"] as? String, let d = Data(base64Encoded: b) { preview(d) }
            case "image":
                guard let b64 = f["v"] as? String, let cg = await Self.away({ Desktop.picture(b64) }) else { throw PCError.bad }
                lastImageSeed = (f["seed"] as? NSNumber)?.intValue
                lastImageRecipe = f["recipe"] as? String
                produced(PCImageInfo(seed: lastImageSeed, recipe: lastImageRecipe, enhanced: enhancedHere,
                                     words: f["words"] as? String, how: f["how"] as? String,
                                     origin: f["origin"] as? String, tool: f["tool"] as? String))
                return cg
            default: break
            }
        }
        throw PCError.server("no image came back")
    }

    /// Whether the computer can redraw just a painted spot from the whole photo and its mask (12-24). An older one
    /// says nothing about it, and gets the window around the spot as before.
    func paintsMasks() async throws -> Bool {
        guard let link else { throw PCError.notPaired }
        do {
            for try await f in call("config", [:], link: link) where f["t"] as? String == "info" {
                return f["paint_mask"] as? Bool == true
            }
        } catch let e as PCError where e.isUnreachable {
            throw e                                 // the iPhone takes over
        } catch {}
        try Task.checkCancellation()
        return false
    }

    /// A short video from the computer: from `prompt`, or animating `start` when given. Returns MP4 data.
    /// `explicit` is "off", "on" or "auto" (the chat always sends "auto": the computer decides from the words).
    func video(prompt: String, start: CGImage?, explicit: String, mode: AppMode, slot: String? = nil,
               style: String? = nil, loras: [LoraSetting] = [], seconds: Int = 5,
               queued: @escaping @Sendable (String) -> Void = { _ in },
               status: @escaping @Sendable (String) -> Void,
               progress: @escaping @Sendable (Double) -> Void) async throws -> Data {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["prompt": prompt, "model": Rules.shared.pcVideoID,
                                      "explicit": explicit, "seconds": seconds,
                                      "mode": mode.room, "mode_level": mode.level, "safe": !mode.adult]  // 11-19: see image()
        if let style { payload["style"] = style }
        if !loras.isEmpty {
            payload["loras"] = loras.map { l -> [String: Any] in
                var d: [String: Any] = ["name": l.name, "strength": l.strength]
                if let t = l.triggers { d["triggers"] = t }
                return d
            }
        }
        if let start {
            guard let jpeg = await Self.away({ Desktop.jpeg(start, longest: 1280) }) else { throw PCError.bad }
            try Task.checkCancellation()
            payload["image"] = jpeg
        }
        for try await f in jobStream("video", payload, slot: slot, link: link, queued: queued) {
            switch f["t"] as? String {
            case "progress": progress(f["v"] as? Double ?? 0)
            case "status": status(f["v"] as? String ?? "")
            case "video":
                guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64) else { throw PCError.bad }
                return data
            default: break
            }
        }
        throw PCError.server("No video came back. Try again.")
    }

    /// 11-20: a song or an album ("song" / "album") on the computer. Every frame is handed over as it comes: status,
    /// progress, note, album (the tracklist), cover, and one audio frame per song.
    func music(_ op: String, _ payload: [String: Any], mode: AppMode, slot: String?,
               frame: @escaping ([String: Any]) -> Void) async throws {
        guard let link else { throw PCError.notPaired }
        var p = payload
        p["mode"] = mode.room
        p["mode_level"] = mode.level
        p["safe"] = !mode.adult                                   // 11-19: 18+ off keeps the written lyrics clean
        for try await f in jobStream(op, p, slot: slot, link: link) { frame(f) }
    }

    /// 12-20: "Stop and show me" for a video scan: it stops looking and sends what it found so far.
    func finishJob(_ id: String) {
        guard isOn, let link else { return }
        let frames = call("queue", ["action": "finish", "id": id], link: link)
        Task.detached(priority: .userInitiated) { do { for try await _ in frames {} } catch {} }
    }

    enum RemoveResult { case removing, unreachable, failed(String) }

    /// 11-20: "Remove Fixer everywhere": the computer uninstalls Fixer Desktop (it answers, then removes itself).
    func removeFromComputer() async -> RemoveResult {
        guard let link else { return .unreachable }
        do {
            for try await f in call("uninstall", ["confirm": "remove-everything"], link: link)
            where f["uninstalling"] as? Bool == true {
                return .removing
            }
            return .failed("It didn't confirm.")
        } catch let e as PCError where e.isUnreachable {
            return .unreachable
        } catch {
            return .failed((error as? LocalizedError)?.errorDescription ?? "It didn't work.")
        }
    }

    /// 11-20: "write the lyrics first": the computer's plan for a song (title, tags, lyrics, length), nothing sung.
    func songWrite(_ payload: [String: Any]) async throws -> [String: Any] {
        guard let link else { throw PCError.notPaired }
        var p = payload
        p["safe"] = !Rules.shared.explicitNow
        for try await f in call("song_write", p, link: link) where f["t"] as? String == "song_plan" { return f }
        throw PCError.server("Nothing was written. Try again.")
    }

    /// What to keep for a cut-out, as a mask the size of `photo`. `boxes` (0–1) limit it to those things; none =
    /// the main subject. The computer picks a hair-and-fur model for people and animals, a crisp one otherwise.
    func cutoutMask(_ photo: CGImage, boxes: [CGRect], labels: [String], mode: AppMode, slot: String? = nil,
                    queued: @escaping @Sendable (String) -> Void = { _ in },
                    status: @escaping @Sendable (String) -> Void) async throws -> (mask: CGImage, origin: String?, tool: String?) {
        guard let link else { throw PCError.notPaired }
        guard let jpeg = await Self.away({ Desktop.jpeg(photo, longest: 2560) }) else { throw PCError.bad }
        try Task.checkCancellation()
        let payload: [String: Any] = ["image": jpeg, "labels": labels, "mode": mode.room, "mode_level": mode.level,
                                      "boxes": boxes.map { [Double($0.minX), Double($0.minY), Double($0.maxX), Double($0.maxY)] }]
        for try await f in jobStream("cutout", payload, slot: slot, link: link, queued: queued) {
            switch f["t"] as? String {
            case "status": status(f["v"] as? String ?? "")
            case "mask":
                guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64),
                      let m = UIImage(data: data)?.cgImage,
                      let full = ImageKit.resized(m, to: CGSize(width: photo.width, height: photo.height))
                else { throw PCError.bad }
                return (mask: full, origin: f["origin"] as? String, tool: f["tool"] as? String)
            default: break
            }
        }
        throw PCError.server("No cut-out came back. Try again.")
    }

    /// A 4x larger, sharper photo from the computer's photo upscaler (longest side up to 8192 px).
    func upscale(_ photo: CGImage, mode: AppMode, slot: String? = nil,
                 queued: @escaping @Sendable (String) -> Void = { _ in },
                 status: @escaping @Sendable (String) -> Void,
                 progress: @escaping @Sendable (Double) -> Void) async throws
        -> (image: CGImage, note: String, origin: String?, tool: String?) {
        guard let link else { throw PCError.notPaired }
        let side = CGFloat(max(photo.width, photo.height))
        guard let jpeg = await Self.away({ Desktop.jpeg(photo, longest: side, quality: 0.95) }) else { throw PCError.bad }
        try Task.checkCancellation()
        for try await f in jobStream("upscale", ["image": jpeg, "mode": mode.room, "mode_level": mode.level], slot: slot, link: link, queued: queued) {
            switch f["t"] as? String {
            case "progress": progress(f["v"] as? Double ?? 0)
            case "status": status(f["v"] as? String ?? "")
            case "image":
                guard let b64 = f["v"] as? String, let cg = await Self.away({ Desktop.picture(b64) }) else { throw PCError.bad }
                return (image: cg, note: f["note"] as? String ?? "", origin: f["origin"] as? String, tool: f["tool"] as? String)
            default: break
            }
        }
        throw PCError.server("No upscaled photo came back. Try again.")
    }

    /// Web search through the PC (works wherever the PC is reachable).
    func search(_ query: String, count: Int) async throws -> [[String: Any]] {
        guard let link else { throw PCError.notPaired }
        for try await f in call("search", ["query": query, "count": count], link: link) where f["t"] as? String == "info" {
            return f["results"] as? [[String: Any]] ?? []
        }
        return []
    }

    /// What the PC said after "forget": what it erased, and anything it found still there afterwards.
    struct ForgetReport: Sendable {
        var erased: [String]
        var left: [String]
        /// nil unless the computer's own frame says it forgot.
        init?(_ f: [String: Any]) {
            guard f["forgot"] as? Bool == true else { return nil }
            erased = f["erased"] as? [String] ?? ["Its memory of your conversations"]
            left = f["left"] as? [String] ?? []
        }
    }

    /// Tells the PC to erase everything it holds about this phone's conversations (chat model memory, the picture
    /// and video engine with any photo it was working on, their temporary files). The report once the PC confirms;
    /// none when it is off or away (it stays owed and goes first next time), and `late` when it had not finished after
    /// `seconds` (owed too, and tried again later).
    func forget(seconds: Double = Desktop.forgetLimit) async -> (report: ForgetReport?, late: Bool) {
        guard let link else { return (nil, false) }
        // a task of its own: a screen that closes meanwhile is not a computer that is late
        return await Task { () -> (report: ForgetReport?, late: Bool) in
            do {
                let answer = try await Self.within(seconds) { () async throws -> ForgetReport? in
                    for try await f in self.call("forget", [:], link: link) {
                        if let report = ForgetReport(f) { return report }
                    }
                    return nil
                }
                guard let answer else {
                    Self.noteForget(nil)
                    return (nil, true)
                }
                if let answer { Self.noteForget(answer) }
                return (answer, false)
            } catch { return (nil, false) }    // anything, a 401 too: stays owed until the PC confirms
        }.value
    }

    /// Chats deleted here that the computer hasn't confirmed as gone (ids only, oldest first).
    private nonisolated static let owedChatsKey = "pc.forgetChats"
    private var owedChats: [String] {
        get { UserDefaults.standard.stringArray(forKey: Self.owedChatsKey) ?? [] }
        set { UserDefaults.standard.set(newValue, forKey: Self.owedChatsKey) }
    }
    /// The modes each of them was in. Not in the plain settings.
    private nonisolated static let owedRoomsKey = "pc.forgetRooms"
    private var owedRooms: [String: [String]] {
        get { SecretPrefs.value(Self.owedRoomsKey) as? [String: [String]] ?? [:] }
        set { SecretPrefs.set(newValue.isEmpty ? nil : newValue, forKey: Self.owedRoomsKey) }
    }
    private var settling = false
    /// How many casebook notes of the current mode went with the chats he deleted.
    static let notesRemoved = PassthroughSubject<Int, Never>()

    /// One write for all of them, before their files go.
    func forgetChats(_ chats: [(id: UUID, rooms: [String])]) {
        var ids = owedChats, rooms = owedRooms
        let had = Set(ids)
        for c in chats {
            if !had.contains(c.id.uuidString) { ids.append(c.id.uuidString) }
            rooms[c.id.uuidString] = c.rooms
        }
        owedChats = ids
        owedRooms = rooms
        settleChats()
    }

    /// The deleted chats the computer has yet to hear of; with a mode, those of that mode only.
    func owedDeletes(in room: String? = nil) -> [UUID] {
        let rooms = owedRooms
        return owedChats.filter { room == nil || rooms[$0]?.last == room }.compactMap { UUID(uuidString: $0) }
    }

    /// Fixer was closed between a delete and its files going: they go now.
    func finishDeletes() {
        for id in owedDeletes() where FileManager.default.fileExists(atPath: History.folder(id).path) {
            History.delete(id)
        }
    }

    /// Tells the computer which chats are gone. Only an id it names as gone is settled; the rest go again: when Fixer
    /// opens and after each answer. Never holds another request back.
    func settleChats() {
        guard isOn, let link, !settling, !owedChats.isEmpty else { return }
        settling = true
        let ids = Array(owedChats.prefix(200))
        var payload: [String: Any] = ["chats": ids]
        let rooms = owedRooms
        if Self.keepsRecords, let vault = RoomKeys.vault(for: ids.flatMap { rooms[$0] ?? [] }) { payload["vault"] = vault }
        let frames = call("forget_chat", payload, link: link)
        Task {
            var gone: Set<String> = []
            do {
                for try await f in frames {
                    for id in f["forgot_chats"] as? [String] ?? [] { gone.insert(id.uppercased()) }
                    // Default's notes stay. Said only while the one other mode it can be about is on the screen.
                    if let n = ((f["casebook"] as? [String: Any])?["removed"] as? NSNumber)?.intValue, n > 0,
                       Set(ids.flatMap { rooms[$0] ?? [] }).subtracting([Modes.defaultRoom]) == [Modes.shared.room] {
                        Self.notesRemoved.send(n)
                    }
                }
            } catch {}                                   // away, an older computer, or its model at work: still owed
            if !gone.isEmpty {
                owedChats.removeAll { gone.contains($0.uppercased()) }
                owedRooms = owedRooms.filter { !gone.contains($0.key.uppercased()) }
            }
            settling = false
            if !gone.isEmpty { settleChats() }           // deleted meanwhile, or more than one request holds
        }
    }

    /// The models downloaded on the PC, by Hugging Face id, with their size in bytes.
    func installedModels() async throws -> [String: Double] {
        guard let link else { throw PCError.notPaired }
        for try await f in call("status", [:], link: link) where f["t"] as? String == "info" {
            let sizes = f["model_sizes"] as? [String: Any] ?? [:]
            return sizes.compactMapValues { ($0 as? NSNumber)?.doubleValue }
        }
        throw PCError.bad
    }

    /// Deletes a downloaded model from the PC. Returns a one-line report (space freed, folder now).
    func removeModel(_ id: String) async throws -> String {
        guard let link else { throw PCError.notPaired }
        for try await f in call("remove_model", ["model": id], link: link) where f["t"] as? String == "info" {
            let freed = f["freed_gb"] as? Double ?? 0, now = f["models_gb"] as? Double ?? 0, cap = f["cap_gb"] as? Double ?? 0
            return "Removed from your computer: \(Int(freed.rounded())) GB freed (\(Int(now.rounded())) of \(Int(cap)) GB used)."
        }
        throw PCError.bad
    }

    /// Every model on the computer the Models screen can remove: one entry per model (picture, video, chat, other).
    func installedInventory() async throws -> [InstalledModel] {
        try await installedEntries().compactMap(InstalledModel.init)
    }

    /// The same list as the computer sent it (ChatModels keeps the chat entries).
    func installedEntries() async throws -> [[String: Any]] {
        guard let link else { throw PCError.notPaired }
        for try await f in call("installed", [:], link: link) where f["t"] as? String == "info" {
            return f["installed"] as? [[String: Any]] ?? []
        }
        throw PCError.bad
    }

    /// The named chat model slots: read them ("get") or change them ("set"). Returns the list as it now is.
    func chatSlots(_ payload: [String: Any]) async throws -> [String: Any] {
        guard let link else { throw PCError.notPaired }
        for try await f in call("chat_slots", payload, link: link) where f["t"] as? String == "info" {
            return f["chat_slots"] as? [String: Any] ?? [:]
        }
        throw PCError.bad
    }

    /// One skills operation (`skills`, `skills_search`, …): its one "info" frame. Status lines come first while the
    /// computer fetches.
    func skillOp(_ op: String, _ payload: [String: Any], status: @escaping (String) -> Void = { _ in })
        async throws -> [String: Any] {
        guard let link else { throw PCError.notPaired }
        for try await f in call(op, payload, link: link) {
            if f["t"] as? String == "status" { status(f["v"] as? String ?? "") }
            if f["t"] as? String == "info" { return f }
        }
        throw PCError.bad
    }

    /// The blind comparison (`compare`): the frames of one action, as they come. A state first; for `next` and `back`
    /// then a sheet's header and its pictures, one by one.
    func compareOp(_ action: String, _ payload: [String: Any] = [:]) throws -> AsyncThrowingStream<[String: Any], Error> {
        guard let link else { throw PCError.notPaired }
        var p = payload
        p["action"] = action
        p["mode"] = Modes.shared.room
        p["mode_level"] = Modes.shared.current.level
        return call("compare", p, link: link)
    }

    /// One chat model's settings: "get", "set" (with `values`) or "reset" to the developer's.
    func modelSettings(_ action: String, _ id: String, values: [String: Any]? = nil) async throws -> ChatModelSettings {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["action": action, "model": id]
        if let values { payload["values"] = values }
        for try await f in call("model_settings", payload, link: link) where f["t"] as? String == "info" {
            if let first = (f["model_settings"] as? [[String: Any]])?.first, let s = ChatModelSettings(first) { return s }
        }
        throw PCError.bad
    }

    // MARK: Create screen (ComfyUI recipes on the computer)

    /// The recipes the computer can run, with the controls to show for each, and its LoRA library (`library`; an
    /// older computer sends file names only, which become entries of unknown family).
    func createRecipes() async throws -> (recipes: [CreateRecipe], loras: [String], library: [LoraEntry], videoFamily: String) {
        guard let link else { throw PCError.notPaired }
        for try await f in call("comfy_recipes", [:], link: link) where f["t"] as? String == "info" {
            Self.saveRecipeReply(f)
            return parseRecipes(f)
        }
        throw PCError.bad
    }

    private func parseRecipes(_ f: [String: Any]) -> (recipes: [CreateRecipe], loras: [String], library: [LoraEntry],
                                                         videoFamily: String) {
        let recipes = (f["recipes"] as? [[String: Any]] ?? []).compactMap(CreateRecipe.init)
        recipeCache = recipes
        let names = f["loras"] as? [String] ?? []
        var library = LoraEntry.rows(f["lora_library"])
        if library.isEmpty, f["lora_library"] == nil { library = names.map { LoraEntry(file: $0) } }
        return (recipes, names, library, f["video_lora_family"] as? String ?? "wan22")
    }

    /// 11-19: the last recipe list, kept so Make's form shows at once on open (then refreshed from the computer).
    /// Model names, controls and add-on names only: no prompts, no pictures. In Caches (never backed up); dropped on
    /// unpair.
    private nonisolated static var recipeFile: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("make-recipes.json")
    }

    private nonisolated static func saveRecipeReply(_ f: [String: Any]) {
        var keep = f
        keep.removeValue(forKey: "t")
        guard let data = try? JSONSerialization.data(withJSONObject: keep) else { return }
        try? data.write(to: recipeFile, options: [.atomic, .completeFileProtection])
    }

    func cachedRecipes() -> (recipes: [CreateRecipe], loras: [String], library: [LoraEntry], videoFamily: String)? {
        guard isPaired, let data = try? Data(contentsOf: Self.recipeFile),
              let f = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        let r = parseRecipes(f)
        return r.recipes.isEmpty ? nil : r
    }

    // MARK: LoRA library (add-ons kept on the computer)

    /// Every LoRA on the computer, and whether a Civitai key is saved there (the key itself never comes back).
    func loraList() async throws -> (loras: [LoraEntry], hasKey: Bool) {
        guard let link else { throw PCError.notPaired }
        for try await f in call("lora_list", [:], link: link) where f["t"] as? String == "info" {
            return (LoraEntry.rows(f["library"]), f["civitai_key"] as? Bool ?? false)
        }
        throw PCError.bad
    }

    /// One page of LoRAs for `family` (or the wider `families`), from Civitai or Hugging Face. `cursor` nil = the
    /// first page. `sort` is "popular"/"rated"/"new"; `period` ("week"/"month"/…) makes a sort "trending";
    /// `category` browses a Civitai tag (e.g. "character").
    func loraSearch(source: String, family: String, query: String, cursor: String?,
                    families: [String]? = nil, sort: String = "popular",
                    period: String? = nil, category: String? = nil)
        async throws -> (results: [LoraSearchResult], cursor: String?) {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["source": source, "family": family, "query": query, "sort": sort,
                                      "safe": !Rules.shared.explicitNow]    // 11-19: 18+ off -> no NSFW results
        if let cursor { payload["cursor"] = cursor }
        if let families, !families.isEmpty { payload["families"] = families }
        if let period { payload["period"] = period }
        if let category, !category.isEmpty { payload["category"] = category }
        for try await f in call("lora_search", payload, link: link) where f["t"] as? String == "info" {
            let results = (f["loras"] as? [[String: Any]] ?? []).compactMap { LoraSearchResult($0) }
            var next = f["cursor"] as? String
            if next == nil, let n = f["cursor"] as? NSNumber { next = n.stringValue }
            return (results, next)
        }
        throw PCError.bad
    }

    /// A search result's small preview, fetched through the computer (nothing is kept on the phone).
    func loraThumb(_ thumb: String, max: Int? = nil) async throws -> UIImage? {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["url": thumb]
        if let max { payload["max"] = max }
        for try await f in call("lora_thumb", payload, link: link) where f["t"] as? String == "info" {
            guard let b64 = f["thumb"] as? String, let data = Data(base64Encoded: b64) else { return nil }
            return UIImage(data: data)
        }
        return nil
    }

    /// What a pasted link (`link`) or a search result (`ref`) holds: a card to confirm, or several files to choose
    /// from first. Each choice carries the link that leads to just that file.
    func loraInspect(link text: String?, ref: String?) async throws -> LoraInspection {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["safe": !Rules.shared.explicitNow]    // gallery is filtered by the 18+ switch
        if let text { payload["link"] = text }
        if let ref { payload["source_id"] = ref }
        for try await f in call("lora_inspect", payload, link: link) where f["t"] as? String == "info" {
            let card = (f["card"] as? [String: Any]).flatMap { LoraCard($0) }
            let names = f["choices"] as? [String] ?? []
            let links = f["links"] as? [String] ?? []
            let repo = f["repo"] as? String
            var choices: [LoraChoice] = []
            for (i, name) in names.enumerated() {
                let short = name.split(separator: "/").last.map(String.init) ?? name
                if i < links.count {
                    choices.append(LoraChoice(id: links[i], name: short))
                } else if let repo {
                    choices.append(LoraChoice(id: "https://huggingface.co/\(repo)/blob/main/\(name)", name: short))
                }
            }
            return LoraInspection(card: card, choices: choices)
        }
        throw PCError.bad
    }

    /// Downloads a LoRA to the computer and adds it to the library, from the same `link` or `ref` its card was
    /// read from. Cancelling the task drops the connection, and the computer then throws the half-downloaded file
    /// away.
    func loraAdd(link text: String?, ref: String?, family: String,
                 status: @escaping (String) -> Void,
                 progress: @escaping (Double) -> Void) async throws -> LoraEntry {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = [:]
        if let text { payload["link"] = text }
        if let ref { payload["source_id"] = ref }
        if !family.isEmpty { payload["family"] = family }
        for try await f in call("lora_add", payload, link: link) {
            switch f["t"] as? String {
            case "progress": progress((f["v"] as? NSNumber)?.doubleValue ?? 0)
            case "status": status(f["v"] as? String ?? "")
            case "info":
                let files = (f["added"] as? [[String: Any]] ?? []).compactMap { $0["file"] as? String }
                guard let first = files.first else { break }
                let rows = LoraEntry.rows(f["library"])
                return rows.first { files.contains($0.file) } ?? LoraEntry(file: first)
            default: break
            }
        }
        try Task.checkCancellation()
        throw PCError.server("The add-on didn't finish downloading. Try again.")
    }

    /// Changes a LoRA's usual strength, its "always use" switch or the model family it is filed under.
    func loraSet(file: String, strength: Double? = nil, alwaysOn: Bool? = nil,
                 family: String? = nil, explicit: Bool? = nil) async throws -> LoraEntry {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["file": file]
        if let strength { payload["strength"] = strength }
        if let alwaysOn { payload["always_on"] = alwaysOn }
        if let explicit { payload["explicit"] = explicit }
        if let family { payload["family"] = family }
        for try await f in call("lora_set", payload, link: link) where f["t"] as? String == "info" {
            let all = (f["library"] as? [[String: Any]] ?? []).compactMap { LoraEntry($0) }
            if let entry = all.first(where: { $0.file == file }) { return entry }
        }
        throw PCError.bad
    }

    /// 11-21: a named add-on role (e.g. "realism") and the installed LoRA it points at.
    struct Role: Identifiable, Hashable {
        var name: String
        var file: String
        var strength: Double
        var enabled: Bool
        var id: String { name }
    }

    /// 11-21: one add-on slot in a macro: either a named role (e.g. "realism") or an installed file at a strength.
    struct MacroLora: Identifiable, Hashable {
        var id = UUID()
        var role: String?
        var file: String?
        var strength: Double = 1

        init(role: String? = nil, file: String? = nil, strength: Double = 1) {
            self.role = role; self.file = file; self.strength = strength
        }
        init?(_ d: [String: Any]) {
            if let r = d["role"] as? String, !r.isEmpty { role = r }
            else if let f = d["file"] as? String, !f.isEmpty { file = f }
            else { return nil }
            strength = (d["strength"] as? NSNumber)?.doubleValue ?? 1
        }
        var raw: [String: Any] {
            if let role { return ["role": role] }
            return ["file": file ?? "", "strength": strength]
        }

        /// A readable add-on name: the role, or the file id without its folder or ".safetensors".
        var shortLabel: String? {
            if let role, !role.isEmpty { return role }
            guard let f = file, !f.isEmpty else { return nil }
            return (f as NSString).lastPathComponent.replacingOccurrences(of: ".safetensors", with: "")
        }

        /// The add-on with its strength, e.g. "detailer ×0.8" (a role shows just its name).
        var pickLabel: String? {
            guard let base = shortLabel else { return nil }
            if role != nil || strength == 1 { return base }
            return "\(base) ×\(String(format: "%.2g", strength))"
        }

        /// Same add-on as `other` by identity (role or file), ignoring id/strength — for dedup when amending a stack.
        func sameAddon(_ other: MacroLora) -> Bool {
            if let r = role, let o = other.role { return r == o }
            if let f = file, let o = other.file { return f == o }
            return false
        }
    }

    /// 11-21: a saved preset: text added to the prompt, the add-on stack, settings and an optional model.
    struct Macro: Identifiable {
        var id: String = UUID().uuidString
        var name = ""
        var promptAdd = ""
        var negativeAdd = ""
        var loras: [MacroLora] = []
        var cfg: Double?
        var steps: Double?
        var model: String?
        var explicit = false
        var adult = false                             // 18+ by its switch or by what is in it, as the computer says
        var pinned = false                            // 11-22: shown as a one-tap favorite chip in Make
        private var extra: [String: Any] = [:]       // keys this version doesn't know are passed back unchanged
        private var extraSettings: [String: Any] = [:]   // settings keys beyond cfg/steps (e.g. shift), passed back too

        init() {}
        init(_ d: [String: Any]) {
            extra = d
            id = d["id"] as? String ?? UUID().uuidString
            name = d["name"] as? String ?? ""
            promptAdd = d["prompt_add"] as? String ?? ""
            negativeAdd = d["negative_add"] as? String ?? ""
            loras = (d["loras"] as? [[String: Any]] ?? []).compactMap { MacroLora($0) }
            let st = d["settings"] as? [String: Any] ?? [:]
            extraSettings = st
            cfg = (st["cfg"] as? NSNumber)?.doubleValue
            steps = (st["steps"] as? NSNumber)?.doubleValue
            let m = d["model"] as? String
            model = (m?.isEmpty ?? true) ? nil : m
            explicit = d["explicit"] as? Bool ?? false
            adult = explicit || (d["adult"] as? Bool ?? true)     // not said: hidden while 18+ is off
            pinned = d["pinned"] as? Bool ?? false
        }
        var raw: [String: Any] {
            var d = extra
            d["id"] = id
            d["name"] = name
            d["prompt_add"] = promptAdd
            d["negative_add"] = negativeAdd
            d["loras"] = loras.map { $0.raw }
            var st = extraSettings
            if let cfg { st["cfg"] = cfg } else { st["cfg"] = nil }
            if let steps { st["steps"] = steps } else { st["steps"] = nil }
            d["settings"] = st
            d["model"] = model ?? NSNull()
            d["explicit"] = explicit
            d["pinned"] = pinned
            return d
        }

        /// Overwrites only the fields a suggestion's `apply` holds.
        /// Applies one AI review suggestion as an AMENDMENT, not a replacement: text is APPENDED (skipped if already
        /// present, so re-applying is safe), add-ons are ADDED to the existing stack (deduped by role/file), and only
        /// the single-value settings (cfg/steps/model/explicit) are set outright. The owner's original macro is kept.
        mutating func merge(_ a: [String: Any]) {
            if let v = (a["prompt_add"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty {
                promptAdd = Self.appendText(promptAdd, v)
            }
            if let v = (a["negative_add"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty {
                negativeAdd = Self.appendText(negativeAdd, v)
            }
            if let v = a["loras"] as? [[String: Any]] {
                for add in v.compactMap({ MacroLora($0) }) where !loras.contains(where: { $0.sameAddon(add) }) {
                    loras.append(add)
                }
            }
            if let st = a["settings"] as? [String: Any] {
                if let v = st["cfg"] as? NSNumber { cfg = v.doubleValue }
                if let v = st["steps"] as? NSNumber { steps = v.doubleValue }
                for (k, v) in st where k != "cfg" && k != "steps" && v is NSNumber { extraSettings[k] = v }   // e.g. shift
            }
            if let v = a["model"] as? String { model = v.isEmpty ? nil : v }
            if let v = a["explicit"] as? Bool { explicit = v }
        }

        /// Append `add` to `base`, deduped: if the addition is already there (case-insensitive substring), leave it.
        private static func appendText(_ base: String, _ add: String) -> String {
            let b = base.trimmingCharacters(in: .whitespacesAndNewlines)
            if b.isEmpty { return add }
            if b.lowercased().contains(add.lowercased()) { return b }    // already present: don't double it
            let joiner = b.hasSuffix(",") || b.hasSuffix(".") ? " " : ", "
            return b + joiner + add
        }

        /// "prompt snippet · add-on names" for the list — names, not just a count, so what it uses is visible.
        var summary: String {
            let t = promptAdd.trimmingCharacters(in: .whitespacesAndNewlines)
            let snippet = t.count > 40 ? String(t.prefix(40)) + "…" : t
            let names = loras.compactMap { $0.shortLabel }
            let adds: String
            if names.isEmpty { adds = "" }
            else if names.count <= 2 { adds = names.joined(separator: ", ") }
            else { adds = names.prefix(2).joined(separator: ", ") + " +\(names.count - 2)" }
            let parts = [snippet, adds].filter { !$0.isEmpty }
            return parts.isEmpty ? "No prompt words" : parts.joined(separator: " · ")
        }

        /// Labelled detail rows for the Suggest screen: what add-ons, model and settings a macro will use.
        var detailRows: [(key: String, value: String)] {
            var out: [(String, String)] = []
            let picks = loras.compactMap { $0.pickLabel }
            if !picks.isEmpty { out.append(("Add-ons", picks.joined(separator: ", "))) }
            if let model, !model.isEmpty { out.append(("Model", model)) }
            var s: [String] = []
            if let cfg { s.append("CFG \(String(format: "%.1f", cfg))") }
            if let steps { s.append("\(Int(steps)) steps") }
            if !s.isEmpty { out.append(("Settings", s.joined(separator: ", "))) }
            if explicit { out.append(("", "18+")) }
            return out
        }
    }

    /// One improvement the local AI suggests. `apply` (when present) holds the macro fields to overwrite.
    struct MacroSuggestion: Identifiable {
        let id: String
        let title: String
        let detail: String
        let apply: [String: Any]?
    }

    /// 11-22: an add-on TYPE the owner doesn't have installed that would lift the suggested macros — a search phrase,
    /// the model family it should match (empty = any) and why. Shown as a "worth getting" row that opens the browser.
    /// One real add-on the computer found in the catalog while verifying a wishlist concept exists (no inventions).
    struct CatalogHit: Identifiable {
        var id = UUID()
        let name: String
        let base: String            // the catalog's base-model label (e.g. "SDXL 1.0")
        let family: String          // resolved family it fits
        let sourceID: String        // "civitai:<id>@<ver>" — opens the add card directly
        let downloads: Int?
        let sizeMB: Double?
        init?(_ d: [String: Any]) {
            let n = (d["name"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !n.isEmpty else { return nil }
            name = n
            base = d["base"] as? String ?? ""
            family = d["family"] as? String ?? ""
            sourceID = d["source_id"] as? String ?? ""
            downloads = (d["downloads"] as? NSNumber)?.intValue
            sizeMB = (d["size_mb"] as? NSNumber)?.doubleValue
        }
    }

    /// An add-on worth acquiring — VERIFIED against the real catalog by the computer, so it always exists. Carries the
    /// model it's for, whether a usable model is already installed (else it's an upgrade needing that model), and the
    /// real candidates found.
    struct Wish: Identifiable {
        var id = UUID()
        let find: String
        let family: String
        let why: String
        let modelLabel: String       // readable name of the model it's for ("" if any)
        let haveModel: Bool          // true = you already have a model that can use it; false = also needs that model
        let results: [CatalogHit]
        init?(_ d: [String: Any]) {
            let f = (d["find"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !f.isEmpty else { return nil }
            find = f
            family = d["family"] as? String ?? ""
            why = (d["why"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            modelLabel = d["model_label"] as? String ?? ""
            haveModel = d["have_model"] as? Bool ?? false
            results = (d["results"] as? [[String: Any]] ?? []).compactMap { CatalogHit($0) }
        }
    }

    /// The editable roles, the saved macros and the installed LoRAs.
    func macrosGet() async throws -> (roles: [Role], macros: [Macro], library: [LoraEntry]) {
        guard let link else { throw PCError.notPaired }
        for try await f in call("macros_get", [:], link: link) where f["t"] as? String == "info" {
            return Self.parseMacros(f)
        }
        throw PCError.bad
    }

    /// Saves the whole document and returns what the computer now holds.
    func macrosSet(roles: [Role], macros: [Macro]) async throws
        -> (roles: [Role], macros: [Macro], library: [LoraEntry]) {
        guard let link else { throw PCError.notPaired }
        var raw: [String: Any] = [:]
        for r in roles { raw[r.name] = ["file": r.file, "strength": r.strength, "enabled": r.enabled] as [String: Any] }
        let payload: [String: Any] = ["roles": raw, "macros": macros.map { $0.raw }]
        for try await f in call("macros_set", payload, link: link) where f["t"] as? String == "info" {
            return Self.parseMacros(f)
        }
        throw PCError.bad
    }

    /// Adds a macro, or replaces the one with the same id.
    @discardableResult
    func saveMacro(_ m: Macro) async throws -> [Macro] {
        let cur = try await macrosGet()
        var list = cur.macros
        if let i = list.firstIndex(where: { $0.id == m.id }) { list[i] = m } else { list.append(m) }
        return try await macrosSet(roles: cur.roles, macros: list).macros
    }

    /// Saves the add-on roles with the macros the computer holds right now, so a macro changed elsewhere since this
    /// screen opened is not overwritten by an old copy.
    func saveRoles(_ roles: [Role]) async throws -> (roles: [Role], macros: [Macro], library: [LoraEntry]) {
        let cur = try await macrosGet()
        return try await macrosSet(roles: roles, macros: cur.macros)
    }

    @discardableResult
    func deleteMacro(id: String) async throws -> [Macro] {
        let cur = try await macrosGet()
        return try await macrosSet(roles: cur.roles, macros: cur.macros.filter { $0.id != id }).macros
    }

    func deleteAllMacros() async throws {
        let cur = try await macrosGet()
        _ = try await macrosSet(roles: cur.roles, macros: [])
    }

    /// Asks the local AI to review a macro; each suggestion is one discrete improvement.
    func analyzeMacro(_ macro: Macro, safe: Bool) async throws -> [MacroSuggestion] {
        guard let link else { throw PCError.notPaired }
        let payload: [String: Any] = ["macro": macro.raw, "safe": safe]
        for try await f in call("analyze_macro", payload, link: link) where f["t"] as? String == "info" {
            let rows = f["suggestions"] as? [[String: Any]] ?? []
            return rows.enumerated().map { i, d in
                MacroSuggestion(id: d["id"] as? String ?? "s\(i)", title: d["title"] as? String ?? "",
                                detail: d["detail"] as? String ?? "", apply: d["apply"] as? [String: Any])
            }
        }
        throw PCError.bad
    }

    /// Asks the local AI for a few complete macros to start from. `context` is what the user is going for (optional).
    /// Also returns a short "wishlist" of add-on types worth acquiring that the owner doesn't have.
    func recommendMacros(context: String, safe: Bool) async throws -> (macros: [Macro], wishlist: [Wish]) {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["safe": safe]
        let c = context.trimmingCharacters(in: .whitespacesAndNewlines)
        if !c.isEmpty { payload["context"] = c }
        for try await f in call("recommend_macros", payload, link: link) where f["t"] as? String == "info" {
            let macros = (f["macros"] as? [[String: Any]] ?? []).map { raw -> Macro in
                var m = Macro(raw)
                m.id = UUID().uuidString          // a fresh id: it is added as a new macro
                return m
            }
            let wishlist = (f["wishlist"] as? [[String: Any]] ?? []).compactMap { Wish($0) }
            return (macros, wishlist)
        }
        throw PCError.bad
    }

    private nonisolated static func parseMacros(_ f: [String: Any])
        -> (roles: [Role], macros: [Macro], library: [LoraEntry]) {
        let doc = f["macros"] as? [String: Any] ?? [:]
        let rawRoles = doc["roles"] as? [String: Any] ?? [:]
        let roles: [Role] = rawRoles.compactMap { key, value in
            guard let d = value as? [String: Any] else { return nil }
            return Role(name: key, file: d["file"] as? String ?? "",
                        strength: (d["strength"] as? NSNumber)?.doubleValue ?? 1,
                        enabled: d["enabled"] as? Bool ?? false)
        }.sorted { $0.name < $1.name }
        let macros = (doc["macros"] as? [[String: Any]] ?? []).map { Macro($0) }
        return (roles, macros, LoraEntry.rows(f["library"]))
    }

    /// Deletes a LoRA (both files of a video pair) from the computer.
    func loraRemove(_ file: String) async throws {
        guard let link else { throw PCError.notPaired }
        for try await f in call("lora_remove", ["file": file], link: link) {
            if f["t"] as? String == "info" { return }
        }
        throw PCError.bad
    }

    /// 12-19: removes many add-ons in one request (Manage add-ons). Returns the library left and the space freed.
    func loraRemove(files: [String]) async throws -> (loras: [LoraEntry], freedGB: Double) {
        guard let link else { throw PCError.notPaired }
        for try await f in call("lora_remove", ["files": files], link: link) where f["t"] as? String == "info" {
            return (LoraEntry.rows(f["library"]), (f["freed_gb"] as? NSNumber)?.doubleValue ?? 0)
        }
        throw PCError.bad
    }

    /// Saves the optional Civitai key on the computer ("" removes it). Returns whether one is saved now.
    func loraKey(_ key: String) async throws -> Bool {
        guard let link else { throw PCError.notPaired }
        for try await f in call("lora_key", ["key": key], link: link) where f["t"] as? String == "info" {
            return f["civitai_key"] as? Bool ?? !key.isEmpty
        }
        throw PCError.bad
    }

    // MARK: VPN (the computer's own: the phone shows what it says and sends the taps)

    func vpnState() async throws -> VPNState { try await vpn(["action": "state"]) }
    func vpnSet(on: Bool) async throws -> VPNState { try await vpn(["action": "set", "on": on]) }
    func vpnSet(region: String) async throws -> VPNState { try await vpn(["action": "set", "region": region]) }
    func vpnSignIn(user: String, password: String) async throws -> VPNState {
        try await vpn(["action": "sign_in", "user": user, "password": password])
    }
    func vpnSignOut() async throws -> VPNState { try await vpn(["action": "sign_out"]) }
    func vpnCheck() async throws -> VPNState { try await vpn(["action": "check"]) }

    /// Before this iPhone looks something up or downloads by itself: a computer that has not said how its VPN stands is
    /// asked first. With no answer it counts as on.
    func askVPN() async {
        if !RemoteConfig.vpnKnown { await refreshConfig() }
    }

    private func vpn(_ payload: [String: Any]) async throws -> VPNState {
        guard let link else { throw PCError.notPaired }
        for try await f in call("vpn", payload, link: link) where f["t"] as? String == "info" {
            guard let now = VPNState(f) else { break }
            return now                                  // the switch itself is kept as the frame arrives
        }
        throw PCError.bad
    }

    /// One of the two public lists ("artists" or "models"), fetched by the computer: the site's JSON as it came.
    func webLookup(what: String, query: [URLQueryItem]) async throws -> Data {
        guard let link else { throw PCError.notPaired }
        let pairs: [[String]] = query.map { [$0.name, $0.value ?? ""] }
        for try await f in call("web_lookup", ["what": what, "query": pairs], link: link) where f["t"] as? String == "info" {
            guard let json = f["json"], JSONSerialization.isValidJSONObject(json) else { break }
            return try JSONSerialization.data(withJSONObject: json)
        }
        throw PCError.bad
    }

    /// The style recipes and quick picks for Make (the computer re-reads its file on every call, so
    /// edits there show up the next time Make opens). Held in memory only.
    func makeRecipes() async throws -> MakeCatalog {
        guard let link else { throw PCError.notPaired }
        for try await f in call("make_recipes", [:], link: link) where f["t"] as? String == "info" {
            return MakeCatalog(f)
        }
        throw PCError.bad
    }

    /// The recipes as last fetched this session (the chat's model cards use them; no second request per screen).
    private(set) var recipeCache: [CreateRecipe]?

    /// The picture models the chat can be told to use. Empty when the computer can't be reached.
    func imageRecipes() async -> [CreateRecipe] {
        if let recipeCache { return recipeCache.filter { $0.kind != "video" } }
        guard isPaired, let r = try? await createRecipes() else { return [] }
        return r.recipes.filter { $0.kind != "video" }
    }

    /// Runs a recipe: `onEvent` gets status lines, progress, live previews and each finished picture.
    func create(recipe: String, values: [String: Any], mode: AppMode, slot: String? = nil,
                queued: @escaping @Sendable (String) -> Void = { _ in },
                onEvent: @escaping (CreateEvent) -> Void) async throws {
        guard let link else { throw PCError.notPaired }
        var enhanced: String?                       // 11-17: sent once, before drawing; goes with every picture of this run
        var payload: [String: Any] = ["recipe": recipe, "values": values, "mode": mode.room, "mode_level": mode.level,
                                      "safe": !mode.adult]          // 11-19: see image()
        // 12-29: drawing as a saved person needs that mode's key so the computer can read the doll; it is read and dropped
        // before the draw is queued, never stored. Only sent when a person is picked.
        if (values["doll"] as? String)?.isEmpty == false, let vault = RoomKeys.vault(for: [mode.room]) { payload["vault"] = vault }
        for try await f in jobStream("comfy_run", payload, slot: slot, link: link, queued: queued) {
            switch f["t"] as? String {
            case "status": onEvent(.status(f["v"] as? String ?? ""))
            case "progress": onEvent(.progress(f["v"] as? Double ?? 0))
            case "enhanced": enhanced = f["v"] as? String
            case "preview":
                if let b = f["v"] as? String, let d = Data(base64Encoded: b), let ui = UIImage(data: d) { onEvent(.preview(ui)) }
            case "image":
                guard let b = f["v"] as? String, let d = Data(base64Encoded: b), let ui = UIImage(data: d) else { throw PCError.bad }
                onEvent(.image(ui, seed: (f["seed"] as? NSNumber)?.intValue ?? 0, enhanced: enhanced,
                               words: f["words"] as? String ?? "", how: f["how"] as? String ?? "",
                               note: f["note"] as? String ?? ""))
            default: break
            }
        }
    }

    /// Runs a saved workflow of mine. `w.run` goes back as it came; `result` gets each picture, or the clip, as it
    /// comes.
    func workflow(_ w: Plan.Workflow, start: CGImage?, mode: AppMode, slot: String? = nil,
                  queued: @escaping @Sendable (String) -> Void = { _ in },
                  status: @escaping @Sendable (String) -> Void,
                  progress: @escaping @Sendable (Double) -> Void,
                  preview: @escaping @Sendable (Data) -> Void = { _ in },
                  result: (PCWorkflowResult) async throws -> Void) async throws {
        guard let link else { throw PCError.notPaired }
        var payload: [String: Any] = ["run": w.run, "prompt": w.prompt, "mode": mode.room, "mode_level": mode.level,
                                      "safe": !mode.adult]          // 11-19: see image()
        if let start {
            guard let packed = await Self.fullPhoto(start) else { throw PCError.bad }
            payload["image"] = packed
        }
        try Task.checkCancellation()
        let wordsOnly = start == nil
        let noted: @Sendable (String) -> Void = { id in
            if wordsOnly { WordsJobs.add(id) }
            queued(id)
        }
        var came = false
        for try await f in jobStream("workflow", payload, slot: slot, link: link, queued: noted) {
            var got = PCWorkflowResult(seed: (f["seed"] as? NSNumber)?.intValue, words: f["words"] as? String,
                                       origin: f["origin"] as? String, tool: f["tool"] as? String,
                                       caption: f["caption"] as? String ?? "")
            switch f["t"] as? String {
            case "progress": progress(f["v"] as? Double ?? 0)
            case "status": status(f["v"] as? String ?? "")
            case "preview":
                if let b = f["v"] as? String, let d = Data(base64Encoded: b) { preview(d) }
            case "image":
                guard let b64 = f["v"] as? String, let cg = await Self.away({ Desktop.picture(b64) }) else { throw PCError.bad }
                got.image = cg
                came = true
                try await result(got)
            case "video":
                guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64) else { throw PCError.bad }
                got.video = data
                came = true
                try await result(got)
            default: break
            }
        }
        if !came { throw PCError.server("Nothing came back. Try again.") }
    }

    /// The computer's saved workflows and its switch: "list", or "set" with `on`. Both answer with the whole state.
    func workflows(_ action: String, on: Bool? = nil) async throws -> PCWorkflows {
        var payload: [String: Any] = ["action": action, "safe": !Modes.shared.current.adult]
        if let on { payload["on"] = on }
        let said = try await skillOp("workflows", payload)
        guard let d = said["workflows"] as? [String: Any] else { throw PCError.bad }
        let state = PCWorkflows(d)
        Self.workflowsOn = state.on
        return state
    }

    private var lastWarmUp: Date?
    private var lastMakeWarmUp: Date?

    /// Opening Fixer wakes the computer: it starts the chat model now (seconds), so the first message doesn't wait,
    /// and the address race runs now too. At most once a minute. (Until 11-17 this warmed the picture model, which
    /// held up the first chat for up to two minutes.)
    func warmUp(force: Bool = false) {
        guard isOn, let link, force || leaveSent || (lastWarmUp.map { Date().timeIntervalSince($0) > 60 } ?? true)
        else { return }
        lastWarmUp = Date()
        leaveSent = false                   // 11-18: coming back always tells the computer, cancelling a pending free
        Task { await ChatModels.shared.refresh() }   // beside the warm-up: the slots don't wait for the model to start
        let frames = call("warm", ["for": "chat", "brain": ChatModels.shared.jobModel, "pick": true,
                                   "free_after_min": freeAfterMinutes], link: link)
        Task.detached(priority: .userInitiated) {
            // 11-19: app open is one request: the first frame also carries the config (was its own "config" call)
            // and how many finished results the computer holds for this phone (the inbox asks only when > 0).
            var gotConfig = false, held: Int? = nil
            do {
                for try await f in frames {
                    await MainActor.run { Desktop.shared.noteLink(true) }
                    if let c = f["config"] as? [String: Any] {
                        gotConfig = true
                        await MainActor.run {
                            Desktop.noteModes(c)
                            Voices.shared.heard(c["speech"])
                            RemoteConfig.save(c)
                            Rules.shared.refreshDefaultPersonality()
                        }
                    }
                    if let n = f["held"] as? Int { held = n }
                }
            } catch {
                if (error as? PCError)?.isUnreachable == true { await MainActor.run { Desktop.shared.noteLink(false) } }
                return
            }
            if !gotConfig { await Desktop.shared.refreshConfig() }      // a computer from before 11-19
            await Desktop.shared.settleChats()                          // chats deleted while it was away
            // unknown (older computer): look anyway. A failed reply isn't counted: a reply still owed is looked for too.
            if held ?? 1 > 0 || JobInbox.owed { await JobInbox.shared.sweep() }
        }
    }

    private var leaveSent = false

    /// The last try didn't reach the computer (published: the dot in the header).
    @Published private(set) var unreached = false

    /// How things stand with the computer: `away` = in use, but the last try didn't reach it.
    enum LinkState { case on, away, off }
    var linkState: LinkState { !isOn ? .off : unreached ? .away : .on }

    func noteLink(_ up: Bool) {
        if unreached == up { unreached = !up }
    }

    /// The computer answered a chat: a deletion still owed goes now.
    func noteAnswered() {
        noteLink(true)
        settleChats()
    }

    /// Waits until the computer answers again, looking every few seconds. It ends as not connected when that hasn't
    /// happened by `end`.
    func waitForLink(until end: Date) async throws {
        while true {
            try await Task.sleep(nanoseconds: 2_000_000_000)
            guard isOn, let link else { throw PCError.notPaired }
            let found = await Self.routes(link)
            try Task.checkCancellation()
            if !found.isEmpty { return }
            if Date() >= end { throw PCError.notPaired }
        }
    }

    /// 11-18: the owner changed "free after" in Settings: tells the computer the number and nothing else. ("for":
    /// "settings" loads no model and does not start a queue job; an older computer ignores the unknown value.)
    func sendFreeAfter() {
        guard isOn, let link else { return }
        let frames = call("warm", ["for": "settings", "free_after_min": freeAfterMinutes], link: link)
        Task.detached(priority: .userInitiated) { do { for try await _ in frames {} } catch {} }
    }

    /// 11-18: the owner's free-the-computer-after-leaving choice (Settings): minutes, 0 = never; 5 until chosen.
    private var freeAfterMinutes: Int {
        let d = UserDefaults.standard
        return d.object(forKey: "pc.freeAfterMinutes") == nil ? 5 : d.integer(forKey: "pc.freeAfterMinutes")
    }

    /// 11-18: the app went to the background: tells the computer so it can give its memory back early. Fire and
    /// forget; an older computer answers 404, which is swallowed. A background task keeps the send alive after iOS
    /// suspends the app. Coming back calls warmUp(), which cancels the pending free on the computer.
    func leave() {
        guard isOn, let link else { return }
        leaveSent = true
        let app = UIApplication.shared
        let box = BackgroundTaskBox()
        box.id = app.beginBackgroundTask(withName: "fixer.leave") { Task { @MainActor in box.end() } }
        let frames = call("leave", ["free_after_min": freeAfterMinutes], link: link)
        Task.detached(priority: .userInitiated) {
            do { for try await _ in frames {} } catch {}
            await MainActor.run { box.end() }
        }
    }

    /// Holds one background-task id so the expiry handler and the finished send can each end it, once.
    final class BackgroundTaskBox: @unchecked Sendable {
        var id = UIBackgroundTaskIdentifier.invalid
        @MainActor func end() {
            guard id != .invalid else { return }
            UIApplication.shared.endBackgroundTask(id)
            id = .invalid
        }
    }

    /// The Make tab opened (or the chat's picture model changed): load the picture model ahead of the first
    /// picture. At most every 10 minutes unless forced.
    /// Stop everything: every picture, video and edit running or waiting on the computer stops now (11-17: abandoned
    /// requests kept the computer busy). Fire and forget; the Stop buttons call it too.
    func stopAll() {
        guard isOn, let link else { return }
        let frames = call("stop_all", [:], link: link)
        Task.detached(priority: .userInitiated) { for try await _ in frames {} }
    }

    // MARK: the computer's line (11-17)

    /// Whether a failure only means the computer is an older Fixer Desktop that doesn't know the line yet.
    nonisolated static func isOldComputer(_ e: Error) -> Bool {
        guard let p = e as? PCError, case .server(let s) = p else { return false }
        return s == "HTTP 404"
    }

    /// Was this failure a dropped connection (phone in the background, network change) rather than an answer?
    nonisolated static func isDrop(_ e: Error) -> Bool {
        if e is CancellationError { return false }
        if let p = e as? PCError {
            switch p {
            case .dropped, .unreachable, .bad: return true
            default: return false
            }
        }
        if let u = e as? URLError { return u.code != .cancelled }
        return true                     // CryptoKit / decoding errors from a half-written frame
    }

    /// Job ids a live task on this phone is still waiting for (the inbox never adopts those).
    nonisolated static let live = LiveJobs()

    /// A picture/edit/video request that waits in the computer's line. Gets a job id first; if the connection drops
    /// (the phone was in the background, the network changed) it re-attaches to the same job instead of failing, and
    /// skips results it already has. Single-result ops acknowledge their result so the computer drops it at once.
    /// `resume`: follow a job that is already on the computer, from the result after number `after` (12-23).
    nonisolated func jobStream(_ op: String, _ payload: [String: Any], slot: String?, link: PCLink,
                               resume: (id: String, after: Int)? = nil,
                               queued: @escaping @Sendable (String) -> Void = { _ in }) -> AsyncThrowingStream<[String: Any], Error> {
        var p = payload
        if let slot { p["slot"] = slot }
        p["ack"] = true
        let first = resume.map { call("queue", ["action": "watch", "id": $0.id, "after": $0.after], link: link) }
            ?? call(op, p, link: link)
        let mark = payload["mode"] as? String
        let single = !["chat", "hunt", "voice", "work", "comfy_run", "album", "song", "video_scan", "workflow"].contains(op)   // an album sends one song per track; a song may send its artwork after it
        return AsyncThrowingStream { continuation in
            let task = Task {
                var jobID: String? = resume?.id
                var last = resume?.after ?? 0       // the newest result this phone has
                var seen = Set<Int>()
                var frames = first
                var tries = 0
                var lost = false, said = ""         // 12-25: a lost line says "Reconnecting…", then the last line again
                defer { if let id = jobID { Task { await Self.live.remove(id) } } }
                if let id = jobID { await Self.live.add(id) }
                while true {
                    do {
                        for try await f in frames {
                            let t = f["t"] as? String
                            if t == "queued" {
                                if resume != nil, let state = f["state"] as? String { continuation.yield(["t": "state", "v": state]) }
                                if lost {
                                    lost = false
                                    continuation.yield(["t": "status", "v": said.isEmpty ? "Working…" : said])
                                }
                                if jobID == nil, let id = f["id"] as? String {
                                    jobID = id
                                    if let mark { JobRooms.set(id, mark) }
                                    await Self.live.add(id)
                                    queued(id)
                                }
                                continue
                            }
                            if t == "status" { said = f["v"] as? String ?? said }
                            if let n = (f["n"] as? NSNumber)?.intValue {
                                if seen.contains(n) || n <= (resume?.after ?? 0) { continue }
                                seen.insert(n)
                                last = max(last, n)
                                tries = 0                    // it works again: a long job may lose its line many times
                            }
                            continuation.yield(f)
                            if single, t == "image" || t == "video" || t == "mask" || t == "audio" || t == "cover", let id = jobID {
                                await Self.live.markCollected(id)
                                // The caller returns on this frame, which cancels this task: send the ack from a task
                                // of its own so the cancel can't cut it off (markCollected already covers the gap).
                                Task.detached(priority: .userInitiated) { await self.ackNow(id, link: link) }
                            }
                        }
                        // A chat reply no longer listened to is not collected: the computer keeps it.
                        if !single, !(op == "chat" && Task.isCancelled), let id = jobID {
                            await Self.live.markCollected(id)
                            // Its own task: finishing below cancels this one, and waiting for the computer's answer
                            // here kept the chat on "Thinking…" with the whole reply already on the screen.
                            Task.detached(priority: .userInitiated) { await self.ackNow(id, link: link) }
                        }
                        continuation.finish()
                        return
                    } catch let e where Self.isDrop(e) && jobID != nil && !Task.isCancelled && tries < 40 {
                        tries += 1
                        lost = true
                        continuation.yield(["t": "status", "v": "Reconnecting…"])
                        try? await Task.sleep(nanoseconds: UInt64(min(10, 1 + tries)) * 1_000_000_000)
                        frames = self.call("queue", ["action": "watch", "id": jobID ?? "", "after": last], link: link)
                    } catch {
                        // 11-17: once a job id is known the computer still has the work; a plain "unreachable" would make
                        // the caller draw the same thing on this iPhone as well, so report it as a dropped connection.
                        if jobID != nil, !Task.isCancelled, let pe = error as? PCError, pe.isUnreachable {
                            continuation.finish(throwing: PCError.dropped)
                        } else {
                            continuation.finish(throwing: error)
                        }
                        return
                    }
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// Same, but waits for the computer to answer and tries once more if the first try fails (11-17).
    nonisolated func ackNow(_ id: String, link: PCLink) async {
        for attempt in 0..<2 {
            do {
                for try await _ in call("queue", ["action": "ack", "id": id], link: link) {}
                return
            } catch {
                if attempt == 0 { try? await Task.sleep(nanoseconds: 1_000_000_000) }
            }
        }
    }

    /// Tells the computer a result arrived, so it drops its held copy at once (fire and forget).
    nonisolated func ack(_ id: String, link: PCLink) {
        let frames = call("queue", ["action": "ack", "id": id], link: link)
        Task.detached(priority: .utility) { for try await _ in frames {} }
    }

    /// Re-attach to a job: its results so far, then live frames (used by the inbox for finished work).
    nonisolated func watch(_ id: String, link: PCLink) -> AsyncThrowingStream<[String: Any], Error> {
        call("queue", ["action": "watch", "id": id], link: link)
    }

    /// Every text the computer's models are given, for the page in Settings.
    func instructionTexts() async throws -> [InstructionText] {
        guard let link else { throw PCError.notPaired }
        for try await f in call("instructions", [:], link: link) where f["t"] as? String == "info" {
            if let list = f["instructions"] as? [[String: Any]] {
                return list.map { InstructionText(group: $0["group"] as? String ?? "", title: $0["title"] as? String ?? "",
                                                  note: $0["note"] as? String ?? "", text: $0["text"] as? String ?? "") }
            }
        }
        throw PCError.bad
    }

    /// What the computer is making, what waits, what is held, and how full its memory is.
    func queueList() async throws -> PCQueue {
        guard let link else { throw PCError.notPaired }
        let ask: [String: Any] = ["action": "list", "caps": ["work"], "mode": Modes.shared.room,
                                  "mode_level": Modes.shared.current.level]
        for try await f in call("queue", ask, link: link) where f["t"] as? String == "info" {
            if let q = f["queue"] as? [String: Any] { return PCQueue(q) }
        }
        throw PCError.bad
    }

    /// Stops these jobs (running or waiting) or drops finished ones. How many it found.
    func cancelJobs(_ ids: [String]) async throws -> Int {
        guard let link else { throw PCError.notPaired }
        for try await f in call("queue", ["action": "cancel", "ids": ids], link: link) where f["t"] as? String == "info" {
            return (f["cancelled"] as? NSNumber)?.intValue ?? 0
        }
        return 0
    }

    /// Pauses work that goes on by itself, or lets it go on. How it stands then comes with the work's own frames.
    func setWork(_ id: String, paused: Bool) async throws {
        guard let link else { throw PCError.notPaired }
        for try await _ in call("queue", ["action": "work", "id": id, "do": paused ? "pause" : "resume"], link: link) {}
    }

    /// Stops what one place (a chat, a Make card) has unfinished on the computer. Fire and forget; an older computer
    /// without the line gets "stop everything" instead.
    func cancel(slot: String) {
        guard isOn, let link else { return }
        let frames = call("queue", ["action": "cancel", "slot": slot], link: link)
        Task.detached(priority: .userInitiated) {
            do { for try await _ in frames {} }
            catch { if Desktop.isOldComputer(error) { await MainActor.run { Desktop.shared.stopAll() } } }
        }
    }

    /// Moves a waiting job to that place in line (1 = next). The place it ended up in.
    func moveJob(_ id: String, to: Int) async throws -> Int {
        guard let link else { throw PCError.notPaired }
        for try await f in call("queue", ["action": "move", "id": id, "to": to], link: link) where f["t"] as? String == "info" {
            return (f["position"] as? NSNumber)?.intValue ?? to
        }
        return to
    }

    /// Stop everything, and wait for the computer to say how many things it stopped.
    func stopAllNow() async throws -> Int {
        guard let link else { throw PCError.notPaired }
        for try await f in call("stop_all", [:], link: link) where f["t"] as? String == "info" {
            return (f["stopped"] as? NSNumber)?.intValue ?? 0
        }
        return 0
    }

    /// Stops everything and unloads every model from the computer's graphics card and memory. Nil on an older
    /// computer that doesn't know how.
    func freeMemory() async throws -> PCQueue? {
        guard let link else { throw PCError.notPaired }
        do {
            var out = PCQueue()
            for try await f in call("free_memory", [:], link: link) where f["t"] as? String == "info" {
                out = PCQueue(f)
            }
            return out
        } catch {
            if Desktop.isOldComputer(error) { return nil }
            throw error
        }
    }

    func warmUpMake(force: Bool = false) {
        guard isOn, let link, force || (lastMakeWarmUp.map { Date().timeIntervalSince($0) > 600 } ?? true) else { return }
        lastMakeWarmUp = Date()
        let frames = call("warm", ["for": "make", "model": Rules.shared.pcImageID,
                                   "model_choice": Rules.shared.chatModelChoice,
                                   "safe": !Rules.shared.explicitNow], link: link)   // 11-19: never preload 18+ when off
        Task.detached(priority: .background) { for try await _ in frames {} }
    }

    /// Texts, word lists and defaults the computer can change without an app update; the last copy is kept.
    func refreshConfig() async {
        guard let link else { return }
        do {
            for try await f in call("config", [:], link: link) where f["t"] as? String == "info" {
                if let c = f["config"] as? [String: Any] {
                    Desktop.noteModes(c)
                    Voices.shared.heard(c["speech"])
                    RemoteConfig.save(c)
                    Rules.shared.refreshDefaultPersonality()
                }
            }
        } catch {}
    }

    /// Asks the PC what it has loaded and how full the model folder is.
    func status() async throws -> String {
        guard let link else { throw PCError.notPaired }
        for try await f in call("status", [:], link: link) where f["t"] as? String == "info" {
            let gpu = f["gpu"] as? String ?? "graphics card"
            let used = f["models_gb"] as? Double ?? 0, cap = f["cap_gb"] as? Double ?? 0
            return "Connected · \(gpu) · \(Int(used)) of \(Int(cap)) GB used by models"
        }
        throw PCError.bad
    }

    nonisolated static func jpeg(_ cg: CGImage, longest: CGFloat, quality: CGFloat = 0.88) -> String? {
        let s = min(1, longest / CGFloat(max(cg.width, cg.height)))
        let img = s < 1 ? ImageKit.resized(cg, to: CGSize(width: CGFloat(cg.width) * s, height: CGFloat(cg.height) * s)) ?? cg : cg
        return UIImage(cgImage: img).jpegData(compressionQuality: quality)?.base64EncodedString()
    }

    nonisolated static func png(_ cg: CGImage) -> String? { UIImage(cgImage: cg).pngData()?.base64EncodedString() }

    /// The photo at full size. A big noisy photo as PNG can pass the computer's upload limit: it goes as a high-quality
    /// JPEG instead.
    nonisolated static func fullPhoto(_ cg: CGImage) async -> String? {
        await away { () -> String? in
            guard let png = Desktop.png(cg) else { return nil }
            guard png.utf8.count > 20_000_000 else { return png }
            return Desktop.jpeg(cg, longest: CGFloat(max(cg.width, cg.height)), quality: 0.95) ?? png
        }
    }

    /// Encoding and decoding pictures takes up to a second: never on the main thread.
    nonisolated static func away<T: Sendable>(_ work: @escaping @Sendable () -> T) async -> T {
        await Task.detached(priority: .userInitiated) { work() }.value
    }

    nonisolated static func picture(_ b64: String) -> CGImage? {
        Data(base64Encoded: b64).flatMap { UIImage(data: $0)?.cgImage }
    }

    /// A request's values on their way to the background, where they become JSON. Never changed after they are packed.
    private struct Parcel: @unchecked Sendable { let values: [String: Any] }
}

/// Web search via SearXNG: through the PC when it's on, otherwise straight to the NAS.
@MainActor
enum WebSearch {
    static func run(_ query: String) async throws -> String {
        let count = Rules.shared.searchResults
        let results: [[String: Any]]
        if Desktop.shared.isOn {
            results = try await Desktop.shared.search(query, count: count)
        } else {
            results = try await direct(query, count: count)
        }
        if results.isEmpty { return "(no results)" }
        return results.enumerated().map { i, r in
            let title = r["title"] as? String ?? ""
            let url = r["url"] as? String ?? ""
            let text = (r["content"] as? String ?? "").prefix(500)
            return "\(i + 1). \(title) — \(url)\n\(text)"
        }.joined(separator: "\n\n")
    }

    private static func direct(_ query: String, count: Int) async throws -> [[String: Any]] {
        // Also with a search server typed in: with the VPN on, nothing is searched from this iPhone.
        await Desktop.shared.askVPN()
        if RemoteConfig.vpnOn { throw PCError.server("Web search needs your computer while the VPN is on.") }
        let typed = Rules.shared.searchURL.trimmingCharacters(in: .whitespacesAndNewlines)
        var c = URLComponents(string: typed.isEmpty ? (RemoteConfig.string("search_url") ?? "") : typed)
        c?.path = "/search"
        c?.queryItems = [URLQueryItem(name: "q", value: query), URLQueryItem(name: "format", value: "json")]
        guard let url = c?.url else { throw PCError.unreachable("bad web search address (Settings → Web search)") }
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        do {
            let (data, _) = try await URLSession(configuration: config).data(from: url)
            let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            return Array((obj?["results"] as? [[String: Any]] ?? []).prefix(count))
        } catch {
            throw PCError.unreachable("web search: \(error.localizedDescription)")
        }
    }
}

/// The address that answered last (home or away), for 30 s.
actor RouteMemory {
    private var best: String?
    private var when = Date.distantPast
    func current() -> String? { Date().timeIntervalSince(when) < 30 ? best : nil }
    func set(_ base: String) { best = base; when = Date() }
    func clear() { best = nil }
}

/// Job ids that a live task on this phone is still following.
/// The computer's id for a running reply, set from the stream and read when it is stopped.
/// One reply being heard from the computer. `left`: the mode changed, so only the listening ends.
final class ReplyHold: @unchecked Sendable {
    let message: UUID                       // its bubble
    var queued = false                      // the computer has it in line (main actor only)
    private let lock = NSLock()
    private var gone = false
    init(message: UUID) { self.message = message }
    var left: Bool { lock.withLock { gone } }
    func leave() { lock.withLock { gone = true } }
}

/// One earlier message of a chat, as the computer is sent it.
struct PastMessage: Sendable {
    let id: UUID
    let role: String              // "user" or "assistant"
    let text: String
    var did: String? = nil        // how a picture or clip of Fixer's came about
    var change: String? = nil     // the words of that change
    var origin: String? = nil     // the computer's own word for it, as it sent it
    var photo: String? = nil      // the id of a photo a character sent
}

final class JobIDBox: @unchecked Sendable {
    private let lock = NSLock()
    private var value: String?
    var id: String? {
        get { lock.withLock { value } }
        set { lock.withLock { value = newValue } }
    }
}

actor LiveJobs {
    private var ids: Set<String> = []
    /// 11-17: ids this phone already took the result of, kept ~35 min (the computer holds a result at most 30 min).
    /// The computer keeps a job as "ready" until the acknowledgement lands, so without this the inbox could file a
    /// result a second time in that gap, or after an acknowledgement that never went out.
    private var collected: [String: Date] = [:]
    func add(_ id: String) { ids.insert(id) }
    func remove(_ id: String) { ids.remove(id) }
    func markCollected(_ id: String) {
        let now = Date()
        collected = collected.filter { now.timeIntervalSince($0.value) < 35 * 60 }
        collected[id] = now
    }
    func contains(_ id: String) -> Bool {
        if ids.contains(id) { return true }
        if let d = collected[id], Date().timeIntervalSince(d) < 35 * 60 { return true }
        return false
    }
}

/// What the computer reported with one finished picture: its seed, the recipe it used, the prompt it wrote.
struct PCImageInfo: Sendable {
    var seed: Int?
    var recipe: String?
    var enhanced: String?
    var words: String? = nil        // 12-17: exactly what it was drawn from (the picture's running description)
    var how: String? = nil          // how a change was made: edit, camera, redraw or fresh
    var origin: String? = nil       // made, redrawn or edited
    var tool: String? = nil         // the name of what did it, ready to show

    /// It was not edited, so the app's own "Edited …" would be wrong. An older computer says it only with `how`.
    var anew: Bool {
        if let origin { return origin == "made" || origin == "redrawn" }
        return how == "fresh" || how == "redraw"
    }
}

/// One result of a saved workflow: a picture or a clip, with what the computer said about it.
struct PCWorkflowResult {
    var image: CGImage? = nil
    var video: Data? = nil
    var seed: Int?
    var words: String?
    var origin: String?
    var tool: String?
    var caption: String
}

/// The computer's saved workflows as its page shows them: its switch, and each one's name and state.
struct PCWorkflows {
    struct Item: Identifiable {
        let id: String
        let name: String
        let state: String
    }
    var on: Bool
    var items: [Item]

    init(_ d: [String: Any]) {
        on = d["on"] as? Bool ?? false
        items = (d["items"] as? [[String: Any]] ?? []).compactMap { item -> Item? in
            guard let id = item["id"] as? String, let name = item["name"] as? String else { return nil }
            return Item(id: id, name: name, state: item["state"] as? String ?? "")
        }
    }
}

/// 12-17: a change to the picture in the chat. The computer merges the change into `words` (the picture's description)
/// and edits it in place, turns the camera, or draws it again. `fromPhoto`: it began as one of the owner's own photos.
struct PCChange: Sendable {
    var words: String
    var fromPhoto: Bool
    var maker: String? = nil        // the recipe that drew the picture it began as
}

/// One entry of the computer's line, as the computer reports it (11-17).
struct PCJob: Identifiable, Equatable {
    let id: String
    let kind: String
    let label: String
    let state: String            // running | waiting | ready | failed
    let position: Int?
    let progress: Double?
    let status: String
    let slot: String?
    let mine: Bool
    let mode: String?            // the key of its mode, when the computer says (its own phone's rows only)
    let etaSeconds: Int?
    let keepSeconds: Int?
    let error: String?

    /// The mode it belongs to here: its chat's, if that went up; else what the computer says, or what this phone noted.
    var room: String? {
        let chat = slot.flatMap { $0.hasPrefix("chat:") ? UUID(uuidString: String($0.dropFirst(5).prefix(36))) : nil }
        return chat.flatMap { RaisedChats.room($0) } ?? mode ?? JobRooms.room(id)
    }

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let state = d["state"] as? String else { return nil }
        self.id = id
        self.state = state
        kind = d["kind"] as? String ?? ""
        label = d["label"] as? String ?? ""
        position = (d["position"] as? NSNumber)?.intValue
        progress = (d["progress"] as? NSNumber)?.doubleValue
        status = d["status"] as? String ?? ""
        slot = d["slot"] as? String
        mine = d["mine"] as? Bool ?? false
        mode = d["mode"] as? String
        etaSeconds = (d["eta_s"] as? NSNumber)?.intValue
        keepSeconds = (d["keep_s"] as? NSNumber)?.intValue
        error = d["error"] as? String
    }
}

/// One finished job's real timings, as the computer measured them while it ran (11-17). No prompt text.
struct PCTiming: Equatable, Identifiable {
    let kind: String             // picture | pictures | edit | change | video | cutout | upscale
    let model: String
    let editor: String?
    let explicit: Bool
    let enhance: Bool
    let mp: Double?
    let steps: Int?
    let totalS: Double
    let drawS: Double
    let loadS: Double
    let enhanceS: Double
    let loaded: Bool             // the computer had to load a model for this job
    let ok: Bool
    let ageS: Int
    /// Derived from the fields: a random id would make every refresh look like a change.
    var id: String { "\(kind)|\(model)|\(ageS)|\(totalS)" }

    init?(_ d: [String: Any]) {
        guard let total = (d["total_s"] as? NSNumber)?.doubleValue else { return nil }
        kind = d["kind"] as? String ?? ""
        model = d["model"] as? String ?? ""
        editor = d["editor"] as? String
        explicit = d["explicit"] as? Bool ?? false
        enhance = d["enhance"] as? Bool ?? false
        mp = (d["mp"] as? NSNumber)?.doubleValue
        steps = (d["steps"] as? NSNumber)?.intValue
        totalS = total
        drawS = (d["draw_s"] as? NSNumber)?.doubleValue ?? 0
        loadS = (d["load_s"] as? NSNumber)?.doubleValue ?? 0
        enhanceS = (d["enhance_s"] as? NSNumber)?.doubleValue ?? 0
        loaded = d["loaded"] as? Bool ?? false
        ok = d["ok"] as? Bool ?? true
        ageS = (d["age_s"] as? NSNumber)?.intValue ?? 0
    }
}

/// What a kind of job usually takes on this computer since it started, per model.
struct PCTimingAverage: Equatable, Identifiable {
    let model: String
    let kind: String             // "new picture", "edit", "video"...
    let explicit: Bool
    let n: Int
    let totalS: Double
    let drawS: Double
    let warmTotalS: Double?      // when the model was already loaded
    let coldTotalS: Double?      // when it had to load
    var id: String { "\(model)|\(kind)|\(explicit)" }

    init?(_ d: [String: Any]) {
        guard let model = d["model"] as? String, let total = (d["total_s"] as? NSNumber)?.doubleValue else { return nil }
        self.model = model
        kind = d["kind"] as? String ?? ""
        explicit = d["explicit"] as? Bool ?? false
        n = (d["n"] as? NSNumber)?.intValue ?? 1
        totalS = total
        drawS = (d["draw_s"] as? NSNumber)?.doubleValue ?? 0
        warmTotalS = (d["warm_total_s"] as? NSNumber)?.doubleValue
        coldTotalS = (d["cold_total_s"] as? NSNumber)?.doubleValue
    }
}

/// The line plus how full the computer is.
struct PCQueue: Equatable {
    var jobs: [PCJob] = []
    var recent: [PCTiming] = []              // newest first, from an updated computer only
    var averages: [PCTimingAverage] = []
    var cardName = "", cardUsed = 0.0, cardTotal = 0.0, memUsed = 0.0, memTotal = 0.0
    var brainState = "off", brainWhy: String? = nil, brainModel = "", brainCard = 0.0, keepMinutes = 30

    init() {}

    init(_ d: [String: Any]) {
        jobs = (d["jobs"] as? [[String: Any]] ?? []).compactMap(PCJob.init)
        recent = (d["recent"] as? [[String: Any]] ?? []).compactMap(PCTiming.init)
        averages = (d["averages"] as? [[String: Any]] ?? []).compactMap(PCTimingAverage.init)
        if let c = d["card"] as? [String: Any] {
            cardName = c["name"] as? String ?? ""
            cardUsed = (c["used_gb"] as? NSNumber)?.doubleValue ?? 0
            cardTotal = (c["total_gb"] as? NSNumber)?.doubleValue ?? 0
        }
        if let m = d["memory"] as? [String: Any] {
            memUsed = (m["used_gb"] as? NSNumber)?.doubleValue ?? 0
            memTotal = (m["total_gb"] as? NSNumber)?.doubleValue ?? 0
        }
        if let b = d["brain"] as? [String: Any] {
            brainState = b["state"] as? String ?? "off"
            brainWhy = b["why"] as? String
            brainModel = b["model"] as? String ?? ""
            brainCard = (b["card_gb"] as? NSNumber)?.doubleValue ?? 0
        }
        keepMinutes = (d["keep_minutes"] as? NSNumber)?.intValue ?? 30
    }
}
