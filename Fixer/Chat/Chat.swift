import Combine
import ImageIO
import Photos
import SwiftUI
import UIKit

/// A file of mine in a message: its sealed copy and the name it has.
struct SentFile: Codable, Equatable, Hashable {
    var file: String
    var name: String
}

/// A file waiting in the message box.
struct FileToSend: Identifiable, Equatable {
    let id = UUID()
    let name: String
    let data: Data
}

/// Something the computer hands over in a chat answer: the file itself, and what it is.
struct Handed {
    let name: String
    let data: Data
    let kind: String              // picture, clip or file
    let place: String             // first = the photo to work on now; next = beside it; none
    let title: String
    let link: String
    var n = 0                     // its number among the job's results
}

/// A take of a new voice: its sound is the message's sealed `file`, plain 16-bit samples.
struct VoiceTake: Codable, Equatable {
    var number: Int
    var rate: Double
    var seconds: Double
}

struct Message: Identifiable, Codable, Equatable {
    enum Role: String, Codable { case me, fixer }
    var id = UUID()
    var role: Role
    var text: String
    var image: String? = nil      // file name inside the conversation's folder
    var video: String? = nil      // .mp4 file name inside the conversation's folder
    var date = Date()
    // Added later: all Optional, so conversations saved by older builds still load.
    var error: Bool? = nil        // a failed request: drawn as a red bubble
    var retry: String? = nil      // the message to send again when Retry is tapped
    var libraryID: UUID? = nil    // the Library copy of this picture (slice 3)
    var thought: String? = nil    // what the model reasoned before answering (Think on)
    var thoughtSeconds: Double? = nil
    var queueLink: Bool? = nil    // 11-17: the error came from a paused chat: show "See what's running"
    var enhanced: String? = nil   // 11-17: the prompt the computer wrote from my words ("Enhance my prompt"), shown under the picture
    var fromPhoto: Bool? = nil    // 12-17: false = made from words (nil / true: treat as the owner's own photo)
    var file: String? = nil       // 12-20: a file to share (a video scan's report), sealed in the conversation's folder
    var fileName: String? = nil   // 12-20: the name it is shared under
    var others: [String]? = nil   // 12-23: photos 2 and up, added with the same message (`image` is photo 1)
    var found: Bool? = nil        // 12-23: a real picture or clip the computer found, not one it made
    var source: String? = nil     // 12-23: what it is called there
    var link: String? = nil       // 12-23: the page it came from
    var sent: [SentFile]? = nil   // 12-23: files I added to this message
    var memo: UUID? = nil         // 12-23: the memory this line is about (its words stay in the memory, not here)
    var memoAction: String? = nil // add, change or forget
    var scan: Bool? = nil         // 12-20: a video scan's contact sheet: never "the photo" being worked on
    var writer: String? = nil     // the model on the computer that wrote this answer
    var partial: UUID? = nil      // on an error: the half-written answer it left behind, which Retry takes away
    var skill: SkillAsk? = nil    // 12-24: a skill the computer asks me about in this answer
    var steps: [WorkStep]? = nil        // what the turn did, from the computer's status lines
    var workSeconds: Double? = nil      // from sending to the end of the answer, plus its picture's time
    var stopped: Bool? = nil            // Stop was pressed
    var onPhone: Bool? = nil            // an older answer, written by the model Fixer once had on this iPhone
    var aspect: Double? = nil           // width over height of `image`, so its place is right before it is read
    var take: VoiceTake? = nil          // `file` is a voice to listen to
    var read: String? = nil             // the computer's own line: what was read for this answer. Never part of `text`
    var did: String? = nil              // how this picture or clip came about: make, edit, more, remove, undo, original…
    var change: String? = nil           // the words of that change, as the plan gave them
    var maker: String? = nil            // the recipe that drew the picture this one began as (nil: my photo, or unknown)
    var origin: String? = nil           // made, redrawn or edited: the computer's word, kept as it came
    var tool: String? = nil             // what did it, by the computer's name for it
    var work: WorkCard? = nil           // a question or the report of work that goes on by itself
    var person: Bool? = nil             // a character of the chat says it, not Fixer
    var photo: String? = nil            // the id of a photo that character sent
    var about: PhotoAbout? = nil        // 12-27: what drew a character's photo, read on a long press (never shown inline)
}

/// 12-27: the chat model and picture recipe behind a character's photo. Kept off the picture itself so the character
/// still reads as a real person; the owner sees it only when he long-presses the photo.
struct PhotoAbout: Codable, Equatable {
    var model: String? = nil            // the chat model answering as the character
    var picture: String? = nil          // the picture recipe's own name (e.g. "MOSS-Image")
    var steps: Int? = nil               // how many steps it drew with
    var explicit: Bool? = nil           // it drew an explicit photo
}

struct Conversation: Identifiable, Codable, Equatable {
    var id = UUID()
    var title = "New chat"
    var updated = Date()
    var messages: [Message] = []
    var pinned: Bool? = nil
    var archived: Bool? = nil
    var unread: Bool? = nil             // something arrived while another chat was open
    var named: Bool? = nil              // renamed by hand: `save` leaves the title alone
    var mode: String? = nil             // the key of the mode it belongs to; nil = older than that: Default's
    var rooms: [String]? = nil          // the modes it was in before it went up; nil = only the present one
    var role: RoleTag? = nil            // the character whose chat it is
    var later: RoleLater? = nil         // the character writes then, without being asked
}

/// A message sent while Fixer was busy. Kept in memory only, like the words in the bar.
struct WaitingMessage: Identifiable, Equatable {
    let id: UUID
    let conversation: UUID
    let room: String                    // the mode it was typed in: never shown, edited or sent in a lower one
    var text: String
    var photos: [UIImage]
    var files: [FileToSend]
}

/// What History shows of a chat, without its messages. `words` is for Search. Kept in memory only.
struct ChatSummary: Identifiable, Equatable, Sendable {
    let id: UUID
    let title: String
    let updated: Date
    let pinned: Bool
    let archived: Bool
    let unread: Bool
    let detail: String?
    let asked: Date?            // a skill question still without an answer
    let words: String
    let mode: String?
    let role: RoleTag?
    let later: RoleLater?
    let last: Date              // its last message

    init(_ c: Conversation) {
        id = c.id
        later = c.later
        last = c.messages.last?.date ?? c.updated
        role = c.role
        mode = c.mode
        title = c.title
        updated = c.updated
        pinned = c.pinned == true
        archived = c.archived == true
        unread = c.unread == true
        words = c.messages.map(\.text).joined(separator: "\n")
        let question = c.messages.last(where: { $0.skill != nil })
        asked = question?.skill?.answered == nil ? question?.date : nil
        if let m = c.messages.last(where: { !$0.text.isEmpty || $0.image != nil || $0.video != nil || $0.file != nil }) {
            let line = ReplyText.plain(String(m.text.prefix(200))).replacingOccurrences(of: "\n", with: " ")
            detail = !line.isEmpty ? line : m.video != nil ? "Video" : m.image != nil ? "Picture" : "File"
        } else {
            detail = nil
        }
    }
}

/// A chat as plain words for the share sheet, read only when it is really shared.
struct ChatWords: Transferable {
    let id: UUID
    var text: String {
        guard let chat = History.peek(id) else { return "" }
        let name = chat.role?.name ?? "Fixer"
        return chat.messages.filter { !$0.text.isEmpty && $0.error != true }.map { m -> String in
            if m.role == .me { return "Me: " + m.text }
            return m.person == true ? name + ": " + m.text : "Fixer: " + ReplyText.plain(m.text)
        }.joined(separator: "\n\n")
    }
    static var transferRepresentation: some TransferRepresentation {
        ProxyRepresentation(exporting: { (item: ChatWords) -> String in item.text })
    }
}

/// Conversations saved on the phone: Application Support/Conversations/<id>/conversation.json + images.
/// Everything in there is sealed (SealedFiles): readable with no prompt for what this run wrote or opened, and for
/// the rest only after the Library's Face ID unlock.
enum History {
    static var root: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Conversations", isDirectory: true)
    }
    static func folder(_ id: UUID) -> URL { root.appendingPathComponent(id.uuidString, isDirectory: true) }

    private static let conversationName = "conversation.json"
    /// Results that arrived for a conversation that was sealed and locked at that moment: a sealed list of messages
    /// beside conversation.json, folded in (and deleted) the next time the conversation can be read.
    private static let pendingPrefix = "pending-"
    /// Serialises conversation.json writes with the launch upgrade of older plain files, so the upgrade can never
    /// put an older copy back over a newer save.
    private static let fileLock = NSLock()
    private static var activeID: UUID?          // the open conversation (guarded by fileLock)
    /// Decoded pictures, limited by their size in memory.
    private static let imageCache: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.totalCostLimit = 96 * 1024 * 1024
        return c
    }()
    /// Width over height of the pictures seen this run.
    private static let shapes = NSCache<NSString, NSNumber>()

    /// Guards `round` and `rowsKept`.
    private static let stateLock = NSLock()
    private static var round = 0                // bumped by dropCaches: what was read before it is not remembered after

    /// Pictures whose sealed file is still being written: read from here until then. The lock is held while a file is
    /// written, so deleting a chat can never be followed by a late write.
    private static let arrivingLock = NSLock()
    private static var arriving: [String: UIImage] = [:]

    private static func arrivingPicture(_ url: URL) -> UIImage? { arrivingLock.withLock { arriving[url.path] } }

    private static func dropArriving(under dir: URL) {
        let folder = dir.path + "/"
        arrivingLock.withLock { arriving = arriving.filter { !$0.key.hasPrefix(folder) } }
    }

    private static func remember(_ ui: UIImage, _ key: NSString, since began: Int) {
        let cost = Int(ui.size.width * ui.scale * ui.size.height * ui.scale) * 4
        stateLock.withLock {
            if began == round { imageCache.setObject(ui, forKey: key, cost: cost) }
        }
    }

    private static func conversationFile(_ id: UUID) -> URL { folder(id).appendingPathComponent(conversationName) }

    private static func contents(of dir: URL) -> [URL] {
        (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
    }

    private static func isPending(_ url: URL) -> Bool {
        url.lastPathComponent.hasPrefix(pendingPrefix) && url.pathExtension.lowercased() == "json"
    }

    /// Drops decoded pictures held in memory (the app is leaving the screen, or files were deleted).
    static func dropCaches() {
        stateLock.withLock {
            round += 1
            imageCache.removeAllObjects()
            rowsKept = [:]
        }
    }

    private struct RowKept { let changed: Date; let size: Int; let row: ChatSummary }
    private static var rowsKept: [UUID: RowKept] = [:]          // guarded by stateLock

    /// One chat as it is on disk; nothing is folded in or written.
    static func peek(_ id: UUID) -> Conversation? {
        guard let data = SealedFiles.read(conversationFile(id)) else { return nil }
        return try? JSONDecoder().decode(Conversation.self, from: data)
    }

    /// Every chat's row, newest first, how many are locked, and which have results waiting to be folded in. Only files that
    /// changed are read again. Reads and decrypts: call it off the main thread. It writes nothing, so it can't undo a save.
    static func summaries() -> (rows: [ChatSummary], locked: Int, waiting: [UUID]) {
        let began = stateLock.withLock { round }
        var rows: [ChatSummary] = []
        var waiting: [UUID] = []
        var locked = 0
        for dir in contents(of: root) {
            guard let id = UUID(uuidString: dir.lastPathComponent) else { continue }
            let url = conversationFile(id)
            guard let v = try? url.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey]),
                  let changed = v.contentModificationDate, let size = v.fileSize else { continue }
            if SealedFiles.isLocked(url) {                  // always asked: a row read before the lock must not be shown after it
                locked += 1
                stateLock.withLock { rowsKept[id] = nil }
                continue
            }
            if contents(of: dir).contains(where: isPending) { waiting.append(id) }
            if let hit = stateLock.withLock({ rowsKept[id] }), hit.changed == changed, hit.size == size {
                rows.append(hit.row)
                continue
            }
            guard let c = peek(id) else { continue }
            let row = ChatSummary(c)
            rows.append(row)
            stateLock.withLock { if began == round { rowsKept[id] = RowKept(changed: changed, size: size, row: row) } }
        }
        return (rows.sorted { $0.updated > $1.updated }, locked, waiting)
    }

    @discardableResult
    static func save(_ chat: Conversation) -> Bool {
        guard !chat.messages.isEmpty else { return false }
        var c = chat
        for i in c.messages.indices where c.messages[i].aspect == nil {
            guard let name = c.messages[i].image,
                  let known = shapes.object(forKey: folder(c.id).appendingPathComponent(name).path as NSString) else { continue }
            c.messages[i].aspect = known.doubleValue
        }
        guard let data = try? JSONEncoder().encode(c) else { return false }
        return fileLock.withLock { SealedFiles.write(data, to: conversationFile(c.id)) }
    }

    /// One saved conversation by id (11-17: a result that arrives for a chat that isn't the open one goes into its file).
    /// nil when it is gone, or sealed and locked (`isLocked`).
    static func load(_ id: UUID) -> Conversation? {
        guard let data = SealedFiles.read(conversationFile(id)),
              let c = try? JSONDecoder().decode(Conversation.self, from: data) else { return nil }
        return merged(c, in: folder(id))
    }

    /// True when the conversation is there but sealed and not readable until the owner unlocks.
    static func isLocked(_ id: UUID) -> Bool { SealedFiles.isLocked(conversationFile(id)) }

    /// True when any file of the conversation (its pictures, videos, pending results) is sealed and not readable now.
    static func hasLockedFiles(_ id: UUID) -> Bool {
        contents(of: folder(id)).contains { SealedFiles.isLocked($0) }
    }

    /// A result for a conversation that isn't open can be filed: it is readable, or sealed and locked (then it goes
    /// into a pending file). False when the conversation is gone.
    static func canReceive(_ id: UUID) -> Bool { isLocked(id) || load(id) != nil }

    /// Files a message for a conversation that can't be read right now: a sealed side file in its folder.
    @discardableResult
    static func addPending(_ m: Message, to id: UUID) -> Bool {
        guard let data = try? JSONEncoder().encode([m]) else { return false }
        return SealedFiles.write(data, to: folder(id).appendingPathComponent(pendingPrefix + UUID().uuidString + ".json"))
    }

    /// `c` with its pending results folded in (by date) and saved; the pending files go only after that save worked.
    /// A pending file that can't be read or decoded is left where it is.
    private static func merged(_ c: Conversation, in dir: URL) -> Conversation {
        let files = contents(of: dir).filter(isPending).sorted { $0.lastPathComponent < $1.lastPathComponent }
        guard !files.isEmpty else { return c }
        var out = c
        var known = Set(out.messages.map { $0.id })
        var taken: [URL] = []
        for url in files {
            guard let data = SealedFiles.read(url),
                  let arrived = try? JSONDecoder().decode([Message].self, from: data) else { continue }
            for m in arrived {
                if !known.insert(m.id).inserted {           // the end of an answer whose bubble was waiting for it
                    guard let i = out.messages.firstIndex(where: { $0.id == m.id }) else { continue }
                    var now = m
                    now.date = out.messages[i].date
                    if now.text.isEmpty { now.text = out.messages[i].text }
                    now.steps = now.steps ?? out.messages[i].steps
                    now.workSeconds = now.workSeconds ?? out.messages[i].workSeconds
                    out.messages[i] = now
                    continue
                }
                let at = out.messages.firstIndex { $0.date > m.date } ?? out.messages.count
                out.messages.insert(m, at: at)
            }
            taken.append(url)
        }
        guard !taken.isEmpty else { return c }
        out.unread = true
        if let newest = out.messages.map({ $0.date }).max() { out.updated = max(out.updated, newest) }
        if save(out) {
            for url in taken {
                try? FileManager.default.removeItem(at: url)
                SealedFiles.forget(url)
            }
        }
        return out
    }

    /// Called when a conversation is opened: files an older build wrote in the clear are sealed now with their key
    /// kept, then every key in the folder is kept, so the conversation on screen stays readable after the Library
    /// locks (switching to another app and back).
    static func keepOpen(_ id: UUID) {
        let dir = folder(id)
        fileLock.withLock { activeID = id }
        for url in contents(of: dir) where !SealedFiles.isSealed(url) {
            sealOlder(url, keepKey: true)
        }
        SealedFiles.keep(folder: dir)
    }

    /// Launch migration: seals every file an older build wrote in the clear. Never deletes anything; a file that
    /// appears or disappears meanwhile is simply skipped. The open conversation's folder is left to `keepOpen`.
    static func sealLegacy() {
        guard let walk = FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.isRegularFileKey]) else { return }
        for case let url as URL in walk {
            guard (try? url.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true else { continue }
            let open = fileLock.withLock { activeID }
            if let open, url.deletingLastPathComponent().lastPathComponent == open.uuidString { continue }
            if !SealedFiles.isSealed(url) { sealOlder(url, keepKey: false) }
        }
    }

    /// Seals one older plain file. Only the small JSON files are done under `fileLock` (a save rewrites those, and the
    /// upgrade must not put an older copy back); pictures and videos are never rewritten, so sealing a large one
    /// doesn't hold up a save on the main thread.
    private static func sealOlder(_ url: URL, keepKey: Bool) {
        if url.pathExtension.lowercased() == "json" {
            fileLock.withLock { _ = SealedFiles.seal(inPlace: url, keepKey: keepKey) }
        } else {
            SealedFiles.seal(inPlace: url, keepKey: keepKey)
        }
    }

    static func delete(_ id: UUID) {
        let dir = folder(id)
        dropArriving(under: dir)
        for url in contents(of: dir) { SealedFiles.removeTempCopy(of: url); SealedFiles.forget(url) }
        try? FileManager.default.removeItem(at: dir)
        dropCaches()
    }
    static func deleteAll() { dropArriving(under: root); try? FileManager.default.removeItem(at: root); dropCaches() }

    static let pictureTypes: Set<String> = ["jpg", "jpeg", "png", "heic", "heif", "webp", "gif"]
    static let videoTypes: Set<String> = ["mp4", "mov", "m4v"]

    /// What Clear everything will delete: conversations, pictures and videos (made and added), and their size.
    struct Inventory: Equatable { var conversations = 0, pictures = 0, videos = 0, other = 0; var bytes: Int64 = 0
        var isEmpty: Bool { conversations + pictures + videos + other == 0 } }

    static func inventory() -> Inventory {
        var inv = Inventory()
        let fm = FileManager.default
        inv.conversations = ((try? fm.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []).count
        let keys: [URLResourceKey] = [.isRegularFileKey, .fileSizeKey]
        guard let walk = fm.enumerator(at: root, includingPropertiesForKeys: keys) else { return inv }
        for case let url as URL in walk {
            guard let v = try? url.resourceValues(forKeys: Set(keys)), v.isRegularFile == true else { continue }
            inv.bytes += Int64(v.fileSize ?? 0)
            let ext = url.pathExtension.lowercased()
            if pictureTypes.contains(ext) { inv.pictures += 1 }
            else if videoTypes.contains(ext) { inv.videos += 1 }
            else if url.lastPathComponent != conversationName, !isPending(url) { inv.other += 1 }   // pending results are part of their conversation
        }
        return inv
    }

    /// Deletes every file with one of `types` in every conversation; returns how many went.
    @discardableResult
    static func deleteFiles(_ types: Set<String>) -> Int {
        let fm = FileManager.default
        if types == pictureTypes { dropArriving(under: root) }
        guard let walk = fm.enumerator(at: root, includingPropertiesForKeys: nil) else { return 0 }
        var n = 0
        for case let url as URL in walk where types.contains(url.pathExtension.lowercased()) {
            if (try? fm.removeItem(at: url)) != nil { SealedFiles.forget(url); n += 1 }
        }
        dropCaches()
        return n
    }

    /// Temporary files left (picked photos, shared videos), not counting a model download in progress.
    static var scratchLeft: Int {
        let fm = FileManager.default
        return ((try? fm.contentsOfDirectory(at: fm.temporaryDirectory, includingPropertiesForKeys: nil)) ?? [])
            .filter { !$0.lastPathComponent.hasPrefix("CFNetworkDownload") }.count
    }

    /// Everything else a conversation can leave behind on the phone: temporary files (picked photos, shared videos),
    /// the URL cache, and iOS's app-switcher screenshots of the last screen. Leaves models, settings and any model
    /// download in progress alone. Photos already saved to the Photos library are the owner's and aren't touched.
    static func wipeScratch() {
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory
        for item in (try? fm.contentsOfDirectory(at: tmp, includingPropertiesForKeys: nil)) ?? []
        where !item.lastPathComponent.hasPrefix("CFNetworkDownload") {
            try? fm.removeItem(at: item)
        }
        URLCache.shared.removeAllCachedResponses()
        let library = fm.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        try? fm.removeItem(at: library.appendingPathComponent("SplashBoard", isDirectory: true))
    }

    /// True when nothing of any conversation is left on disk.
    static var isEmpty: Bool {
        ((try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []).isEmpty
    }

    /// Its name at once; the picture is encoded, sealed and written off the main thread, and read from memory until
    /// that write has worked. iOS is asked for the time to finish it if Fixer is left meanwhile.
    @MainActor
    static func store(_ image: UIImage, in id: UUID) -> String? {
        let alpha = image.cgImage.map { ![.none, .noneSkipLast, .noneSkipFirst].contains($0.alphaInfo) } ?? false
        let name = UUID().uuidString + (alpha ? ".png" : ".jpg")
        let url = folder(id).appendingPathComponent(name)
        if image.size.height > 0 {
            shapes.setObject(NSNumber(value: Double(image.size.width / image.size.height)), forKey: url.path as NSString)
        }
        arrivingLock.withLock { arriving[url.path] = image }
        let app = UIApplication.shared
        let box = Desktop.BackgroundTaskBox()
        box.id = app.beginBackgroundTask(withName: "fixer.store") { Task { @MainActor in box.end() } }
        Task.detached(priority: .userInitiated) {
            var data: Data?
            var wait: UInt64 = 1
            // A failed encode or write (a full phone) is tried again, ever less often, until it works or is deleted.
            while !finishStoring(image, alpha: alpha, at: url, data: &data) {
                if wait >= 8 { await box.end() }
                try? await Task.sleep(nanoseconds: wait * 1_000_000_000)
                wait = min(wait * 2, 60)
            }
            await box.end()
        }
        return name
    }

    /// True when nothing is left to do: the file is written, or its chat or pictures were deleted meanwhile.
    private static func finishStoring(_ image: UIImage, alpha: Bool, at url: URL, data: inout Data?) -> Bool {
        if arrivingPicture(url) == nil { return true }
        if data == nil { data = alpha ? image.pngData() : image.jpegData(compressionQuality: 0.92) }
        guard let sealed = data else { return false }
        return arrivingLock.withLock {
            guard arriving[url.path] != nil else { return true }
            guard SealedFiles.write(sealed, to: url) else { return false }
            arriving[url.path] = nil
            return true
        }
    }

    /// True while a picture's file is still to be written: what is read for it then is the picture as it was handed in.
    static func isArriving(_ name: String, in id: UUID) -> Bool {
        arrivingPicture(folder(id).appendingPathComponent(name)) != nil
    }

    /// 12-20: any other file (a video scan's report zip), sealed like the rest; shared through `playableVideo`'s copy.
    static func storeFile(_ data: Data, ext: String, in id: UUID) -> String? {
        let name = UUID().uuidString + "." + ext
        return SealedFiles.write(data, to: folder(id).appendingPathComponent(name)) ? name : nil
    }

    /// The words of a file `storeFile` sealed. nil when it can't be read right now. Reads a file: off the main thread.
    static func words(_ file: String, in id: UUID) -> String? {
        SealedFiles.read(folder(id).appendingPathComponent(file)).map { String(decoding: $0, as: UTF8.self) }
    }

    static func storeVideo(_ data: Data, in id: UUID) -> String? {
        let name = UUID().uuidString + ".mp4"
        return SealedFiles.write(data, to: folder(id).appendingPathComponent(name)) ? name : nil
    }

    /// A readable copy of any file under its own name, to open or share. Removed like the playable copies below.
    static func namedFile(_ file: String, as name: String, in id: UUID) -> URL? {
        SealedFiles.namedCopy(of: folder(id).appendingPathComponent(file), as: name)
    }

    /// A playable (decrypted, temporary) copy of a conversation's video, for a player or a thumbnail. The copy is
    /// deleted when the Library locks (the app goes to the background) and at launch, so never hold on to the URL:
    /// ask again when the view appears and when the app becomes active. nil when the video can't be read right now.
    static func playableVideo(_ name: String, in id: UUID) -> URL? {
        SealedFiles.tempCopy(of: folder(id).appendingPathComponent(name))
    }

    /// The small copy if it is in memory now. Never reads a file.
    static func cachedPreview(_ name: String, in id: UUID, side: Int = 1280) -> UIImage? {
        imageCache.object(forKey: "\(folder(id).appendingPathComponent(name).path)#\(side)" as NSString)
    }

    /// A picture at the size the chat shows it, ready to draw. Reads, decrypts and decodes: call it off the main thread.
    static func preview(_ name: String, in id: UUID, side: Int = 1280) -> UIImage? {
        let url = folder(id).appendingPathComponent(name)
        let key = "\(url.path)#\(side)" as NSString
        if let hit = imageCache.object(forKey: key) { return hit }
        let began = stateLock.withLock { round }
        var small: UIImage?
        if let whole = arrivingPicture(url) {
            let k = min(1, CGFloat(side) / max(whole.size.width, whole.size.height, 1))
            small = whole.preparingThumbnail(of: CGSize(width: max(1, whole.size.width * k),
                                                        height: max(1, whole.size.height * k)))
        } else if let data = SealedFiles.read(url), let source = CGImageSourceCreateWithData(data as CFData, nil) {
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: true, kCGImageSourceThumbnailMaxPixelSize: side]
            if let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) {
                small = UIImage(cgImage: cg)
            }
        }
        guard let small else { return nil }
        remember(small, key, since: began)
        return small
    }

    /// Width over height, from the file's own head: no decoding. Asked for once per picture; `save` keeps it.
    static func aspect(_ name: String, in id: UUID) -> Double? {
        let url = folder(id).appendingPathComponent(name)
        let key = url.path as NSString
        if let known = shapes.object(forKey: key) { return known.doubleValue }
        var ratio: Double?
        if let ui = arrivingPicture(url) {
            if ui.size.height > 0 { ratio = Double(ui.size.width / ui.size.height) }
        } else if let data = SealedFiles.read(url), let source = CGImageSourceCreateWithData(data as CFData, nil),
                  let p = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
                  let w = (p[kCGImagePropertyPixelWidth] as? NSNumber)?.doubleValue,
                  let h = (p[kCGImagePropertyPixelHeight] as? NSNumber)?.doubleValue, w > 0, h > 0 {
            let turned = ((p[kCGImagePropertyOrientation] as? NSNumber)?.intValue ?? 1) >= 5
            ratio = turned ? h / w : w / h
        }
        if let ratio { shapes.setObject(NSNumber(value: ratio), forKey: key) }
        return ratio
    }

    /// The picture itself, full size: for the viewer, copying, sharing and editing.
    static func image(_ name: String, in id: UUID) -> UIImage? {
        let url = folder(id).appendingPathComponent(name)
        let key = url.path as NSString
        if let hit = imageCache.object(forKey: key) { return hit }
        if let new = arrivingPicture(url) { return new }
        let began = stateLock.withLock { round }
        guard let data = SealedFiles.read(url), let ui = UIImage(data: data) else { return nil }
        remember(ui, key, since: began)
        return ui
    }

    static func whole(_ name: String, in id: UUID) async -> UIImage? {
        await Task.detached(priority: .userInitiated) { image(name, in: id) }.value
    }
}

/// Words that arrive in many small pieces, drawn at most about twelve times a second. The last piece is never left waiting.
@MainActor
private final class PacedText {
    private(set) var text = ""
    private var drawn = Date.distantPast
    private var undrawn = false
    private var later: Task<Void, Never>?
    private let draw: (String) -> Void

    init(_ draw: @escaping (String) -> Void) { self.draw = draw }

    func add(_ more: String) {
        text += more
        undrawn = true
        guard later == nil else { return }
        let wait = min(0.08, 0.08 - Date().timeIntervalSince(drawn))
        if wait <= 0 { show(); return }
        later = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            guard !Task.isCancelled, let self else { return }
            self.later = nil
            self.show()
        }
    }

    /// What came so far no longer counts.
    func startOver() {
        later?.cancel()
        later = nil
        text = ""
        undrawn = false
    }

    /// The stream is over: what has not been drawn is drawn now, and nothing comes after it.
    func finish() {
        later?.cancel()
        later = nil
        show()
    }

    private func show() {
        guard undrawn else { return }
        undrawn = false
        drawn = Date()
        draw(text)
    }
}

/// The stretch of reasoning being heard now, and whether the computer tells its steps itself.
@MainActor
private final class StepEar {
    var told = false
    var mind: PacedText?
}

/// The one conversation on screen: messages, the photo being worked on (with paint mask and undo), and the brain.
@MainActor
final class Chat: ObservableObject {
    @Published private(set) var conversation = Conversation()
    @Published private(set) var photo: UIImage? { didSet { photoFile = nil; photoExact = false } }
    /// The sealed file of `photo` in this chat, set right after `photo`; nil when it has none.
    private var photoFile: String?
    /// True when reading `photoFile` again gives the very pixels of `photo`. A picture saved as a JPEG from memory
    /// does not: only one that was itself read from its file does. Set right after `photoFile`.
    private var photoExact = false
    /// 12-23: photos 2 and up of the message that brought the working photo: an edit can take something from them.
    @Published private(set) var otherPhotos: [UIImage] = []
    /// One step back, with the picture kept whole. The newest step holds it decoded. An older one reads it from its
    /// sealed file when that file is exact, and otherwise holds it packed without loss, in memory only.
    struct UndoStep {
        let id = UUID()
        let file: String?
        let exact: Bool
        var image: UIImage?
        var packed: Data? = nil
    }
    @Published private(set) var undoStack: [UndoStep] = []
    @Published var strokes: [Stroke] = [] { didSet { refreshMask() } }
    @Published var pickedMask: CGImage? { didSet { refreshMask() } }
    @Published var busy: String? {
        didSet {
            // 12-25: while an answer is on its way the screen stays on. A chat model that has to load takes a minute or
            // two; the screen locked meanwhile, iOS cut the line, and the chat sat on "Thinking" with nothing coming.
            if (busy == nil) != (oldValue == nil) { ScreenOn.hold("chat", busy != nil) }
            if busy == nil, oldValue != nil { scheduleNext() }
        }
    }
    @Published var progress: Double?
    /// 12-20: a video scan in progress (drawn by ScanCard), and the checklist when "Let me pick the videos" is on.
    /// The scan runs in a task of its own (`scanTask`), beside the chat: `busy` and `task` belong to the chat's reply
    /// only, so a message can be sent while it runs, and the brain can steer it (`controlScan`). One scan at a time.
    @Published var scanLive: ScanLive?
    private var plainPrompt: String?       // 12-23: this turn's words for the computer's agent (no tool text)
    private var filesNow: [FileToSend] = []      // 12-23: the files that go with this message
    private var messageNow: UUID?          // the message this turn answers; nil for the app's own follow-ups
    private var photoAdded = false         // this message came with a photo, or with an area painted on the open one
    private var photoOwn = false           // the photo that goes with this message is one of mine, unchanged
    private var agentTurn = false          // the computer's agent is answering this turn
    @Published var scanChoice: ScanChoice?
    private var scanJobID: String?
    private var scanTask: Task<Void, Never>?
    private var scanRun: UUID?             // which run `scanLive` belongs to (an ended run must not clear a newer one)
    @Published var notice: String?
    @Published var pendingPlan: Plan? {
        didSet {
            guard pendingPlan == nil else { return }
            pendingPlanChat = nil
            pendingPlanAnswer = nil
            scheduleNext()
        }
    }
    private(set) var pendingPlanChat: UUID?      // the chat whose question card this is
    private(set) var pendingPlanAnswer: UUID?    // the answer that asked for it
    @Published private(set) var waiting: [WaitingMessage] = []
    @Published private(set) var held: Set<UUID> = []       // chats whose waiting messages stay until Send All
    @Published private(set) var live: LiveWork?            // the turn being worked on now
    private var carryPending = 0                           // looks at a finished picture that haven't started yet
    // Counters that drive haptics (each bump is one buzz).
    @Published private(set) var doneCount = 0
    @Published private(set) var errorCount = 0
    @Published private(set) var sendCount = 0

    private(set) var mask: CGImage?
    private var photoLibraryID: UUID?      // the Library copy of the photo being worked on (the parent of what comes next)
    private var task: Task<Void, Never>?
    private var computerReply: ReplyHold?  // the reply being heard from the computer now
    private var following: [Following] = []      // replies being collected after this phone had stopped listening
    private var followed: Following?       // the one of them the open chat shows as it comes
    private var sendGen = 0                // which send() is the latest (a stopped one must not touch busy)
    private let working = "Working…"       // until the computer says what it is doing

    /// Computer work this chat started (11-17): runs in the background, so the conversation stays usable meanwhile.
    struct Job: Identifiable, Equatable {
        let id = UUID()
        let conversation: UUID
        let slot: String
        var mode: String                    // the chat's mode, also after it went up: its result is filed there
        var title: String
        var status = "Starting…"
        var progress: Double?
        var pcID: String?
        var base: UIImage? = nil            // the photo it works on (nil for a new picture)
        var preview: UIImage? = nil         // the half-drawn picture, when the computer sends one
        let started = Date()
        var answer: UUID? = nil             // the answer that started it: its time and step go there
        var sound = false                   // it makes a voice: its card has no place for a picture
        var kind = ""                       // "work": it goes on by itself and has a card of its own
        var work: WorkCard? = nil           // how that work stands
        var photo: String? = nil            // a character's photo: a quiet place in the chat, no card
    }
    @Published private(set) var jobs: [Job] = []
    @Published private(set) var pace: RolePace?          // a character's answer that comes part by part
    @Published private(set) var phoneWork = false {     // the phone itself is drawing (computer unreachable)
        didSet { if oldValue, !phoneWork { scheduleNext() } }
    }
    private var jobsStarted: [UUID: Int] = [:]           // per conversation, so a waiting follow-up knows of newer work
    @Published private(set) var landed = 0               // counts up when words arrive in a chat that isn't open
    private var collecting = false                       // what characters wrote first is being fetched
    private var carryScene: Onscreen?                    // what was on screen when the picture being looked at was done
    private var jobTasks: [UUID: Task<Void, Never>] = [:]
    /// Thinking has finished and the phone isn't drawing: a new message may go.
    var canSend: Bool { busy == nil && !phoneWork }

    init() {
        room = Modes.shared.room
        conversation.mode = room
        Desktop.shared.finishDeletes()
        roomWatch = Modes.shared.moved.sink { [weak self] next in self?.enter(next) }
        JobInbox.shared.toChat = { [weak self] conv, job, kind, words, said, frames in
            Task { await self?.adopt(conv, job: job, kind: kind, words: words, said: said, frames: frames) }
        }
        JobInbox.shared.follow = { [weak self] conv, kind, id, label, said in
            if kind != "chat" { self?.followHunt(id, kind: kind, label: label, in: conv, said: said) }
            else { self?.finishReply(id, in: conv, said: said) }
        }
        // 12-25: iOS closes Fixer when it has been away for a while, and it then opened on an empty new chat: the
        // thread he was in was gone from the screen. The chat that was open comes back, once its files can be read
        // (after Face ID). New Chat and deleting it are the ways out of a thread, not time.
        reopenWatch = LibraryStore.shared.$state.sink { [weak self] state in
            switch state {
            case .unlocked, .unavailable: Task { @MainActor in self?.reopenLast(); self?.collectTexts() }
            case .locked, .unlocking: break
            }
        }
    }

    private var reopenWatch: AnyCancellable?
    private static let lastOpenKey = "chat.lastOpen"
    private static let openKey = "chat.lastOpenBy"                  // a mode's key -> its open chat
    private static let roleKey = "chat.lastRoleBy"                  // the same for the Roleplay tab

    /// The mode on screen. The open chat belongs to it, or to a lower one and is only shown here (`onlyShown`).
    private var room = Modes.defaultRoom
    private var roomWatch: AnyCancellable?
    private var reopenOwed = true                                   // this mode's open chat still has to come back
    private var heldChoice: (room: String, choice: ScanChoice)?     // a checklist that came while another mode was shown
    /// The last change of mode left the open chat on screen (the words in the bar go with it).
    private(set) var wentUp = false
    /// How often the open chat has moved up with a send (the bar's words went with it).
    private(set) var movedUp = 0
    /// Counts sends refused because the mode on screen is no longer higher than the shown chat's (`maySend`).
    @Published private(set) var sentBack = 0
    /// The open chat is a lower mode's, shown here until something is sent from it. Nothing of it has moved.
    private var onlyShown: Bool { (conversation.mode ?? Modes.defaultRoom) != room }
    /// Nothing typed now may be written into the open chat without a send (Rename).
    var shownOnly: Bool { onlyShown }

    private func fresh() -> Conversation {
        var c = Conversation()
        c.mode = room
        return c
    }

    /// The app's mode changed. To a more sensitive one the open chat stays on screen, still its own mode's: it moves up only
    /// when something is sent from it (`moveUp`). Otherwise it stays in the mode it belongs to, and this mode's own open chat
    /// takes its place.
    private func enter(_ next: String) {
        guard next != room else { return }
        Speaker.shared.stop()          // also when the chat stays on screen
        wentUp = staysOpen(for: next)
        if wentUp { keepShowing(in: next) } else { park(in: next) }
    }

    private func park(in next: String) {
        if let choice = scanChoice {
            let at = choice.conversation == conversation.id ? conversation.mode ?? Modes.defaultRoom : room
            heldChoice = (room: at, choice: choice)
        }
        leave(keepReply: true)
        notice = nil
        room = next
        conversation = fresh()
        reopenOwed = true
        reopenLast()
        Task { await JobInbox.shared.sweep() }        // a reply left running is followed again, into its own chat
        showHeldChoice()
    }

    /// Something of the mode on screen is about to be put into the chat with nothing sent: a lower chat only shown here is
    /// left in its own mode, and this mode's chat takes its place.
    func leaveShown() {
        if onlyShown || inRole { park(in: room) }           // nor into a character's chat
    }

    private func showHeldChoice() {
        guard scanChoice == nil, let held = heldChoice, held.room == room else { return }
        heldChoice = nil
        scanChoice = held.choice
    }

    /// The open chat stays on screen: back in its own mode, or a pick that goes up. Not one that is empty or locked. Up is
    /// never down or sideways, not when only the list of modes changed, and not when the computer couldn't follow.
    private func staysOpen(for next: String) -> Bool {
        let modes = Modes.shared
        guard !conversation.messages.isEmpty, AppLock.shared.hiddenChat != conversation.id else { return false }
        let own = conversation.mode ?? Modes.defaultRoom
        if next == own { return true }
        guard modes.picking, Desktop.shared.link == nil || Desktop.takesModeUp else { return false }
        let to = modes.mode(in: next)
        return Self.higher(to, than: modes.mode(in: room)) && Self.higher(to, than: modes.mode(in: own))
    }

    private static func higher(_ to: AppMode, than from: AppMode) -> Bool {
        to.level > from.level && (to.adult || !from.adult)      // a Default marked 18+ never goes into a plain mode
    }

    private func keepShowing(in next: String) {
        if let choice = scanChoice, let asked = choice.conversation, asked != conversation.id {      // another chat's: it stays there
            heldChoice = (room: room, choice: choice)
            scanChoice = nil
        }
        holdLine(conversation.id)          // what waits doesn't go by itself after a change of mode
        room = next
        reopenOwed = false
        showHeldChoice()
    }

    /// Asked just before anything is sent. A mode's 18+ mark can change while a lower chat is shown: if the mode on screen
    /// is no longer higher, the chat is left in its own mode, this mode's chat takes its place and nothing is sent.
    func maySend() -> Bool {
        guard onlyShown else { return true }
        let modes = Modes.shared
        if Self.higher(modes.mode(in: room), than: modes.mode(in: conversation.mode ?? Modes.defaultRoom)) { return true }
        park(in: room)
        sentBack += 1
        return false
    }

    /// Something is sent from the open chat: a lower one shown here belongs to this mode from here on, with everything of it.
    /// False: nothing may be sent (`maySend`).
    private func moveUp() -> Bool {
        guard maySend() else { return false }
        guard onlyShown else { return true }
        movedUp += 1
        let id = conversation.id
        let next = room
        if heldChoice?.choice.conversation == id { heldChoice?.room = next }
        conversation.rooms = (conversation.rooms ?? []) + [conversation.mode ?? Modes.defaultRoom]
        conversation.mode = next
        RaisedChats.set(id, next)
        save()
        for i in jobs.indices where jobs[i].conversation == id { jobs[i].mode = next }
        if scanLive?.conversation == id { scanLive?.mode = next }
        LibraryStore.shared.show()
        showHeldChoice()
        return true
    }

    /// The mode a job asks in: its chat's, which may have gone up since the job began.
    func home(of job: JobContext) -> AppMode {
        Modes.shared.mode(in: jobs.first { $0.id == job.id }?.mode ?? job.mode.room)
    }

    /// The mode a chat belongs to. One that can't be read now is known from its running job, or from what the computer said.
    private func roomOf(_ conv: UUID, said: String? = nil, job: String? = nil) -> String {
        if conv == conversation.id { return conversation.mode ?? Modes.defaultRoom }
        if let c = History.peek(conv) { return c.mode ?? Modes.defaultRoom }
        return RaisedChats.room(conv) ?? jobs.first { $0.conversation == conv }?.mode ?? said ?? job.flatMap { JobRooms.room($0) } ?? Modes.defaultRoom
    }

    /// The modes a chat was in before its present one, as far as it can be read now.
    private func roomsBefore(_ conv: UUID) -> [String] {
        (conv == conversation.id ? conversation.rooms : History.peek(conv)?.rooms) ?? []
    }

    /// The chat is still there: a result for a deleted one must not make its folder again.
    private func exists(_ conv: UUID) -> Bool { conv == conversation.id || History.canReceive(conv) }

    /// Ends the open chat's reply and saves it. One hidden by the lock stays locked: the save must not leave its key behind.
    /// `keepReply`: a mode change ends only the listening. The computer finishes the reply and it is collected into
    /// this chat; Stop, New Chat and opening another chat still stop it.
    private func closeOpen(keepReply: Bool = false) {
        holdLine(conversation.id)
        letGo()                                       // a reply being collected goes on into its chat
        if keepReply, let hold = computerReply {
            hold.leave()                              // before the task is cancelled, which is what stops the reply
            computerReply = nil
            finishWork()
            // not in line yet: its bubble can't be found again, so the reply will come as a new one
            if !hold.queued { dropIfEmpty(hold.message) }
        } else {
            finishWork(stopped: true)  // an answer cut by leaving the chat says "Stopped", not an empty "Worked for"
        }
        stop()
        save()
        if AppLock.shared.hiddenChat == conversation.id { SealedFiles.forgetKept(under: History.folder(conversation.id)) }
    }

    private func leave(keepReply: Bool = false) {
        closeOpen(keepReply: keepReply)
        conversation = fresh()
        photo = nil
        otherPhotos = []
        photoLibraryID = nil
        undoStack = []
        clearMask()
    }

    /// Which thread to come back to in this mode: the open one when it has something in it, none after New Chat.
    private func rememberOpen() {
        let d = UserDefaults.standard
        let all = d.dictionary(forKey: Self.openKey) as? [String: String] ?? [:]
        let now = conversation.messages.isEmpty ? nil : conversation.id.uuidString
        let own = now == nil ? room : conversation.mode ?? Modes.defaultRoom      // a chat only shown here stays its own mode's
        let roles = d.dictionary(forKey: Self.roleKey) as? [String: String] ?? [:]
        var played = roles.filter { $0.value != now }
        var next = all.filter { $0.value != now }          // a chat that went up is no longer the lower mode's
        if inRole { played[own] = now } else { next[own] = now }
        if played != roles { d.set(played, forKey: Self.roleKey) }
        if next != all { d.set(next, forKey: Self.openKey) }
        if own == Modes.defaultRoom { d.removeObject(forKey: Self.lastOpenKey) }        // an older build's
    }

    private static func lastOpen(in room: String) -> UUID? {
        let d = UserDefaults.standard
        let mine = (d.dictionary(forKey: openKey) as? [String: String])?[room]
            ?? (room == Modes.defaultRoom ? d.string(forKey: lastOpenKey) : nil)
        return mine.flatMap { UUID(uuidString: $0) }
    }

    /// Only into an untouched new chat. Still locked: it comes once Face ID has been answered.
    private func reopenLast() {
        guard reopenOwed else { return }
        guard conversation.messages.isEmpty, busy == nil, !inRole, let id = Self.lastOpen(in: room) else {
            reopenOwed = false
            return
        }
        if History.isLocked(id) { return }
        reopenOwed = false
        guard let c = History.load(id), !c.messages.isEmpty, Modes.belongs(c.mode, to: room),
              c.role == nil || !Desktop.keepsRoles else { return }
        open(c)
    }

    var cgImage: CGImage? { photo.flatMap(ImageKit.cgImage) }

    /// 12-17: what is known about the picture being worked on: the words it was drawn from (its running description,
    /// "" when unknown) and whether it began as one of the owner's own photos (assumed, unless it was made from words).
    var photoInfo: PCChange {
        var known: Message?
        if let id = photoLibraryID { known = conversation.messages.last(where: { $0.libraryID == id }) }
        // After an undo: the message the picture first came with.
        if known == nil, let file = photoFile { known = conversation.messages.first(where: { $0.image == file }) }
        guard let m = known else { return PCChange(words: "", fromPhoto: true) }
        return PCChange(words: m.enhanced ?? "", fromPhoto: m.fromPhoto ?? true, maker: m.maker)
    }

    /// My newest photo in this chat (photo 1 of its message).
    private var myPhoto: Message? { conversation.messages.last(where: { $0.role == .me && $0.image != nil }) }

    /// The open picture is exactly one of my own photos.
    private var ownPhotoOpen: Bool {
        guard let file = photoFile else { return false }
        return conversation.messages.contains(where: { $0.role == .me && $0.image == file })
    }
    var messages: [Message] { conversation.messages }

    // MARK: conversations

    func newChat() {
        let away = onlyShown              // its reply was not stopped by looking from a higher mode, and isn't now
        leave(keepReply: away)
        rememberOpen()
        if away { Task { await JobInbox.shared.sweep() } }
    }

    /// Something is still being done for this chat.
    func isWorking(_ id: UUID) -> Bool {
        (conversation.id == id && busy != nil) || jobs.contains { $0.conversation == id } || scanLive?.conversation == id
    }

    /// Deletes a saved conversation, here and on the computer. If it is the open one, the in-memory copy goes too (without
    /// saving), so the next New chat or send can't write the deleted chat back.
    func deleteConversation(_ id: UUID) { deleteConversations([id]) }

    /// `known`: their mode, for chats that are only on the computer and can't say it here.
    func deleteConversations(_ ids: [UUID], in known: String? = nil) {
        guard !ids.isEmpty else { return }
        let owed = ids.map { (id: $0, rooms: roomsBefore($0) + [known ?? roomOf($0)]) }      // read before they go
        let gone = Set(ids)
        if let id = scanLive?.conversation, gone.contains(id) { stopScan() }   // 12-20: its scan has nowhere to put what it finds
        waiting.removeAll { gone.contains($0.conversation) }
        for id in ids { held.remove(id); RoleAlerts.drop(id) }
        if let id = pendingPlanChat, gone.contains(id) { pendingPlan = nil }
        for j in jobs where gone.contains(j.conversation) { cancelJob(j.id) }
        if gone.contains(conversation.id) {
            let played = inRole
            if phoneWork { stop() }
            stop()
            conversation = fresh()
            photo = nil
            otherPhotos = []
            photoLibraryID = nil
            undoStack = []
            clearMask()
            pendingPlan = nil
            if played {                         // the last ordinary chat comes back
                forgetRole()
                if let last = Self.lastOpen(in: room), !gone.contains(last) {
                    reopenOwed = true
                    reopenLast()
                }
            } else {
                rememberOpen()
            }
        }
        Desktop.shared.forgetChats(owed)          // owed first: a delete cut short finishes when Fixer opens
        for id in ids { History.delete(id) }
    }

    /// `keepReply`: the open chat's answer goes on into its own chat.
    func open(_ c: Conversation, keepReply: Bool = false) {
        History.keepOpen(c.id)        // keeps every key in its folder, so it stays readable after the Library re-locks
        let away = onlyShown || keepReply
        closeOpen(keepReply: away)
        if away { Task { await JobInbox.shared.sweep() } }
        conversation = c
        holdLine(c.id)          // Send All in a lower mode doesn't free what was typed in a higher one
        if c.unread == true {
            conversation.unread = nil
            History.save(conversation)         // without touching `updated`
        }
        otherPhotos = []
        undoStack = []
        clearMask()
        let last = c.messages.last(where: { $0.image != nil && $0.scan != true && $0.photo == nil })
        let unwritten = last?.image.map { History.isArriving($0, in: c.id) } ?? false
        let raw: UIImage? = last?.image.flatMap { History.image($0, in: c.id) }
        let huge = raw.map { max($0.size.width, $0.size.height) > 4096 } ?? false
        photo = huge ? raw : raw.map { ImageKit.upright($0) }
        photoFile = photo == nil ? nil : last?.image
        photoExact = photo != nil && !huge && !unwritten
        if huge, let raw {
            // an upscaled last picture must not freeze the opening: it is made smaller off the main thread
            let file = last?.image
            Task { [weak self] in
                let ready = await Task.detached(priority: .userInitiated) { ImageKit.upright(raw) }.value
                guard let self, self.photo === raw else { return }
                self.photo = ready
                self.photoFile = file
            }
        }
        photoLibraryID = c.messages.last(where: { $0.image != nil && $0.photo == nil })?.libraryID
        rememberOpen()
        for r in following { showFollowed(r) }
    }

    /// Clear everything, step 1: stops any running job and drops the conversation, photo, mask and undo history held
    /// in memory (replaced before the files go, so nothing saves the old conversation back). The other steps are
    /// run one by one by ClearEverythingView so each can be shown as it finishes.
    func wipeSession() {
        RoleAlerts.dropAll()
        waiting = []
        held = []
        stop()
        heldChoice = nil
        reopenOwed = false
        conversation = fresh()
        for key in [Self.openKey, Self.lastOpenKey, Self.roleKey] { UserDefaults.standard.removeObject(forKey: key) }   // every mode's
        photo = nil
        otherPhotos = []
        photoLibraryID = nil
        undoStack = []
        clearMask()
        pendingPlan = nil
        notice = nil
        for t in jobTasks.values { t.cancel() }          // the computer's side is erased by "forget" in Clear everything
        scanTask?.cancel()                               // 12-20: a running video scan goes the same way
        scanTask = nil
        scanRun = nil
        scanLive = nil
        scanJobID = nil
        jobTasks = [:]
        jobs = []
        phoneWork = false
    }

    func save() {
        guard !conversation.messages.isEmpty else { return }
        conversation.updated = Date()
        if conversation.named != true, conversation.title == "New chat",
           let first = conversation.messages.first(where: { $0.role == .me && !$0.text.isEmpty }) {
            conversation.title = String(first.text.prefix(48))
        }
        History.save(conversation)
        rememberOpen()
    }

    /// Fixer leaves the screen, and iOS may close it at any time: the open chat is saved as it stands.
    func keep() {
        guard !conversation.messages.isEmpty else { return }
        History.save(conversation)
        rememberOpen()
        if AppLock.shared.hiddenChat == conversation.id { SealedFiles.forgetKept(under: History.folder(conversation.id)) }
    }

    @discardableResult
    func append(_ m: Message) -> UUID {
        // A job stopped by "new chat" or "clear everything" can still finish (a PC video, an error message);
        // its result must not land in the next conversation.
        guard !Task.isCancelled else { return m.id }
        conversation.messages.append(m)
        return m.id
    }

    /// Pin, rename, archive and unread: the open chat in memory and saved, any other through its file. `updated` stays.
    func change(_ id: UUID, _ edit: (inout Conversation) -> Void) {
        if id == conversation.id {
            edit(&conversation)
            History.save(conversation)
            return
        }
        guard var c = History.load(id) else { return }
        edit(&c)
        History.save(c)
    }

    // MARK: waiting messages

    var waitingHere: [WaitingMessage] { waiting.filter { inLine($0) } }
    var isHeld: Bool { held.contains(conversation.id) }
    /// A message sent now would be answered now.
    var goesNow: Bool { canSend && (waitingHere.isEmpty || isHeld) }

    /// The open chat's, and typed in the mode on screen or a lower one.
    private func inLine(_ message: WaitingMessage) -> Bool {
        guard message.conversation == conversation.id else { return false }
        if message.room == room { return true }
        let modes = Modes.shared
        return Self.higher(modes.mode(in: room), than: modes.mode(in: message.room))
    }

    /// Lets the open chat's line go, unless some of it is out of sight here: that stays held.
    private func freeLine() {
        if !waiting.contains(where: { $0.conversation == conversation.id }) { held.remove(conversation.id) }
    }

    func enqueue(_ text: String, photos: [UIImage], files: [FileToSend], at index: Int? = nil) {
        let message = WaitingMessage(id: UUID(), conversation: conversation.id, room: room, text: text,
                                     photos: photos, files: files)
        let here = waiting.indices.filter { inLine(waiting[$0]) }
        if let index, index >= 0, index < here.count { waiting.insert(message, at: here[index]) }
        else { waiting.append(message) }
        scheduleNext()
    }

    /// The pencil: out of the line and back into the bar.
    func takeWaiting(_ id: UUID) -> (message: WaitingMessage, index: Int)? {
        guard let i = waiting.firstIndex(where: { $0.id == id }) else { return nil }
        let index = waitingHere.firstIndex(where: { $0.id == id }) ?? 0
        let message = waiting.remove(at: i)
        freeLine()
        return (message: message, index: index)
    }

    func removeWaiting(_ id: UUID) {
        waiting.removeAll { $0.id == id }
        freeLine()
    }

    /// The line goes on, one after another, in order.
    func sendAllWaiting() {
        held.remove(conversation.id)
        sendNextWaiting()
    }

    /// The bar's Stop. What waits stays until Send All.
    func stopHere() {
        let here = conversation.id
        holdLine(here)
        if let r = followed {
            r.stopped = true
            r.paint?.finish()
            finishWork(stopped: true)
            stop()
            if let place = r.place { dropIfEmpty(place) }
            save()
            let id = r.id
            StoppedReplies.add(id)
            Task { await Desktop.shared.stopReplies([id]) }
        } else if busy != nil {
            if let hold = computerReply, let id = JobInbox.reply(into: hold.message) { StoppedReplies.add(id) }
            finishWork(stopped: true)
            stop()
        } else if jobs.contains(where: { $0.conversation == here }) {
            for job in jobs where job.conversation == here { noteStopped(job) }
            stopThisChat()
        } else {
            stop()
        }
    }

    private func holdLine(_ id: UUID) {
        if waiting.contains(where: { $0.conversation == id }) { held.insert(id) }
    }

    /// Later in the same moment, so the update that freed Fixer ends first.
    private func scheduleNext() {
        guard !waiting.isEmpty else { return }
        Task { @MainActor [weak self] in self?.sendNextWaiting() }
    }

    /// A new request from a chat replaces its own unfinished picture on the computer, so a waiting message also waits
    /// for this chat's jobs.
    private func sendNextWaiting() {
        guard canSend, !isHeld, carryPending == 0, pendingPlan == nil || pendingPlanChat != conversation.id,
              !jobs.contains(where: { $0.slot == "chat:\(conversation.id.uuidString)" }),
              let i = waiting.firstIndex(where: { inLine($0) }), maySend() else { return }
        let next = waiting.remove(at: i)
        send(next.text, attachments: next.photos, files: next.files, fromLine: true)
        if busy == nil { scheduleNext() }          // it needed no answer ("undo"): the one after it goes
    }

    // MARK: what a turn did

    private func beginWork(_ reply: UUID) {
        live = LiveWork(message: reply, started: Date())
    }

    /// The step under way is over: it is kept with its answer.
    private func closeStep() {
        guard let work = live, var step = work.step else { return }
        step.seconds = Date().timeIntervalSince(work.stepStarted)
        if let i = conversation.messages.firstIndex(where: { $0.id == work.message }) {
            conversation.messages[i].steps = (conversation.messages[i].steps ?? []) + [step]
        }
        live?.step = nil
    }

    /// A step the computer sent, into its answer.
    private func takeStep(_ value: Any?, into reply: UUID) -> WorkStep? {
        guard let i = conversation.messages.firstIndex(where: { $0.id == reply }) else { return nil }
        var steps = conversation.messages[i].steps ?? []
        guard let step = WorkStep.take(value, into: &steps) else { return nil }
        conversation.messages[i].steps = steps
        return step
    }

    private func setStepText(_ reply: UUID, _ step: UUID, _ text: String) {
        if let i = conversation.messages.firstIndex(where: { $0.id == reply }),
           let j = conversation.messages[i].steps?.firstIndex(where: { $0.id == step }) {
            conversation.messages[i].steps?[j].text = text
        }
    }

    /// A status line from the computer: the ones that name a tool become steps, unless it sends those itself.
    private func noteStatus(_ line: String, into reply: UUID) {
        guard let work = live, work.message == reply else { return }
        let (words, ran) = WorkStep.timed(line)
        let next = work.told ? nil : WorkStep.from(status: words)
        if let next, let now = work.step, now.kind == next.kind, now.detail == next.detail { return }
        closeStep()
        live?.step = next
        live?.line = words
        // Also for a line that is not kept: it is shown while it runs. A line with a time says since when.
        if let ran {
            let began = Date().addingTimeInterval(-ran)
            if abs(began.timeIntervalSince(work.stepStarted)) > 2 { live?.stepStarted = began }
        } else if words != work.line || next != nil || work.step != nil {
            live?.stepStarted = Date()
        }
    }

    private func finishWork(_ only: UUID? = nil, stopped: Bool = false) {
        guard let work = live, only == nil || only == work.message else { return }
        closeStep()
        if let i = conversation.messages.firstIndex(where: { $0.id == work.message }) {
            conversation.messages[i].workSeconds = Date().timeIntervalSince(work.started)
            if var steps = conversation.messages[i].steps {
                WorkStep.close(&steps)
                conversation.messages[i].steps = steps
            }
            if stopped { conversation.messages[i].stopped = true }
        }
        live = nil
    }

    /// A finished picture or video counts to the answer that started it.
    private func noteMade(_ job: Job, video: Bool) {
        guard let answer = job.answer else { return }
        let took = Date().timeIntervalSince(job.started)
        change(job.conversation) { c in
            guard let i = c.messages.firstIndex(where: { $0.id == answer }) else { return }
            // the picture or clip it put here says what it was and which model did it
            let made = c.messages.last { video ? $0.video != nil : $0.image != nil && $0.role == .fixer }
            // a workflow is an edit when the computer says it worked on a photo
            let changed = !video && (made?.did == "workflow" ? made?.origin == "edited"
                                     : !["make", "more", ""].contains(made?.did ?? ""))
            let step = WorkStep(kind: video ? .video : .picture,
                                title: video ? "Made a Video" : changed ? "Edited a Picture" : "Made a Picture",
                                detail: made?.tool ?? "", seconds: took)
            c.messages[i].steps = (c.messages[i].steps ?? []) + [step]
            c.messages[i].workSeconds = (c.messages[i].workSeconds ?? 0) + took
        }
    }

    private func noteStopped(_ job: Job) {
        guard let answer = job.answer, let i = conversation.messages.firstIndex(where: { $0.id == answer }) else { return }
        conversation.messages[i].workSeconds = (conversation.messages[i].workSeconds ?? 0) + Date().timeIntervalSince(job.started)
        conversation.messages[i].stopped = true
    }

    func say(_ text: String) { append(Message(role: .fixer, text: text)) }

    /// A failed request shows as a red bubble in the conversation, with a Retry button when there is text to resend.
    func fail(_ error: Error, retry: String?, in conv: UUID? = nil, partial: UUID? = nil) {
        guard !Task.isCancelled else { return }
        var m = Message(role: .fixer, text: error.localizedDescription)
        m.error = true
        m.retry = retry
        m.partial = partial
        holdLine(conv ?? conversation.id)
        if let p = error as? PCError, case .paused = p { m.queueLink = true }
        if let conv, conv != conversation.id { post(m, to: conv) } else { append(m) }
        errorCount += 1
    }

    /// A message into conversation `conv`: the open one in memory, any other straight into its saved file.
    private func post(_ m: Message, to conv: UUID) {
        if conv == conversation.id { append(m); save(); return }
        guard var c = History.load(conv) else {
            // Sealed and locked right now: the message waits in a sealed side file and joins the conversation the next
            // time it can be read. Otherwise the conversation was deleted meanwhile: dropped.
            if History.isLocked(conv) { History.addPending(m, to: conv) }
            return
        }
        c.messages.append(m)
        c.updated = Date()
        c.unread = true
        History.save(c)
        landed += 1
    }

    /// Several messages at once (a video scan's contact sheets): one save for all of them.
    private func post(_ ms: [Message], to conv: UUID) {
        guard !ms.isEmpty else { return }
        if conv == conversation.id {
            for m in ms { append(m) }
            save()
            return
        }
        guard var c = History.load(conv) else {
            if History.isLocked(conv) { for m in ms { History.addPending(m, to: conv) } }
            return
        }
        c.messages.append(contentsOf: ms)
        c.updated = Date()
        c.unread = true
        History.save(c)
    }

    /// Sends a failed message again without repeating it in the conversation.
    func retry(_ id: UUID) {
        guard canSend, let i = conversation.messages.firstIndex(where: { $0.id == id }),
              let text = conversation.messages[i].retry, maySend() else { return }
        let partial = conversation.messages[i].partial
        let mine = conversation.messages[..<i].last(where: { $0.role == .me && $0.text == text })?.id
        conversation.messages.remove(at: i)
        if let partial { conversation.messages.removeAll { $0.id == partial } }
        send(text, attachments: [], isRetry: true, retryOf: mine)
    }

    private func dropIfEmpty(_ id: UUID) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }),
           conversation.messages[i].text.isEmpty || conversation.messages[i].text == "…" {
            // a stopped one stays, for its "Stopped after" line
            if conversation.messages[i].stopped == true, conversation.messages[i].person != true { conversation.messages[i].text = "" }
            else { conversation.messages.remove(at: i) }
        }
    }

    private func update(_ id: UUID, text: String) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }) { conversation.messages[i].text = text }
    }

    private func setThought(_ id: UUID, _ text: String, seconds: Double) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }) {
            conversation.messages[i].thought = text
            conversation.messages[i].thoughtSeconds = seconds
        }
    }

    private func setWriter(_ id: UUID, _ name: String?) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }) { conversation.messages[i].writer = name }
    }

    private func setRead(_ id: UUID, _ line: String?) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }) { conversation.messages[i].read = line }
    }

    /// The half-written answer `place` is whole now: a Retry offered for it must not take it away.
    private func keepFinished(_ place: UUID, in messages: inout [Message]) {
        for i in messages.indices where messages[i].partial == place { messages[i].partial = nil }
    }

    /// The conversation so far (before the message just sent), for the PC brain.
    /// All of it for a computer that keeps the record; for an older one newest kept first, as much as fits its model (its
    /// memory holds 16k tokens; ~36k characters leaves room for the instructions and the reply). 11-17: it was the last 30 messages whatever
    /// their size, error bubbles were sent as Fixer's words, and pictures without text were left out entirely.
    /// `skip`: on a retry, my message being sent again, wherever it is. Otherwise the last message is left out.
    private func pcHistory(without skip: UUID? = nil) -> [PastMessage] {
        var out: [PastMessage] = []
        var budget = Desktop.keepsRecords ? Int.max : Int(RemoteConfig.string("history_chars") ?? "") ?? 36_000
        let before = skip.map { id in conversation.messages.filter { $0.id != id } } ?? Array(conversation.messages.dropLast())
        for m in before.reversed() where m.error != true && m.take == nil {      // the computer tells of takes itself
            var t = m.text.trimmingCharacters(in: .whitespacesAndNewlines)
            if t == "…" { t = "" }
            let media = m.video != nil ? "a video" : m.image != nil ? (m.role == .me ? "a photo" : "a picture") : nil
            // 12-23: something found or handed over is told apart from something made, or the computer would redraw it
            if m.role == .fixer, m.found == true || m.scan == true || m.file != nil {
                let kind = m.file != nil ? "a file" : m.scan == true ? "video frames" : m.video != nil ? "a found clip" : "a found picture"
                t = "(\(kind)) " + (m.source ?? m.fileName ?? t) + (m.link.map { "\nFrom: " + $0 } ?? "")
            } else if let media { t = t.isEmpty ? "(\(media))" : "(\(media)) \(t)" }
            if let mine = m.sent, !mine.isEmpty { t += "\n(With files: \(mine.map(\.name).joined(separator: ", ")))" }
            // 12-23: what it was drawn from, so "again" or "the same but at night" has something to go on
            if m.role == .fixer, media != nil, m.photo == nil, let drawn = m.enhanced, !drawn.isEmpty { t += "\nDrawn from: " + String(drawn.prefix(1500)) }
            if t.isEmpty { continue }
            if t.count > budget { break }
            budget -= t.count
            let shown = m.role == .fixer && media != nil
            out.append(PastMessage(id: m.id, role: m.role == .me ? "user" : "assistant", text: t,
                                did: shown ? m.did : nil, change: shown && m.did != nil ? m.change : nil,
                                origin: shown ? m.origin : nil, photo: m.photo))
        }
        return out.reversed()
    }

    // MARK: photo

    func closePhoto() { photo = nil; otherPhotos = []; photoLibraryID = nil; undoStack = []; clearMask() }

    func clearMask() { strokes = []; pickedMask = nil }

    /// A tool's result: becomes the current photo and appears in the conversation.
    /// `made` says how it was made; the picture is then also kept in the Library. `libraryID` is for a picture that is
    /// already in the Library (sent over from Make), so it isn't saved twice.
    func commit(_ cg: CGImage, caption: String, made: Made? = nil, libraryID: UUID? = nil, into conv: UUID? = nil,
                mode: String? = nil) {
        guard !Task.isCancelled else { return }        // stopped job: nothing is kept
        if let conv, conv != conversation.id {
            // 11-17: the result of work started in another chat lands in that chat, not in the one on screen.
            guard History.canReceive(conv) else { return }        // gone (a locked one still takes it, see `post`)
            let ui = UIImage(cgImage: cg)
            var m = Message(role: .fixer, text: caption, image: History.store(ui, in: conv))
            m.enhanced = made?.enhanced
            m.fromPhoto = made?.fromPhoto
            m.did = made?.did
            m.change = made?.change
            m.maker = made?.maker
            m.origin = made?.origin
            m.tool = made?.tool
            if let made {
                m.libraryID = LibraryStore.shared.add(picture: ui, meta: made.meta(kind: .picture, conversation: conv,
                                                                                   mode: mode ?? roomOf(conv)))
            } else {
                m.libraryID = libraryID
            }
            post(m, to: conv)
            doneCount += 1
            return
        }
        keepForUndo()
        let ui = UIImage(cgImage: cg)
        photo = ui
        clearMask()
        var m = Message(role: .fixer, text: caption, image: History.store(ui, in: conversation.id))
        photoFile = m.image
        m.enhanced = made?.enhanced
        m.fromPhoto = made?.fromPhoto
        m.did = made?.did
        m.change = made?.change
        m.maker = made?.maker
        m.origin = made?.origin
        m.tool = made?.tool
        if let made {
            var info = made
            info.parent = info.parent ?? photoLibraryID
            m.libraryID = LibraryStore.shared.add(picture: ui, meta: info.meta(kind: .picture, conversation: conversation.id,
                                                                               mode: conversation.mode ?? Modes.defaultRoom))
        } else {
            m.libraryID = libraryID
        }
        photoLibraryID = m.libraryID
        append(m)
        doneCount += 1
        save()
    }

    /// A video result: appears in the conversation (it doesn't replace the photo being worked on).
    func commitVideo(_ data: Data, made: Made? = nil, into conv: UUID? = nil, mode: String? = nil) {
        guard !Task.isCancelled else { return }        // stopped job: nothing is kept
        if let conv, conv != conversation.id {
            guard History.canReceive(conv) else { return }        // gone (a locked one still takes it, see `post`)
            let name = History.storeVideo(data, in: conv)
            var m = Message(role: .fixer, text: name == nil ? "Couldn't save the video." : "", video: name)
            m.did = made?.did
            m.change = made?.change
            if let made {
                m.libraryID = LibraryStore.shared.addVideo(data, meta: made.meta(kind: .video, conversation: conv,
                                                                                 mode: mode ?? roomOf(conv)),
                                                           source: nil)     // the Library takes the first frame from `data`
            }
            post(m, to: conv)
            doneCount += 1
            return
        }
        let name = History.storeVideo(data, in: conversation.id)
        var m = Message(role: .fixer, text: name == nil ? "Couldn't save the video." : "", video: name)
        m.did = made?.did
        m.change = made?.change
        if let made {
            var info = made
            info.parent = info.parent ?? photoLibraryID
            m.libraryID = LibraryStore.shared.addVideo(data, meta: info.meta(kind: .video, conversation: conversation.id,
                                                                             mode: conversation.mode ?? Modes.defaultRoom),
                                                       source: nil)         // the Library takes the first frame from `data`
        }
        append(m)
        doneCount += 1
        save()
    }

    /// Keeps the current picture as a step back. Call it before `photo` changes.
    private func keepForUndo() {
        guard let photo else { return }
        if let i = undoStack.indices.last, let held = undoStack[i].image {
            if undoStack[i].exact, undoStack[i].file != nil { undoStack[i].image = nil }
            else { pack(held, for: undoStack[i].id) }
        }
        undoStack.append(UndoStep(file: photoFile, exact: photoExact, image: photo))
        if undoStack.count > 12 { undoStack.removeFirst() }
    }

    /// Packs an older step's picture without loss, off the main thread. It stays decoded until that has worked.
    private func pack(_ picture: UIImage, for step: UUID) {
        guard picture.imageOrientation == .up else { return }
        Task { [weak self] in
            let packed = await Task.detached(priority: .utility) { picture.pngData() }.value
            guard let self, let packed, let i = self.undoStack.firstIndex(where: { $0.id == step }) else { return }
            self.undoStack[i].packed = packed
            self.undoStack[i].image = nil
        }
    }

    func undo() {
        var back: UIImage?
        var file: String?
        var exact = false
        while back == nil, let step = undoStack.popLast() {
            if let held = step.image ?? step.packed.flatMap({ UIImage(data: $0) }) {
                back = held
            } else if step.exact, let name = step.file, let saved = History.image(name, in: conversation.id) {
                back = ImageKit.upright(saved, maxSide: .greatestFiniteMagnitude)
            }
            file = step.file
            exact = step.exact
        }
        guard let last = back else { say("Nothing to undo."); return }
        photo = last
        let kept = file ?? History.store(last, in: conversation.id)
        photoFile = kept
        photoExact = file != nil && exact
        photoLibraryID = nil
        clearMask()
        var note = Message(role: .fixer, text: "Went back to the previous version.", image: kept)
        note.did = "undo"
        if let kept, let first = conversation.messages.first(where: { $0.image == kept }) {     // it first came with this one
            note.origin = first.origin
            note.tool = first.tool
        }
        append(note)
        save()
    }

    /// The computer's "original" step: my newest photo here is the open picture again, as picking it does, so one undo
    /// goes back. The photos beside it stay: they came with it.
    private func backToOriginal() -> Bool {
        let beside = otherPhotos
        guard let m = myPhoto, usePhoto(m) else {
            say("The original is gone.")
            save()
            return false
        }
        otherPhotos = beside
        var back = Message(role: .fixer, text: "Went back to the original.", image: m.image)
        back.did = "original"
        append(back)
        save()
        return true
    }

    @discardableResult
    func usePhoto(_ m: Message) -> Bool {
        guard let name = m.image else { return false }
        let unwritten = History.isArriving(name, in: conversation.id)
        guard let ui = History.image(name, in: conversation.id) else { return false }
        keepForUndo()
        photo = ImageKit.upright(ui)               // a found file may be stored on its side: paint is made upright
        photoFile = name
        photoExact = !unwritten && max(ui.size.width, ui.size.height) <= 4096        // a larger one was made smaller
        otherPhotos = []
        photoLibraryID = m.libraryID
        clearMask()
        return true
    }

    /// Runs one action on a picture picked in the viewer: that picture becomes the one being worked on (unless it
    /// already is), and the painted spot, if any, is the mask.
    func apply(_ action: Plan.Action, to messageID: UUID, mask: CGImage? = nil) {
        guard canSend else { return }
        if let m = conversation.messages.first(where: { $0.id == messageID }), m.image != nil {
            let latest = conversation.messages.last(where: { $0.image != nil })?.id
            var other = latest != messageID || photo == nil
            // 12-24: paint is only good on the picture it was painted on. The photo being worked on can be another one,
            // or the same one smaller (a found picture), so it is loaded afresh then.
            if let mask, !other {
                let now = cgImage
                other = photoLibraryID != m.libraryID || now?.width != mask.width || now?.height != mask.height
            }
            if other { usePhoto(m) }
        }
        strokes = []
        if let mask, let now = cgImage {
            pickedMask = ImageKit.fitted(mask, width: now.width, height: now.height)
        } else {
            pickedMask = mask
        }
        run(Plan(say: "", actions: [action]))
    }

    private func refreshMask() {
        guard let photo else { mask = nil; return }
        let painted = BrushMask.render(strokes, size: CGSize(width: photo.size.width * photo.scale,
                                                              height: photo.size.height * photo.scale))
        mask = ImageKit.union(painted, pickedMask)
    }

    // MARK: computer work (11-17)

    /// Starts a plan's picture/video work on the computer as a background job: the conversation stays usable meanwhile.
    func startJob(_ plan: Plan, answer: UUID? = nil) {
        if plan.original {                                  // before anything reads the open picture
            guard backToOriginal(), !plan.actions.isEmpty else { return }
        }
        let conv = conversation.id
        let slot = plan.lineUp ? "chat:\(conv.uuidString):\(UUID().uuidString.prefix(8))" : "chat:\(conv.uuidString)"
        if !plan.lineUp {                                   // same place: the computer replaces it; drop our watcher
            for j in jobs where j.slot == slot { jobTasks[j.id]?.cancel(); jobTasks[j.id] = nil }
            jobs.removeAll { $0.slot == slot }
        }
        let home = Modes.shared.mode(in: conversation.mode ?? Modes.defaultRoom)
        var made = Job(conversation: conv, slot: slot, mode: home.room, title: Agent.title(plan))
        made.answer = answer
        if let first = plan.actions.first(where: { !$0.isQueueControl }) {
            // the card needs no full photo
            let small: UIImage? = photoFile.flatMap { History.cachedPreview($0, in: conv) } ?? photo
            switch first {
            case .redraw, .remove, .cutout, .upscale: made.base = small
            case .video(_, let fromPhoto): if fromPhoto { made.base = small }
            case .workflow(let w): if w.photo { made.base = small }
            case .make, .search, .queueCancel, .queueMove, .stopAll, .freeMemory: break
            }
        }
        let job = made
        jobs.append(job)
        let ctx = JobContext(id: job.id, conversation: conv, slot: slot, mask: mask, mode: home)
        clearMask()             // 12-24: the paint goes with this job; left on, it would catch my next change too
        let sent = sendCount
        jobsStarted[conv, default: 0] += 1
        let number = jobsStarted[conv] ?? 0
        jobTasks[job.id] = Task {
            var ended: Carried?                             // what a model waiting to see this is told
            let wantsVideo = plan.actions.contains { a in
                switch a {
                case .video: return true
                case .workflow(let w): return w.video
                default: return false
                }
            }
            do {
                let shown = try await Agent.run(plan, chat: self, job: ctx)
                if !Task.isCancelled, !shown.pictures.isEmpty || shown.video {
                    ended = Carried(outcome: "shown", shown: shown)
                    noteMade(job, video: wantsVideo || shown.video)
                }
            }
            catch is CancellationError {}
            catch PCError.stopped(_) {}                     // replaced or stopped on the computer: nothing to show
            catch PCError.dropped { fail(PCError.dropped, retry: nil, in: conv) }
            catch ToolError.blocked {
                fail(ToolError.blocked, retry: nil, in: conv)
                ended = Carried(outcome: "blocked")
            }
            catch {
                fail(error, retry: nil, in: conv)
                ended = Carried(outcome: "failed", why: error.localizedDescription)
            }
            endJob(job.id)
            if let back = plan.back, let ended, !Task.isCancelled {
                await carryOn(back, ended, conv: conv, sent: sent, job: number)
            }
        }
    }

    /// Sets only the values given (status lines, progress, the computer's job id once it says "queued").
    func updateJob(_ id: UUID, status: String? = nil, progress: Double? = nil, pcID: String? = nil,
                   preview: UIImage? = nil) {
        guard let i = jobs.firstIndex(where: { $0.id == id }) else { return }
        if let preview { jobs[i].preview = preview }
        if let status { jobs[i].status = status }
        if let progress { jobs[i].progress = progress }
        if let pcID { jobs[i].pcID = pcID }
    }

    /// The job bubble's Stop: this job only (11-17: Stop used to stop everything on the computer).
    func cancelJob(_ id: UUID) {
        guard let j = jobs.first(where: { $0.id == id }) else { return }
        jobTasks[id]?.cancel()
        jobTasks[id] = nil
        jobs.removeAll { $0.id == id }
        scheduleNext()
        if let pc = j.pcID { Task { _ = try? await Desktop.shared.cancelJobs([pc]) } }
        else { Desktop.shared.cancel(slot: j.slot) }        // not in line yet (or an old computer): by place
    }

    /// The composer's Stop when only computer work is running: every job of the open conversation, nothing else.
    func stopThisChat() {
        let conv = conversation.id
        for j in jobs where j.conversation == conv { cancelJob(j.id) }
        if phoneWork { stop() }
    }

    private func endJob(_ id: UUID) {
        jobTasks[id] = nil
        jobs.removeAll { $0.id == id }
        scheduleNext()
    }

    // MARK: the model looks at what it made (12-24)

    /// How a job ended, for the turn on the computer that is waiting to see it.
    private struct Carried {
        var outcome: String                 // shown, blocked or failed
        var why = ""
        var shown = Agent.Shown()
    }

    /// Where things stood when the job was done. If I have moved on, the follow-up is dropped.
    private struct Onscreen {
        let conv: UUID
        let sent: Int
        let job: Int
        var photo: UIImage?
        var mask: CGImage?
    }

    private func unchanged(_ s: Onscreen) -> Bool {
        conversation.id == s.conv && sendCount == s.sent && jobsStarted[s.conv] == s.job
            && photo === s.photo && mask === s.mask
    }

    /// Sends the finished picture back to the computer's model and writes what it says next as a new message under it.
    /// Never for a chat that isn't open, or after I've written, undone, painted or started something else. Whatever
    /// goes wrong ends without a word: I asked for nothing just now.
    private func carryOn(_ turn: String, _ ended: Carried, conv: UUID, sent: Int, job: Int) async {
        carryPending += 1
        defer { carryPending -= 1; scheduleNext() }
        let scene = Onscreen(conv: conv, sent: sent, job: job, photo: photo, mask: mask)
        var outcome = ended.outcome
        var images: [String] = []
        if outcome == "shown" {
            for p in ended.shown.pictures.suffix(3) {
                // Checked here too: not every kind of result was checked when it was made.
                if await ContentGate.blocks(p.image, p.fresh ? Rules.shared.newFilter : Rules.shared.editFilter) {
                    outcome = "blocked"
                    images = []
                    break
                }
                if let jpeg = Desktop.jpeg(p.image, longest: 1280) { images.append(jpeg) }
            }
        }
        while busy != nil || phoneWork {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if Task.isCancelled { return }
        }
        guard Desktop.shared.isOn, unchanged(scene) else { return }
        var carry: [String: Any] = ["turn": turn, "outcome": outcome, "video": ended.shown.video]
        if outcome == "failed" { carry["why"] = String(ended.why.prefix(300)) }
        if !images.isEmpty { carry["images"] = images }
        let id = append(Message(role: .fixer, text: ""))
        carryScene = scene
        busy = images.isEmpty ? "Carrying on…" : "Looking at it…"
        agentTurn = true
        beginWork(id)
        sendGen += 1
        let gen = sendGen
        task = Task {
            do {
                let full = try await streamTurn("", image: nil, history: [], into: id, carry: carry)
                try Task.checkCancellation()
                try await finishCarry(full, into: id)
            } catch {
                dropIfEmpty(id)                        // part of an answer stays; the inbox finishes a dropped one
            }
            finishWork(id)
            if gen == sendGen {
                busy = nil
                progress = nil
                agentTurn = false
                carryScene = nil
            }
            save()
        }
    }

    private func finishCarry(_ full: String, into id: UUID) async throws {
        if !full.isEmpty {
            Desktop.shared.noteAnswered()
        }
        var plan = Plan.parseAgent(full)
        let control = plan.actions.filter { $0.isQueueControl }
        plan.actions.removeAll { a in
            if case .search = a { return true }
            return a.isQueueControl
        }
        let go = (!plan.actions.isEmpty || plan.original) && carryScene.map { unchanged($0) } == true
        update(id, text: plan.say.isEmpty ? (go ? "On it." : "") : plan.say)
        dropIfEmpty(id)                                // nothing to add (or the turn was gone): no empty bubble
        if !control.isEmpty { await Agent.control(control, chat: self, said: !plan.say.isEmpty) }
        try Task.checkCancellation()
        guard go else { return }
        plan.lineUp = true                             // never in place of work that is already running
        let hasVideo = plan.actions.contains { if case .video = $0 { return true } else { return false } }
        if Rules.shared.askBeforeVideo, hasVideo {
            if pendingPlan == nil {
                pendingPlanChat = conversation.id
                pendingPlanAnswer = id
                pendingPlan = plan
            }
        } else {
            startJob(plan, answer: id)
        }
    }

    /// My tap on a skill the computer asked about: a plain yes or no, sent like any message of mine.
    func answerSkill(_ id: UUID, yes: Bool) {
        guard canSend, Desktop.shared.isOn, let i = conversation.messages.firstIndex(where: { $0.id == id }),
              conversation.messages[i].skill != nil, maySend() else { return }
        conversation.messages[i].skill?.answered = yes
        send(yes ? "yes" : "no", attachments: [])
    }

    /// My tap on a question of work that goes on by itself: the computer's own words for yes or no, sent as my message.
    func answerWork(_ id: UUID, yes: Bool) {
        guard canSend, Desktop.shared.isOn, let ask = conversation.messages.first(where: { $0.id == id })?.work?.ask,
              let words = yes ? ask.yes : ask.no, maySend() else { return }
        send(words, attachments: [])
    }

    func pauseWork(_ id: UUID, _ paused: Bool) {
        guard let pc = jobs.first(where: { $0.id == id })?.pcID else { return }
        Task {
            do { try await Desktop.shared.setWork(pc, paused: paused) } catch { notice = error.localizedDescription }
        }
    }

    private func setSkill(_ id: UUID, _ frame: [String: Any]) {
        if let i = conversation.messages.firstIndex(where: { $0.id == id }) {
            conversation.messages[i].skill = SkillAsk(frame: frame)
        }
    }

    // MARK: work that goes on without this phone (12-23)

    /// How far this phone got with a job's results, kept over a restart so that nothing is filed twice.
    private enum Got {
        private static let key = "jobs.got"
        static func number(_ id: String) -> Int { (UserDefaults.standard.dictionary(forKey: key)?[id] as? Int) ?? 0 }
        static func set(_ id: String, _ n: Int?) {
            var all = UserDefaults.standard.dictionary(forKey: key) ?? [:]
            if all.count > 60 { all = [:] }
            all[id] = n
            UserDefaults.standard.set(all, forKey: key)
        }
    }

    /// A message of work that goes on by itself. Its question or its changes are kept with it, the changed lines in a
    /// sealed file of their own beside the chat.
    private func workMessage(_ text: String, _ value: Any?, in conv: UUID) -> Message {
        var m = Message(role: .fixer, text: text)
        guard var card = WorkCard(value), card.kind == "report" || card.ask?.yes != nil, exists(conv) else { return m }
        if let diff = (value as? [String: Any])?["diff"] as? String, !diff.isEmpty {
            card.diff = History.storeFile(Data(diff.utf8), ext: "diff", in: conv)
        }
        m.work = card
        return m
    }

    /// A picture hunt, or work, runs on the computer by itself. This only collects: each find or message goes into the
    /// chat it belongs to, and after a lost connection or a restart it goes on after the last one this phone has.
    /// 12-25: a voice being made is followed the same way; its takes are the results.
    private func followHunt(_ id: String, kind: String = "hunt", label: String, in conv: UUID, said: String? = nil) {
        guard kind == "hunt" || kind == "voice" || kind == "work" else { return }
        guard !jobs.contains(where: { $0.pcID == id }), let link = Desktop.shared.link else { return }
        let voice = kind == "voice", works = kind == "work"
        let title = works ? (label.isEmpty ? "Work" : "Work: \(label)")
            : voice ? "Making Voice" : label.isEmpty ? "Finding pictures" : "Finding: \(label)"
        var made = Job(conversation: conv, slot: "chat:\(conv.uuidString):\(kind)", mode: roomOf(conv, said: said, job: id),
                       title: title)
        made.pcID = id
        made.sound = voice
        made.kind = kind
        if !works { made.status = voice ? "Starting…" : "Looking…" }
        let job = made
        jobs.append(job)
        jobTasks[job.id] = Task {
            do {
                for try await f in Desktop.shared.jobStream(kind, [:], slot: nil, link: link, resume: (id: id, after: Got.number(id))) {
                    switch f["t"] as? String {
                    case "status": updateJob(job.id, status: f["v"] as? String)
                    case "progress": updateJob(job.id, progress: (f["v"] as? NSNumber)?.doubleValue)
                    case "voice_take": receiveTake(f, in: conv)
                    case "file":
                        if let v = f["v"] as? String, let d = Data(base64Encoded: v) {
                            receive(Handed(name: f["name"] as? String ?? "picture.jpg", data: d, kind: f["kind"] as? String ?? "file",
                                           place: "none", title: f["title"] as? String ?? "", link: f["url"] as? String ?? ""), in: conv)
                        }
                    case "info":
                        if let text = f["hunt"] as? String { post(workMessage(text, f["work"], in: conv), to: conv) }
                    case "work":
                        if let card = WorkCard(f["v"]), let i = jobs.firstIndex(where: { $0.id == job.id }) { jobs[i].work = card }
                    default: break
                    }
                    if let n = (f["n"] as? NSNumber)?.intValue { Got.set(id, n) }
                }
                // Work stays on the computer until it knows this phone has it: should that word get lost, the number says
                // that nothing is to be filed again.
                if !works { Got.set(id, nil) }
            } catch is CancellationError {
            } catch PCError.stopped(_) {                    // stopped, or replaced by a changed hunt
            } catch PCError.dropped {                       // still on the computer: the inbox follows it again later
            } catch {
                if works { await workFailed(id, error, in: conv, link: link) } else { fail(error, retry: nil, in: conv) }
            }
            endJob(job.id)
        }
    }

    /// Work that failed stays on the computer until this phone has collected it, and every look at it says why again.
    /// So its reason is shown once and then it is collected. An error of the line or the clock is not the work's end:
    /// only the computer's list says that, and work it still runs is never collected (its report would be lost).
    private func workFailed(_ id: String, _ error: Error, in conv: UUID, link: PCLink) async {
        let ended = (try? await Desktop.shared.queueList())?.jobs.contains { $0.id == id && $0.state == "failed" } == true
        let told = UserDefaults.standard.stringArray(forKey: "jobs.failed") ?? []
        if !told.contains(id) { fail(error, retry: nil, in: conv) }
        guard ended else { return }
        if !told.contains(id) { UserDefaults.standard.set(Array((told + [id]).suffix(20)), forKey: "jobs.failed") }
        await Desktop.live.markCollected(id)
        Desktop.shared.ack(id, link: link)
    }

    /// Where the reply of a job is being written, so that a restart can finish the same bubble.
    private func replyPlace(_ id: String) -> UUID? { JobInbox.place(id) }

    private func setReplyPlace(_ id: String, _ message: UUID?, in conv: UUID? = nil) {
        JobInbox.setPlace(id, message, in: conv)
    }

    /// Replies that are a model going on after a picture, not an answer to a message: nothing of mine to send again.
    private func isCarry(_ id: String) -> Bool {
        UserDefaults.standard.stringArray(forKey: "jobs.carry")?.contains(id) == true
    }

    private func markCarry(_ id: String) {
        let all = (UserDefaults.standard.stringArray(forKey: "jobs.carry") ?? []) + [id]
        UserDefaults.standard.set(Array(all.suffix(20)), forKey: "jobs.carry")
    }

    /// A reply being collected after this phone had stopped listening to it, and what of it has come so far.
    @MainActor
    private final class Following {
        let id: String
        let conv: UUID
        var place: UUID?                // its bubble
        var full = ""
        var isAgent = false
        var tells = false               // the computer sends the steps itself
        var steps: [WorkStep] = []
        var status: String?
        var running: Bool?              // the computer is still writing it; nil = not said yet
        var stopped = false             // Stop was pressed on it here
        var person: Bool?               // a character says it; nil = the computer said nothing about it
        var ready = false               // it may be shown: one that was stopped has said so by then
        var paint: PacedText?

        init(id: String, conv: UUID, place: UUID?) {
            self.id = id
            self.conv = conv
            self.place = place
        }
    }

    /// What a collected reply leaves in its bubble.
    private struct Collected {
        var words: String
        var steps: [WorkStep]
        var ask: SkillAsk?
        var writer: String?
        var read: String?
        var cut: Bool                   // stopped before its end
        var person: Bool?

        var isEmpty: Bool { words.isEmpty && steps.isEmpty && ask == nil }

        func put(into m: inout Message) {
            if !words.isEmpty || m.text == "…" { m.text = words }
            if !steps.isEmpty { m.steps = steps }
            if let ask { m.skill = ask }
            if let writer { m.writer = writer }
            if let read { m.read = read }
            if cut { m.stopped = true }
            if let person { m.person = person ? true : nil }
        }
    }

    /// A bubble with nothing to show in it.
    private static func isBare(_ m: Message) -> Bool {
        m.text.isEmpty && (m.steps ?? []).isEmpty && (m.thought ?? "").isEmpty && m.skill == nil
            && !(m.stopped == true && m.workSeconds != nil)
    }

    /// A collected reply into its bubble. False: there was nothing to show, and the bubble is gone.
    private func settle(_ got: Collected, at place: UUID, whole: Bool, carried: Bool, in all: inout [Message]) -> Bool {
        guard let i = all.firstIndex(where: { $0.id == place }) else { return false }
        got.put(into: &all[i])
        if var steps = all[i].steps {               // open since an earlier start of Fixer: how long they took isn't known
            for j in steps.indices where steps[j].isOpen {
                steps[j].seconds = 0
                steps[j].began = nil
            }
            all[i].steps = steps
        }
        if Self.isBare(all[i]) || (carried && all[i].text.isEmpty) {
            all.remove(at: i)
            return false
        }
        if whole { keepFinished(place, in: &all) }
        return true
    }

    /// The open chat shows a reply the computer is still writing as it comes, like one it was asked for just now.
    private func showFollowed(_ r: Following) {
        guard r.ready, followed == nil, r.running == true, !r.stopped, canSend, r.conv == conversation.id else { return }
        if conversation.messages.contains(where: { $0.id == r.place && $0.stopped == true }) { return }
        if !conversation.messages.contains(where: { $0.id == r.place }) {
            let id = append(Message(role: .fixer, text: ""))
            r.place = id
            setReplyPlace(r.id, id, in: r.conv)
        }
        guard let place = r.place, let m = conversation.messages.first(where: { $0.id == place }) else { return }
        followed = r
        sendGen += 1                            // the end of an older turn must not clear `busy`
        live = LiveWork(message: place, started: m.date, told: r.tells)
        busy = r.status ?? working
        drawFollowed()
    }

    private func drawFollowed() {
        guard let r = followed, let i = conversation.messages.firstIndex(where: { $0.id == r.place }) else { return }
        if !r.steps.isEmpty, conversation.messages[i].steps != r.steps { conversation.messages[i].steps = r.steps }
        let text = Self.visible(r.full, agent: r.isAgent)
        if !text.isEmpty, conversation.messages[i].person != true, conversation.messages[i].text != text {
            conversation.messages[i].text = text
        }
    }

    /// Ends the showing only: the reply is collected on, into its chat.
    private func letGo() {
        guard let r = followed else { return }
        r.paint?.finish()
        followed = nil
        live = nil
        progress = nil
        busy = nil
    }

    /// The line was lost and the reply is still on the computer: what has come stays, and the inbox tries again later.
    private func leaveFollowed(_ r: Following) {
        following.removeAll { $0 === r }
        guard followed === r else { return }
        holdLine(r.conv)                        // the next message would take the place of the reply
        WorkStep.close(&r.steps)
        drawFollowed()
        letGo()
        save()
    }

    /// Whether the reply itself is over. An error of the line is not its end: only the computer's list says that.
    private func replyEnded(_ id: String, _ error: Error) async -> Bool {
        if let e = error as? PCError, case .gone = e { return true }
        if error is CancellationError || Desktop.isDrop(error) { return false }
        guard let line = try? await Desktop.shared.queueList() else { return false }
        guard let job = line.jobs.first(where: { $0.id == id }) else { return true }
        return job.state == "failed"
    }

    /// A failure is shown once, however often the computer is asked about it. False: it was shown already.
    @discardableResult
    private func tellFailed(_ id: String) -> Bool {
        let told = UserDefaults.standard.stringArray(forKey: "jobs.failed") ?? []
        if told.contains(id) { return false }
        UserDefaults.standard.set(Array((told + [id]).suffix(20)), forKey: "jobs.failed")
        return true
    }

    /// A reply the computer finished (or is still writing) after Fixer was closed: the words go into the bubble that was
    /// waiting for them, its files below. While its chat is the open one it is shown as it comes, and Fixer is busy with
    /// it. Picture work it wanted to start is offered with one tap, not started unasked.
    private func finishReply(_ id: String, in conv: UUID, said: String? = nil) {
        guard let link = Desktop.shared.link, !following.contains(where: { $0.id == id }), !StoppedReplies.has(id) else { return }
        let r = Following(id: id, conv: conv, place: replyPlace(id))
        r.paint = PacedText { [weak self] _ in self?.drawFollowed() }
        following.append(r)
        Task {
            // The computer lists a stopped reply as running until its work lets go, and says so right after that.
            try? await Task.sleep(for: .milliseconds(400))
            r.ready = true
            if following.contains(where: { $0 === r }) { showFollowed(r) }
        }
        Task {
            var writer: String?
            var read: String?
            var ask: SkillAsk?
            var gave = false              // a file, a memory or work of its own: not an empty answer
            var cut = false
            var trouble: Error?
            let carried = isCarry(id)
            do {
                for try await f in Desktop.shared.jobStream("chat", [:], slot: nil, link: link, resume: (id: id, after: 0)) {
                    if r.stopped { break }
                    let n = (f["n"] as? NSNumber)?.intValue ?? 0
                    switch f["t"] as? String {
                    case "state":
                        let state = f["v"] as? String
                        r.running = state == "running" || state == "waiting"
                    case "status":
                        guard let v = f["v"] as? String else { break }
                        r.status = v
                        r.running = r.running ?? true
                        WorkStep.hear(v, in: &r.steps)
                        if followed === r, let place = r.place {
                            busy = v
                            noteStatus(v, into: place)
                        }
                    case "agent":
                        r.isAgent = true
                        if f["steps"] as? Bool == true { r.tells = true }
                    case "info":
                        if let v = f["model_name"] as? String { writer = v }
                        if f["stopped"] != nil { r.running = false }
                    case "text":
                        let v = f["v"] as? String ?? ""
                        r.full += v
                        if followed === r, live?.step != nil, !v.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { closeStep() }
                    case "step":
                        r.tells = true
                        WorkStep.take(f["v"], into: &r.steps)
                    case "thought":
                        if let i = r.steps.indices.last, r.steps[i].kind == .think, r.steps[i].isOpen {
                            r.steps[i].text = (r.steps[i].text ?? "") + (f["v"] as? String ?? "")
                        }
                    case "read":
                        if let v = f["v"] as? String, !v.isEmpty { read = v }
                    case "skill_request": ask = SkillAsk(frame: f)
                    case "role":
                        guard let v = f["v"] as? [String: Any] else { break }
                        r.full = ""
                        r.steps = []
                        r.person = Self.speaks(v)
                        noteRole(v, in: conv, reply: r.place)
                    case "later":
                        if let v = f["v"] as? [String: Any] { noteLater(v, in: conv) }
                    case "plan":
                        if let v = f["v"] as? [String: Any], let d = try? JSONSerialization.data(withJSONObject: v),
                           let s = String(data: d, encoding: .utf8) { r.full += Plan.mark + s }
                    case "started":
                        gave = true
                        if let hunt = f["id"] as? String {
                            followHunt(hunt, kind: f["kind"] as? String ?? "hunt", label: f["label"] as? String ?? "",
                                       in: conv, said: said)
                        }
                    case "memory":
                        gave = true
                        if n > Got.number(id) {
                            await MemoryStore.shared.ready()
                            remember(f, in: conv, job: id, said: said)
                            Got.set(id, n)
                        }
                    case "file":
                        gave = true
                        if n > Got.number(id), let v = f["v"] as? String, let d = Data(base64Encoded: v) {
                            receive(Handed(name: f["name"] as? String ?? "file.zip", data: d, kind: f["kind"] as? String ?? "file",
                                           place: f["place"] as? String ?? "none", title: f["title"] as? String ?? "",
                                           link: f["url"] as? String ?? ""), in: conv)
                            Got.set(id, n)
                        }
                    default: break
                    }
                    if followed === r {
                        if r.tells { live?.told = true }
                        r.paint?.add("")
                    } else {
                        showFollowed(r)
                    }
                }
            } catch PCError.stopped(_) {
                cut = true
            } catch {
                // Stop counts also when the line is down, or was pressed while the computer was asked.
                if !r.stopped, !(await replyEnded(id, error)), !r.stopped { leaveFollowed(r); return }
                trouble = error
            }
            if r.stopped || cut { await Desktop.live.markCollected(id) }      // still listed until its work lets go
            if r.stopped {                                   // its bubble was closed when Stop was pressed
                following.removeAll { $0 === r }
                setReplyPlace(id, nil)
                Got.set(id, nil)
                return
            }
            WorkStep.close(&r.steps)
            let plan = r.isAgent ? Plan.parseAgent(r.full) : Plan.parse(r.full)
            let wants = trouble == nil && !cut && (!plan.actions.isEmpty || plan.original || plan.videoScan != nil)
            let sends = plan.sends
            var person = r.person == true
            if r.person == nil, let place = r.place {          // the line broke before the computer said who answers
                let known: [Message] = conv == conversation.id ? conversation.messages : History.peek(conv)?.messages ?? []
                person = known.first(where: { $0.id == place })?.person == true
            }
            let nothing = carried || !wants || person
            let got = Collected(words: plan.say.isEmpty ? (nothing ? "" : "On it.") : plan.say, steps: r.steps, ask: ask,
                                writer: writer, read: read, cut: cut, person: r.person)
            let failed = trouble != nil
            if !failed, !cut, !wants, !carried, !gave, ask == nil, got.words.isEmpty {
                trouble = PCError.server("No answer came back.")
            }
            if trouble != nil {
                // Retry needs my message, which a locked chat can't give: it is told once the chat can be read.
                while conv != conversation.id, History.isLocked(conv) { try? await Task.sleep(nanoseconds: 2_000_000_000) }
            }
            if failed {                                      // the computer keeps a failed one until it is collected
                if !tellFailed(id) { trouble = nil }
                await Desktop.live.markCollected(id)
                Desktop.shared.ack(id, link: link)
            }
            if followed === r {
                r.paint?.finish()
                finishWork(r.place)
            }
            let whole = trouble == nil && !failed && !cut && !got.words.isEmpty
            let open = conv == conversation.id
            let messages = open ? conversation.messages : History.load(conv)?.messages ?? []
            let at = messages.firstIndex(where: { $0.id == r.place })
            let mine = messages.prefix(at ?? messages.count).last(where: { $0.role == .me })?.text ?? ""
            var left = r.place                               // the bubble, while there is something in it
            if let place = r.place, at != nil {
                if open {
                    var all = conversation.messages
                    if !settle(got, at: place, whole: whole, carried: carried, in: &all) { left = nil }
                    conversation.messages = all
                    save()
                } else if var c = History.load(conv) {
                    if !settle(got, at: place, whole: whole, carried: carried, in: &c.messages) { left = nil }
                    if !got.words.isEmpty { c.unread = true }
                    History.save(c)
                    landed += 1
                }
            } else if !got.isEmpty, !(carried && got.words.isEmpty),
                      !cut || (!open && History.isLocked(conv)) {        // a stopped one gets no bubble of its own
                var m = Message(role: .fixer, text: "")
                if let place = r.place { m.id = place }      // in a locked chat it still finds its bubble (`History.merged`)
                got.put(into: &m)
                left = m.id
                post(m, to: conv)
            } else {
                left = nil
            }
            if let e = trouble as? PCError, case .gone = e {
                // no bubble waits for it, its failure is shown already, or a later message took its place
                let waits = at.map { i in
                    messages[i].stopped != true && !messages[i...].contains { $0.role == .me || $0.partial == r.place }
                } ?? false
                if !waits { trouble = nil }
            }
            if let trouble, !carried, exists(conv) {
                fail(trouble, retry: mine.isEmpty ? nil : mine, in: conv, partial: left)
                if open { save() }
            }
            if wants, !sends.isEmpty {
                sendPhotos(sends, back: plan.back, in: conv)
            } else if !carried, wants, !mine.isEmpty {
                var m = Message(role: .fixer, text: "Not started.")
                m.error = true
                m.retry = mine
                post(m, to: conv)
            }
            following.removeAll { $0 === r }
            setReplyPlace(id, nil)
            Got.set(id, nil)
            if followed === r { letGo() }
        }
    }

    /// The phone's own drawing (the computer can't be reached): waits until the chat has finished thinking, and
    /// holds the next message meanwhile.
    func onPhone<T>(_ work: () async throws -> T) async throws -> T {
        while busy != nil { try await Task.sleep(nanoseconds: 300_000_000) }
        phoneWork = true
        defer { phoneWork = false }
        return try await work()
    }

    /// Finished work the computer held while Fixer was closed, filed into the chat that asked for it (11-17).
    func adopt(_ conv: UUID, job: String, kind: String, words: String, said: String?, frames: [[String: Any]]) async {
        if kind == "video_scan" { await adoptScan(conv, frames: frames); return }      // 12-20
        let mine = roomOf(conv, said: said)
        let rules = Rules.shared
        let filter = (kind == "edit" || kind == "change" || kind == "upscale") ? rules.editFilter : rules.newFilter
        for f in frames {
            guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64) else { continue }
            let note = words.isEmpty ? nil : words
            switch f["t"] as? String {
            case "image":
                guard let cg = UIImage(data: data)?.cgImage, !Detector.blocks(cg, filter) else { continue }
                if let photo = f["photo"] as? String {
                    var about: PhotoAbout? = nil
                    if let a = f["about"] as? [String: Any] {
                        about = PhotoAbout(model: a["model"] as? String, picture: a["picture"] as? String,
                                           steps: (a["steps"] as? NSNumber)?.intValue, explicit: a["explicit"] as? Bool)
                    }
                    takePhoto(cg, photo, words: f["words"] as? String, seed: (f["seed"] as? NSNumber)?.intValue,
                              recipe: f["recipe"] as? String, about: about, in: conv, mode: mine)
                    continue
                }
                let action = (kind == "edit" || kind == "change") ? "edit" : kind == "upscale" ? "upscale" : "make"
                let how = f["how"] as? String ?? ""
                var made = Made(action: action, words: note)
                made.did = f["did"] as? String ?? (how == "more" ? "more" : action)
                made.origin = f["origin"] as? String
                made.tool = f["tool"] as? String
                if action == "make" || how == "fresh", let drawn = f["words"] as? String, !drawn.isEmpty {
                    made.enhanced = drawn
                    made.fromPhoto = false
                    made.maker = f["recipe"] as? String
                }
                commit(cg, caption: f["caption"] as? String ?? "", made: made, into: conv, mode: mine)
            case "video":
                // a workflow's clip may have come from a photo: then it is checked as an edit of that photo
                let ofPhoto = f["did"] as? String == "workflow" && !WordsJobs.has(job)
                if await ContentGate.blocksVideo(data, ofPhoto ? rules.editFilter : filter) { continue }
                var clip = Made(action: "video", words: note)
                clip.did = f["did"] as? String
                clip.origin = f["origin"] as? String
                clip.tool = f["tool"] as? String
                commitVideo(data, made: clip, into: conv, mode: mine)
            default: break
            }
        }
    }

    // MARK: talking

    /// Stops the chat's own reply (the composer's Stop, a new chat, opening another one). 12-20: a running video
    /// scan is NOT stopped here: it carries on beside the chat, and its card has its own Stop (`stopScan`).
    func stop() {
        Speaker.shared.stop()
        finishWork()
        followed = nil
        scanChoice = nil
        task?.cancel()
        task = nil
        busy = nil
        progress = nil
    }

    /// `attachments`: up to ten photos. The first is the one an edit changes; it can take things from the others.
    /// `files`: anything else, for the computer to read.
    /// `fromLine`: it waited its turn, so the answer before it is still read to its end.
    func send(_ raw: String, attachments: [UIImage], files: [FileToSend] = [], isRetry: Bool = false,
              retryOf: UUID? = nil, fromLine: Bool = false) {
        let attachment = attachments.first
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty, !files.isEmpty { text = files.count == 1 ? "Have a look at this file." : "Have a look at these files." }
        guard (!text.isEmpty || attachment != nil), canSend else { return }
        guard moveUp() else { return }  // before anything of this message is filed or sent
        if !fromLine { Speaker.shared.stop() }
        sendCount += 1
        dropLater(conversation.id)      // what waited to be written is not sent any more
        var msg = Message(role: .me, text: text)
        if let attachment {
            let up = ImageKit.upright(attachment)
            keepForUndo()
            photo = up
            clearMask()
            msg.image = History.store(up, in: conversation.id)
            photoFile = msg.image
            // A photo the owner adds is kept in the Library too, so it can be found and used again.
            msg.libraryID = LibraryStore.shared.add(picture: up, meta: Made(source: .added, action: "added")
                .meta(kind: .picture, conversation: conversation.id, mode: conversation.mode ?? Modes.defaultRoom))
            photoLibraryID = msg.libraryID
            otherPhotos = attachments.dropFirst().map { ImageKit.upright($0) }
            let files = otherPhotos.compactMap { History.store($0, in: conversation.id) }
            if !files.isEmpty { msg.others = files }
        }
        if !files.isEmpty {
            msg.sent = files.compactMap { f in
                History.storeFile(f.data, ext: Self.ext(f.name), in: conversation.id).map { SentFile(file: $0, name: f.name) }
            }
        }
        if !isRetry { append(msg) }
        guard !text.isEmpty else { save(); return }
        let person = inRole
        if !person, ["undo", "undo that", "undo it", "go back"].contains(text.lowercased()) { undo(); return }

        let painted = mask != nil
        let ownOpen = ownPhotoOpen
        // A Retry of a message whose photo is still the open one is that same message: its photo came with it.
        let again = isRetry && photoFile != nil
            && conversation.messages.first(where: { $0.id == retryOf })?.image == photoFile
        // The PC keeps nothing between turns, so it gets the conversation and the current photo every time. A character is
        // shown only what came with this message.
        let image = !person || attachment != nil || painted || again ? cgImage : nil
        let history = pcHistory(without: isRetry ? retryOf : msg.id)
        var first = Message(role: .fixer, text: "")
        first.person = person ? true : nil
        let firstReplyID = append(first)
        busy = working
        beginWork(firstReplyID)
        save()                          // iOS may close Fixer during a long answer: the message and its bubble are kept
        sendGen += 1
        let gen = sendGen
        let words = text
        task = Task {
            let text = words
            let replyID = firstReplyID
            var answered = false            // the reply's words are complete: a later failure leaves them alone
            do {
                await MemoryStore.shared.ready()
                try Task.checkCancellation()
                // A normal assistant by default; the photo tools ride along only on photo messages.
                let photoTurn = !person && (attachment != nil || painted || Plan.asksForPicture(text)
                    || Plan.asksForAnother(text, after: conversation.messages))
                var words = (photoTurn ? ChatTexts.photoTools + "\n\nMy message: " : "") + text
                if !person, painted { words += "\n(I painted an area of the photo.)" }
                if !person, image != nil { words += "\n(This is the current photo.)" }
                if !person, let note = scanNote() { words += "\n\n" + note }     // 12-20: a scan is running: the brain may steer it
                let prompt = words
                // 12-23: for the computer's agent, my words without the tool text above. It has real tools and chooses.
                var own = text
                if !person, painted { own += "\n(I painted an area of the photo.)" }
                if !person, image != nil { own += "\n(This is the current photo.)" }
                if !person, let note = scanNote() { own += "\n\n" + note }
                plainPrompt = own
                photoAdded = attachment != nil || painted || again
                photoOwn = ownOpen
                agentTurn = false
                filesNow = files
                messageNow = isRetry ? retryOf : msg.id
                defer { plainPrompt = nil; filesNow = []; messageNow = nil }
                var full = try await think(prompt, image: image, history: history, into: replyID)
                try Task.checkCancellation()        // Stop ends the stream quietly: don't parse the half reply or start work
                var plan = agentTurn ? Plan.parseAgent(full) : Plan.parse(full)
                // A search nobody needed ("Test" went to the web, 11-17): answer directly instead.
                // 12-23: every "it overreached, ask again" check below is for older computers. The agent's choice
                // stands.
                let agent = agentTurn
                // Several photos came with this very message and the one edit didn't say which it needs: the first two.
                if plan.photos.count == 1, plan.photos[0].isEmpty, attachments.count > 1 {
                    plan.photos = [Array(2..<(2 + min(2, otherPhotos.count)))]
                }
                plainPrompt = nil
                filesNow = []
                messageNow = nil
                if !agent, plan.searchQuery != nil, !Plan.mayNeedWeb(text) {
                    busy = working
                    full = try await think("Answer my last message directly. Do not search the web.", image: nil,
                                           history: pcHistory(), into: replyID)
                    try Task.checkCancellation()
                    plan = Plan.parse(full)
                    plan.actions.removeAll { if case .search = $0 { return true } else { return false } }
                    if plan.say.isEmpty, plan.actions.isEmpty { plan.say = full.trimmingCharacters(in: .whitespacesAndNewlines) }
                }
                // Web search: run it, hand the results back, let the brain answer (at most two rounds).
                var rounds = 0
                while let query = plan.searchQuery, rounds < 2 {
                    rounds += 1
                    update(replyID, text: "Searching the web for “\(query)”…")
                    busy = "Searching…"
                    noteStatus("Searching: \(query)", into: replyID)
                    let results = try await WebSearch.run(query)
                    closeStep()
                    busy = working
                    let followUp = "Web results for \"\(query)\":\n\(results)\n\nUse these to answer my last message. Mention the sources you used."
                    full = try await think(followUp, image: nil, history: pcHistory(), into: replyID)
                    try Task.checkCancellation()
                    plan = Plan.parse(full)
                }
                plan.actions.removeAll { if case .search = $0 { return true } else { return false } }
                // 12-20: a video scan nobody asked for (a plain message the brain turned into one): answer instead
                if !agent, plan.videoScan != nil, !Plan.mayWatch(text) {
                    busy = working
                    full = try await think("Answer my last message directly. Do not watch any videos.", image: nil,
                                           history: pcHistory(), into: replyID)
                    try Task.checkCancellation()
                    plan = Plan.parse(full)
                    plan.videoScan = nil
                    if plan.say.isEmpty, plan.actions.isEmpty { plan.say = full.trimmingCharacters(in: .whitespacesAndNewlines) }
                }
                // 12-20: steering the running scan from the chat ("also look for keys", "skip this one", "stop and
                // show me"). On a message that asks for no such thing, the brain answers instead.
                if let control = plan.scanControl {
                    if !agent, scanLive != nil, !Plan.mayControlScan(text) {
                        busy = working
                        full = try await think("Answer my last message directly. Do not change or stop the video scan.",
                                               image: nil, history: pcHistory(), into: replyID)
                        try Task.checkCancellation()
                        plan = Plan.parse(full)
                        plan.scanControl = nil
                        plan.videoScan = nil
                        if plan.say.isEmpty, plan.actions.isEmpty { plan.say = full.trimmingCharacters(in: .whitespacesAndNewlines) }
                    } else {
                        let said = await controlScan(control, text: text)
                        try Task.checkCancellation()
                        plan.say = said                       // anything else it asked for in the same reply still runs
                        plan.scanControl = nil
                    }
                }
                // 12-20: watching videos (on the computer) runs BESIDE the chat: this turn ends here and the chat stays
                // usable. The pictures and the report go into the chat as they come; when it is done the findings go
                // to the brain, which answers in a new bubble (`afterScan`).
                if let scan = plan.videoScan {
                    if scanLive != nil {
                        plan = Plan(say: "A video scan is already running. Tell me what to change in it, or to stop it, "
                                    + "and ask for the new one after.", actions: [])
                    } else {
                        let say = plan.say.isEmpty ? "Watching…" : plan.say
                        try startScan(scan, asked: text, anchor: replyID, in: conversation.id)   // throws: computer off
                        update(replyID, text: say)
                        plan.say = say
                        plan.videoScan = nil
                    }
                }
                // A brain that "answers" a plain question by making an image (it drew the 50 state capitals as
                // gibberish once): ask again for text instead of starting the image generator.
                let worked = plan.actions.filter { !$0.isQueueControl }
                let makesOnly = !worked.isEmpty && worked.allSatisfy { if case .make = $0 { return true } else { return false } }
                if !agent, makesOnly, !Plan.asksForPicture(text), !Plan.asksForAnother(text, after: conversation.messages) {
                    busy = working
                    let retry = "Answer my last message in plain text. Do not make an image."
                    full = try await think(retry, image: nil, history: pcHistory(), into: replyID)
                    try Task.checkCancellation()
                    plan = Plan.parse(full)
                    plan.actions.removeAll { if case .make = $0 { return true } else { return false } }
                    if plan.say.isEmpty, plan.actions.isEmpty { plan.say = full.trimmingCharacters(in: .whitespacesAndNewlines) }
                }
                plan = plan.withPrompts(userText: text, useMyWords: Rules.shared.useMyWords, agent: agent)
                // 12-20: the brain stopping the scan through the line (queue_cancel) keeps what it found, like the
                // card's "Stop and show me", unless my words say to throw it away.
                if let scanID = scanJobID, scanHere != nil, !Plan.saysDiscard(text) {
                    var kept = false
                    plan.actions = plan.actions.compactMap { a -> Plan.Action? in
                        guard case .queueCancel(let ids) = a, ids.contains(scanID) else { return a }
                        kept = true
                        let rest = ids.filter { $0 != scanID }
                        return rest.isEmpty ? nil : .queueCancel(rest)
                    }
                    if kept {
                        finishScan()
                        if plan.say.isEmpty { plan.say = "Stopping the scan. What it found so far is on its way." }
                    }
                }
                // 12-25: the computer ended the turn with nothing (seen when its chat model was swapped under the
                // request). That was drawn as a bare "…" for ever; now it is an error with Retry, and waiting
                // messages hold. Replies that are only a file, a memory, a skill question or a hunt are not empty.
                if plan.say.isEmpty, plan.actions.isEmpty, !plan.original, conversation.messages.last?.id == replyID,
                   conversation.messages.last?.skill == nil, !jobs.contains(where: { $0.conversation == conversation.id }) {
                    throw PCError.server("No answer came back.")
                }
                let nothing = plan.actions.isEmpty && !plan.original
                if isPerson(replyID) {
                    sayInParts(plan.say, into: replyID)
                    if plan.say.isEmpty { dropIfEmpty(replyID) }        // only a photo came
                } else {
                    update(replyID, text: plan.say.isEmpty ? (nothing ? "…" : "On it.") : plan.say)
                }
                answered = true
                // 11-17: managing the computer's line (stop, move, free memory) runs at once, before any picture work.
                let control = plan.actions.filter { $0.isQueueControl }
                var work = plan
                work.actions.removeAll { $0.isQueueControl }
                if !control.isEmpty { await Agent.control(control, chat: self, said: !plan.say.isEmpty) }
                try Task.checkCancellation()
                if !plan.sends.isEmpty {
                    sendPhotos(plan.sends, back: plan.back, in: conversation.id)
                } else if !work.actions.isEmpty || work.original {
                    // Photo changes just run. Only a video (minutes of the computer's time) asks first.
                    let hasVideo = work.actions.contains { if case .video = $0 { return true } else { return false } }
                    if Rules.shared.askBeforeVideo, hasVideo {
                        pendingPlanChat = conversation.id
                        pendingPlanAnswer = replyID
                        pendingPlan = work
                    } else {
                        startJob(work, answer: replyID)     // the computer works, the chat stays free
                    }
                }
            } catch is CancellationError {
                dropIfEmpty(replyID)                // stopped before any words came: no empty "…" bubble left behind
            } catch {
                dropIfEmpty(replyID)
                let left = !answered && conversation.messages.contains(where: { $0.id == replyID })
                fail(error, retry: text, partial: left ? replyID : nil)
            }
            finishWork(replyID)
            // A stopped send must not clear the busy state of a newer one that is already running.
            if gen == sendGen {
                busy = nil
                progress = nil
                agentTurn = false
            }
            save()
        }
    }

    // MARK: roleplay

    /// The open chat is a character's, and the computer plays it.
    var inRole: Bool { conversation.role != nil && Desktop.keepsRoles }

    private func isPerson(_ id: UUID) -> Bool { conversation.messages.first { $0.id == id }?.person == true }

    /// The character speaks in this answer: not after its end, and not in an answer Fixer gives in between.
    private static func speaks(_ v: [String: Any]) -> Bool {
        v["on"] as? Bool == true && v["aside"] as? Bool != true
    }

    /// The computer said whose chat this is, and who gives the answer being written. What the answer showed so far goes.
    private func noteRole(_ v: [String: Any], in conv: UUID, reply: UUID?) {
        var tag: RoleTag?
        if v["on"] as? Bool == true {
            tag = RoleTag(v)
            if tag == nil { return }
        } else {
            dropLater(conv)
        }
        guard conv == conversation.id else {
            if let known = History.peek(conv), known.role != tag { change(conv) { $0.role = tag } }
            return
        }
        if conversation.role != tag { conversation.role = tag }
        guard let i = conversation.messages.firstIndex(where: { $0.id == reply }) else { return }
        conversation.messages[i].person = Self.speaks(v) ? true : nil
        conversation.messages[i].text = ""
        conversation.messages[i].steps = nil
        conversation.messages[i].thought = nil
        conversation.messages[i].thoughtSeconds = nil
        if live?.message == reply { live?.step = nil }
    }

    // MARK: a character writes first

    private func laterOf(_ conv: UUID) -> RoleLater? {
        conv == conversation.id ? conversation.later : History.peek(conv)?.later
    }

    private func noteLater(_ v: [String: Any], in conv: UUID) {
        guard Desktop.keepsRoles, exists(conv), let later = RoleLater(v) else { return }
        change(conv) { $0.later = later }
        let tag = conv == conversation.id ? conversation.role : History.peek(conv)?.role
        if let tag { RoleAlerts.set(later, chat: conv, name: tag.name) }
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(max(0, later.at.timeIntervalSinceNow) + 1))
            self?.collectTexts()
        }
    }

    func dropLater(_ conv: UUID) {
        RoleAlerts.drop(conv)
        if laterOf(conv) != nil { change(conv) { $0.later = nil } }
    }

    /// What characters of this mode have written meanwhile is fetched, once its time has come.
    func collectTexts() {
        guard Desktop.keepsRoles, Desktop.shared.isOn, !collecting, AppLock.shared.hiddenChat == nil else { return }
        collecting = true
        let here = room
        Task {
            defer { collecting = false }
            let rows = await Task.detached(priority: .utility) { History.summaries().rows }.value
            let now = Date()
            let due: [UUID] = rows.filter { row in
                guard row.role != nil, let later = row.later, Modes.belongs(row.mode, to: here) else { return false }
                return later.at <= now
            }.map { $0.id }
            guard !due.isEmpty, here == room, let texts = try? await RoleStore.shared.texts(due) else { return }
            for conv in due {
                guard let later = laterOf(conv), later.at <= now else { continue }      // I have written meanwhile
                if let t = texts.first(where: { $0.chat == conv }) { take(t) }
                dropLater(conv)
            }
        }
    }

    private func take(_ t: RoleWritten) {
        let known = t.chat == conversation.id ? conversation.messages : History.peek(t.chat)?.messages ?? []
        guard !known.contains(where: { $0.id == t.id }) else { return }
        if !t.say.isEmpty {
            var m = Message(role: .fixer, text: t.say)
            m.id = t.id
            m.date = t.at
            m.person = true
            post(m, to: t.chat)
        }
        let photos = t.photos.filter { p in !known.contains(where: { $0.photo == p.id }) }
        if !photos.isEmpty { sendPhotos(photos, back: nil, in: t.chat) }
    }

    /// A character's whole answer: its parts come one after the other, with time to write each.
    private func sayInParts(_ text: String, into id: UUID) {
        let parts = RoleText.parts(text)
        if parts.count > 1 {
            pace = RolePace(message: id, shown: 1)
            Task {
                for i in 1..<parts.count {
                    try? await Task.sleep(for: .seconds(RoleText.seconds(parts[i])))
                    guard pace?.message == id else { return }       // a newer answer: this one is shown whole
                    pace?.shown = i + 1
                }
                pace = nil
            }
        }
        update(id, text: text)
    }

    /// The Chat tab shows an ordinary chat: a character's gives way to the last one. What runs goes on into its own chat.
    func showChats() {
        if inRole { park(in: room) }
    }

    /// The Roleplay tab brings back the chat that was open there. False: none was.
    func showRole() -> Bool {
        if inRole { return true }
        let all = UserDefaults.standard.dictionary(forKey: Self.roleKey) as? [String: String] ?? [:]
        guard Desktop.keepsRoles, let id = all[room].flatMap({ UUID(uuidString: $0) }), !History.isLocked(id),
              !History.hasLockedFiles(id), let c = History.load(id), c.role != nil, !c.messages.isEmpty,
              Modes.belongs(c.mode, to: room) else { return false }
        open(c, keepReply: true)
        return true
    }

    /// Back to the list of characters.
    func closeRole() {
        showChats()
        forgetRole()
    }

    private func forgetRole() {
        var all = UserDefaults.standard.dictionary(forKey: Self.roleKey) as? [String: String] ?? [:]
        all[room] = nil
        UserDefaults.standard.set(all, forKey: Self.roleKey)
    }

    /// Opens the character's chat: the saved one, or a new one with its first message.
    func openRole(_ c: RoleCharacter, chat id: UUID) {
        if id == conversation.id {
            conversation.role = c.row.tag
            save()
            return
        }
        if History.isLocked(id) { return }
        if var saved = History.load(id) {
            guard Modes.belongs(saved.mode, to: room) else { return }
            saved.role = c.row.tag
            open(saved, keepReply: true)
            return
        }
        var new = fresh()
        new.id = id
        new.title = c.row.name
        new.role = c.row.tag
        if !c.opening.isEmpty {
            var m = Message(role: .fixer, text: c.opening)
            m.person = true
            new.messages = [m]
        }
        open(new, keepReply: true)
        save()
    }

    /// The photos of one answer, until the last of them has ended.
    @MainActor
    private final class PhotoRound {
        var left: Int
        var missing: [String] = []
        var outcome = "failed"
        var why = ""
        init(_ count: Int) { left = count }
    }

    /// Each photo is a job of its own. What didn't arrive is told to the computer once, and the character says something about it.
    private func sendPhotos(_ photos: [RolePhoto], back: String?, in conv: UUID) {
        let round = PhotoRound(photos.count)
        let sent = sendCount
        let home = Modes.shared.mode(in: roomOf(conv))
        for p in photos {
            var job = Job(conversation: conv, slot: "chat:\(conv.uuidString):\(UUID().uuidString.prefix(8))", mode: home.room,
                          title: "Photo")
            job.photo = p.id
            let ctx = JobContext(id: job.id, conversation: conv, slot: job.slot, mask: nil, mode: home)
            jobs.append(job)
            jobTasks[job.id] = Task {
                do {
                    try await drawPhoto(p, ctx)
                } catch is CancellationError {
                } catch PCError.stopped(_) {
                } catch ToolError.blocked {
                    round.missing.append(p.id)
                    round.outcome = "blocked"
                } catch {
                    // a lost line is no failure: the computer goes on, and the inbox brings the photo
                    if !Task.isCancelled, !Desktop.isDrop(error) {
                        round.missing.append(p.id)
                        round.why = error.localizedDescription
                    }
                }
                round.left -= 1
                let stopped = Task.isCancelled
                endJob(ctx.id)
                if !stopped, round.left == 0, !round.missing.isEmpty, let back {
                    await tellMissing(round, turn: back, in: conv, sent: sent)
                }
            }
        }
    }

    private func drawPhoto(_ p: RolePhoto, _ job: JobContext) async throws {
        let info = PhotoInfo()
        let jobID = job.id
        let cg = try await Desktop.shared.image(
            prompt: p.prompt, start: nil, mode: home(of: job), slot: job.slot, explicit: p.explicit, photo: p.id,
            queued: { [weak self] id in Task { @MainActor in self?.updateJob(jobID, pcID: id) } },
            status: { _ in }, progress: { _ in },
            produced: { got in info.set(got) })
        try Task.checkCancellation()
        if await ContentGate.blocks(cg, Rules.shared.newFilter) { throw ToolError.blocked }
        try Task.checkCancellation()
        let got = info.value
        takePhoto(cg, p.id, words: got?.words ?? p.prompt, seed: got?.seed, recipe: got?.recipe, in: job.conversation,
                  mode: roomOf(job.conversation))
    }

    private final class PhotoInfo: @unchecked Sendable {
        private let lock = NSLock()
        private var got: PCImageInfo?
        var value: PCImageInfo? { lock.withLock { got } }
        func set(_ info: PCImageInfo) { lock.withLock { got = info } }
    }

    /// A character's photo into its chat. It never becomes the photo being worked on.
    private func takePhoto(_ cg: CGImage, _ photo: String, words: String?, seed: Int?, recipe: String?,
                           about: PhotoAbout? = nil, in conv: UUID, mode: String) {
        guard exists(conv) else { return }
        let known = conv == conversation.id ? conversation.messages : History.peek(conv)?.messages ?? []
        guard !known.contains(where: { $0.photo == photo }) else { return }
        let ui = UIImage(cgImage: cg)
        var made = Made(action: "make", words: nil)
        made.enhanced = words
        made.fromPhoto = false
        made.seed = seed
        made.recipeID = recipe
        made.origin = "made"
        var m = Message(role: .fixer, text: "", image: History.store(ui, in: conv))
        m.person = true
        m.photo = photo
        m.about = about
        m.enhanced = words
        m.fromPhoto = false
        m.did = "make"
        m.maker = recipe
        m.origin = "made"
        m.libraryID = LibraryStore.shared.add(picture: ui, meta: made.meta(kind: .picture, conversation: conv, mode: mode))
        post(m, to: conv)
        doneCount += 1
    }

    /// Photos that didn't arrive: the character says something about it. Not when I have written meanwhile.
    private func tellMissing(_ round: PhotoRound, turn: String, in conv: UUID, sent: Int) async {
        carryPending += 1
        defer { carryPending -= 1; scheduleNext() }
        while busy != nil || phoneWork || pace != nil {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if Task.isCancelled { return }
        }
        guard Desktop.shared.isOn, inRole, conversation.id == conv, sendCount == sent else { return }
        var carry: [String: Any] = ["turn": turn, "outcome": round.outcome, "video": false, "photos": round.missing]
        if round.outcome == "failed" { carry["why"] = String(round.why.prefix(300)) }
        var m = Message(role: .fixer, text: "")
        m.person = true
        let id = append(m)
        busy = working
        agentTurn = true
        beginWork(id)
        sendGen += 1
        let gen = sendGen
        task = Task {
            do {
                let full = try await streamTurn("", image: nil, history: [], into: id, carry: carry)
                try Task.checkCancellation()
                let plan = Plan.parseAgent(full)
                sayInParts(plan.say, into: id)
                if plan.say.isEmpty { dropIfEmpty(id) }
                if !plan.sends.isEmpty { sendPhotos(plan.sends, back: plan.back, in: conv) }
            } catch {
                dropIfEmpty(id)
            }
            finishWork(id)
            if gen == sendGen {
                busy = nil
                progress = nil
                agentTurn = false
            }
            save()
        }
    }

    // MARK: video scan (12-20)

    /// Starts a video scan on the computer as a task of its own (job video_scan, slot "chat:<conversation>:scan" so
    /// its Stop and a restart's inbox can find it). The chat is free meanwhile. `asked` is my message that wanted
    /// it (the answer is written for it), `anchor` the message its live card is drawn under.
    private func startScan(_ request: [String: Any], asked: String, anchor: UUID?, in conv: UUID) throws {
        guard Desktop.shared.isOn, let link = Desktop.shared.link else {
            throw PCError.server("Watching videos runs on your computer. Turn on Use my computer in Settings.")
        }
        var req = request
        if UserDefaults.standard.bool(forKey: "scan.pick"), req["urls"] == nil, Self.manyVideos(req) { req["choose"] = true }
        let every = UserDefaults.standard.integer(forKey: "scan.every")      // the saved "Look every"; chat words win
        if req["survey_s"] == nil, (1...3).contains(every) { req["survey_s"] = every }
        let home = roomOf(conv)
        req["mode"] = home
        req["mode_level"] = Modes.shared.mode(in: home).level
        var live = ScanLive()
        live.mode = home
        live.conversation = conv
        live.anchor = anchor
        live.status = "Asking your computer to watch…"
        let run = UUID()
        scanRun = run
        scanLive = live
        scanJobID = nil
        scanTask = Task {
            var outcome: (findings: String, chose: Bool)?
            do {
                outcome = try await watch(req, asked: asked, conv: conv, link: link, run: run)
            } catch is CancellationError {
            } catch PCError.stopped(_) {                // stopped on the computer (its line, "stop everything")
            } catch {
                endScan(run)
                fail(error, retry: nil, in: conv)
            }
            endScan(run)
            guard let found = outcome, !Task.isCancelled else { return }
            await afterScan(found.findings, chose: found.chose, asked: asked, conv: conv)
        }
    }

    /// The scan `run` is over: its card goes (unless a newer scan has started since).
    private func endScan(_ run: UUID) {
        guard scanRun == run else { return }
        scanRun = nil
        scanLive = nil
        scanJobID = nil
        scanTask = nil
    }

    /// Follows the scan's frames. The live card follows "scan_state"; close-ups ("scan_find"), contact sheets and the
    /// report go into the scan's own chat as they are made, whichever chat is open (12-20, the owner: scan pictures
    /// are not run through the content filter). Returns the plain findings for the brain.
    private func watch(_ req: [String: Any], asked: String, conv: UUID, link: PCLink,
                       run: UUID) async throws -> (findings: String, chose: Bool) {
        var findings = ""
        var chose = false
        let stream = Desktop.shared.jobStream("video_scan", req, slot: "chat:\(conv.uuidString):scan", link: link,
                                              queued: { [weak self] id in
                                                  Task { @MainActor in
                                                      guard let self, self.scanRun == run else { return }
                                                      self.scanJobID = id
                                                  }
                                              })
        for try await f in stream {
            let mine = scanRun == run                   // false once a newer scan owns the card
            switch f["t"] as? String {
            case "status":
                if mine, let v = f["v"] as? String, !v.isEmpty { scanLive?.status = v }
            case "scan_state":
                if mine { scanLive?.update(f) }
            case "scan_find":
                guard mine, let b64 = f["image"] as? String, let data = Data(base64Encoded: b64),
                      let ui = UIImage(data: data) else { break }
                scanLive?.addFind(f, image: ui)
            case "scan_video":
                let title = (f["video"] as? [String: Any])?["title"] as? String ?? "Video"
                var sheets: [Message] = []
                for b64 in f["sheets"] as? [String] ?? [] {
                    guard let data = Data(base64Encoded: b64), let ui = UIImage(data: data),
                          let name = History.store(ui, in: conv) else { continue }
                    var m = Message(role: .fixer, text: sheets.isEmpty ? "“\(title)”" : "", image: name)
                    m.scan = true
                    sheets.append(m)
                }
                post(sheets, to: conv)
            case "file":
                guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64),
                      let name = History.storeFile(data, ext: "zip", in: conv) else { break }
                var m = Message(role: .fixer, text: "The full report: every time, link, box, label and close-up.")
                m.file = name
                m.fileName = f["name"] as? String ?? "video-scan.zip"
                post(m, to: conv)
            case "scan_candidates":
                var choice = ScanChoice(f, request: req)
                choice.asked = asked
                choice.conversation = conv
                if !choice.candidates.isEmpty {
                    chose = true
                    let home = roomOf(conv)
                    if home == room || conv == conversation.id { scanChoice = choice } else { heldChoice = (room: home, choice: choice) }
                    if mine { scanLive = nil }          // the listing is done: the checklist takes over from the card
                }
            case "info":
                if let text = f["scan"] as? String { findings = text }
            default: break
            }
        }
        return (findings.isEmpty ? "The scan finished but sent nothing back." : findings, chose)
    }

    /// A channel, person, search, playlist or several videos: worth a checklist when "Let me pick the videos" is on.
    private static func manyVideos(_ req: [String: Any]) -> Bool {
        if ((req["videos"] as? NSNumber)?.intValue ?? 1) > 1 { return true }
        let url = (req["url"] as? String ?? "").lowercased()
        if url.hasPrefix("channel:") || url.hasPrefix("person:") || url.hasPrefix("search:") { return true }
        return !(url.contains("watch?v=") || url.contains("youtu.be/") || url.contains("/shorts/"))
    }

    /// The scan is done. A checklist: say so. Findings: the brain answers from them as a chat turn of its own, which
    /// waits for a reply being written (it never cuts one off). In another chat than the open one, the plain
    /// findings are filed there instead.
    private func afterScan(_ findings: String, chose: Bool, asked: String, conv: UUID) async {
        if chose {
            post(Message(role: .fixer, text: "Here are the videos I found. Tick the ones to watch."), to: conv)
            return
        }
        while busy != nil || phoneWork {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if Task.isCancelled { return }
        }
        guard conversation.id == conv, !onlyShown else {       // no model of a higher mode answers into a chat only shown
            post(Message(role: .fixer, text: "Your video scan finished. What it found:\n\n" + findings), to: conv)
            doneCount += 1
            return
        }
        busy = working
        sendGen += 1
        let gen = sendGen
        task = Task {
            await answerScan(findings, asked: asked, conv: conv)
            if gen == sendGen {
                busy = nil
                progress = nil
            }
            save()
        }
    }

    /// The brain's answer to a scan, in its own bubble, in WORDS ONLY: titles and on-screen text come from other
    /// people's videos, so nothing in the reply may start a tool. A reply that is only JSON shows the findings; so
    /// does an answer that failed or was stopped before a word came (the findings took minutes to get).
    private func answerScan(_ findings: String, asked: String, conv: UUID) async {
        let id = append(Message(role: .fixer, text: ""))
        beginWork(id)
        defer { finishWork(id) }
        let plain = "Here's what the scan found:\n\n" + findings
        let what = asked.isEmpty ? "what I asked the scan for" : "what I asked the scan for (“\(asked.prefix(400))”)"
        let followUp = "The video scan has finished. What it found:\n\(findings)\n\nUse this to answer \(what). Give the "
            + "times as they are written, each with its link. Say plainly when something was not found. Answer in "
            + "plain words only."
        do {
            let full = try await think(followUp, image: nil, history: pcHistory(), into: id)
            try Task.checkCancellation()
            let say = Plan.parse(full).say.trimmingCharacters(in: .whitespacesAndNewlines)
            update(id, text: (say.isEmpty || say.hasPrefix("{")) ? plain : say)
            doneCount += 1
        } catch {
            if let i = conversation.messages.firstIndex(where: { $0.id == id }) {
                let got = conversation.messages[i].text.trimmingCharacters(in: .whitespacesAndNewlines)
                if got.isEmpty || got == "…" { conversation.messages[i].text = plain }
            } else {
                // another chat was opened while the answer was being written: the findings go to the scan's own chat
                post(Message(role: .fixer, text: "Your video scan finished. What it found:\n\n" + findings), to: conv)
            }
        }
    }

    /// The checklist's "Watch N": the same scan, on exactly those videos, in the chat that asked.
    func watchChosen(_ urls: [String]) {
        guard maySend() else { return }           // the checklist is kept for its own mode
        guard let choice = scanChoice, !urls.isEmpty else { scanChoice = nil; return }
        scanChoice = nil
        var req = choice.request
        req["urls"] = urls
        req["videos"] = urls.count
        req["choose"] = nil
        let conv = choice.conversation ?? conversation.id
        let listing = scanTask                  // the listing's own run may still be closing (a moment at most)
        Task {
            _ = await listing?.value
            guard scanLive == nil else { notice = "A video scan is already running."; return }
            if conv == conversation.id, !moveUp() { return }
            let m = Message(role: .fixer, text: "Watching \(urls.count) video\(urls.count == 1 ? "" : "s")…")
            post(m, to: conv)
            do { try startScan(req, asked: choice.asked, anchor: m.id, in: conv) }
            catch { fail(error, retry: nil, in: conv) }
        }
    }

    /// "Stop and show me": the computer stops looking and sends what it has found so far.
    func finishScan() {
        guard let id = scanJobID else { return }
        scanLive?.finishing = true
        Desktop.shared.finishJob(id)
    }

    /// 12-21: my answer on a suspect the card showed ("that's it" / "not it"). It goes to the running scan, which
    /// keeps or drops that sighting by it and doesn't spend a brain check there; the answer at the end says so.
    func judgeSuspect(_ key: String, ok: Bool) {
        guard let live = scanLive, let i = live.live.firstIndex(where: { $0.key == key }) else { return }
        scanLive?.live[i].verdict = ok
        sendToScan(["verdict": ["id": key, "ok": ok] as [String: Any]], in: live)
    }

    /// The card's Skip: the video being watched wraps up with what it found, and the next one starts.
    func skipScanVideo() {
        guard let live = scanLive else { return }
        scanLive?.status = "Skipping this video…"
        sendToScan(["skip": true], in: live)
    }

    /// One change to the running scan, sent and forgotten (the card shows what the computer made of it).
    private func sendToScan(_ change: [String: Any], in live: ScanLive) {
        guard Desktop.shared.isOn, let link = Desktop.shared.link else { return }
        var payload: [String: Any] = ["action": "update", "change": change]
        if let id = scanJobID { payload["id"] = id }
        else { payload["slot"] = "chat:\(live.conversation.uuidString):scan" }
        let frames = Desktop.shared.call("queue", payload, link: link)
        Task.detached(priority: .userInitiated) { do { for try await _ in frames {} } catch {} }
    }

    /// The card's Stop: the scan only, and what it found is thrown away. A reply being written carries on.
    func stopScan() {
        guard let live = scanLive else { return }
        if let id = scanJobID { Task { _ = try? await Desktop.shared.cancelJobs([id]) } }
        else { Desktop.shared.cancel(slot: "chat:\(live.conversation.uuidString):scan") }   // not in line yet: by place
        scanTask?.cancel()
        scanTask = nil
        scanRun = nil
        scanLive = nil
        scanJobID = nil
    }

    /// The running scan, when it belongs to the mode on screen. Another mode's scan is told to nothing here.
    private var scanHere: ScanLive? { scanLive.flatMap { $0.mode == room ? $0 : nil } }

    /// One line about the running scan, added to the end of my message (never kept in the conversation), so the
    /// brain can answer questions about it and steer it. No video titles: those are other people's words.
    private func scanNote() -> String? {
        guard let live = scanHere else { return nil }
        var parts: [String] = []
        if !live.looking.isEmpty { parts.append("looking for \(live.looking)") }
        if live.videos.count > 1 {
            parts.append("on video \(min(live.current + 1, live.videos.count)) of \(live.videos.count)")
        }
        parts.append("\(ScanLive.clock(live.elapsed)) so far")
        if live.finds > 0 { parts.append("\(live.finds) frames with a find so far") }
        if let last = live.changes.last { parts.append("last change: \(last)") }
        let here = live.conversation == conversation.id ? "" : ", started in another chat"
        return "(A video scan is running on my computer\(here); this note is added automatically and is not part of my "
            + "message: " + parts.joined(separator: "; ") + ". Change or stop it only when my message asks for that.)"
    }

    /// Carries out the brain's scan_control: update (a change the running scan takes in between frames), finish
    /// (stop and show me) or stop (throw it away: only when my words say so). Returns the line for the chat.
    private func controlScan(_ control: [String: Any], text: String) async -> String {
        guard let live = scanHere, Desktop.shared.isOn, let link = Desktop.shared.link else {
            return "No video scan is running right now."
        }
        var action = control["action"] as? String ?? "update"
        if action == "stop", !Plan.saysDiscard(text) { action = "finish" }      // "stop" keeps what was found
        switch action {
        case "stop":
            stopScan()
            return "Stopped the video scan and threw away what it had."
        case "finish":
            guard scanJobID != nil else {
                stopScan()
                return "Stopped the video scan before it had started watching."
            }
            finishScan()
            return "Stopping the scan. What it found so far is on its way."
        default:
            var change = control["change"] as? [String: Any] ?? [:]
            if change["videos"] != nil, !Plan.saysHowMany(text) { change["videos"] = nil }
            if change["skip"] != nil, !Plan.saysSkip(text) { change["skip"] = nil }
            guard !change.isEmpty else { return "I couldn't tell what to change in the scan. Say it another way?" }
            var payload: [String: Any] = ["action": "update", "change": change]
            if let id = scanJobID { payload["id"] = id }
            else { payload["slot"] = "chat:\(live.conversation.uuidString):scan" }
            do {
                var n = 0
                for try await f in Desktop.shared.call("queue", payload, link: link) where f["t"] as? String == "info" {
                    n = (f["updated"] as? NSNumber)?.intValue ?? n
                }
                guard n > 0 else { return "The scan had just finished, so nothing changed." }
                return "Told the scan: \(Self.changeWords(change)). It takes effect within a few seconds."
            } catch {
                return "Couldn't reach the scan: \(error.localizedDescription)"
            }
        }
    }

    /// A change to a running scan, in plain words.
    private static func changeWords(_ c: [String: Any]) -> String {
        func list(_ k: String) -> String { ((c[k] as? [String]) ?? []).joined(separator: ", ") }
        var parts: [String] = []
        if c["find"] != nil { parts.append("look for \(list("find")) instead") }
        if c["add_find"] != nil { parts.append("also look for \(list("add_find"))") }
        if c["remove_find"] != nil { parts.append("stop looking for \(list("remove_find"))") }
        if let e = c["event"] as? String { parts.append("find the moment “\(e)”") }
        if let n = (c["videos"] as? NSNumber)?.intValue { parts.append("watch \(n) video\(n == 1 ? "" : "s") in all") }
        if c["skip"] as? Bool == true { parts.append("skip this video") }
        if let every = (c["survey_s"] as? NSNumber)?.doubleValue {
            parts.append("look every \(String(format: "%g", every)) s from the next video")
        }
        return parts.joined(separator: "; ")
    }

    /// A scan that finished while Fixer was closed (the inbox found it): its pictures (filtered), report and
    /// findings go into its chat.
    private func adoptScan(_ conv: UUID, frames: [[String: Any]]) async {
        guard exists(conv) else { return }
        for f in frames {
            switch f["t"] as? String {
            case "scan_video":
                let title = (f["video"] as? [String: Any])?["title"] as? String ?? "Video"
                var first = true
                for b64 in f["sheets"] as? [String] ?? [] {
                    guard let data = Data(base64Encoded: b64), let ui = UIImage(data: data),
                          let name = History.store(ui, in: conv) else { continue }
                    var m = Message(role: .fixer, text: first ? "“\(title)”" : "", image: name)
                    m.scan = true
                    post(m, to: conv)
                    first = false
                }
            case "file":
                guard let b64 = f["v"] as? String, let data = Data(base64Encoded: b64),
                      let name = History.storeFile(data, ext: "zip", in: conv) else { continue }
                var m = Message(role: .fixer, text: "The full report: every time, link, box, label and close-up.")
                m.file = name
                m.fileName = f["name"] as? String ?? "video-scan.zip"
                post(m, to: conv)
            case "info":
                if let text = f["scan"] as? String {
                    post(Message(role: .fixer, text: "Your video scan finished while Fixer was closed. What it found:\n\n" + text),
                         to: conv)
                }
            default: break
            }
        }
    }

    /// One turn, streamed into the reply message; the full raw reply. The computer alone answers: while it can't be
    /// reached the message waits, up to two minutes, and goes by itself once it can.
    private func think(_ prompt: String, image: CGImage?, history: [PastMessage], into replyID: UUID) async throws -> String {
        guard Desktop.shared.isOn else { throw PCError.notPaired }
        var end: Date?
        while true {
            do {
                let full = try await streamTurn(prompt, image: image, history: history, into: replyID)
                try Task.checkCancellation()           // a stopped turn says nothing about the computer
                Desktop.shared.noteAnswered()
                return full
            } catch let e as PCError where e.isUnreachable {
                try Task.checkCancellation()
                Desktop.shared.noteLink(false)
                let until = end ?? Date().addingTimeInterval(120)
                end = until
                if Date() >= until { throw PCError.notPaired }
                busy = "Connecting…"
                noteStatus("Connecting…", into: replyID)
                try await Desktop.shared.waitForLink(until: until)
                Desktop.shared.noteLink(true)
                busy = working
                noteStatus(working, into: replyID)
            }
        }
    }

    /// Voice mode: the computer reads this answer, from the moment it starts writing it.
    private func readReply(_ message: UUID, _ what: [String: Any], in conv: UUID) {
        guard conversation.id == conv, VoiceMode.shared.reads(message, in: conv) else { return }
        Speaker.shared.follow(message, what, words: { [weak self] in
            self?.conversation.messages.first { $0.id == message }?.text ?? ""
        }, failed: { line in VoiceMode.shared.failed(line) })
    }

    private func streamTurn(_ prompt: String, image: CGImage?, history: [PastMessage],
                            into replyID: UUID, carry: [String: Any]? = nil) async throws -> String {
        let carrying = carry != nil
        let started = Date()
        let thinking = PacedText { [weak self] t in
            self?.setThought(replyID, t, seconds: Date().timeIntervalSince(started))
        }
        let answer = PacedText { [weak self] t in
            guard let self, !self.isPerson(replyID) else { return }       // a character's words come whole
            self.update(replyID, text: Self.visible(t, agent: self.agentTurn))
        }
        let ear = StepEar()
        defer { ear.mind?.finish(); thinking.finish(); answer.finish() }
        let hold = ReplyHold(message: replyID)
        computerReply = hold
        defer { if computerReply === hold { computerReply = nil } }
        let conv = conversation.id
        let running = JobIDBox()
        var original: (name: String, chat: UUID)?      // my own photo, when what is open is something else
        if image != nil, !photoOwn, let name = myPhoto?.image { original = (name: name, chat: conv) }
        let stream = try await Desktop.shared.chat(history: history, text: prompt, image: image,
                                         mode: { Modes.shared.mode(in: roomOf(conv)) },
                                         rooms: { roomsBefore(conv) },
                                         messageID: carry == nil ? messageNow : nil,
                                         slot: "chat:\(conversation.id.uuidString)",
                                         plain: carry == nil ? plainPrompt : nil, scanning: scanHere != nil,
                                         attached: photoAdded,
                                         files: filesNow.map { (name: $0.name, data: $0.data) },
                                         others: image == nil ? [] : otherPhotos.compactMap { ImageKit.cgImage($0) },
                                         own: image == nil ? nil : photoOwn, original: original,
                                         carry: carry,
                                         role: conversation.role?.id,
                                         hold: hold,
                                         status: { [weak self] s in
                                             self?.busy = s
                                             self?.noteStatus(s, into: replyID)
                                         },
                                         thought: { [weak self] t in
                                             if let mind = ear.mind { mind.add(t) } else { thinking.add(t) }
                                             // an older computer sends its reasoning without a line that says so
                                             if let self, !ear.told, self.live?.step == nil, self.busy != "Thinking…" {
                                                 self.busy = "Thinking…"
                                                 self.noteStatus("Thinking…", into: replyID)
                                             }
                                         },
                                         agent: { [weak self] in self?.agentTurn = true },
                                         step: { [weak self] value in
                                             ear.told = true
                                             if self?.live?.message == replyID { self?.live?.told = true }
                                             ear.mind?.finish()
                                             ear.mind = nil
                                             guard let value, let step = self?.takeStep(value, into: replyID),
                                                   step.kind == .think, step.isOpen else { return }
                                             ear.mind = PacedText { [weak self] t in self?.setStepText(replyID, step.id, t) }
                                         },
                                         wrote: { [weak self] name in self?.setWriter(replyID, name) },
                                         proof: { [weak self] line in self?.setRead(replyID, line) },
                                         job: { [weak self] id in
                                             Task { @MainActor in
                                                 running.id = id
                                                 hold.queued = true
                                                 self?.setReplyPlace(id, replyID, in: conv)
                                                 if carrying { self?.markCarry(id) }
                                                 self?.readReply(replyID, ["job": id, "slot": "chat:\(conv.uuidString)"], in: conv)
                                             }
                                         },
                                         started: { [weak self] id, kind, label in
                                             self?.followHunt(id, kind: kind, label: label, in: conv)
                                         },
                                         memory: { [weak self] f in
                                             self?.remember(f, in: conv)
                                             if let id = running.id { Got.set(id, (f["n"] as? NSNumber)?.intValue ?? 0) }
                                         },
                                         file: { [weak self] handed in
                                             self?.receive(handed, in: conv)
                                             if carrying {          // a picture it fetched itself is not my change
                                                 self?.carryScene?.photo = self?.photo
                                                 self?.carryScene?.mask = self?.mask
                                             }
                                             if let id = running.id { Got.set(id, handed.n) }
                                         },
                                         skill: { [weak self] f in self?.setSkill(replyID, f) },
                                         cast: { [weak self] v in
                                             ear.mind?.startOver()
                                             ear.mind = nil
                                             thinking.startOver()
                                             self?.noteRole(v, in: conv, reply: replyID)
                                         },
                                         later: { [weak self] v in self?.noteLater(v, in: conv) })
        do {
            for try await chunk in stream {
                if chunk == Desktop.startOver {
                    answer.startOver()
                    continue
                }
                // An older computer's "Searching…" line stays until its next words arrive; a newer one says "Writing…" itself.
                if !ear.told, busy != working, busy != "Writing…",
                   !agentTurn || !chunk.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    busy = working
                }
                if live?.step != nil, live?.message == replyID, !chunk.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    closeStep()                            // the answer's words have started
                }
                answer.add(chunk)
            }
        } catch {
            // its failure is shown now: the inbox must not show it again
            if let id = running.id, !(error is CancellationError), !Desktop.isDrop(error) { tellFailed(id) }
            if let id = running.id, let e = error as? PCError, case .stopped = e {      // listed until its work lets go
                setReplyPlace(id, nil)
                await Desktop.live.markCollected(id)
            }
            throw error
        }
        if let id = running.id, !Task.isCancelled { setReplyPlace(id, nil) }       // heard to its end: nothing to collect
        return answer.text
    }

    /// Runs a plan directly (quick buttons, or after "ask before changing" is confirmed).
    func run(_ plan: Plan, answer: UUID? = nil) {
        if Desktop.shared.isOn {                  // 11-17: the computer works, the chat stays free
            if moveUp() { startJob(plan, answer: answer) }
            return
        }
        guard busy == nil, moveUp() else { return }
        busy = "Working…"
        task = Task {
            do { try await Agent.run(plan, chat: self) }
            catch is CancellationError {}
            catch {
                clearMask()                     // 12-24: spent paint must not catch the next change
                fail(error, retry: nil)
            }
            busy = nil
            progress = nil
            save()
        }
    }

    private static func ext(_ name: String) -> String {
        let e = (name as NSString).pathExtension.lowercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
        return e.isEmpty || e.count > 8 ? "bin" : e
    }

    /// The computer asks to remember, correct or forget something. The memory itself is only here; the chat shows each change.
    private func remember(_ f: [String: Any], in conv: UUID, job: String? = nil, said: String? = nil) {
        let store = MemoryStore.shared
        // The computer says which mode it was said in; an older one doesn't, and the chat's own mode counts.
        let home = f["mode"] as? String ?? roomOf(conv, said: said, job: job)
        guard store.use, let action = f["action"] as? String else { return }
        let text = f["text"] as? String ?? ""
        var id = (f["id"] as? String).flatMap { UUID(uuidString: $0) }
        switch action {
        case "add": id = store.add(text, byFixer: true, mode: home)?.id
        case "change": if let id { store.edit(id, text: text, in: home) }
        case "forget": if let id { store.delete(id, in: home) }
        default: return
        }
        guard let id else { return }
        var m = Message(role: .fixer, text: "")
        m.memo = id
        m.memoAction = action
        post(m, to: conv)
    }

    /// What the computer hands over in a reply, sealed as it came: a real picture or clip shows in the chat, anything else is
    /// a file to open or share. A picture also becomes the photo to work on, or joins it, so "make it red" can follow.
    private func receive(_ h: Handed, in conv: UUID) {
        guard exists(conv) else { return }
        var m = Message(role: .fixer, text: "")
        m.source = h.title.isEmpty ? h.name : h.title
        m.link = h.link.isEmpty ? nil : h.link
        if h.kind == "open" {                               // one of its finds becomes the photo to work on; it is shown already
            if conv == conversation.id, let ui = UIImage(data: h.data) {
                keepForUndo()
                photo = ImageKit.upright(ui, maxSide: 2048)
                otherPhotos = []
                photoLibraryID = nil
                clearMask()
            }
            return
        }
        if h.kind == "picture", let cg = UIImage(data: h.data)?.cgImage, Detector.blocks(cg, Rules.shared.newFilter) {
            m.text = "A picture was found, but your content filter hides it."
            m.source = nil
            post(m, to: conv)
            return
        }
        if h.kind == "picture", let ui = UIImage(data: h.data), let file = History.storeFile(h.data, ext: Self.ext(h.name), in: conv) {
            m.image = file
            m.found = true
            post(m, to: conv)
            guard conv == conversation.id, h.place != "none" else { return }
            let ready = ImageKit.upright(ui, maxSide: 2048)
            if h.place == "next", photo != nil {
                if otherPhotos.count < 9 { otherPhotos.append(ready) }
            } else {
                keepForUndo()
                photo = ready
                photoFile = file
                photoExact = max(ui.size.width, ui.size.height) <= 2048
                otherPhotos = []
                photoLibraryID = nil
                clearMask()
            }
            return
        }
        if h.kind == "clip", let file = History.storeVideo(h.data, in: conv) {
            m.video = file
            m.found = true
            post(m, to: conv)
            return
        }
        guard let file = History.storeFile(h.data, ext: Self.ext(h.name), in: conv) else { return }
        m.file = file
        m.fileName = h.name
        post(m, to: conv)
    }

    /// One take of a voice being made, sealed in the chat it came from.
    private func receiveTake(_ f: [String: Any], in conv: UUID) {
        guard exists(conv), f["format"] as? String == "pcm16", (f["channels"] as? NSNumber)?.intValue == 1,
              let rate = (f["rate"] as? NSNumber)?.doubleValue, rate > 0,
              let v = f["v"] as? String, let sound = Data(base64Encoded: v),
              let file = History.storeFile(sound, ext: "pcm", in: conv) else { return }
        let number = (f["take"] as? NSNumber)?.intValue ?? 1
        var m = Message(role: .fixer, text: "")
        m.file = file
        m.fileName = "Take \(number)"
        m.take = VoiceTake(number: number, rate: rate, seconds: Double(sound.count) / 2 / rate)
        post(m, to: conv)
    }

    /// Hides raw action JSON while it streams.
    private static func visible(_ s: String, agent: Bool = false) -> String {
        if let cut = s.range(of: Plan.mark) { return String(s[..<cut.lowerBound]) }
        if agent { return s }
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.hasPrefix("{") || t.hasPrefix("```") ? "…" : s
    }

    func saveToPhotos() {
        guard let image = photo else { return }
        PHPhotoLibrary.requestAuthorization(for: .addOnly) { status in
            Task { @MainActor in
                guard status == .authorized || status == .limited else {
                    self.notice = "To save photos, allow Fixer to add to your library in iOS Settings."
                    return
                }
                PHPhotoLibrary.shared().performChanges({
                    if let data = image.pngData() {
                        PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
                    }
                }) { ok, error in
                    Task { @MainActor in
                        self.notice = ok ? "Saved to Photos." : (error?.localizedDescription ?? "Couldn't save.")
                    }
                }
            }
        }
    }
}
